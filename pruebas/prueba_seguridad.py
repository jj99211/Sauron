#!/usr/bin/env python3
"""Prueba de cada versión: el panel no se alcanza desde fuera, y el registro solo da lo mínimo.

Arranca Sauron con datos temporales en puertos de prueba y comprueba:
  - el panel solo escucha en 127.0.0.1 (desde las IP de la red de este PC no responde);
  - sin la cookie de sesión no se ve nada; Host u Origin extraños se rechazan (DNS rebinding);
  - el registro solo escucha con un examen abierto, no sirve la API del panel y no da datos de otros;
  - alta, aviso con token, token falso, registro cerrado; alta rechazada en NAT o con IP repetida;
  - la vista proyector solo se ve con sesión y no trae datos del alumnado;
  - finalizar y reanudar un puesto (la recogida de todas se salta las finalizadas);
  - el buzón normaliza los nombres, no pisa y atribuye por IP;
  - versiones: Acerca de y la consulta de versiones solo con sesión; no se actualiza con un examen en marcha.
GitHub no se consulta: SAURON_REPOSITORIO apunta a un puerto cerrado de este PC.
Uso:  python3 pruebas/prueba_seguridad.py
"""
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlencode

RAIZ = Path(__file__).resolve().parent.parent
PANEL, REGISTRO = 8785, 8786  # Sauron usa 8781-8782; WebPEC 8765 y sus pruebas 8793+
fallos = 0


def ok(cond, texto):
    global fallos
    print(("  OK   " if cond else "  FALLO ") + texto)
    if not cond:
        fallos += 1


def peticion(puerto, metodo, ruta, cuerpo=None, cabeceras=None, host="127.0.0.1"):
    c = http.client.HTTPConnection(host, puerto, timeout=5)
    c.request(metodo, ruta, body=cuerpo, headers=cabeceras or {})
    r = c.getresponse()
    datos = r.read()
    c.close()
    return r.status, datos.decode("utf-8", "replace"), r


def conecta(ip, puerto):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex((ip, puerto)) == 0


def ips_locales():
    salida = subprocess.run(["ip", "-4", "-o", "addr"], capture_output=True, text=True).stdout
    return [l.split()[3].split("/")[0] for l in salida.splitlines() if " lo " not in l]


def main():
    for puerto in (PANEL, REGISTRO):
        if conecta("127.0.0.1", puerto):
            sys.exit(f"El puerto {puerto} está ocupado: cierra lo que lo usa y repite la prueba")
    tmp = Path(tempfile.mkdtemp(prefix="sauron_prueba_"))
    datos = tmp / "DATOS"
    datos.mkdir()
    (datos / "configuracion.ini").write_text(
        f"[sauron]\npuerto_panel = {PANEL}\npuerto_registro = {REGISTRO}\ncarpeta_buzon = {tmp}/buzon\n")
    entorno = dict(os.environ, SAURON_REPOSITORIO="http://127.0.0.1:9/sin-github")
    proc = subprocess.Popen([sys.executable, str(RAIZ / "sauron.py"), "--sin-navegador", "--carpeta", str(datos)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=entorno)
    try:
        for _ in range(50):
            if (datos / ".sesion").exists() and conecta("127.0.0.1", PANEL):
                break
            time.sleep(0.2)
        token = (datos / ".sesion").read_text().strip()
        H = {"Host": f"127.0.0.1:{PANEL}"}
        C = {**H, "Cookie": f"sauron={token}", "Content-Type": "application/json"}

        print("Panel")
        ips = ips_locales()
        ok(bool(ips), f"este PC tiene IP de red para probar: {ips}")
        for ip in ips:
            ok(not conecta(ip, PANEL), f"el panel NO responde desde {ip}:{PANEL}")
        ok(peticion(PANEL, "GET", "/api/estado", cabeceras=H)[0] == 401, "sin cookie: 401")
        for ruta in ("/api/acerca", "/api/actualizacion?forzar=1"):
            ok(peticion(PANEL, "GET", ruta, cabeceras=H)[0] == 401, f"sin cookie, {ruta}: 401")
        ok(peticion(PANEL, "POST", "/api/actualizar", "{}", H)[0] == 401, "sin cookie, actualizar: 401")
        ok(peticion(PANEL, "GET", "/api/estado", cabeceras={**C, "Host": f"malo.example:{PANEL}"})[0] == 403,
           "Host extraño (DNS rebinding): 403")
        ok(peticion(PANEL, "GET", "/entrar?t=falso", cabeceras=H)[0] == 403, "token falso en /entrar: 403")
        st, _, r = peticion(PANEL, "GET", f"/entrar?t={token}", cabeceras=H)
        ok(st == 303 and "HttpOnly" in (r.getheader("Set-Cookie") or ""), "token bueno: cookie HttpOnly")
        ok(peticion(PANEL, "POST", "/api/examen/crear", "{}", {**C, "Origin": "http://malo.example"})[0] == 403,
           "POST con Origin extraño: 403")
        ok(not conecta("127.0.0.1", REGISTRO), "sin examen, el registro no escucha")

        st, txt, _ = peticion(PANEL, "POST", "/api/examen/crear",
                              json.dumps({"nombre": "Prueba", "perfil": "basico"}), C)
        ok(st == 200, f"crear examen ({txt[:80]})")
        time.sleep(0.5)
        estado = json.loads(peticion(PANEL, "GET", "/api/estado", cabeceras=C)[1])
        ok(estado["examen"]["recogida_activa"] is True, "la recogida periódica se activa al crear el examen")
        # Para que el alta de prueba no lance una recogida SSH a este PC
        peticion(PANEL, "POST", "/api/examen/opcion", json.dumps({"recogida_activa": False}), C)

        print("Versiones")
        st, txt, _ = peticion(PANEL, "GET", "/api/acerca", cabeceras=C)
        version = (RAIZ / "VERSION").read_text().strip()
        ok(st == 200 and json.loads(txt).get("version") == version, f"Acerca de: versión {version}")
        st, txt, _ = peticion(PANEL, "GET", "/", cabeceras=C)
        ok(f"v{version}" in txt and "@@VERSION@@" not in txt, "la barra superior lleva la versión")
        st, txt, _ = peticion(PANEL, "GET", "/api/actualizacion?forzar=1", cabeceras=C)
        ok(st == 200 and "error" in json.loads(txt), "sin GitHub, la consulta de versiones da un error legible")
        st, txt, _ = peticion(PANEL, "POST", "/api/actualizar", "{}", C)
        ok(st == 400 and "examen en marcha" in txt, "con un examen en marcha no se actualiza")

        print("Registro")
        ip_red = ips[0] if ips else "127.0.0.1"
        ok(conecta(ip_red, REGISTRO), f"con examen, el registro escucha en {ip_red}:{REGISTRO}")
        st, txt, _ = peticion(REGISTRO, "GET", "/", host=ip_red)
        ok(st == 200 and "wget -qO-" in txt, "página de alta")
        st, txt, _ = peticion(REGISTRO, "GET", "/alta", host=ip_red)
        ok(st == 200 and "sauron-profesor" in txt and txt.isascii(), "script de alta (ASCII, con la clave)")
        st, txt, _ = peticion(REGISTRO, "GET", "/alta.ps1", host=ip_red)
        ok(st == 200 and "sauron-profesor" in txt and txt.isascii() and "@@" not in txt,
           "script de alta de Windows (ASCII, con la clave y el servidor)")
        ok(peticion(REGISTRO, "GET", "/openssh.zip", host=ip_red)[0] == 404, "sin descargar, no se sirve OpenSSH")
        for ruta in ("/api/estado", "/api/descargar", "/entrar", "/app.js", "/api/maquina?id=x", "/api/acerca",
                     "/api/actualizacion"):
            ok(peticion(REGISTRO, "GET", ruta, host=ip_red)[0] == 404, f"el registro no sirve {ruta}")
        ok(peticion(REGISTRO, "POST", "/api/examen/crear", "{}", host=ip_red)[0] in (400, 404),
           "el registro no acepta acciones del panel")
        ok(peticion(REGISTRO, "POST", "/api/actualizar", "{}", host=ip_red)[0] in (400, 404),
           "el registro no deja actualizar")
        ok("Adaptador puente" in txt and "wifi" in txt, "la página de alta avisa de la red (puente, nada de wifi)")
        alta = {"puesto": "7", "apellido": "Pérez", "nombre": "Ñuño", "papel": "srv", "hostname": "srv-perez",
                "mac": "08:00:27:aa:bb:cc", "ip": "10.0.2.15", "sistema": "Debian", "boot_id": "b1"}
        F = {"Content-Type": "application/x-www-form-urlencoded"}
        st, txt, _ = peticion(REGISTRO, "POST", "/api/alta", urlencode(alta), F, host=ip_red)
        ok(st == 400 and "NAT" in txt and "puente" in txt, "alta en NAT (IP distinta de la de origen): rechazada")
        alta["ip"] = ip_red
        st, txt, _ = peticion(REGISTRO, "POST", "/api/alta", urlencode(alta), F, host=ip_red)
        resp = dict(l.split("=", 1) for l in txt.split() if "=" in l)
        ok(st == 200 and resp.get("id") and resp.get("token"), "alta aceptada con id y token")
        ok(ip_red not in txt and "PEREZ" not in txt, "la respuesta del alta no trae datos de nadie")
        win = {**alta, "mac": "08:00:27:12:12:12", "hostname": "WS2016", "puesto": "9", "so": "windows",
               "ip": "", "usuario_ssh": "Administrador & del C:"}
        st, txt, _ = peticion(REGISTRO, "POST", "/api/alta", urlencode(win), F, host=ip_red)
        ok(st == 400 and "no válido" in txt, "alta de Windows con un usuario raro: rechazada")
        otra = {**alta, "mac": "08:00:27:dd:ee:ff", "hostname": "clon", "puesto": "8"}
        st, txt, _ = peticion(REGISTRO, "POST", "/api/alta", urlencode(otra), F, host=ip_red)
        ok(st == 400 and "misma IP" in txt, "alta de otra máquina con la IP de una encendida: rechazada")
        av = {"id": resp.get("id"), "token": resp.get("token"), "ip": "10.9.9.8", "boot_id": "b2"}
        ok(peticion(REGISTRO, "POST", "/api/aviso", urlencode(av), F, host=ip_red)[1].strip() == "ok", "aviso con token")
        ok(peticion(REGISTRO, "POST", "/api/aviso", urlencode({**av, "token": "x"}), F, host=ip_red)[1].strip()
           == "desconocida", "aviso con token falso: rechazado")
        estado = json.loads(peticion(PANEL, "GET", "/api/estado", cabeceras=C)[1])
        m = estado["examen"]["maquinas"][0]
        ok(m["ip"] == "10.9.9.8" and m["reinicios"] == 1, "el aviso actualiza la IP y cuenta el reinicio")
        ok(estado["examen"]["puestos"]["07"]["carpeta"] == "PEREZ_NUNO", "carpeta del alumno PEREZ_NUNO")
        ok("token" not in json.dumps(estado), "el estado del panel no expone los tokens")
        ok(bool(m.get("aviso_red")), "aviso desde una IP distinta de la declarada: marcada como NAT u otra red")

        print("Vista proyector")
        for ruta in ("/proyector", "/api/proyector"):
            ok(peticion(PANEL, "GET", ruta, cabeceras=H)[0] == 401, f"sin cookie, {ruta}: 401")
            ok(peticion(REGISTRO, "GET", ruta, host=ip_red)[0] == 404, f"el registro no sirve {ruta}")
        st, txt, _ = peticion(PANEL, "GET", "/proyector", cabeceras=C)
        ok(st == 200 and "proyector.js" in txt and "@@" not in txt, "con sesión, la vista proyector se abre")
        st, txt, _ = peticion(PANEL, "GET", "/api/proyector", cabeceras=C)
        pr = json.loads(txt)
        ok(st == 200 and pr["examen"]["registro_abierto"] and not pr["examen"]["buzon"]["abierto"],
           "proyector: registro abierto, buzón cerrado")
        ok(not any(x in txt for x in ("PEREZ", "srv-perez", "maquinas", "puestos", "eventos", "clave")),
           "proyector: sin alumnos, máquinas, eventos ni contraseña con el buzón cerrado")

        print("Finalizar")
        st, txt, _ = peticion(PANEL, "POST", "/api/maquina/finalizar", json.dumps({"puesto": "7", "forzar": True}), C)
        ok(st == 200 and json.loads(txt)["maquinas"] == 1, "finalizar el puesto 7 (sin recogida)")
        m = json.loads(peticion(PANEL, "GET", "/api/estado", cabeceras=C)[1])["examen"]["maquinas"][0]
        ok(bool(m["finalizada"]), "la máquina sale finalizada")
        st, txt, _ = peticion(PANEL, "POST", "/api/recoger", "{}", C)
        ok(json.loads(txt).get("lanzadas") == 0, "«Recoger ahora» se salta las finalizadas")
        peticion(PANEL, "POST", "/api/maquina/reanudar", json.dumps({"puesto": "7"}), C)
        m = json.loads(peticion(PANEL, "GET", "/api/estado", cabeceras=C)[1])["examen"]["maquinas"][0]
        ok(not m["finalizada"], "«Reanudar» la vuelve a vigilar")
        peticion(PANEL, "POST", "/api/examen/opcion", json.dumps({"registro_abierto": False}), C)
        st, txt, _ = peticion(REGISTRO, "POST", "/api/alta", urlencode(alta), F, host=ip_red)
        ok(st == 400 and "cerrado" in txt, "con el registro cerrado no se aceptan altas")
        st, txt, _ = peticion(REGISTRO, "GET", "/alta", host=ip_red)
        ok("cerrado" in txt and "sauron-profesor" not in txt, "con el registro cerrado no se da el script")
        st, txt, _ = peticion(REGISTRO, "GET", "/alta.ps1", host=ip_red)
        ok("cerrado" in txt and "sauron-profesor" not in txt, "ni el de Windows")
        (datos / "OpenSSH-Win64.zip").write_bytes(b"PK")
        ok(peticion(REGISTRO, "GET", "/openssh.zip", host=ip_red)[0] == 404, "ni OpenSSH")

        print("Recogida en Windows")
        sys.path.insert(0, str(RAIZ))
        import recogida as R
        guion = R.script_windows(None, "srv", 0, 1024)
        ok(guion.isascii() and "$ORDENES.Add(@('dns'" in guion and "ConvertTo-Json" not in guion,
           "el script de Windows se genera (ASCII, con las órdenes por defecto)")
        ok("'" not in R.ORDEN_WIN.split('"', 2)[0] and R.ORDEN_WIN.count('"') == 2,
           "la orden remota de Windows va entre comillas dobles (cmd.exe)")

        print("Red aislada")
        ok(peticion(PANEL, "POST", "/api/red/arrancar", "{}", H)[0] == 401, "sin cookie, arrancar la red: 401")
        ok(peticion(PANEL, "POST", "/api/red/internet", '{"modo":"si"}', H)[0] == 401, "sin cookie, internet: 401")
        ok(all(peticion(REGISTRO, "POST", r, "{}", host=ip_red)[0] in (400, 404)
               for r in ("/api/red/arrancar", "/api/red/parar", "/api/red/internet")), "el registro no da la API de red")
        st, txt, _ = peticion(PANEL, "POST", "/api/red/arrancar", json.dumps({"interfaz": "eth0", "red": "10.99.0.0/16"}), C)
        ok(st == 400 and "desconecta" in txt, "sin marcar «cable desconectado» no se arranca el DHCP")
        st, txt, _ = peticion(PANEL, "GET", "/api/estado", cabeceras=C)
        ok(st == 200 and "red" in json.loads(txt), "el estado trae la red aislada")
        ayudante = [sys.executable, "-I", str(RAIZ / "ayudante" / "red_aislada.py")]
        sal = subprocess.run(ayudante + ["version"], capture_output=True, text=True).stdout
        ok('"version"' in sal, "el ayudante responde a «version»")
        sal = subprocess.run(ayudante + ["arrancar", "x;rm", "10.99.0.0/16", "8784"], capture_output=True, text=True)
        ok(sal.returncode != 0 and '"error"' in sal.stdout, "el ayudante sin root no hace nada")
        sys.path.insert(0, str(RAIZ / "ayudante"))
        import red_aislada as RA
        for malo in ("x;rm", "../etc", "lo", "a" * 16, ""):
            try:
                RA.valida_interfaz(malo)
                ok(False, f"interfaz {malo!r} aceptada")
            except RA.Error:
                pass
        ok(True, "el ayudante rechaza nombres de interfaz raros")
        for malo in ("8.8.0.0/16", "10.0.0.0/8", "10.99.0.1/16", "192.168.1.0/25", "texto"):
            try:
                RA.valida_red(malo)
                ok(False, f"red {malo!r} aceptada")
            except RA.Error:
                pass
        ok(RA.valida_red("10.99.0.0/16").prefixlen == 16, "el ayudante solo admite redes privadas de /16 a /24")

        print("Buzón")
        sys.path.insert(0, str(RAIZ))
        import buzon as B
        from motor import Motor
        mo = Motor(datos)
        b = B.Buzon.__new__(B.Buzon)
        b.motor, b.vistos = mo, {}
        B.ESPERA_ESTABLE = 0
        d = tmp / "buzon" / "10.9.9.8"
        (d / "Mi carpeta").mkdir(parents=True)
        (d / "Práctica final ñ ç (v2).TXT").write_text("uno")
        (d / "Mi carpeta" / "año 1.odt").write_text("dos")
        b.revisa(); time.sleep(0.05); b.revisa()
        (d / "Práctica final ñ ç (v2).TXT").write_text("otra versión")
        b.revisa(); time.sleep(0.05); b.revisa()
        destino = mo.examen.carpeta / "ENTREGAS" / "PEREZ_NUNO"
        ficheros = sorted(str(p.relative_to(destino)) for p in destino.rglob("*") if p.is_file())
        ok(ficheros == ["Mi_carpeta/ano_1.odt", "Practica_final_n_c_v2.TXT", "Practica_final_n_c_v2_2.TXT"],
           f"nombres normalizados, sin pisar, atribuidos por IP: {ficheros}")
        ok(not any(p.is_file() for p in d.rglob("*")), "en la carpeta compartida no queda nada")
        ok(len(mo.examen.entregas) == 3, "tres entregas anotadas en entregas.csv")

        peticion(PANEL, "POST", "/api/salir", "{}", C)
        proc.wait(timeout=10)
        ok(proc.returncode == 0, "se apaga con /api/salir")
    finally:
        if proc.poll() is None:
            proc.kill()
            print(proc.stdout.read())
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{'TODO CORRECTO' if not fallos else f'{fallos} FALLO(S)'}")
    sys.exit(1 if fallos else 0)


if __name__ == "__main__":
    main()
