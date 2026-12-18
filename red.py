"""Red aislada del examen: este PC da DHCP al aula por su tarjeta de cable y, si el profesor quiere, internet.

Solo en Linux. Lo que necesita root lo hace el ayudante (ayudante/red_aislada.py), que `sudo ./preparar_pc.sh`
instala en /usr/local/lib/sauron/red_aislada con una regla de sudo solo para él. El estado y las concesiones se
leen de /run/sauron sin sudo: el panel los pide cada 3 s.

Salvaguardas (nunca un DHCP en la red del centro): el ayudante no arranca si responde otro servidor DHCP o si la
tarjeta ya tiene IP, y aquí se sondea cada 30 s mientras está en marcha. Si aparece un servidor desconocido (el
del centro, porque alguien ha conectado el cable de subida), se para el nuestro. Si es la VM de un alumno dada
de alta, se avisa de quién es. Al cerrar Sauron, la red se para.
"""
import ipaddress
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

from motor import BASE, CERROJO, EN_WINDOWS, ErrorSauron, ahora

# Igual que en el ayudante: al menos dos etiquetas («org» solo no vale)
DOMINIO = re.compile(r"(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
AYUDANTE = Path(os.environ.get("SAURON_AYUDANTE_RED", "/usr/local/lib/sauron/red_aislada"))
FUENTE = BASE / "ayudante" / "red_aislada.py"
RUN = Path("/run/sauron")
INTERVALO_SONDEO = 30
DEFECTO = {"interfaz": "", "red": "10.99.0.0/16", "dominios": "educa.madrid.org"}
NO_CABLE = ("lo", "virbr", "docker", "veth", "vnet", "br-", "tun", "wg", "vboxnet")


class Red:
    def __init__(self, motor, puerto_registro):
        self.motor = motor
        self.puerto_registro = int(puerto_registro)
        self.alarma = ""
        self.intrusos = {}
        self.ultimo_sondeo = ""
        self.cerrojo = threading.Lock()
        self.fin = threading.Event()
        self.ruta_config = motor.datos / "red.json"
        if not EN_WINDOWS:
            threading.Thread(target=self._vigila, daemon=True, name="red").start()

    # ------------------------------------------------------------ configuración y estado

    def config(self):
        try:
            return {**DEFECTO, **json.loads(self.ruta_config.read_text(encoding="utf-8"))}
        except (OSError, ValueError):
            return dict(DEFECTO)

    def _guarda_config(self, **cambios):
        c = {**self.config(), **cambios}
        self.ruta_config.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")

    def instalacion(self):
        if EN_WINDOWS:
            return "windows"
        if not AYUDANTE.exists():
            return "falta"
        try:
            if FUENTE.exists() and AYUDANTE.read_bytes() != FUENTE.read_bytes():
                return "desactualizado"
        except OSError:
            pass
        return "ok"

    def activa(self):
        e = _lee_json(RUN / "estado.json")
        return e if e.get("activa") else None

    def estado(self):
        e = self.activa()
        salida = {"instalacion": self.instalacion(), "config": self.config(), "activa": bool(e),
                  "alarma": self.alarma, "intrusos": list(self.intrusos.values()), "ultimo_sondeo": self.ultimo_sondeo}
        if EN_WINDOWS:
            return salida
        if e:
            salida.update({k: e.get(k) for k in ("interfaz", "red", "internet", "dominios", "desde")})
            salida["ip_pc"] = e.get("ip", "").split("/")[0]
            salida["concesiones"] = self._concesiones()
        else:
            salida["interfaces"] = interfaces_de_cable()
        return salida

    def _concesiones(self):
        por_mac = {}
        ex = self.motor.examen
        if ex:
            with CERROJO:
                for m in ex.maquinas.values():
                    if m.get("mac"):
                        por_mac[m["mac"].lower()] = m
        salida = []
        try:
            lineas = (RUN / "dnsmasq.leases").read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lineas = []
        for linea in lineas:
            p = linea.split()
            if len(p) < 4:
                continue
            m = por_mac.get(p[1].lower())
            salida.append({"ip": p[2], "mac": p[1], "nombre": "" if p[3] == "*" else p[3],
                           "alta": f"{m.get('puesto', '')} {m.get('alumno_declarado') or ''} {m.get('papel', '')}".strip() if m else ""})
        return sorted(salida, key=lambda c: ipaddress.IPv4Address(c["ip"]) if _es_ip(c["ip"]) else 0)

    # ------------------------------------------------------------ acciones

    def _llama(self, *args, entrada=""):
        if EN_WINDOWS:
            raise ErrorSauron("La red aislada solo funciona con Sauron en Linux")
        if self.instalacion() == "falta":
            raise ErrorSauron("Falta preparar este PC para la red aislada: ejecuta una vez «sudo ./preparar_pc.sh»")
        try:
            r = subprocess.run(["sudo", "-n", str(AYUDANTE), *args], input=entrada, capture_output=True,
                               text=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as e:
            raise ErrorSauron(f"No se ha podido usar el ayudante de red: {e}")
        try:
            datos = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            if "password" in r.stderr or "contraseña" in r.stderr:
                raise ErrorSauron("Falta la regla de sudo de la red aislada: ejecuta una vez «sudo ./preparar_pc.sh»")
            raise ErrorSauron(f"El ayudante de red ha fallado: {(r.stderr or r.stdout).strip()[:300]}")
        if "error" in datos:
            raise ErrorSauron(datos["error"])
        return datos

    def arrancar(self, interfaz, red, cable_desconectado):
        if not cable_desconectado:
            raise ErrorSauron("Antes de arrancar el DHCP, desconecta del switch del aula el cable que va a la red "
                              "del centro y marca la casilla")
        red = (red or "").strip()
        self._guarda_config(interfaz=interfaz, red=red)
        e = self._llama("arrancar", interfaz, red, str(self.puerto_registro))
        self.alarma = ""
        self.intrusos = {}
        self._evento("red", f"Red aislada en marcha: DHCP en {e['interfaz']} ({e['red']}), este PC en {e['ip']}")
        self.actualiza_reservas()
        return e

    def parar(self, motivo="Red aislada parada"):
        if EN_WINDOWS or not self.activa():
            return {"activa": False}
        r = self._llama("parar")
        self._evento("red", motivo)
        return r

    def internet(self, modo, dominios=""):
        if modo == "dominios":
            lista = []
            for d in re.split(r"[\s,;]+", (dominios or "").strip().lower()):
                d = re.sub(r"^(\*\.|\.)+", "", d).strip(".")  # «*.educa.madrid.org» o «.org» -> sin prefijo
                if not d:
                    continue
                if not DOMINIO.fullmatch(d):
                    raise ErrorSauron(f"«{d[:80]}» no es un dominio completo: escribe, por ejemplo, educa.madrid.org")
                if d not in lista:
                    lista.append(d)
            if not lista:
                raise ErrorSauron("Escribe al menos un dominio permitido, por ejemplo educa.madrid.org")
            e = self._llama("internet", "dominios", entrada="\n".join(lista) + "\n")
            self._guarda_config(dominios=", ".join(lista))  # solo si el ayudante la ha aceptado
        else:
            e = self._llama("internet", modo)
        texto = {"no": "sin internet", "si": "con internet",
                 "dominios": "solo " + ", ".join(e.get("dominios", []))}[modo]
        self._evento("red", f"Internet para el alumnado: {texto}")
        return e

    def actualiza_reservas(self):
        """Cada VM dada de alta conserva su IP: se fija en el DHCP por su MAC."""
        e = self.activa()
        ex = self.motor.examen
        if not e or not ex:
            return
        red = ipaddress.IPv4Network(e["red"])
        with CERROJO:
            lineas = [f"{m['mac']} {m['ip']}" for m in ex.maquinas.values()
                      if m.get("mac") and _es_ip(m.get("ip", "")) and ipaddress.IPv4Address(m["ip"]) in red]
        try:
            self._llama("reservas", entrada="\n".join(lineas) + "\n")
        except ErrorSauron as err:
            self._evento("aviso", f"No se han podido fijar las IP en el DHCP: {err}")

    # ------------------------------------------------------------ vigilancia

    def _vigila(self):
        while not self.fin.wait(INTERVALO_SONDEO):
            if not self.activa():
                continue
            try:
                self.sondea()
            except Exception as e:  # noqa: BLE001 - el hilo no debe morir
                self.alarma = f"No se ha podido comprobar la red: {e}"

    def sondea(self):
        r = self._llama("sondeo")
        self.ultimo_sondeo = ahora()
        if not r.get("dnsmasq"):
            self.alarma = "El servidor DHCP (dnsmasq) se ha parado. Pulsa «Parar» y vuelve a arrancarlo."
        alumnos = self._maquinas_por_mac()
        vistos = {o["mac"] for o in r.get("otros", [])}
        for mac in [k for k in self.intrusos if k not in vistos]:  # ya lo ha quitado
            self.intrusos.pop(mac, None)
        for o in r.get("otros", []):
            m = alumnos.get(o["mac"].lower())
            if m:
                if o["mac"] not in self.intrusos:
                    quien = f"puesto {m.get('puesto', '?')}, {m.get('alumno_declarado') or ''} ({m.get('hostname', '')})"
                    self.intrusos[o["mac"]] = {**o, "quien": quien, "hora": ahora()}
                    self._evento("aviso", f"Hay un servidor DHCP en la red del aula en la VM del {quien}: "
                                          f"ofrece {o['ip_ofrecida']}. Debe quitarlo de la interfaz puente.")
                continue
            # Desconocido: puede ser el DHCP del centro (cable de subida conectado). Primero, la seguridad.
            self.alarma = (f"Ha aparecido otro servidor DHCP en la red del aula ({o['servidor']}, MAC {o['mac']}, "
                           f"ofrece {o['ip_ofrecida']}): ¿se ha conectado el cable de subida? Se ha parado el DHCP "
                           "del examen para no dar IP en la red del centro.")
            self._llama("parar")
            self._evento("aviso", self.alarma)
            return r
        return r

    def _maquinas_por_mac(self):
        ex = self.motor.examen
        if not ex:
            return {}
        with CERROJO:
            return {m["mac"].lower(): dict(m) for m in ex.maquinas.values() if m.get("mac")}

    def _evento(self, tipo, texto):
        ex = self.motor.examen
        if ex:
            ex.evento(tipo, texto)

    def cerrar(self):
        """Al apagar Sauron: nunca queda un DHCP suelto."""
        self.fin.set()
        try:
            self.parar("Red aislada parada al cerrar Sauron")
        except ErrorSauron:
            pass


def _lee_json(ruta):
    try:
        return json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _es_ip(texto):
    try:
        ipaddress.IPv4Address(texto)
        return True
    except ValueError:
        return False


def interfaces_de_cable():
    """Tarjetas Ethernet de este PC que pueden ir al switch del aula (sin wifi ni interfaces virtuales)."""
    salida = []
    try:
        defecto = subprocess.run(["ip", "-4", "route", "show", "default"], capture_output=True, text=True,
                                 timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        defecto = ""
    for d in sorted(Path("/sys/class/net").iterdir()) if Path("/sys/class/net").exists() else []:
        n = d.name
        if (n.startswith(NO_CABLE) or (d / "wireless").exists() or (d / "phy80211").exists()
                or (d / "brport").exists() or (d / "tun_flags").exists()):  # wifi, puertos de un puente, tap
            continue
        try:
            if (d / "type").read_text().strip() != "1":
                continue
            cable = (d / "carrier").read_text().strip() == "1"
        except OSError:
            cable = False
        try:
            ips = re.findall(r"inet ([\d.]+/\d+)", subprocess.run(["ip", "-4", "addr", "show", "dev", n],
                                                                  capture_output=True, text=True, timeout=3).stdout)
        except (OSError, subprocess.SubprocessError):
            ips = []
        salida.append({"nombre": n, "cable": cable, "ips": ips, "salida": f"dev {n} " in defecto + " "})
    return salida
