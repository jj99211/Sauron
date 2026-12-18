#!/usr/bin/env python3
"""Prueba de los nombres que chocan al guardar las evidencias (mayúsculas, tildes, espacios y puntos finales).

Procesa paquetes de recogida inventados en una carpeta temporal, sin red ni VM, con las reglas de Linux y con las
de Windows (solo las de los nombres: el disco sigue siendo el de este PC).
Uso:  python3 pruebas/prueba_nombres.py
"""
import csv
import io
import json
import sys
import tarfile
import tempfile
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.dont_write_bytecode = True
import motor  # noqa: E402
import recogida  # noqa: E402

fallos = 0
reloj = datetime(2026, 1, 1, 10, 0, 0)


def ok(cond, texto):
    global fallos
    print(("  OK   " if cond else "  FALLO ") + texto)
    fallos += not cond


class Hora(datetime):
    @classmethod
    def now(cls, tz=None):
        return reloj


class Examen:
    def __init__(self):
        self.eventos = []

    def evento(self, tipo, detalle, maquina=None):
        self.eventos.append(detalle)


class Maquina:
    """Carpeta de una máquina a la que le llegan recogidas, cada una un minuto después de la anterior."""

    def __init__(self, base):
        self.carpeta, self.ex = Path(base), Examen()
        self.carpeta.mkdir(parents=True, exist_ok=True)

    def recoge(self, ficheros, cortar=False):
        global reloj
        reloj += timedelta(minutes=1)
        paquete = self.carpeta.parent / "paquete.tar.gz"
        with tarfile.open(paquete, "w:gz") as t:
            for nombre, texto in ficheros.items():
                info = tarfile.TarInfo(nombre)
                info.size = len(texto.encode())
                t.addfile(info, io.BytesIO(texto.encode()))
        if cortar:
            datos = paquete.read_bytes()
            paquete.write_bytes(datos[:len(datos) * 2 // 3])
        clase = next(c for c in vars(recogida).values() if isinstance(c, type) and "_procesa" in vars(c))
        with mock.patch.object(recogida, "datetime", Hora):
            return clase._procesa(clase.__new__(clase), paquete, self.carpeta, self.ex, {})["cambios"]

    def lee(self, donde="actual"):
        base = self.carpeta / donde
        return {f.relative_to(base).as_posix(): f.read_text() for f in sorted(base.rglob("*")) if f.is_file()}

    def indice(self):
        return json.loads((self.carpeta / ".indice.json").read_text(encoding="utf-8"))

    def cambios(self):
        with open(self.carpeta / "cambios.csv", encoding="utf-8", newline="") as f:
            return [(x["ruta"], x["cambio"]) for x in csv.DictReader(f)]

    def sin_choques(self):
        for donde in ("actual", "versiones", "borrados"):
            rutas = [p.relative_to(self.carpeta).as_posix() for p in (self.carpeta / donde).rglob("*")]
            if len({motor.iguala(r) for r in rutas}) != len(rutas) or any(r.endswith((" ", ".")) for r in rutas):
                return False
        return True


def prueba(base):
    a, b = "etc/bind/Zona.local", "etc/bind/zona.local"
    print("Mayúsculas: recoger, repetir, modificar, borrar y volver a crear")
    m = Maquina(base / "a")
    m.recoge({a: "zona", b: ""})
    ok(m.lee() == {a: "zona", "etc/bind/zona~2.local": ""}, "se guardan los dos, cada uno con su contenido")
    ok(len(m.lee("versiones")) == 2 and m.sin_choques(), "tampoco chocan en versiones/")
    ok(m.cambios() == [(a, "nuevo"), (b, "nuevo")] and set(m.indice()) == {a, b}, "cambios.csv e índice: ruta original")
    ok(len(m.ex.eventos) == 1, "un aviso en los eventos")
    ok(m.recoge({b: "", a: "zona"}) == 0 and len(m.ex.eventos) == 1, "repetida en otro orden: ni cambios ni avisos")
    m.recoge({a: "zona", b: "nueva"})
    ok(m.lee() == {a: "zona", "etc/bind/zona~2.local": "nueva"}, "modificar el segundo no toca el primero")
    m.recoge({b: "nueva"})
    ok(m.lee() == {"etc/bind/zona~2.local": "nueva"}, "borrar el primero deja el segundo con su nombre")
    ok(list(m.lee("borrados").values()) == ["zona"] and set(m.indice()) == {b}, "pasa a borrados/ el que se borró")
    m.recoge({b: "nueva", a: "otra"})
    ok(m.lee() == {a: "otra", "etc/bind/zona~2.local": "nueva"} and m.sin_choques(), "al volver recupera su nombre")

    print("Sufijo ocupado, carpetas, tildes y finales")
    m = Maquina(base / "b")
    nfc, nfd = "home/u/año.txt", unicodedata.normalize("NFD", "home/u/año.txt")
    f = {"etc/z~2.conf": "1", "etc/Z.conf": "2", "etc/z.conf": "3", "srv/Web/i": "4", "srv/web/i": "5", nfc: "6",
         nfd: "7", "home/u/nota ": "8", "home/u/nota.": "9", "home/u/nota_": "10", "home/u/.bashrc": "11"}
    m.recoge(f)
    ok(sorted(m.lee().values()) == sorted(f.values()) and m.sin_choques(), "no se pierde ninguno ni choca nada")
    ok(m.lee().get("srv/web~2/i") == "5" and m.lee().get("etc/z~3.conf") == "3", "carpeta «web~2» y sufijo libre «~3»")
    ok(m.lee().get("home/u/.bashrc") == "11" and m.recoge(f) == 0, "lo que no choca no cambia; repetida: 0 cambios")
    m.recoge({k: v for k, v in f.items() if not k.startswith("srv/Web")})
    m.recoge({k: v + "x" for k, v in f.items()})
    ok(m.sin_choques() and len(m.lee()) == len(f), "carpeta borrada y recreada: sigue sin choques")

    print("Paquete cortado")
    m = Maquina(base / "c")
    grande = "".join(chr(33 + (i * i * 7 + i // 3) % 90) for i in range(60000))
    try:
        m.recoge({a: "zona", b: "dos", "etc/grande": grande}, cortar=True)
        ok(False, "el paquete cortado da error")
    except (tarfile.TarError, EOFError, OSError):
        ok((m.carpeta / ".nombres.json").exists(), "da error y se conserva el reparto de nombres")
    m.recoge({b: "dos", a: "zona", "etc/grande": "g"})
    ok(m.lee().get(a) == "zona" and m.lee().get("etc/bind/zona~2.local") == "dos", "la siguiente recogida queda bien")


def prueba_anterior(base, windows):
    """Examen empezado con la versión anterior (sin .nombres.json)."""
    print("Examen empezado con la versión anterior")
    a, b = "etc/Bind/Zona.local", "etc/bind/zona.local"
    m = Maquina(base / "d")
    m.recoge({a: "zona", b: ""})
    (m.carpeta / ".nombres.json").unlink()
    for f in sorted((m.carpeta / "actual").rglob("*"), reverse=True):
        f.unlink() if f.is_file() else f.rmdir()
    # En Windows los dos compartían fichero y quedó el contenido del último
    for ruta, texto in {a: ""}.items() if windows else {a: "zona", b: ""}.items():
        f = m.carpeta / "actual" / ruta
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(texto)
    cambios = m.recoge({a: "zona", b: ""})
    ok(m.lee() == {a: "zona", "etc/bind~2/zona.local": ""}, "actual/ queda con los dos contenidos buenos")
    ok(cambios == 0 and len({motor.iguala(p.name) for p in (m.carpeta / "actual/etc").iterdir()}) == 2,
       "sin cambios falsos ni carpetas vacías que choquen")


with tempfile.TemporaryDirectory(prefix="sauron_nombres_") as tmp:
    for windows in (False, True):
        print(f"\n== Reglas de {'Windows' if windows else 'Linux'}")
        with mock.patch.object(motor, "EN_WINDOWS", windows), mock.patch.object(recogida, "EN_WINDOWS", windows):
            if windows:  # en Windows «nota.» ya se guardaba sin el punto: también es un choque
                m = Maquina(Path(tmp) / "w" / "x")
                m.recoge({"etc/a:b": "1", "etc/a?b": "2", "etc/NUL": "3"})
                ok(m.lee() == {"etc/a_b": "1", "etc/a_b~2": "2", "etc/_NUL": "3"}, "caracteres no admitidos: sin choques")
            prueba(Path(tmp) / str(windows))
            prueba_anterior(Path(tmp) / str(windows), windows)

print(f"\n{'TODO BIEN' if not fallos else f'{fallos} FALLOS'}")
sys.exit(1 if fallos else 0)
