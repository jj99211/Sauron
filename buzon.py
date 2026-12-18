"""Buzón de entregas por Samba.

preparar_pc.sh define el recurso ENTREGAS con path = <carpeta_buzon>/%I: cada equipo entra en una carpeta
con su propia IP y no ve las de los demás. Samba solo deja entrar si existe <carpeta_buzon>/.abierto, que
crea y borra Sauron. El vigilante mueve cada fichero ya terminado de copiar a
EXAMENES/<id>/ENTREGAS/<APELLIDO_NOMBRE>/ con el nombre normalizado, sin pisar nada.
"""
import hashlib
import os
import shutil
import threading
import time
from pathlib import Path

from motor import EN_WINDOWS, CERROJO, ahora, ip_valida, mac_de_ip, nombre_seguro, sin_choque

ESPERA_ESTABLE = 8  # segundos sin cambiar de tamaño ni de hora antes de recogerlo


class Buzon:
    def __init__(self, motor):
        self.motor = motor
        self.vistos = {}  # ruta -> (tamaño, mtime, desde cuándo está igual)
        self.parar = threading.Event()
        self.hilo = threading.Thread(target=self._bucle, daemon=True, name="buzon")
        self.hilo.start()

    def carpeta(self):
        return Path(self.motor.buzon()["carpeta"])

    def estado(self):
        """Comprobaciones para el panel."""
        c = self.carpeta()
        preparado = (not EN_WINDOWS and Path("/etc/samba/sauron.conf").exists() and c.is_dir()
                     and os.access(c, os.W_OK))
        return {"preparado": preparado, "disponible": not EN_WINDOWS, "carpeta": str(c),
                "abierto": (c / ".abierto").exists(), **{k: v for k, v in self.motor.buzon().items()
                                                         if k in ("recurso", "usuario", "clave")}}

    def abre(self, abrir):
        c = self.carpeta()
        if abrir:
            from motor import ErrorSauron
            if EN_WINDOWS:
                raise ErrorSauron("El buzón de entregas todavía no funciona con Sauron en Windows: "
                                  "solo en Linux, con Samba. La recogida por SSH sí funciona.")
            if not self.estado()["preparado"]:
                raise ErrorSauron("El buzón no está preparado en este PC: ejecuta una vez "
                                  "«sudo ./preparar_pc.sh» en la carpeta de Sauron")
            (c / ".abierto").touch()
        else:
            (c / ".abierto").unlink(missing_ok=True)

    def _bucle(self):
        while not self.parar.wait(2):
            try:
                self.revisa()
            except Exception as e:  # el vigilante no debe morir
                print(f"Buzón: {e}")

    def revisa(self):
        ex = self.motor.examen
        raiz = self.carpeta()
        if not ex or not raiz.is_dir():
            return
        presentes = set()
        ahora_s = time.time()
        for dir_ip in raiz.iterdir():
            if not dir_ip.is_dir():
                continue
            for actual, _dirs, ficheros in os.walk(dir_ip):
                for nombre in ficheros:
                    ruta = Path(actual) / nombre
                    try:
                        st = ruta.stat()
                    except FileNotFoundError:
                        continue
                    presentes.add(ruta)
                    firma = (st.st_size, st.st_mtime)
                    previo = self.vistos.get(ruta)
                    if not previo or previo[:2] != firma:
                        self.vistos[ruta] = (*firma, ahora_s)
                        continue
                    if ahora_s - previo[2] >= ESPERA_ESTABLE and ahora_s - st.st_mtime >= ESPERA_ESTABLE:
                        self._recoge(ex, dir_ip, ruta)
                        self.vistos.pop(ruta, None)
            # Carpetas vacías que han quedado dentro (la de la IP se deja)
            for actual, dirs, ficheros in os.walk(dir_ip, topdown=False):
                if Path(actual) != dir_ip and not dirs and not ficheros:
                    try:
                        os.rmdir(actual)
                    except OSError:
                        pass
        for ruta in list(self.vistos):
            if ruta not in presentes:
                del self.vistos[ruta]

    def _recoge(self, ex, dir_ip, ruta):
        ip = ip_valida(dir_ip.name)
        with CERROJO:
            m = ex.por_ip(ip) if ip else None
            puesto = (m or {}).get("puesto", "")
            alumno = ex.alumno_de_puesto(puesto) if puesto else ""
        carpeta = alumno or (f"SIN_ASIGNAR_{puesto}" if puesto else f"SIN_ASIGNAR_IP_{nombre_seguro(ip or dir_ip.name)}")
        relativa = ruta.relative_to(dir_ip)
        partes = [nombre_seguro(p) for p in relativa.parts]
        destino = sin_choque(ex.carpeta / "ENTREGAS" / carpeta / Path(*partes))
        destino.parent.mkdir(parents=True, exist_ok=True)
        h = hashlib.sha256()
        with open(ruta, "rb") as f:
            for trozo in iter(lambda: f.read(1 << 20), b""):
                h.update(trozo)
        tam = ruta.stat().st_size
        shutil.move(str(ruta), str(destino))
        fila = {"hora": ahora(), "ip": ip, "mac": (m or {}).get("mac") or mac_de_ip(ip), "puesto": puesto,
                "alumno": carpeta, "nombre_original": str(relativa),
                "nombre_final": str(destino.relative_to(ex.carpeta / "ENTREGAS")),
                "bytes": tam, "sha256": h.hexdigest()}
        ex.anota_entrega(fila)
        ex.evento("entrega", f"{relativa} -> {fila['nombre_final']} ({tam} bytes)", m, puesto)
