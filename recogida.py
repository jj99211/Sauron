"""Recogida periódica de evidencias por SSH (VM Linux, usuario `user` con sudo).

Cada recogida trae un tar.gz con los ficheros del perfil y la salida de sus órdenes. En la carpeta de la
máquina quedan:
  actual/      copia del estado actual (misma ruta que en la VM)
  ordenes/     última salida de cada orden
  versiones/   cada versión distinta de cada fichero: ruta@AAAAMMDD-HHMMSS
  borrados/    ficheros que han desaparecido de la VM: ruta@AAAAMMDD-HHMMSS
  cambios.csv  hora de la recogida, ruta, nuevo/modificado/borrado, tamaño, hora del fichero, sha256
  recogidas.csv  una línea por recogida (resultado, ficheros, cambios, duración, error)
"""
import configparser
import csv
import hashlib
import json
import re
import shlex
import shutil
import subprocess
import tarfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from motor import (BASE, CERROJO, EN_WINDOWS, SIN_VENTANA, ErrorSauron, ahora, escribe_json, lee_json,
                   nombre_seguro, ruta_local)

# Siempre se recogen (además de lo que diga el perfil)
COMUNES = ["/var/log/sauron/terminales", "/home/*/.bash_history", "/root/.bash_history"]
CAMBIADOS_DEFECTO = ["/etc", "/home", "/root", "/srv", "/var/www", "/opt"]
EXCLUIR_DEFECTO = [
    r"^/etc/(shadow|gshadow|shadow-|gshadow-|subuid|subgid|sudoers|ld\.so\.cache)",
    r"^/etc/(ssh/ssh_host_|ssl/private|NetworkManager/system-connections|cups/|apparmor\.d/cache)",
    r"^/etc/sauron/", r"^/etc/systemd/system/(timers\.target\.wants/)?sauron-aviso\.", r"^/usr/local/sbin/sauron-",
    r"^/home/user/\.ssh/authorized_keys$", r"/\.ssh/id_", r"/\.cache/", r"/\.mozilla/", r"/snap/", r"/\.local/share/Trash/",
    r"/\.config/(google-chrome|chromium|Code)/", r"/\.vscode-server/",
]
# Ficheros que solo crecen: se guarda la última copia, no cada versión
SIN_VERSIONES = re.compile(r"^(var/log/sauron/terminales/|home/[^/]+/\.bash_history$|root/\.bash_history$)")


def lee_perfil(ruta):
    c = configparser.ConfigParser(interpolation=None, allow_no_value=True, delimiters=("=",),
                                  comment_prefixes=("#", ";"), strict=False)
    c.optionxform = str
    c.read_string(Path(ruta).read_text(encoding="utf-8"))
    return c


def comprueba_perfil(texto):
    c = configparser.ConfigParser(interpolation=None, allow_no_value=True, delimiters=("=",),
                                  comment_prefixes=("#", ";"), strict=False)
    c.optionxform = str
    try:
        c.read_string(texto)
    except configparser.Error as e:
        raise ErrorSauron(f"El perfil tiene un error de formato: {e}")
    for seccion in c.sections():
        base = seccion.split()[0]
        if base not in ("perfil", "ficheros", "cambiados", "excluir", "ordenes"):
            raise ErrorSauron(f"Sección desconocida en el perfil: [{seccion}]")
        if base == "ordenes":
            for nombre, orden in c[seccion].items():
                if not orden:
                    raise ErrorSauron(f"La orden «{nombre}» de [{seccion}] no tiene texto (nombre = orden)")
    return c


def _lista(perfil, seccion, papel):
    salida = []
    for s in (seccion, f"{seccion} {papel}"):
        if perfil and perfil.has_section(s):
            for clave, valor in perfil[s].items():
                salida.append(clave if valor is None else f"{clave}={valor}")
    return salida


def _ordenes(perfil, papel):
    salida = []
    for s in ("ordenes", f"ordenes {papel}"):
        if perfil and perfil.has_section(s):
            for nombre, orden in perfil[s].items():
                if orden:
                    salida.append((nombre_seguro(nombre, "orden"), orden.strip()))
    return salida


def script_remoto(perfil, papel, desde_epoch, max_kb):
    """Script bash que se ejecuta en la VM con sudo y escribe un tar.gz en la salida."""
    ficheros = COMUNES + _lista(perfil, "ficheros", papel)
    if perfil and perfil.has_section("cambiados"):
        cambiados = _lista(perfil, "cambiados", papel)
    else:
        cambiados = CAMBIADOS_DEFECTO
    excluir = EXCLUIR_DEFECTO + _lista(perfil, "excluir", papel)
    ordenes = _ordenes(perfil, papel)
    q = shlex.quote
    partes = [
        "set -u",
        "export LC_ALL=C.UTF-8 PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        f"DESDE_EPOCH={int(desde_epoch)}",
        # Hora de inicio en la hora local de la VM (su zona horaria puede no ser la del profesor)
        "SAURON_DESDE=$(date -d \"@$DESDE_EPOCH\" '+%Y-%m-%d %H:%M:%S')",
        "SAURON_DESDE_EPOCH=$DESDE_EPOCH",
        "export SAURON_DESDE SAURON_DESDE_EPOCH",
        f"MAX_KB={int(max_kb)}",
        "FICHEROS=(" + " ".join(q(f) for f in ficheros) + ")",
        "CAMBIADOS=(" + " ".join(q(d) for d in cambiados) + ")",
        f"EXCLUIR={q('|'.join(excluir))}",
        "ORDEN_NOMBRE=(" + " ".join(q(n) for n, _ in ordenes) + ")",
        "ORDEN_TEXTO=(" + " ".join(q(o) for _, o in ordenes) + ")",
        (BASE / "plantillas" / "recogida_linux.sh").read_text(encoding="utf-8"),
    ]
    return "\n".join(partes) + "\n"


def sha256(ruta):
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for trozo in iter(lambda: f.read(1 << 20), b""):
            h.update(trozo)
    return h.hexdigest()


class Recolector:
    """Lanza las recogidas: periódicas, a petición y la final."""

    def __init__(self, motor):
        self.motor = motor
        cfg = motor.config
        self.pool = ThreadPoolExecutor(max_workers=int(cfg["recogidas_simultaneas"]))
        self.en_curso = set()
        self.proxima = 0
        self.parar = threading.Event()
        self.hilo = threading.Thread(target=self._bucle, daemon=True, name="recogida")
        self.hilo.start()

    def intervalo(self):
        ex = self.motor.examen
        return int((ex.info.get("intervalo") if ex else 0) or self.motor.config["intervalo_recogida"])

    def _bucle(self):
        while not self.parar.wait(1):
            ex = self.motor.examen
            if ex and ex.info.get("recogida_activa") and time.time() >= self.proxima:
                self.proxima = time.time() + self.intervalo()
                self.lanza_todas("periódica")

    def lanza_todas(self, motivo):
        ex = self.motor.examen
        if not ex:
            raise ErrorSauron("No hay ningún examen abierto")
        n = 0
        for m in list(ex.maquinas.values()):
            if m.get("tipo") == "vm" and m.get("ip") and not m.get("finalizada"):
                n += self.lanza(m["id"], motivo)
        return n

    def lanza(self, mid, motivo):
        with CERROJO:
            if mid in self.en_curso:
                return 0
            self.en_curso.add(mid)
        self.pool.submit(self._recoge_seguro, self.motor.examen, mid, motivo)
        return 1

    def finaliza(self, mid):
        """Recogida final de una máquina; si sale bien, queda finalizada (ver recoge)."""
        ex = self.motor.examen
        m = ex.maquinas.get(mid) if ex else None
        if not m or m.get("finalizada"):
            return 0
        with CERROJO:
            m["finalizando"] = True
            m.pop("finalizar_fallida", None)
            ex.guardar()

        def cuando_quede_libre():
            fin = time.time() + int(self.motor.config["tiempo_maximo_recogida"]) + 30
            while mid in self.en_curso and time.time() < fin:  # termina antes la recogida que esté en marcha
                time.sleep(0.5)
            if not self.lanza(mid, "finalizar"):
                with CERROJO:
                    m.pop("finalizando", None)
        threading.Thread(target=cuando_quede_libre, daemon=True, name=f"finalizar-{mid}").start()
        return 1

    def espera(self, segundos):
        fin = time.time() + segundos
        while self.en_curso and time.time() < fin:
            time.sleep(0.5)
        return not self.en_curso

    def _recoge_seguro(self, ex, mid, motivo):
        try:
            self.recoge(ex, mid, motivo)
        except Exception as e:  # que un fallo no pare las demás recogidas
            m = ex.maquinas.get(mid, {})
            m["estado_ssh"], m["ultimo_error"] = "error", f"Error inesperado: {e}"
            m.pop("finalizando", None)
            ex.evento("error", f"Recogida: error inesperado: {e}", m)
        finally:
            with CERROJO:
                self.en_curso.discard(mid)

    # ---- una recogida

    def _orden_ssh(self, ex, m):
        cfg = self.motor.config
        known = ex.carpeta / "ssh" / "known_hosts"
        con_clave = known.exists() and f"sauron-{m['id']} " in known.read_text(encoding="utf-8")
        destino, puerto = m["ip"], int(m.get("puerto_ssh") or 22)
        # Solo para las pruebas con VM en red de usuario de qemu: IP=127.0.0.1:puerto
        for par in (self.motor.redirecciones or {}).items():
            if par[0] == destino:
                destino, puerto = par[1].rsplit(":", 1)
        # Rutas entre comillas (puede haber espacios) y, en Windows, con «/». Fichero global: en Windows, uno
        # que no existe (no hay /dev/null)
        conocidas = f'"{known.as_posix()}"'
        global_ = f'"{(known.parent / "ninguno").as_posix()}"' if EN_WINDOWS else "/dev/null"
        return ["ssh", "-i", str(self.motor.clave), "-p", str(puerto),
                "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=6",
                "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=3",
                "-o", f"UserKnownHostsFile={conocidas}", "-o", f"GlobalKnownHostsFile={global_}",
                "-o", f"HostKeyAlias=sauron-{m['id']}",
                "-o", f"StrictHostKeyChecking={'yes' if con_clave else 'accept-new'}",
                "-o", "LogLevel=ERROR", "-o", "RequestTTY=no",
                f"{cfg['usuario_ssh']}@{destino}", "sudo -n bash -s"]

    def recoge(self, ex, mid, motivo):
        m = ex.maquinas.get(mid)
        if not m:
            return
        cfg = self.motor.config
        perfil = None
        nombre_perfil = ex.info.get("perfil")
        if nombre_perfil:
            ruta = self.motor.datos / "PERFILES" / f"{nombre_perfil}.ini"
            if ruta.exists():
                perfil = lee_perfil(ruta)
        script = script_remoto(perfil, m.get("papel", "vm"), ex.info.get("inicio_epoch", 0),
                               int(cfg["tamano_maximo_mb"]) * 1024)
        carpeta = ex.carpeta / m.get("carpeta", ex.ruta_maquina(m))
        carpeta.mkdir(parents=True, exist_ok=True)
        tmp = ex.carpeta / "ssh" / f"recogida_{mid}.tar.gz"
        inicio = time.time()
        try:
            with open(tmp, "wb") as salida:
                r = subprocess.run(self._orden_ssh(ex, m), input=script.encode(), stdout=salida,
                                   stderr=subprocess.PIPE, timeout=int(cfg["tiempo_maximo_recogida"]),
                                   **SIN_VENTANA)
            error = r.stderr.decode(errors="replace").strip()
            codigo = r.returncode
        except subprocess.TimeoutExpired:
            codigo, error = -1, "La recogida ha tardado demasiado y se ha cortado"
        estado = "ok"
        if codigo != 0 or tmp.stat().st_size == 0:
            estado, error = self._clasifica(codigo, error)
            ok = False
        else:
            ok = True
        resumen = {"ficheros": 0, "cambios": 0, "bytes": tmp.stat().st_size}
        if ok:
            try:
                resumen.update(self._procesa(tmp, carpeta, ex, m))
            except (tarfile.TarError, OSError, EOFError) as e:
                ok, estado, error = False, "error", f"Paquete recibido dañado: {e}"
        tmp.unlink(missing_ok=True)
        duracion = round(time.time() - inicio, 1)
        anterior = m.get("estado_ssh")
        with CERROJO:
            m["estado_ssh"] = estado
            m["ultima_recogida_intento"] = ahora()
            if ok:
                m["ultima_recogida"] = ahora()
                m["ultimo_cambio"] = ahora() if resumen.get("cambios_ficheros") else m.get("ultimo_cambio", "")
                m["ultimo_error"] = ""
                m["recogidas"] = m.get("recogidas", 0) + 1
            else:
                m["ultimo_error"] = error
            ex.guardar()
        with open(carpeta / "recogidas.csv", "a", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            if f.tell() == 0:
                w.writerow(["hora", "motivo", "resultado", "ficheros", "cambios", "bytes", "segundos", "error"])
            w.writerow([ahora(), motivo, estado, resumen["ficheros"], resumen["cambios"],
                        resumen["bytes"], duracion, error])
        if motivo == "finalizar":
            if ok:
                self.motor.finaliza(m, "recogida final correcta")
            else:
                with CERROJO:
                    m.pop("finalizando", None)
                    m["finalizar_fallida"] = error
                    ex.guardar()
                ex.evento("aviso", f"No se ha finalizado: la recogida final ha fallado ({error})", m)
            return
        if not ok and anterior != estado:
            ex.evento("recogida", f"Recogida fallida: {error}", m)
        elif ok and anterior not in (None, "ok"):
            ex.evento("recogida", "La recogida vuelve a funcionar", m)

    @staticmethod
    def _clasifica(codigo, error):
        e = error.lower()
        if codigo == -1:
            return "lenta", error
        if "identification has changed" in e or "host key verification failed" in e:
            return "clave-cambiada", ("La clave SSH de la máquina ha cambiado: puede ser otra máquina "
                                      "con la misma IP. Compruébalo y, si es correcta, acepta la clave nueva.")
        if "permission denied" in e:
            return "sin-acceso", "La máquina no acepta la clave del profesor (¿se ha repetido el alta?)"
        if "password is required" in e or "sudo:" in e:
            return "sin-sudo", "El usuario no tiene sudo sin contraseña (repite el alta)"
        if any(x in e for x in ("timed out", "no route", "refused", "unreachable", "closed")):
            return "sin-conexion", f"Sin conexión SSH ({error.splitlines()[-1] if error else codigo})"
        return "error", error.splitlines()[-1] if error else f"Código de salida {codigo}"

    def _procesa(self, tmp, carpeta, ex, m):
        hora = datetime.now().strftime("%Y%m%d-%H%M%S")
        actual = carpeta / "actual"
        indice_ruta = carpeta / ".indice.json"
        indice = lee_json(indice_ruta, {})
        vistos, filas, n = set(), [], 0
        with tarfile.open(tmp, "r:gz") as tar:
            for miembro in tar:
                if not miembro.isfile():
                    continue
                ruta = miembro.name.lstrip("./")
                if not ruta or ".." in Path(ruta).parts:
                    continue
                if ruta.startswith("_sauron/"):
                    destino = carpeta / ruta_local(ruta.replace("_sauron/", "", 1))
                    clave = ruta
                else:
                    destino = actual / ruta_local(ruta)
                    clave = ruta
                origen = tar.extractfile(miembro)
                if origen is None:
                    continue
                n += 1
                vistos.add(clave)
                nuevo_tmp = destino.with_name(destino.name + ".sauron-tmp")
                destino.parent.mkdir(parents=True, exist_ok=True)
                h = hashlib.sha256()
                with open(nuevo_tmp, "wb") as f:
                    for trozo in iter(lambda: origen.read(1 << 20), b""):
                        h.update(trozo)
                        f.write(trozo)
                huella = h.hexdigest()
                previo = indice.get(clave)
                if previo and previo["sha256"] == huella:
                    nuevo_tmp.unlink()
                    continue
                if clave == "_sauron/info.txt" or clave == "_sauron/omitidos.txt":
                    nuevo_tmp.replace(destino)
                    indice[clave] = {"sha256": huella, "bytes": miembro.size}
                    continue
                tipo = "nuevo" if not previo else "modificado"
                versionar = not SIN_VERSIONES.match(clave)
                if previo and not versionar and miembro.size < previo["bytes"] and destino.exists():
                    # Un historial o una grabación que encoge: se guarda la versión anterior
                    copia = carpeta / "versiones" / ruta_local(f"{clave}@{hora}_antes_de_encoger")
                    copia.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(destino, copia)
                    tipo = "encoge"
                    ex.evento("aviso", f"Un fichero que solo debería crecer ha encogido: /{clave}", m)
                nuevo_tmp.replace(destino)
                if versionar:
                    copia = carpeta / "versiones" / ruta_local(f"{clave.replace('_sauron/', '_', 1)}@{hora}")
                    copia.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(destino, copia)
                fecha = datetime.fromtimestamp(miembro.mtime).strftime("%Y-%m-%d %H:%M:%S")
                indice[clave] = {"sha256": huella, "bytes": miembro.size, "mtime": fecha}
                filas.append([ahora(), clave, tipo, miembro.size, fecha, huella])
        # Lo que ya no está en la VM pasa a borrados/
        for clave in list(indice):
            if clave in vistos or clave.startswith("_sauron/"):
                continue
            origen = actual / ruta_local(clave)
            if origen.exists():
                destino = carpeta / "borrados" / ruta_local(f"{clave}@{hora}")
                destino.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(origen), str(destino))
            filas.append([ahora(), clave, "borrado", "", "", indice[clave]["sha256"]])
            del indice[clave]
        escribe_json(indice_ruta, indice)
        if filas:
            with open(carpeta / "cambios.csv", "a", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                if f.tell() == 0:
                    w.writerow(["hora_recogida", "ruta", "cambio", "bytes", "hora_fichero", "sha256"])
                w.writerows(filas)
        return {"ficheros": n, "cambios": len(filas),
                "cambios_ficheros": sum(1 for f in filas if not f[1].startswith("_sauron/"))}
