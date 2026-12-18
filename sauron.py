#!/usr/bin/env python3
"""Sauron: recogida de evidencias en exámenes prácticos.

Dos servidores:
  * Panel del profesor: solo en 127.0.0.1 (puerto_panel). Exige el token de la sesión (cookie que se pone
    al abrirlo desde el lanzador) y comprueba Host y Origin para evitar el DNS rebinding.
  * Registro del alumnado: en todas las interfaces (puerto_registro), solo mientras hay un examen activo.
    Sirve la página de alta, el script de alta y recibe las altas y los avisos de las VM. No da datos
    de nadie más.
"""
import argparse
import hmac
import html
import json
import mimetypes
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import actualizacion as A
import motor as M
from buzon import Buzon
from motor import BASE, CERROJO, VERSION, ErrorSauron, Motor
from recogida import Recolector, comprueba_perfil
from red import Red

MAX_CUERPO = 256 * 1024


class Base(BaseHTTPRequestHandler):
    server_version = "Sauron"
    sys_version = ""
    app = None  # se rellena en main()

    def log_message(self, formato, *args):
        pass

    def _enviar(self, codigo, cuerpo, tipo, extra=None):
        if isinstance(cuerpo, str):
            cuerpo = cuerpo.encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(cuerpo)

    def _json(self, datos, codigo=200):
        self._enviar(codigo, json.dumps(datos, ensure_ascii=False), "application/json; charset=utf-8")

    def _cuerpo(self):
        largo = int(self.headers.get("Content-Length") or 0)
        if largo > MAX_CUERPO:
            raise ErrorSauron("Petición demasiado grande")
        return self.rfile.read(largo) if largo else b""

    def _formulario(self):
        return {k: v[0] for k, v in parse_qs(self._cuerpo().decode("utf-8", "replace"),
                                              keep_blank_values=True).items()}


# ======================================================================= panel del profesor

class Panel(Base):
    def _host_valido(self):
        puerto = self.server.server_address[1]
        return self.headers.get("Host", "") in (f"127.0.0.1:{puerto}", f"localhost:{puerto}")

    def _origen_valido(self):
        origen = self.headers.get("Origin")
        if not origen:
            return True
        puerto = self.server.server_address[1]
        return origen in (f"http://127.0.0.1:{puerto}", f"http://localhost:{puerto}")

    def _con_sesion(self):
        cookies = self.headers.get("Cookie", "")
        for trozo in cookies.split(";"):
            k, _, v = trozo.strip().partition("=")
            if k == "sauron" and hmac.compare_digest(v, self.app.token):
                return True
        return False

    def do_GET(self):
        self._atender("GET")

    def do_POST(self):
        self._atender("POST")

    def _atender(self, metodo):
        url = urlparse(self.path)
        if not self._host_valido():
            return self._enviar(403, "Acceso no permitido", "text/plain; charset=utf-8")
        if url.path == "/entrar":
            t = parse_qs(url.query).get("t", [""])[0]
            if hmac.compare_digest(t, self.app.token):
                return self._enviar(303, "", "text/plain", {
                    "Location": "/", "Set-Cookie": f"sauron={self.app.token}; HttpOnly; SameSite=Strict; Path=/"})
            return self._enviar(403, "Enlace caducado: abre Sauron desde su icono.", "text/plain; charset=utf-8")
        if not self._con_sesion():
            return self._enviar(401, PAGINA_SIN_SESION, "text/html; charset=utf-8")
        if metodo == "POST" and not self._origen_valido():
            return self._enviar(403, "Origen no permitido", "text/plain; charset=utf-8")
        try:
            if metodo == "GET":
                self._get(url.path, {k: v[0] for k, v in parse_qs(url.query).items()})
            else:
                datos = json.loads(self._cuerpo() or b"{}")
                self._json(self._post(url.path, datos) or {"ok": True})
        except ErrorSauron as e:
            self._json({"error": str(e)}, 400)
        except Exception as e:
            traceback.print_exc()
            self._json({"error": f"Error inesperado: {e}"}, 500)

    def _get(self, ruta, q):
        app = self.app
        if ruta in ("/", "/index.html"):
            pagina = (BASE / "web" / "index.html").read_text(encoding="utf-8").replace("@@VERSION@@", html.escape(VERSION))
            return self._enviar(200, pagina, "text/html; charset=utf-8")
        if ruta == "/proyector":
            pagina = (BASE / "web" / "proyector.html").read_text(encoding="utf-8").replace("@@AVISO_RED@@", html.escape(AVISO_RED))
            return self._enviar(200, pagina, "text/html; charset=utf-8")
        if ruta in ("/app.js", "/estilo.css", "/favicon.svg", "/sauron.png", "/proyector.js"):
            return self._estatico(ruta[1:])
        if ruta == "/api/estado":
            return self._json(app.estado())
        if ruta == "/api/proyector":
            return self._json(app.proyector())
        if ruta == "/api/actualizacion":  # consulta Internet: puede tardar unos segundos
            return self._json(A.comprobar_actualizacion(app.motor.config, forzar="forzar" in q))
        if ruta == "/api/acerca":
            return self._json(acerca())
        if ruta == "/api/perfil":
            nombre = M.nombre_seguro(q.get("nombre", ""))
            ruta_p = app.motor.datos / "PERFILES" / f"{nombre}.ini"
            if not ruta_p.exists():
                raise ErrorSauron("No existe ese perfil")
            return self._json({"nombre": nombre, "texto": ruta_p.read_text(encoding="utf-8")})
        if ruta == "/api/maquina":
            return self._json(app.detalle_maquina(q.get("id", "")))
        if ruta == "/api/descargar":
            zipruta = app.empaqueta(q.get("id") or (app.motor.examen.id if app.motor.examen else ""))
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(zipruta.stat().st_size))
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(zipruta.name)}")
            self.end_headers()
            with open(zipruta, "rb") as f:
                shutil.copyfileobj(f, self.wfile, 1 << 20)
            zipruta.unlink(missing_ok=True)
            return
        self._enviar(404, "No encontrado", "text/plain; charset=utf-8")

    def _estatico(self, nombre):
        ruta = BASE / "web" / nombre
        tipo = mimetypes.guess_type(nombre)[0] or "application/octet-stream"
        if tipo.startswith("text/") or tipo.endswith("javascript"):
            tipo += "; charset=utf-8"
        self._enviar(200, ruta.read_bytes(), tipo)

    def _post(self, ruta, d):
        app, mo = self.app, self.app.motor
        if ruta == "/api/examen/crear":
            mo.crear_examen(d.get("nombre"), d.get("perfil", ""), d.get("importar", ""))
            app.sincroniza()
        elif ruta == "/api/examen/activar":
            mo.activar(d.get("id", ""))
            app.sincroniza()
        elif ruta == "/api/examen/cerrar":
            app.buzon.abre(False)
            mo.cerrar_examen()
            app.sincroniza()
        elif ruta == "/api/examen/opcion":
            ex = mo._examen()
            if ex.info.get("terminado") and any(d.get(k) for k in ("registro_abierto", "recogida_activa", "buzon_abierto")):
                raise ErrorSauron("El examen está terminado. Para seguir, pulsa «Reanudar».")
            for clave in ("registro_abierto", "recogida_activa", "buzon_abierto"):
                if clave in d:
                    valor = bool(d[clave])
                    if clave == "buzon_abierto":
                        app.buzon.abre(valor)
                    with CERROJO:
                        ex.info[clave] = valor
                    ex.evento("panel", f"{clave.replace('_', ' ')}: {'sí' if valor else 'no'}")
                    if clave == "recogida_activa" and valor:
                        app.recolector.proxima = 0
            if "intervalo" in d:
                seg = int(d["intervalo"])
                if not 30 <= seg <= 3600:
                    raise ErrorSauron("El intervalo debe estar entre 30 y 3600 segundos")
                ex.info["intervalo"] = seg
            ex.guardar()
            app.sincroniza()
        elif ruta == "/api/examen/borrar":
            mo.borra_examen(d.get("id", ""), d.get("confirmacion", ""))
        elif ruta == "/api/examen/terminar":
            return app.terminar()
        elif ruta == "/api/examen/reanudar":
            ex = mo._examen()
            ex.info["terminado"] = ""
            ex.guardar()
            ex.evento("examen", "Examen reanudado")
            app.sincroniza()
        elif ruta == "/api/recoger":
            if d.get("id"):
                n = app.recolector.lanza(d["id"], "manual")
            else:
                n = app.recolector.lanza_todas("manual")
            return {"ok": True, "lanzadas": n}
        elif ruta == "/api/maquina/editar":
            mo.edita_maquina(d.get("id", ""), {k: d[k] for k in ("puesto", "papel", "ip") if k in d})
        elif ruta == "/api/maquina/finalizar":
            n = 0
            for m in mo.maquinas_de(d.get("id", ""), d.get("puesto", "")):
                if m.get("finalizada"):
                    continue
                if d.get("forzar"):
                    mo.finaliza(m, "sin recogida final, a petición del profesor")
                    n += 1
                else:
                    n += app.recolector.finaliza(m["id"])
            return {"ok": True, "maquinas": n}
        elif ruta == "/api/maquina/reanudar":
            for m in mo.maquinas_de(d.get("id", ""), d.get("puesto", "")):
                if m.get("finalizada") or m.get("finalizar_fallida"):
                    m.pop("finalizar_fallida", None)
                    mo.reanuda_maquina(m)
        elif ruta == "/api/maquina/borrar":
            mo.borra_maquina(d.get("id", ""))
        elif ruta == "/api/maquina/aceptar_clave":
            ex = mo._examen()
            m = ex.maquinas.get(d.get("id", ""))
            if not m:
                raise ErrorSauron("No existe esa máquina")
            with CERROJO:
                mo.olvida_clave_host(m)
                m["estado_ssh"] = ""
                ex.guardar()
            ex.evento("panel", "Clave SSH olvidada: se aceptará la que presente en la próxima recogida", m)
            app.recolector.lanza(m["id"], "manual")
        elif ruta == "/api/alumno":
            mo._examen().pon_alumno(d.get("puesto", ""), d.get("apellido", ""), d.get("nombre", ""))
        elif ruta == "/api/perfil/guardar":
            nombre = M.nombre_seguro(d.get("nombre", ""), "")
            if not nombre:
                raise ErrorSauron("Pon un nombre al perfil")
            comprueba_perfil(d.get("texto", ""))
            (mo.datos / "PERFILES" / f"{nombre}.ini").write_text(d.get("texto", ""), encoding="utf-8")
        elif ruta == "/api/perfil/borrar":
            nombre = M.nombre_seguro(d.get("nombre", ""), "")
            (mo.datos / "PERFILES" / f"{nombre}.ini").unlink(missing_ok=True)
        elif ruta == "/api/examen/perfil":
            ex = mo._examen()
            ex.info["perfil"] = M.nombre_seguro(d.get("perfil", ""), "")
            ex.guardar()
            ex.evento("panel", f"Perfil de recogida: {ex.info['perfil'] or '(ninguno)'}")
        elif ruta == "/api/abrir_carpeta":
            carpeta = mo.examen.carpeta if mo.examen else mo.datos
            if d.get("sub"):
                sub = (carpeta / d["sub"]).resolve()
                if str(sub).startswith(str(carpeta.resolve())) and sub.exists():
                    carpeta = sub
            M.abre_carpeta(carpeta)
        elif ruta == "/api/actualizar":
            return app.actualizar()
        elif ruta == "/api/openssh/descargar":
            try:
                return A.descargar_openssh(mo.datos)
            except RuntimeError as e:
                raise ErrorSauron(str(e))
        elif ruta == "/api/red/arrancar":
            return app.red.arrancar(d.get("interfaz", ""), d.get("red", ""), bool(d.get("cable_desconectado")))
        elif ruta == "/api/red/parar":
            return app.red.parar("Red aislada parada desde el panel")
        elif ruta == "/api/red/internet":
            return app.red.internet(d.get("modo", ""), d.get("dominios", ""))
        elif ruta == "/api/red/sondear":
            return app.red.sondea()
        elif ruta == "/api/salir":
            threading.Timer(0.5, app.apagar).start()
        else:
            raise ErrorSauron("Acción desconocida")
        return None


PAGINA_SIN_SESION = """<!doctype html><html lang="es"><meta charset="utf-8"><title>Sauron</title>
<body style="font-family:system-ui;max-width:40rem;margin:3rem auto">
<h1>Sauron</h1><p>Para entrar al panel, abre Sauron desde su icono (o con <code>Sauron.sh</code> en Linux y
<code>Sauron.bat</code> en Windows).
Si ya está en marcha, se abrirá esta página con la sesión.</p></body></html>"""


# ======================================================================= registro del alumnado

class Registro(Base):
    def do_GET(self):
        try:
            self._get()
        except Exception:
            traceback.print_exc()
            self._enviar(500, "Error", "text/plain; charset=utf-8")

    def do_POST(self):
        try:
            self._post()
        except ErrorSauron as e:
            self._responde_error(str(e))
        except Exception:
            traceback.print_exc()
            self._responde_error("Error del servidor")

    def _servidor(self):
        host = self.headers.get("Host", "")
        if not host or any(c in host for c in "/\\ \"'`$;&|<>()") or len(host) > 80:
            ip = self.connection.getsockname()[0]
            host = f"{ip}:{self.server.server_address[1]}"
        return f"http://{host}"

    def _examen(self):
        ex = self.app.motor.examen
        return ex if ex and not ex.info.get("terminado") else None

    def _get(self):
        ruta = urlparse(self.path).path
        ex = self._examen()
        if ruta == "/alta":
            if not ex or not ex.info.get("registro_abierto"):
                texto = "#!/bin/sh\necho 'Sauron: el registro esta cerrado. Pide al profesor que lo abra.'\nexit 1\n"
            else:
                texto = (BASE / "plantillas" / "alta_linux.sh").read_text(encoding="utf-8")
                texto = texto.replace("@@SERVIDOR@@", self._servidor()).replace("@@CLAVE@@", self.app.motor.clave_publica())
            return self._enviar(200, texto, "text/plain; charset=utf-8")
        if ruta == "/alta.ps1":
            if not ex or not ex.info.get("registro_abierto"):
                texto = "Write-Host 'Sauron: el registro esta cerrado. Pide al profesor que lo abra.' -ForegroundColor Red\n"
            else:
                texto = (BASE / "plantillas" / "alta_windows.ps1").read_text(encoding="utf-8")
                texto = texto.replace("@@SERVIDOR@@", self._servidor()).replace("@@CLAVE@@", self.app.motor.clave_publica())
            return self._enviar(200, texto, "text/plain; charset=utf-8")
        if ruta == "/openssh.zip":  # para instalar OpenSSH en Windows sin internet (lo descarga antes el profesor)
            zipruta = self.app.motor.datos / "OpenSSH-Win64.zip"
            if ex and ex.info.get("registro_abierto") and zipruta.is_file():
                return self._enviar(200, zipruta.read_bytes(), "application/zip")
            return self._enviar(404, "No disponible", "text/plain; charset=utf-8")
        if ruta in ("/", "/index.html"):
            return self._enviar(200, self._pagina(ex), "text/html; charset=utf-8")
        self._enviar(404, "No encontrado", "text/plain; charset=utf-8")

    def _pagina(self, ex, mensaje=""):
        e = html.escape
        s = self._servidor()
        if not ex:
            cuerpo = "<p>Ahora mismo no hay ningún examen abierto.</p>"
        else:
            partes = [f"<h2>{e(ex.info.get('nombre', ''))}</h2>"]
            if mensaje:
                partes.append(mensaje)
            if ex.info.get("registro_abierto"):
                partes.append(f"""
<section class="aviso"><b>Antes de empezar:</b> {e(AVISO_RED)}</section>
<section><h3>1. En cada máquina virtual (servidor y cliente)</h3>
<p>Con la tarjeta de red en <b>adaptador puente</b>, copia esta orden:</p>
<p><b>Linux</b>, en una terminal:</p>
<pre>wget -qO- {e(s)}/alta | sudo bash</pre>
<p>Si tienes <code>curl</code>, también vale: <code>curl -s {e(s)}/alta | sudo bash</code></p>
<p><b>Windows</b>, en PowerShell como administrador (clic derecho &gt; Ejecutar como administrador):</p>
<pre>irm {e(s)}/alta.ps1 | iex</pre>
<p>Te pedirá el número de puesto, el primer apellido, el nombre y si es el servidor o el cliente.
Al terminar, cierra la terminal (o PowerShell) y abre otra.</p></section>
<section><h3>2. En el ordenador del puesto (si vas a entregar ficheros desde él)</h3>
<p>Desde el navegador del propio ordenador, no desde la máquina virtual.</p>
<form method="post" action="/anfitrion">
<label>Puesto <input name="puesto" required maxlength="6" size="4"></label>
<label>Primer apellido <input name="apellido" required maxlength="60"></label>
<label>Nombre <input name="nombre" required maxlength="60"></label>
<button>Registrar este ordenador</button></form></section>""")
            else:
                partes.append("<p>El registro de máquinas está cerrado.</p>")
            if ex.info.get("buzon_abierto"):
                b = self.app.motor.buzon()
                ip = s.split("//", 1)[1].split(":")[0]
                partes.append(f"""
<section><h3>Entregar ficheros</h3>
<p>Copia tus ficheros en la carpeta compartida <b>\\\\{e(ip)}\\{e(b['recurso'])}</b>
(en Linux: <code>smb://{e(ip)}/{e(b['recurso'])}</code>) con el usuario <b>{e(b['usuario'])}</b>
{f"y la contraseña <b>{e(b['clave'])}</b>" if b.get('clave') else "y la contraseña que te dé el profesor"}.</p>
<p>Los ficheros desaparecen de la carpeta a los pocos segundos: es normal, ya los tiene el profesor.
Si entregas otra versión con el mismo nombre, se guardan las dos.</p></section>""")
            cuerpo = "".join(partes)
        return f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Sauron: alta en el examen</title>
<style>body{{font:16px/1.5 system-ui,sans-serif;background:#f4f6fa;color:#1d2733;margin:0}}
header{{background:#17386f;color:#fff;padding:.6rem 1rem;font-weight:700;font-size:1.15rem}}
main{{max-width:52rem;margin:0 auto;padding:1rem}}section{{background:#fff;border:1px solid #d5dbe5;border-radius:8px;padding:.5rem 1rem;margin:1rem 0}}
h2{{color:#17386f}}h3{{color:#17386f;margin:.5rem 0}}pre,code{{background:#eef2f8;border-radius:4px}}pre{{padding:.7rem;font-size:1.1rem;overflow-x:auto}}
label{{display:inline-block;margin:.3rem .8rem .3rem 0;font-weight:600}}input{{font:inherit;padding:.3rem;border:1px solid #9aa5b1;border-radius:4px}}
button{{font:inherit;font-weight:600;background:#1f4e9c;color:#fff;border:0;border-radius:4px;padding:.45rem .9rem}}
.ok{{background:#e6f4ec;border-left:4px solid #1b7a43;padding:.5rem .8rem}}section.aviso{{background:#fff6e0;border-left:5px solid #8a5a00;font-size:1.05rem}}.mal{{background:#fbe9ec;border-left:4px solid #c8102e;padding:.5rem .8rem}}</style></head>
<body><header>Sauron · alta en el examen</header><main>{cuerpo}</main></body></html>"""

    def _responde_error(self, texto):
        if urlparse(self.path).path == "/anfitrion":
            msg = f"<p class='mal'>{html.escape(texto)}</p>"
            return self._enviar(400, self._pagina(self._examen(), msg), "text/html; charset=utf-8")
        self._enviar(400, f"error={texto}\n", "text/plain; charset=utf-8")

    def _post(self):
        ruta = urlparse(self.path).path
        ip = self.client_address[0]
        d = self._formulario()
        mo = self.app.motor
        if not self._examen():
            raise ErrorSauron("No hay ningún examen abierto")
        if ruta == "/api/alta":
            m = mo.alta(d, ip)
            threading.Thread(target=self.app.red.actualiza_reservas, daemon=True).start()
            if self._examen().info.get("recogida_activa"):
                # Primera recogida en cuanto el script de alta termina: comprueba ya el acceso del profesor
                threading.Timer(ESPERA_PRIMERA_RECOGIDA, self.app.recolector.lanza, [m["id"], "alta"]).start()
            return self._enviar(200, f"id={m['id']}\ntoken={m['token']}\n", "text/plain; charset=utf-8")
        if ruta == "/api/aviso":
            return self._enviar(200, mo.aviso(d, ip) + "\n", "text/plain; charset=utf-8")
        if ruta == "/anfitrion":
            m = mo.alta_anfitrion(d.get("puesto", ""), d.get("apellido", ""), d.get("nombre", ""), ip)
            msg = (f"<p class='ok'>Ordenador registrado en el puesto <b>{html.escape(m['puesto'])}</b> "
                   f"(IP {html.escape(m['ip'])}).</p>")
            return self._enviar(200, self._pagina(self._examen(), msg), "text/html; charset=utf-8")
        self._enviar(404, "No encontrado", "text/plain; charset=utf-8")


# ======================================================================= aplicación

class App:
    def __init__(self, carpeta):
        self.motor = Motor(carpeta)
        # Tras «Actualizar», la versión nueva hereda el token: la pestaña abierta del panel sigue entrando
        heredado = os.environ.pop("SAURON_TOKEN", "")
        self.token = heredado if len(heredado) >= 32 else secrets.token_urlsafe(24)
        self.recolector = Recolector(self.motor)
        self.buzon = Buzon(self.motor)
        self.red = Red(self.motor, self.motor.config["puerto_registro"])
        self.registro = None
        self.error_registro = ""
        self.panel = None
        Base.app = self

    def sincroniza(self):
        """El servicio de registro escucha solo mientras hay un examen activo y sin terminar."""
        ex = self.motor.examen
        quiere = bool(ex and not ex.info.get("terminado"))
        if quiere and not self.registro:
            puerto = int(self.motor.config["puerto_registro"])
            try:
                self.registro = ThreadingHTTPServer(("0.0.0.0", puerto), Registro)
                self.registro.daemon_threads = True
                threading.Thread(target=self.registro.serve_forever, daemon=True, name="registro").start()
                self.error_registro = ""
            except OSError as e:
                self.registro = None
                self.error_registro = f"No se puede abrir el puerto de registro {puerto}: {e}"
        elif not quiere and self.registro:
            self.registro.shutdown()
            self.registro.server_close()
            self.registro = None
        if not ex:
            self.buzon.abre(False)

    def terminar(self):
        ex = self.motor._examen()
        with CERROJO:
            ex.info.update({"registro_abierto": False, "recogida_activa": False})
        self.buzon.abre(False)
        ex.info["buzon_abierto"] = False
        ex.guardar()
        ex.evento("examen", "Fin del examen: recogida final")
        n = self.recolector.lanza_todas("final")
        terminado = self.recolector.espera(int(self.motor.config["tiempo_maximo_recogida"]) + 20)
        time.sleep(ESPERA_FINAL_BUZON)
        self.buzon.revisa()
        ex.info["terminado"] = M.ahora()
        ex.guardar()
        ex.evento("examen", f"Examen terminado ({n} recogidas finales{'' if terminado else ', alguna sin acabar'})")
        self.sincroniza()
        fallos = [m.get("hostname", m["id"]) for m in ex.maquinas.values()
                  if m.get("tipo") == "vm" and m.get("estado_ssh") != "ok" and not m.get("finalizada")]
        return {"ok": True, "lanzadas": n, "fallos": fallos}

    def estado(self):
        mo = self.motor
        ex = mo.examen
        perfiles = sorted(p.stem for p in (mo.datos / "PERFILES").glob("*.ini"))
        salida = {
            "version": VERSION, "windows": M.EN_WINDOWS, "examenes": mo.lista_examenes(), "perfiles": perfiles,
            "ips": M.ips_locales(), "puerto_registro": int(mo.config["puerto_registro"]),
            "registro_escuchando": bool(self.registro), "error_registro": self.error_registro,
            "buzon": self.buzon.estado(), "clave_publica": mo.clave_publica(),
            "datos": str(mo.datos), "aviso_red": AVISO_RED, "examen": None,
            "openssh_windows": openssh_windows(mo.datos), "red": self.red.estado(),
        }
        if ex:
            maquinas = []
            ahora_s = time.time()
            with CERROJO:
                for m in ex.maquinas.values():
                    v = {k: m.get(k, "") for k in (
                        "id", "tipo", "puesto", "papel", "hostname", "ip", "mac", "sistema", "alta",
                        "ultimo_aviso", "reinicios", "estado_ssh", "ultima_recogida", "ultimo_cambio",
                        "ultimo_error", "recogidas", "alumno_declarado", "carpeta", "ultima_recogida_intento",
                        "finalizada", "finalizando", "finalizar_fallida", "aviso_red", "so", "usuario_ssh")}
                    v["en_linea"] = ex.en_linea(m) if m.get("tipo") == "vm" else None
                    v["segundos_aviso"] = int(ahora_s - m["ultimo_aviso_epoch"]) if m.get("ultimo_aviso_epoch") else None
                    v["recogiendo"] = m["id"] in self.recolector.en_curso
                    v["entregas"] = sum(1 for f in ex.entregas if f.get("ip") == m.get("ip") and m.get("ip"))
                    maquinas.append(v)
                salida["examen"] = {
                    "id": ex.id, "carpeta": str(ex.carpeta), "puestos": ex.puestos, "maquinas": maquinas,
                    "eventos": list(ex.eventos)[-80:][::-1], "entregas": ex.entregas[-200:][::-1],
                    "intervalo": self.recolector.intervalo(),
                    "proxima": max(0, int(self.recolector.proxima - ahora_s)) if ex.info.get("recogida_activa") else None,
                    **{k: ex.info.get(k) for k in ("nombre", "perfil", "creado", "registro_abierto",
                                                   "recogida_activa", "buzon_abierto", "terminado")},
                }
        return salida

    def proyector(self):
        """Lo que se proyecta al alumnado: nada de alumnos, máquinas ni eventos."""
        ex = self.motor.examen
        salida = {"ips": [x["ip"] for x in M.ips_locales()], "puerto_registro": int(self.motor.config["puerto_registro"]),
                  "examen": None}
        if ex:
            b = self.buzon.estado()
            abierto = bool(ex.info.get("buzon_abierto") and b.get("abierto"))
            salida["examen"] = {
                "nombre": ex.info.get("nombre", ""), "terminado": bool(ex.info.get("terminado")),
                "registro_abierto": bool(ex.info.get("registro_abierto")) and not ex.info.get("terminado"),
                "buzon": {"abierto": abierto, **({k: b.get(k, "") for k in ("recurso", "usuario", "clave")} if abierto else {})},
            }
        return salida

    def detalle_maquina(self, mid):
        ex = self.motor._examen()
        m = ex.maquinas.get(mid)
        if not m:
            raise ErrorSauron("No existe esa máquina")
        carpeta = ex.carpeta / m.get("carpeta", "")
        def ultimas(nombre, n=40):
            ruta = carpeta / nombre
            if not ruta.exists():
                return []
            return ruta.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]
        return {"maquina": {k: v for k, v in m.items() if k != "token"},
                "recogidas": ultimas("recogidas.csv", 15), "cambios": ultimas("cambios.csv", 60),
                "eventos": [e for e in ex.eventos if e.get("maquina") == m.get("hostname")][-30:]}

    def empaqueta(self, eid):
        eid = M.nombre_seguro(eid, "")
        carpeta = self.motor.datos / "EXAMENES" / eid
        if not eid or not carpeta.is_dir():
            raise ErrorSauron("No existe ese examen")
        destino = self.motor.datos / "TMP" / f"Sauron_{eid}_{time.strftime('%H%M%S')}.zip"
        with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            for ruta in sorted(carpeta.rglob("*")):
                rel = ruta.relative_to(carpeta)
                if ruta.is_dir() or rel.parts[0] == "ssh" or ruta.name.endswith((".tmp", ".sauron-tmp")):
                    continue
                if rel.name == "maquinas.json":  # sin los tokens de las VM
                    datos = json.loads(ruta.read_text(encoding="utf-8"))
                    for m in datos.values():
                        m.pop("token", None)
                    z.writestr(f"{eid}/{rel}", json.dumps(datos, ensure_ascii=False, indent=1))
                    continue
                z.write(ruta, f"{eid}/{rel}")
        return destino

    def actualizar(self):
        """«Actualizar»: descarga la versión nueva y apaga Sauron; al salir, main() lanza su instalador."""
        ex = self.motor.examen
        if ex and not ex.info.get("terminado") and any(
                ex.info.get(k) for k in ("registro_abierto", "recogida_activa", "buzon_abierto")):
            raise ErrorSauron("Hay un examen en marcha (registro, recogida o buzón abiertos). Termina el examen "
                              "o ciérralos antes de actualizar: Sauron se apaga unos segundos.")
        r = A.descargar_actualizacion(self.motor.config)
        if ex:
            ex.evento("panel", f"Actualización de Sauron: {VERSION} -> {r['version']}")
        print(f"\nActualizando Sauron a la versión {r['version']}…")
        threading.Timer(0.5, self.apagar).start()
        return r

    def apagar(self):
        self.buzon.abre(False)
        self.red.cerrar()
        self.recolector.parar.set()
        if self.registro:
            self.registro.shutdown()
        if self.panel:
            self.panel.shutdown()


ESPERA_FINAL_BUZON = 2
ESPERA_PRIMERA_RECOGIDA = 8  # segundos tras el alta (el script aún deja el aviso y la grabación)
AVISO_RED = ("Todas las máquinas deben estar en la misma red que el ordenador del profesor: tarjeta de red de "
             "la máquina virtual en «Adaptador puente», sobre la tarjeta de red física por cable. En un portátil, "
             "nunca sobre la wifi (si no tiene toma de red, usa un adaptador USB-Ethernet). En NAT no funciona.")


def openssh_windows(datos):
    """El ZIP de OpenSSH para Windows que se sirve a las VM sin internet, si está descargado."""
    ruta = Path(datos) / "OpenSSH-Win64.zip"
    if not ruta.is_file():
        return None
    return {"bytes": ruta.stat().st_size, "fecha": time.strftime("%Y-%m-%d %H:%M", time.localtime(ruta.stat().st_mtime))}


def acerca():
    return {"version": VERSION, "python": sys.version.split()[0], "sistema": sistema(),
            "carpeta": str(BASE), "repositorio": A.REPOSITORIO, "descargas": A.ULTIMA_VERSION}


def sistema():
    import platform
    return f"{platform.system()} {platform.release()}".strip()


def aviso_version(config):
    """Al arrancar: si hay una versión nueva en GitHub, se avisa en la terminal (el panel la muestra también)."""
    r = A.comprobar_actualizacion(config)
    if r.get("hay_nueva"):
        print("\n" + "*" * 66)
        print(f"  Hay una versión nueva de Sauron: la {r['ultima']} (tienes la {VERSION}).")
        print("  Para instalarla: panel > Ayuda > Actualizar.")
        print("*" * 66)


def en_marcha(puerto):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", puerto)) == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sin-navegador", action="store_true", help="no abrir el navegador al arrancar")
    parser.add_argument("--carpeta", type=Path, default=BASE / M.DATOS, help="carpeta de datos (DATOS/)")
    parser.add_argument("--instalar", action="store_true",
                        help="elegir carpeta, copiar el programa, crear el icono y arrancar")
    parser.add_argument("--aqui", action="store_true", help=argparse.SUPPRESS)  # instalar sin preguntar
    parser.add_argument("--destino", type=Path,
                        help="con --instalar: actualizar sin preguntas la instalación de esa carpeta")
    parser.add_argument("--crear-acceso-directo", action="store_true",
                        help="crear el icono de Sauron (escritorio y menú) y terminar")
    parser.add_argument("--preparar-windows", action="store_true",
                        help="Windows, como administrador: cortafuegos, rutas largas y OpenSSH (Preparar_PC_Windows.bat)")
    parser.add_argument("--quitar", action="store_true", help="con --preparar-windows: deshacerlo")
    args = parser.parse_args()

    if args.preparar_windows:
        A.preparar_windows(args.quitar)
        return

    if args.crear_acceso_directo:
        try:
            print(A.crear_acceso_directo())
        except (RuntimeError, OSError) as e:
            sys.exit(f"No se ha podido crear el icono: {e}")
        return
    if args.instalar and args.destino:
        A.actualizar_sin_preguntas(args.destino.resolve(), args.sin_navegador)
    if args.instalar:
        A.instalar(preguntar_destino=not args.aqui, sin_navegador=args.sin_navegador)

    config = M.lee_config(args.carpeta)
    puerto = int(config["puerto_panel"])
    sesion = args.carpeta / ".sesion"
    if en_marcha(puerto):
        try:
            token = sesion.read_text(encoding="utf-8").strip()
        except OSError:
            token = ""
        url = f"http://127.0.0.1:{puerto}/entrar?t={token}"
        print(f"Sauron ya está en marcha: se abre el panel ({url.split('?')[0]})")
        if not args.sin_navegador:
            webbrowser.open(url)
        return

    mimetypes.add_type("application/javascript", ".js")
    mimetypes.add_type("image/svg+xml", ".svg")
    A.limpiar_temporales()
    try:
        app = App(args.carpeta)
    except (ErrorSauron, OSError, subprocess.CalledProcessError) as e:
        sys.exit(f"No se puede arrancar Sauron: {e}")
    try:
        app.panel = ThreadingHTTPServer(("127.0.0.1", puerto), Panel)
        app.panel.daemon_threads = True
    except OSError as e:
        sys.exit(f"No se puede usar el puerto {puerto} ({e}). Cámbialo en DATOS/configuracion.ini")
    fd = os.open(sesion, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(app.token)
    app.sincroniza()
    url = f"http://127.0.0.1:{puerto}/entrar?t={app.token}"
    print("=" * 66)
    print(f"  Sauron {VERSION} en marcha. Panel (solo en este PC): http://127.0.0.1:{puerto}")
    print(f"  Registro del alumnado: puerto {config['puerto_registro']} (solo con un examen abierto)")
    print("  Licencia CC BY-NC-SA 4.0 · Departamento de Informática del IES Rosa Chacel (Madrid)")
    print("  NO CIERRES ESTA VENTANA durante el examen: la recogida se hace desde aquí.")
    print("  Para terminar: botón «Apagar» del panel, cerrar esta ventana o Ctrl+C.")
    print("=" * 66)
    if app.error_registro:
        print("  AVISO:", app.error_registro)
    if not args.sin_navegador:
        threading.Timer(0.8, webbrowser.open, [url]).start()
    threading.Thread(target=aviso_version, args=(app.motor.config,), daemon=True, name="version").start()
    try:
        app.panel.serve_forever()
    except KeyboardInterrupt:
        print("\nSauron detenido")
        A.PENDIENTE.clear()
    finally:
        app.buzon.abre(False)
        app.red.cerrar()
        app.panel.server_close()
        sesion.unlink(missing_ok=True)
    if A.PENDIENTE:  # «Actualizar»: con el servidor apagado, se instala la versión descargada
        app.recolector.parar.set()
        A.lanzar_instalador_descargado(app.token)


if __name__ == "__main__":
    main()
