"""Datos de Sauron: configuración, exámenes, puestos, máquinas y eventos.

Todo se guarda en DATOS/ (JSON y CSV). Un solo examen está activo a la vez; sus datos van en
DATOS/EXAMENES/<id>/ con las evidencias en ALUMNOS/<APELLIDO_NOMBRE>/ y las entregas en ENTREGAS/.
"""
import configparser
import csv
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
from collections import deque
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
VERSION = (BASE / "VERSION").read_text(encoding="utf-8").strip()
DATOS = "DATOS"
EN_WINDOWS = os.name == "nt"
# En Windows, que las órdenes de consola (ssh, arp, powershell, icacls) no abran ventanas
SIN_VENTANA = {"creationflags": subprocess.CREATE_NO_WINDOW} if EN_WINDOWS else {}

# Todas las modificaciones de los datos se hacen con este cerrojo
CERROJO = threading.RLock()

CONFIG_DEFECTO = {
    "puerto_panel": "8781",
    "puerto_registro": "8782",
    "intervalo_recogida": "600",       # segundos entre recogidas periódicas
    "recogidas_simultaneas": "8",
    "tamano_maximo_mb": "20",          # ficheros más grandes no se recogen (se anotan)
    "tiempo_maximo_recogida": "180",   # segundos por máquina
    "usuario_ssh": "user",
    "carpeta_buzon": "/var/lib/sauron/buzon",
    "buscar_actualizaciones": "si",    # al arrancar, mira en GitHub si hay una versión nueva
}
EN_LINEA_SEGUNDOS = 150  # sin aviso en este tiempo, la VM se da por apagada
CONSEJO_RED = ("Pon su tarjeta de red en «Adaptador puente» sobre la tarjeta de red por cable del ordenador "
               "(en un portátil, nunca la wifi: usa un adaptador USB-Ethernet) y repite la orden de alta.")

TRADUCE = str.maketrans({"ñ": "n", "Ñ": "N", "ç": "c", "Ç": "C", "ß": "ss"})


class ErrorSauron(Exception):
    """Error que se muestra tal cual al profesor."""


def ahora():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def sin_tildes(texto):
    t = unicodedata.normalize("NFKD", str(texto).translate(TRADUCE))
    return "".join(c for c in t if not unicodedata.combining(c))


def nombre_seguro(texto, defecto="archivo"):
    """Nombre de fichero: sin tildes, espacios a _, solo [A-Za-z0-9._-], sin punto inicial."""
    t = re.sub(r"\s+", "_", sin_tildes(texto).strip())
    t = re.sub(r"[^A-Za-z0-9._-]", "_", t)
    t = re.sub(r"_{2,}", "_", t)
    t = re.sub(r"_*\._*", ".", t).strip("_").lstrip(".")
    return t[:150] or defecto


def normaliza_alumno(texto):
    """Apellido o nombre como se guarda: mayúsculas, sin tildes (Ñ -> N), solo A-Z, 0-9 y _ (espacios -> _)."""
    t = re.sub(r"[^A-Z0-9]+", "_", sin_tildes(str(texto)).upper())
    return t.strip("_")[:60]


def carpeta_alumno(apellido, nombre):
    """APELLIDO_NOMBRE en mayúsculas, como recoge_examen.sh."""
    t = "_".join(x for x in (normaliza_alumno(apellido), normaliza_alumno(nombre)) if x)
    return t or "SIN_NOMBRE"


def normaliza_puesto(texto):
    t = nombre_seguro(str(texto).strip(), "").upper()
    if t.isdigit():
        t = f"{int(t):02d}"
    return t[:12]


def sin_choque(destino):
    """Devuelve una ruta libre: nombre, nombre_2, nombre_3..."""
    destino = Path(destino)
    if not destino.exists():
        return destino
    base, ext = destino.stem, destino.suffix
    if destino.name.startswith(".") or not base:
        base, ext = destino.name, ""
    n = 2
    while True:
        otro = destino.with_name(f"{base}_{n}{ext}")
        if not otro.exists():
            return otro
        n += 1


def escribe_json(ruta, datos):
    ruta = Path(ruta)
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, ruta)


def lee_json(ruta, defecto):
    try:
        return json.loads(Path(ruta).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return defecto


def mac_valida(mac):
    mac = (mac or "").strip().lower()
    return mac if re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", mac) else ""


# Prefijos de MAC de máquinas virtuales (VirtualBox, QEMU/KVM, VMware, Hyper-V, Parallels, Xen)
PREFIJOS_MAC_VM = ("08:00:27", "52:54:00", "00:0c:29", "00:50:56", "00:05:69", "00:15:5d", "00:1c:42", "00:16:3e")


def es_mac_de_vm(mac):
    return bool(mac) and mac.startswith(PREFIJOS_MAC_VM)


def usuario_ssh_valido(texto):
    """Cuenta de Windows con la que entra el profesor: «usuario» o «DOMINIO\\usuario»."""
    t = (texto or "").strip()
    if not re.fullmatch(r"([A-Za-z0-9._-]{1,64}\\)?[A-Za-z0-9._ -]{1,64}", t):
        raise ErrorSauron("Nombre de usuario de Windows no válido")
    return t


def ip_valida(ip):
    ip = (ip or "").strip()
    if ip.startswith("::ffff:"):
        ip = ip[7:]
    try:
        return str(ipaddress.ip_address(ip))
    except ValueError:
        return ""


def mac_de_ip(ip):
    """MAC de una IP de la misma subred, de la tabla de vecinos (ARP)."""
    if not ip_valida(ip):
        return ""
    orden = ["arp", "-a", ip] if EN_WINDOWS else ["ip", "neigh", "show", ip]
    try:
        salida = subprocess.run(orden, capture_output=True, text=True, timeout=3, **SIN_VENTANA).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    return mac_en_salida(salida, ip)


def mac_en_salida(salida, ip):
    """La MAC de ip en la salida de «ip neigh» (Linux) o de «arp -a» (Windows, con guiones)."""
    m = re.search(r"lladdr ([0-9a-fA-F:]{17})", salida)
    if m:
        return mac_valida(m.group(1))
    for linea in salida.splitlines():
        trozos = linea.split()
        if len(trozos) >= 2 and trozos[0] == ip and re.fullmatch(r"([0-9a-fA-F]{2}-){5}[0-9a-fA-F]{2}", trozos[1]):
            return mac_valida(trozos[1].replace("-", ":"))
    return ""


_ips = {"cuando": 0.0, "datos": []}


def ips_locales():
    """IPv4 de este PC (sin loopback ni autoconfiguradas), primero la de la ruta por defecto.
    Se guarda unos segundos: el panel la pide cada 3 s y en Windows cuesta lanzar PowerShell."""
    if time.time() - _ips["cuando"] > (30 if EN_WINDOWS else 5):
        _ips.update(cuando=time.time(), datos=_ips_windows() if EN_WINDOWS else _ips_linux())
        if not _ips["datos"]:
            ip = ip_de_salida()
            _ips["datos"] = [{"interfaz": "red", "ip": ip}] if ip else []
    return _ips["datos"]


def _ips_linux():
    ips = []
    try:
        salida = subprocess.run(["ip", "-4", "-o", "addr", "show"], capture_output=True,
                                text=True, timeout=3).stdout
        for linea in salida.splitlines():
            m = re.search(r"^\d+:\s+(\S+)\s+inet\s+([\d.]+)/(\d+)", linea)
            if m and not m.group(2).startswith("127."):
                ips.append({"interfaz": m.group(1), "ip": m.group(2)})
        ruta = subprocess.run(["ip", "-4", "route", "show", "default"], capture_output=True,
                              text=True, timeout=3).stdout
        m = re.search(r"dev (\S+)", ruta)
        if m:
            ips.sort(key=lambda x: x["interfaz"] != m.group(1))
    except (OSError, subprocess.SubprocessError):
        pass
    return ips


# PowerShell: IPv4 de las tarjetas y la tarjeta de la ruta por defecto (no depende del idioma de Windows)
PS_IPS = ("$r = Get-NetRoute -DestinationPrefix 0.0.0.0/0 -ErrorAction SilentlyContinue | "
          "Sort-Object RouteMetric | Select-Object -First 1; "
          "$i = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | "
          "Select-Object InterfaceAlias, InterfaceIndex, IPAddress; "
          "@{defecto = $r.InterfaceIndex; ips = @($i)} | ConvertTo-Json -Compress")


def _ips_windows():
    try:
        salida = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_IPS],
                                capture_output=True, text=True, timeout=15, **SIN_VENTANA).stdout
        return ips_de_powershell(salida)
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


def ips_de_powershell(salida):
    datos = json.loads(salida or "{}")
    lista = datos.get("ips") or []
    if isinstance(lista, dict):
        lista = [lista]
    ips = [{"interfaz": x.get("InterfaceAlias", ""), "ip": x.get("IPAddress", ""), "indice": x.get("InterfaceIndex")}
           for x in lista if ip_valida(x.get("IPAddress")) and not x["IPAddress"].startswith(("127.", "169.254."))]
    ips.sort(key=lambda x: x["indice"] != datos.get("defecto"))
    for x in ips:
        x.pop("indice")
    return ips


def ip_de_salida():
    """IP con la que este PC sale hacia fuera (no envía nada: solo elige la ruta)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
            return "" if ip.startswith("127.") else ip
    except OSError:
        return ""


# Caracteres y nombres que Windows no admite en un fichero (en Linux todo vale salvo «/»)
NO_VALE_WINDOWS = re.compile(r'[<>:"\\|?*\x00-\x1f]')
RESERVADOS_WINDOWS = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def parte_local(parte):
    """Un trozo de ruta de la VM tal como se puede guardar en este PC."""
    if not EN_WINDOWS:
        return parte
    p = NO_VALE_WINDOWS.sub("_", parte).rstrip(" .") or "_"
    if p.split(".")[0].upper() in RESERVADOS_WINDOWS:
        p = "_" + p
    return p


def ruta_local(ruta):
    """Ruta relativa de la VM («etc/ssh/sshd_config») como ruta de este PC."""
    return Path(*[parte_local(p) for p in ruta.split("/") if p])


def iguala(nombre):
    """Dos nombres con el mismo resultado chocan en Windows o en Dropbox (mayúsculas, forma de las tildes)."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", nombre).casefold())


class NombresLocales:
    """Nombre con el que se guarda en este PC cada fichero de una VM, sin choques entre ellos.

    Linux distingue «Zona.local» de «zona.local»; Windows y Dropbox, no. El primero que llega conserva su nombre y
    el siguiente lleva un sufijo («zona~2.local»). También se cambian los espacios y puntos finales, que Dropbox no
    admite. El reparto se guarda en .nombres.json y no se olvida aunque el fichero se borre de la VM, porque
    versiones/ y borrados/ conservan sus copias. Solo se anotan las carpetas y ficheros: {carpeta: {nombre: local}}.
    """

    def __init__(self, ruta):
        self.ruta = Path(ruta)
        self.nuevo = not self.ruta.exists()
        self.mapa = lee_json(self.ruta, {})
        self.usados = {c: {iguala(x) for x in n.values()} for c, n in self.mapa.items()}
        self.cambiado = False
        self.avisos = []  # (ruta en la VM, nombre local) de los choques nuevos

    def _parte(self, carpeta, parte):
        nombres = self.mapa.setdefault(carpeta, {})
        if parte in nombres:
            return nombres[parte]
        usados = self.usados.setdefault(carpeta, set())
        base = parte_local(parte)
        limpio = base.rstrip(" .")
        base = limpio + "_" * (len(base) - len(limpio))
        local, n = base, 1
        raiz, extension = os.path.splitext(base)
        while iguala(local) in usados:
            n += 1
            local = f"{raiz}~{n}{extension}"
        nombres[parte] = local
        usados.add(iguala(local))
        self.cambiado = True
        if n > 1 or base != parte_local(parte):
            self.avisos.append((f"{carpeta}/{parte}" if carpeta else parte, local))
        return local

    def local(self, ruta):
        """Ruta relativa de la VM como ruta relativa de este PC (siempre la misma)."""
        carpeta, partes = "", []
        for parte in ruta.split("/"):
            if parte in ("", "."):
                continue
            partes.append(self._parte(carpeta, parte))
            carpeta = f"{carpeta}/{parte}" if carpeta else parte
        return Path(*partes)

    def guarda(self):
        if self.cambiado or self.nuevo:
            escribe_json(self.ruta, self.mapa)
            self.cambiado = self.nuevo = False


def protege_clave(ruta):
    """La clave privada solo la puede leer el profesor (si no, ssh se niega a usarla)."""
    if not EN_WINDOWS:
        os.chmod(ruta, 0o600)
        return
    usuario = os.environ.get("USERNAME", "")
    if os.environ.get("USERDOMAIN"):
        usuario = os.environ["USERDOMAIN"] + "\\" + usuario
    if usuario:
        subprocess.run(["icacls", str(ruta), "/inheritance:r", "/grant:r", f"{usuario}:F"],
                       capture_output=True, timeout=15, **SIN_VENTANA)


def abre_carpeta(carpeta):
    """Abre la carpeta en el explorador de archivos."""
    if EN_WINDOWS:
        os.startfile(str(carpeta))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(carpeta)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(["xdg-open", str(carpeta)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


CAMPOS_EVENTOS = ["hora", "tipo", "puesto", "maquina", "detalle"]
CAMPOS_ENTREGAS = ["hora", "ip", "mac", "puesto", "alumno", "nombre_original", "nombre_final",
                   "bytes", "sha256"]


class Examen:
    """Un examen: sus máquinas, puestos, eventos y carpetas."""

    def __init__(self, carpeta):
        self.carpeta = Path(carpeta)
        self.id = self.carpeta.name
        self.info = lee_json(self.carpeta / "examen.json", {})
        self.maquinas = lee_json(self.carpeta / "maquinas.json", {})
        self.puestos = lee_json(self.carpeta / "puestos.json", {})
        self.eventos = deque(maxlen=300)
        ruta = self.carpeta / "eventos.csv"
        if ruta.exists():
            with open(ruta, encoding="utf-8", newline="") as f:
                for fila in csv.DictReader(f):
                    self.eventos.append(fila)
        self.entregas = []
        ruta = self.carpeta / "ENTREGAS" / "entregas.csv"
        if ruta.exists():
            with open(ruta, encoding="utf-8", newline="") as f:
                self.entregas = list(csv.DictReader(f))

    # ---- guardar

    def guardar(self):
        with CERROJO:
            escribe_json(self.carpeta / "examen.json", self.info)
            escribe_json(self.carpeta / "maquinas.json", self.maquinas)
            escribe_json(self.carpeta / "puestos.json", self.puestos)

    def evento(self, tipo, detalle, maquina=None, puesto=""):
        fila = {"hora": ahora(), "tipo": tipo, "puesto": puesto or (maquina or {}).get("puesto", ""),
                "maquina": (maquina or {}).get("hostname", ""), "detalle": detalle}
        with CERROJO:
            self.eventos.append(fila)
            ruta = self.carpeta / "eventos.csv"
            nuevo = not ruta.exists()
            with open(ruta, "a", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, CAMPOS_EVENTOS)
                if nuevo:
                    w.writeheader()
                w.writerow(fila)

    def anota_entrega(self, fila):
        with CERROJO:
            self.entregas.append(fila)
            ruta = self.carpeta / "ENTREGAS" / "entregas.csv"
            ruta.parent.mkdir(parents=True, exist_ok=True)
            nuevo = not ruta.exists()
            with open(ruta, "a", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, CAMPOS_ENTREGAS)
                if nuevo:
                    w.writeheader()
                w.writerow(fila)

    # ---- alumnado y carpetas

    def alumno_de_puesto(self, puesto):
        return self.puestos.get(puesto or "", {}).get("carpeta", "")

    def carpeta_de_alumno(self, puesto):
        alumno = self.alumno_de_puesto(puesto)
        if alumno:
            return alumno
        return f"SIN_ASIGNAR_{puesto}" if puesto else "SIN_ASIGNAR"

    def ruta_maquina(self, m):
        nombre = nombre_seguro(f"{m.get('papel') or 'maq'}_{m.get('hostname') or m['id'][:8]}")
        return Path("ALUMNOS") / self.carpeta_de_alumno(m.get("puesto")) / nombre

    def reubicar(self, m):
        """Mueve las evidencias de una máquina si ha cambiado su alumno, puesto o nombre."""
        nueva = str(self.ruta_maquina(m))
        vieja = m.get("carpeta")
        if vieja == nueva:
            return
        origen, destino = self.carpeta / vieja if vieja else None, self.carpeta / nueva
        if origen and origen.exists():
            if destino.exists():
                destino = sin_choque(destino)
                nueva = str(destino.relative_to(self.carpeta))
            destino.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(origen), str(destino))
            try:
                origen.parent.rmdir()  # carpeta del alumno anterior, si ha quedado vacía
            except OSError:
                pass
        m["carpeta"] = nueva

    def pon_alumno(self, puesto, apellido, nombre, origen="profesor"):
        puesto = normaliza_puesto(puesto)
        if not puesto:
            raise ErrorSauron("Falta el puesto")
        apellido, nombre = normaliza_alumno(apellido), normaliza_alumno(nombre)
        with CERROJO:
            p = self.puestos.setdefault(puesto, {})
            if apellido or nombre:
                p.update({"apellido": apellido, "nombre": nombre,
                          "carpeta": carpeta_alumno(apellido, nombre), "origen": origen})
            else:
                self.puestos.pop(puesto, None)
            for m in self.maquinas.values():
                if m.get("puesto") == puesto:
                    self.reubicar(m)
            self.guardar()

    # ---- máquinas

    def busca(self, mid=None, mac=None):
        if mid and mid in self.maquinas:
            return self.maquinas[mid]
        if mac:
            for m in self.maquinas.values():
                if m.get("mac") == mac:
                    return m
        return None

    def por_ip(self, ip):
        """Máquina (VM o anfitrión) con esa IP; la más reciente si hay varias."""
        candidatas = [m for m in self.maquinas.values() if m.get("ip") == ip]
        candidatas.sort(key=lambda m: m.get("ultimo_aviso") or m.get("alta") or "", reverse=True)
        return candidatas[0] if candidatas else None

    def en_linea(self, m):
        t = m.get("ultimo_aviso_epoch") or 0
        return time.time() - t < EN_LINEA_SEGUNDOS


def lee_config(carpeta):
    config = configparser.ConfigParser(interpolation=None)
    config["sauron"] = CONFIG_DEFECTO
    config.read(Path(carpeta) / "configuracion.ini", encoding="utf-8")
    return config["sauron"]


class Motor:
    """Configuración, clave SSH del profesor y examen activo."""

    def __init__(self, carpeta):
        self.datos = Path(carpeta).resolve()
        for sub in ("EXAMENES", "PERFILES", "claves", "TMP"):
            (self.datos / sub).mkdir(parents=True, exist_ok=True)
        ruta = self.datos / "configuracion.ini"
        if not ruta.exists():
            c = configparser.ConfigParser(interpolation=None)
            c["sauron"] = CONFIG_DEFECTO
            with open(ruta, "w", encoding="utf-8") as f:
                f.write("# Configuración de Sauron. Se lee al arrancar.\n")
                c.write(f)
        self.config = lee_config(self.datos)
        # Perfiles de ejemplo: se copian si no hay ninguno con ese nombre
        for p in (BASE / "perfiles").glob("*.ini"):
            if not (self.datos / "PERFILES" / p.name).exists():
                shutil.copy(p, self.datos / "PERFILES" / p.name)
        self.clave = self.datos / "claves" / "sauron_ed25519"
        if not self.clave.exists():
            if not shutil.which("ssh-keygen"):
                raise ErrorSauron("No se encuentra el cliente de OpenSSH (ssh y ssh-keygen). " + (
                    "En Windows: Configuración > Aplicaciones > Características opcionales > Cliente OpenSSH."
                    if EN_WINDOWS else "Instala el paquete openssh-client."))
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C",
                            "sauron-profesor", "-f", str(self.clave)], check=True, **SIN_VENTANA)
        protege_clave(self.clave)
        # Solo para pruebas con VM qemu en red de usuario: "10.0.3.15=127.0.0.1:2223,..."
        self.redirecciones = dict(par.split("=", 1) for par in
                                  os.environ.get("SAURON_PRUEBA_SSH", "").split(",") if "=" in par)
        self.examen = None
        activo = self.datos / "examen_activo"
        if activo.exists():
            eid = activo.read_text(encoding="utf-8").strip()
            if (self.datos / "EXAMENES" / eid / "examen.json").exists():
                self.examen = Examen(self.datos / "EXAMENES" / eid)

    def clave_publica(self):
        return (self.clave.with_suffix(".pub")).read_text(encoding="utf-8").strip()

    def buzon(self):
        """Datos del buzón Samba que deja preparar_pc.sh en DATOS/buzon.ini."""
        c = configparser.ConfigParser(interpolation=None)
        c.read(self.datos / "buzon.ini", encoding="utf-8")
        b = dict(c["buzon"]) if c.has_section("buzon") else {}
        b.setdefault("carpeta", self.config["carpeta_buzon"])
        b.setdefault("recurso", "ENTREGAS")
        b.setdefault("usuario", "entregas")
        b.setdefault("clave", "")
        return b

    # ---- exámenes

    def lista_examenes(self):
        salida = []
        for d in sorted((self.datos / "EXAMENES").iterdir(), reverse=True):
            info = lee_json(d / "examen.json", None)
            if info:
                salida.append({"id": d.name, "nombre": info.get("nombre", d.name),
                               "creado": info.get("creado", ""), "terminado": info.get("terminado", ""),
                               "activo": bool(self.examen and self.examen.id == d.name)})
        return salida

    def crear_examen(self, nombre, perfil, importar_de=""):
        nombre = (nombre or "").strip()
        if not nombre:
            raise ErrorSauron("Pon un nombre al examen")
        if perfil and not (self.datos / "PERFILES" / f"{perfil}.ini").exists():
            raise ErrorSauron(f"No existe el perfil {perfil}")
        with CERROJO:
            eid = f"{datetime.now():%Y%m%d_%H%M}_{nombre_seguro(nombre)[:40]}"
            carpeta = self.datos / "EXAMENES" / eid
            if carpeta.exists():
                raise ErrorSauron("Ya hay un examen con ese nombre creado en este minuto")
            (carpeta / "ALUMNOS").mkdir(parents=True)
            (carpeta / "ENTREGAS").mkdir()
            (carpeta / "ssh").mkdir()
            info = {"nombre": nombre, "perfil": perfil, "creado": ahora(),
                    "inicio_epoch": int(time.time()), "registro_abierto": True,
                    "recogida_activa": True, "buzon_abierto": False, "terminado": ""}
            escribe_json(carpeta / "examen.json", info)
            examen = Examen(carpeta)
            if importar_de:
                self._importar_altas(examen, importar_de)
            examen.guardar()
            examen.evento("examen", f"Examen creado con el perfil {perfil or '(ninguno)'}")
            self.activar(eid)
            return examen

    def _importar_altas(self, examen, origen):
        """Copia puestos y máquinas de otro examen, sin estado ni evidencias."""
        otro = Examen(self.datos / "EXAMENES" / nombre_seguro(origen))
        examen.puestos = json.loads(json.dumps(otro.puestos))
        for mid, m in otro.maquinas.items():
            nueva = {k: v for k, v in m.items() if k in (
                "id", "token", "tipo", "mac", "ip", "hostname", "sistema", "papel", "puesto",
                "puerto_ssh", "alta", "boot_id", "so", "usuario_ssh")}
            nueva["importada_de"] = otro.id
            nueva["reinicios"] = 0
            examen.maquinas[mid] = nueva
            examen.reubicar(nueva)
        conocidas = otro.carpeta / "ssh" / "known_hosts"
        if conocidas.exists():
            shutil.copy(conocidas, examen.carpeta / "ssh" / "known_hosts")

    def borra_examen(self, eid, confirmacion):
        """Borra un examen que no está abierto, con todas sus evidencias y entregas."""
        eid = nombre_seguro(eid, "")
        carpeta = self.datos / "EXAMENES" / eid
        info = lee_json(carpeta / "examen.json", None) if eid else None
        if not info:
            raise ErrorSauron("No existe ese examen")
        if self.examen and self.examen.id == eid:
            raise ErrorSauron("No se puede borrar el examen abierto: ciérralo antes")
        if (confirmacion or "").strip() != info.get("nombre", eid):
            raise ErrorSauron("El nombre escrito no coincide: no se ha borrado")
        with CERROJO:
            shutil.rmtree(carpeta)

    def activar(self, eid):
        eid = nombre_seguro(eid)
        carpeta = self.datos / "EXAMENES" / eid
        if not (carpeta / "examen.json").exists():
            raise ErrorSauron("No existe ese examen")
        with CERROJO:
            self.examen = Examen(carpeta)
            (self.datos / "examen_activo").write_text(eid, encoding="utf-8")

    def cerrar_examen(self):
        with CERROJO:
            self.examen = None
            (self.datos / "examen_activo").unlink(missing_ok=True)

    # ---- altas y avisos (llegan del servicio de registro)

    def alta(self, d, ip_origen):
        """Alta de una VM Linux o Windows. Devuelve la máquina (con su token)."""
        ex = self.examen
        if not ex or not ex.info.get("registro_abierto"):
            raise ErrorSauron("El registro está cerrado")
        mac = mac_valida(d.get("mac"))
        ip = ip_valida(d.get("ip")) or ip_valida(ip_origen)
        puesto = normaliza_puesto(d.get("puesto", ""))
        if not puesto:
            raise ErrorSauron("Falta el puesto")
        papel = (d.get("papel") or "").strip().lower()
        papel = papel if papel in ("srv", "cli") else "vm"
        apellido, nombre = normaliza_alumno(d.get("apellido", "")), normaliza_alumno(d.get("nombre", ""))
        windows = d.get("so") == "windows"
        usuario_ssh = usuario_ssh_valido(d.get("usuario_ssh")) if windows else ""
        problema = self.problema_de_red(ip, ip_origen)
        if problema:
            raise ErrorSauron(problema + " " + CONSEJO_RED)
        with CERROJO:
            otra = next((x for x in ex.maquinas.values() if x.get("ip") == ip and x.get("tipo") == "vm"
                         and x["id"] != nombre_seguro(d.get("id", ""), "") and x.get("mac") != mac
                         and ex.en_linea(x) and not x.get("finalizada")), None)
            if otra:
                raise ErrorSauron(f"La IP {ip} ya la usa otra máquina encendida ({otra.get('hostname')}, puesto "
                                  f"{otra.get('puesto')}): dos máquinas con la misma IP. ¿Es un clon? Avisa al profesor.")
            m = ex.busca(nombre_seguro(d.get("id", ""), ""), mac)
            if m and mac and m.get("mac") and m["mac"] != mac:
                m = None  # mismo identificador con otra MAC: es un clon, máquina nueva
            nueva = m is None
            era_anfitrion = bool(m) and m.get("tipo") == "anfitrion"
            if nueva:
                mid = nombre_seguro(d.get("id", ""), "") or secrets.token_hex(8)
                if mid in ex.maquinas:
                    mid = secrets.token_hex(8)
                m = {"id": mid, "alta": ahora(), "reinicios": 0}
                ex.maquinas[mid] = m
            if not m.get("token"):  # p. ej., la VM se había registrado antes como anfitrión desde el navegador
                m["token"] = secrets.token_urlsafe(24)
            m.pop("aviso_red", None)
            m.update({
                "tipo": "vm", "mac": mac, "ip": ip, "puesto": puesto, "papel": papel,
                "hostname": nombre_seguro(d.get("hostname", ""), "")[:60],
                "sistema": d.get("sistema", "")[:80], "boot_id": d.get("boot_id", "")[:40],
                "puerto_ssh": int(d.get("puerto_ssh") or 22), "realta": ahora(),
                "so": "windows" if windows else "linux", "usuario_ssh": usuario_ssh,
                "ultimo_aviso": ahora(), "ultimo_aviso_epoch": time.time(),
            })
            claves = d.get("claves_host", "")
            if claves:
                self._guarda_claves_host(m, claves)
            declarado = carpeta_alumno(apellido, nombre) if (apellido or nombre) else ""
            m["alumno_declarado"] = declarado
            actual = ex.alumno_de_puesto(puesto)
            if declarado and not actual:
                ex.puestos[puesto] = {"apellido": apellido, "nombre": nombre,
                                      "carpeta": declarado, "origen": "alta"}
            elif declarado and actual != declarado:
                ex.evento("aviso", f"El puesto ya era de {actual} y la máquina dice {declarado}: "
                                   "revisa el alumno en el panel", m)
            ex.reubicar(m)
            ex.guardar()
        if era_anfitrion:
            ex.evento("aviso", "Esta máquina virtual se había registrado como ordenador del puesto desde "
                               "su navegador: queda como máquina virtual", m)
        ex.evento("alta", f"{'Alta' if nueva else 'Alta repetida'} de {m['hostname']} ({papel}) "
                          f"IP {ip} MAC {mac}", m)
        return m

    def problema_de_red(self, ip, ip_origen):
        """Texto del problema si la máquina no se puede alcanzar desde este PC; "" si todo va bien.

        Si la IP que dice tener la VM no es la IP desde la que llega la petición, entre ella y este PC hay un
        NAT (VirtualBox en NAT, portátil por wifi...) o un router: el aviso sale, pero la recogida no entra.
        """
        origen = ip_valida(ip_origen)
        if not ip or not origen or ip == origen or ip in self.redirecciones:
            return ""
        return (f"Esta máquina dice tener la IP {ip}, pero llega al profesor desde la {origen}: está detrás de "
                "un NAT o en otra red, y el profesor no puede entrar en ella.")

    def _guarda_claves_host(self, m, texto):
        """Guarda las claves públicas SSH de la VM (las envía el alta) en known_hosts."""
        lineas = []
        for linea in texto.splitlines()[:6]:
            partes = linea.split()
            if len(partes) >= 2 and re.fullmatch(r"(ssh|ecdsa|sk)-[\w@.-]+", partes[0]) \
                    and re.fullmatch(r"[A-Za-z0-9+/=]+", partes[1]):
                lineas.append(f"sauron-{m['id']} {partes[0]} {partes[1]}")
        if lineas:
            self.olvida_clave_host(m)
            with open(self.examen.carpeta / "ssh" / "known_hosts", "a", encoding="utf-8") as f:
                f.write("\n".join(lineas) + "\n")
            m["clave_host"] = "alta"

    def olvida_clave_host(self, m):
        ruta = self.examen.carpeta / "ssh" / "known_hosts"
        if ruta.exists():
            otras = [l for l in ruta.read_text(encoding="utf-8").splitlines()
                     if not l.startswith(f"sauron-{m['id']} ")]
            ruta.write_text("\n".join(otras) + ("\n" if otras else ""), encoding="utf-8")
        m.pop("clave_host", None)

    def aviso(self, d, ip_origen):
        """Aviso periódico de una VM (cada minuto y al arrancar)."""
        ex = self.examen
        if not ex:
            return "sin-examen"
        mid = nombre_seguro(d.get("id", ""), "")
        with CERROJO:
            m = ex.maquinas.get(mid)
            if not m or not hmac.compare_digest(m.get("token", ""), d.get("token", "")):
                return "desconocida"
            ip = ip_valida(d.get("ip")) or ip_valida(ip_origen)
            boot = d.get("boot_id", "")[:40]
            cambios = []
            problema = self.problema_de_red(ip, ip_origen)
            if problema and problema != m.get("aviso_red"):
                cambios.append(("aviso", problema))
            if problema:
                m["aviso_red"] = problema
            elif m.pop("aviso_red", None):
                cambios.append(("en-linea", "Vuelve a estar en la misma red que el profesor"))
            if ip and ip != m.get("ip"):
                cambios.append(("ip", f"Cambio de IP: {m.get('ip')} -> {ip}"))
                m.setdefault("ips_anteriores", []).append([ahora(), m.get("ip")])
                m["ip"] = ip
            if boot and m.get("boot_id") and boot != m["boot_id"]:
                m["reinicios"] = m.get("reinicios", 0) + 1
                cambios.append(("reinicio", f"Reinicio de la máquina (el {m['reinicios']}.º)"))
            if boot:
                m["boot_id"] = boot
            if not ex.en_linea(m) and m.get("ultimo_aviso_epoch"):
                cambios.append(("en-linea", "Vuelve a estar en línea"))
            m["ultimo_aviso"], m["ultimo_aviso_epoch"] = ahora(), time.time()
            m["uptime"] = d.get("uptime", "")[:40]
            ex.guardar()
        if m.get("finalizada"):  # ya no se vigila: sin eventos
            return "ok"
        for tipo, texto in cambios:
            ex.evento(tipo, texto, m)
        return "ok"

    def alta_anfitrion(self, puesto, apellido, nombre, ip):
        """Registro del PC anfitrión (o portátil) desde la página de alta."""
        ex = self.examen
        if not ex or not ex.info.get("registro_abierto"):
            raise ErrorSauron("El registro está cerrado")
        ip = ip_valida(ip)
        puesto = normaliza_puesto(puesto)
        if not puesto:
            raise ErrorSauron("Indica el número de puesto")
        apellido, nombre = normaliza_alumno(apellido), normaliza_alumno(nombre)
        if not (apellido and nombre):
            raise ErrorSauron("Indica el primer apellido y el nombre")
        mac = mac_de_ip(ip)
        aviso_vm = ("Esta página está abierta en una máquina virtual. El ordenador del puesto se registra "
                    "desde su propio navegador, no desde la máquina virtual; en la máquina virtual basta "
                    "con la orden wget.")
        if es_mac_de_vm(mac):
            raise ErrorSauron(aviso_vm)
        with CERROJO:
            m = ex.busca(mac=mac) if mac else None
            if m and m.get("tipo") != "anfitrion":
                raise ErrorSauron(aviso_vm)
            if not m:
                m = next((x for x in ex.maquinas.values()
                          if x.get("tipo") == "anfitrion" and x.get("ip") == ip), None)
            if not m:
                mid = secrets.token_hex(8)
                m = {"id": mid, "tipo": "anfitrion", "alta": ahora(), "reinicios": 0}
                ex.maquinas[mid] = m
            m.update({"ip": ip, "mac": mac, "puesto": puesto, "papel": "anfitrion",
                      "hostname": "anfitrion", "realta": ahora(),
                      "alumno_declarado": carpeta_alumno(apellido, nombre)})
            actual = ex.alumno_de_puesto(puesto)
            if not actual:
                ex.puestos[puesto] = {"apellido": apellido, "nombre": nombre,
                                      "carpeta": m["alumno_declarado"], "origen": "anfitrion"}
            elif actual != m["alumno_declarado"]:
                ex.evento("aviso", f"El puesto ya era de {actual} y el anfitrión dice "
                                   f"{m['alumno_declarado']}: revisa el alumno en el panel", m)
            ex.reubicar(m)
            ex.guardar()
        ex.evento("alta", f"Anfitrión registrado: IP {ip} MAC {mac or 'desconocida'}", m)
        return m

    # ---- cambios desde el panel

    def edita_maquina(self, mid, campos):
        ex = self._examen()
        with CERROJO:
            m = ex.maquinas.get(mid)
            if not m:
                raise ErrorSauron("No existe esa máquina")
            if "puesto" in campos:
                m["puesto"] = normaliza_puesto(campos["puesto"])
            if "papel" in campos and campos["papel"] in ("srv", "cli", "vm", "anfitrion"):
                m["papel"] = campos["papel"]
            if "ip" in campos:
                ip = ip_valida(campos["ip"])
                if not ip:
                    raise ErrorSauron("IP no válida")
                m["ip"] = ip
            ex.reubicar(m)
            ex.guardar()
        ex.evento("panel", f"Máquina editada: {campos}", m)

    def maquinas_de(self, mid="", puesto=""):
        """VM de un puesto, o la máquina indicada."""
        ex = self._examen()
        if mid:
            m = ex.maquinas.get(mid)
            if not m:
                raise ErrorSauron("No existe esa máquina")
            return [m]
        puesto = normaliza_puesto(puesto)
        lista = [m for m in ex.maquinas.values() if m.get("puesto") == puesto and m.get("tipo") == "vm"]
        if not lista:
            raise ErrorSauron(f"El puesto {puesto or '?'} no tiene máquinas virtuales")
        return lista

    def finaliza(self, m, motivo):
        """La máquina deja de vigilarse: sin recogidas periódicas ni fallos (sale «Finalizada»)."""
        ex = self._examen()
        with CERROJO:
            m.pop("finalizando", None)
            m.pop("finalizar_fallida", None)
            m["finalizada"] = ahora()
            ex.guardar()
        ex.evento("finalizada", f"Máquina finalizada ({motivo}): ya no se recoge", m)

    def reanuda_maquina(self, m):
        ex = self._examen()
        with CERROJO:
            m.pop("finalizada", None)
            m.pop("finalizando", None)
            ex.guardar()
        ex.evento("panel", "Máquina reanudada: vuelve a recogerse", m)

    def borra_maquina(self, mid):
        ex = self._examen()
        with CERROJO:
            m = ex.maquinas.pop(mid, None)
            if not m:
                raise ErrorSauron("No existe esa máquina")
            self.olvida_clave_host(m)
            ex.guardar()
        ex.evento("panel", "Máquina quitada de la lista (sus evidencias se conservan)", m)

    def _examen(self):
        if not self.examen:
            raise ErrorSauron("No hay ningún examen abierto")
        return self.examen
