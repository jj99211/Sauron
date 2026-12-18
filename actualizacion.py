"""Instalación, accesos directos y actualizaciones de Sauron (Linux y Windows).

Es la solución de WebPEC adaptada a Sauron:
  * Las versiones se publican en GitHub (Releases) con el paquete Sauron_vX.YY.zip adjunto. La última se
    averigua mirando adónde redirige la página «latest» (…/releases/tag/vX.YY): no se usa la API de GitHub,
    que solo admite 60 consultas por hora desde una misma IP (todo el instituto sale con una). No se envía
    ningún dato: solo se pide esa página y, al actualizar, el ZIP.
  * «Actualizar»: el panel descarga y comprueba el ZIP en una carpeta temporal, Sauron se apaga y este mismo
    proceso lanza «sauron.py --instalar --destino <carpeta>» de la versión nueva, que copia el programa sin
    tocar DATOS/ y vuelve a arrancar. NO cambiar el nombre ni el significado de --instalar --destino: lo
    llaman las versiones anteriores.
  * NO cambiar Sauron.bat sin necesidad: cmd relee el .bat en marcha y, si cambia mientras se actualiza, se
    confunde. Sauron.sh no tiene ese problema (se sustituye por un fichero nuevo).
"""
import filecmp
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

from motor import BASE, DATOS, EN_WINDOWS, SIN_VENTANA, VERSION, ErrorSauron, lee_config

# SAURON_REPOSITORIO: otra dirección con la misma estructura (solo para pruebas)
REPOSITORIO = os.environ.get("SAURON_REPOSITORIO", "https://github.com/jj99211/Sauron").rstrip("/")
ULTIMA_VERSION = REPOSITORIO + "/releases/latest"
CONSULTA_CADA = 6 * 3600       # como mucho, una consulta cada 6 horas (salvo «Comprobar ahora»)
MAXIMO_ZIP = 50 * 1024 * 1024
PREFIJO_TEMPORAL = "Sauron_actualizacion_"
_consulta = {"cuando": 0.0, "datos": None}
PENDIENTE = {}  # versión descargada cuyo instalador se lanza al apagar el servidor
DESCRIPCION = "Recogida de evidencias en examenes practicos"


# ------------------------------------------------------------------ versiones

class _SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def peticion(url, metodo="GET"):
    return urllib.request.Request(url, method=metodo, headers={"User-Agent": f"Sauron/{VERSION}"})


OPENSSH_WINDOWS = os.environ.get(
    "SAURON_OPENSSH", "https://github.com/PowerShell/Win32-OpenSSH/releases/latest/download/OpenSSH-Win64.zip")


def descargar_openssh(datos):
    """Descarga el ZIP oficial de OpenSSH para Windows a DATOS/: el alta de las VM Windows sin internet lo
    toma del PC del profesor (Windows Server 2016 no trae OpenSSH)."""
    destino = Path(datos) / "OpenSSH-Win64.zip"
    tmp = destino.with_name(destino.name + ".tmp")
    try:
        with urllib.request.urlopen(peticion(OPENSSH_WINDOWS), timeout=120) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f)
        with zipfile.ZipFile(tmp) as z:
            if not any(n.endswith("/sshd.exe") for n in z.namelist()):
                raise ValueError("el ZIP no trae sshd.exe")
    except (OSError, ValueError, zipfile.BadZipFile) as e:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"No se ha podido descargar OpenSSH para Windows: {e}")
    os.replace(tmp, destino)
    return {"bytes": destino.stat().st_size}


def numero_version(texto):
    try:
        return float(texto)
    except (TypeError, ValueError):
        return 0.0


def ultima_publicada():
    """Número de la última versión publicada en GitHub («1.10»)."""
    destino = ""
    try:
        urllib.request.build_opener(_SinRedireccion).open(peticion(ULTIMA_VERSION, "HEAD"), timeout=8)
    except urllib.error.HTTPError as e:
        destino = e.headers.get("Location", "") if e.code in (301, 302, 303, 307, 308) else ""
    m = re.search(r"/releases/tag/v(\d+\.\d+)/?$", destino)
    if not m:
        raise ErrorSauron("GitHub no ha indicado cuál es la última versión")
    return m.group(1)


def comprobar_actualizacion(config, forzar=False):
    """¿Hay una versión más moderna en GitHub? Sin Internet, devuelve el error sin más."""
    if str(config.get("buscar_actualizaciones", "si")).lower() in ("no", "0", "false") and not forzar:
        return {"activada": False, "actual": VERSION, "descargas": ULTIMA_VERSION}
    if forzar or not _consulta["datos"] or time.time() - _consulta["cuando"] > CONSULTA_CADA:
        try:
            ultima = ultima_publicada()
        except (OSError, ErrorSauron) as e:
            motivo = getattr(e, "reason", None) or e
            return {"activada": True, "actual": VERSION, "error": f"No se ha podido consultar GitHub ({motivo})",
                    "descargas": ULTIMA_VERSION}
        _consulta.update(cuando=time.time(), datos={
            "activada": True, "actual": VERSION, "ultima": ultima,
            "hay_nueva": numero_version(ultima) > numero_version(VERSION),
            "novedades": f"{REPOSITORIO}/releases/tag/v{ultima}",
            "zip": f"{REPOSITORIO}/releases/download/v{ultima}/Sauron_v{ultima}.zip",
            "descargas": ULTIMA_VERSION})
    return _consulta["datos"]


def limpiar_temporales(dias=1):
    """Borra las carpetas de actualizaciones anteriores (las deja el instalador, que se ejecuta desde ellas)."""
    limite = time.time() - dias * 24 * 3600
    for carpeta in Path(tempfile.gettempdir()).glob(PREFIJO_TEMPORAL + "*"):
        try:
            if carpeta.is_dir() and carpeta.stat().st_mtime < limite:
                shutil.rmtree(carpeta, ignore_errors=True)
        except OSError:
            pass


def se_puede_escribir(carpeta):
    try:
        with tempfile.NamedTemporaryFile(dir=carpeta):
            return True
    except OSError:
        return False


def descargar_actualizacion(config):
    """
    «Actualizar»: descarga y comprueba el ZIP de la última versión y lo descomprime en una carpeta temporal.
    Su instalador se lanza cuando se apaga el servidor (ver lanzar_instalador_descargado).
    """
    info = comprobar_actualizacion(config, forzar=True)
    a_mano = f"Se puede descargar a mano desde {ULTIMA_VERSION}"
    if info.get("error"):
        raise ErrorSauron(f"{info['error']}. {a_mano}")
    if not info["hay_nueva"]:
        raise ErrorSauron(f"Ya tienes la última versión ({VERSION})")
    if not se_puede_escribir(BASE):
        raise ErrorSauron(f"No se puede escribir en la carpeta de Sauron ({BASE}). {a_mano}")
    limpiar_temporales()
    carpeta = Path(tempfile.mkdtemp(prefix=PREFIJO_TEMPORAL))
    ultima = info["ultima"]
    try:
        with urllib.request.urlopen(peticion(info["zip"]), timeout=90) as r:
            datos = r.read(MAXIMO_ZIP + 1)
        if len(datos) > MAXIMO_ZIP:
            raise ErrorSauron("el fichero descargado es demasiado grande")
        with zipfile.ZipFile(io.BytesIO(datos)) as z:
            nombres = z.namelist()
            if any(not n.startswith("Sauron/") or ".." in PurePosixPath(n).parts for n in nombres) or \
                    "Sauron/sauron.py" not in nombres or "Sauron/VERSION" not in nombres:
                raise ErrorSauron("el ZIP descargado no es un paquete de Sauron")
            if z.testzip() is not None:
                raise ErrorSauron("el ZIP descargado está dañado")
            if z.read("Sauron/VERSION").decode("utf-8").strip() != ultima:
                raise ErrorSauron("el ZIP descargado no es de la versión anunciada")
            z.extractall(carpeta)
    except (OSError, zipfile.BadZipFile, ErrorSauron) as e:
        shutil.rmtree(carpeta, ignore_errors=True)
        motivo = getattr(e, "reason", None) or e
        raise ErrorSauron(f"No se ha podido descargar la versión {ultima} ({motivo}). {a_mano}")
    hacer_ejecutables(carpeta / "Sauron")
    PENDIENTE.update(instalador=carpeta / "Sauron" / "sauron.py", version=ultima)
    return {"ok": True, "version": ultima}


def lanzar_instalador_descargado(token):
    """
    Con el servidor ya apagado, el instalador de la versión descargada actualiza esta carpeta y arranca la
    versión nueva. Todo sigue en esta misma ventana (este proceso espera a que termine). La versión nueva
    recibe el token de la sesión, para que la pestaña del panel ya abierta siga entrando.
    """
    print("=" * 66)
    print(f"  Instalando Sauron {PENDIENTE['version']} (los datos no se tocan)…")
    print("=" * 66)
    orden = [sys.executable, str(PENDIENTE["instalador"]), "--instalar", "--destino", str(BASE),
             "--sin-navegador"]
    entorno = dict(os.environ, SAURON_TOKEN=token)
    sys.exit(subprocess.call(orden, cwd=str(BASE), env=entorno))


# ---------------------------------------------------------- accesos directos

def crear_acceso_directo(carpeta=BASE):
    """Crea el icono de Sauron (escritorio y, en Linux, menú). Devuelve un texto con lo que se ha hecho."""
    if EN_WINDOWS:
        return acceso_windows(carpeta)
    if sys.platform.startswith("linux"):
        return acceso_linux(carpeta)
    raise RuntimeError("Solo se pueden crear accesos directos en Windows y Linux")


def acceso_windows(carpeta):
    def texto(ruta):  # cadena entre comillas simples de PowerShell
        return "'" + str(ruta).replace("'", "''") + "'"

    script = "\n".join([
        "$ErrorActionPreference = 'Stop'",
        "$shell = New-Object -ComObject WScript.Shell",
        "foreach ($donde in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {",
        "  $acceso = $shell.CreateShortcut((Join-Path $donde 'Sauron.lnk'))",
        f"  $acceso.TargetPath = {texto(carpeta / 'Sauron.bat')}",
        f"  $acceso.WorkingDirectory = {texto(carpeta)}",
        f"  $acceso.IconLocation = {texto(carpeta / 'web' / 'sauron.ico')} + ',0'",
        "  $acceso.WindowStyle = 7",  # ventana de Sauron minimizada
        f"  $acceso.Description = {texto('Sauron - ' + DESCRIPCION)}",
        "  $acceso.Save()",
        "}",
    ])
    with tempfile.TemporaryDirectory() as tmp:
        ps1 = Path(tmp) / "acceso_directo.ps1"
        ps1.write_text(script, encoding="utf-8-sig")
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
                           capture_output=True, text=True, **SIN_VENTANA)
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or "PowerShell no ha podido crearlo")
    return "Creado el icono «Sauron» en el escritorio y en el menú Inicio."


def escritorio_linux():
    try:
        r = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True, timeout=5)
        carpeta = Path(r.stdout.strip())
        # xdg-user-dir devuelve la carpeta personal si no hay escritorio configurado
        if r.stdout.strip() and carpeta.is_dir() and carpeta != Path.home():
            return carpeta
    except (OSError, subprocess.SubprocessError):
        pass
    for nombre in ("Escritorio", "Desktop"):
        if (Path.home() / nombre).is_dir():
            return Path.home() / nombre
    return None


def menu_linux():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "applications"


def acceso_linux(carpeta):
    lanzador = carpeta / "Sauron.sh"
    try:
        lanzador.chmod(0o755)
    except OSError:
        pass  # en discos NTFS o FAT no se pueden cambiar permisos (ya son ejecutables)
    exec_ = '"' + "".join("\\" + c if c in '"`$\\' else c for c in str(lanzador)) + '"'
    contenido = "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        "Name=Sauron",
        f"Comment={DESCRIPCION}",
        f"Exec={exec_}",
        f"Path={carpeta}",
        f"Icon={carpeta / 'web' / 'sauron.png'}",
        "Terminal=false",  # Sauron.sh abre su propia terminal
        "Categories=Education;Network;",
        "",
    ])
    destinos = [("en el menú de aplicaciones", menu_linux())]
    escritorio = escritorio_linux()
    if escritorio:
        destinos.insert(0, ("en el escritorio", escritorio))
    hechos = []
    for donde, destino in destinos:
        destino.mkdir(parents=True, exist_ok=True)
        fichero = destino / "Sauron.desktop"
        fichero.write_text(contenido, encoding="utf-8")
        fichero.chmod(0o755)
        if shutil.which("gio"):  # GNOME: marcarlo como de confianza para poder abrirlo
            subprocess.run(["gio", "set", str(fichero), "metadata::trusted", "true"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        hechos.append(donde)
    mensaje = f"Creado el icono «Sauron» {' y '.join(hechos)}."
    if escritorio:
        mensaje += ("\nSi al abrirlo el escritorio pregunta, elige «Permitir ejecución» "
                    "(KDE) o «Permitir lanzar» (GNOME).")
    return mensaje


# ---------------------------------------------------------------- instalador

# Ficheros de versiones anteriores que ya no forman parte del programa (al actualizar se quitan)
OBSOLETOS = ["perfiles/ASIR2A_SRI_1EV_RECU.ini", "perfiles/SMR2B_SeR_1EV_RECU.ini", "perfiles/SRI_DNS_DHCP.ini"]
# Lo que hay en la carpeta y no es programa: no se copia al instalar en otra carpeta
NO_PROGRAMA = {DATOS, "__pycache__", ".git"}
COPIAS = "COPIAS_PROGRAMA"   # dentro de DATOS/
COPIAS_PROGRAMA = 3          # copias del programa que se guardan antes de actualizar (las más recientes)


def salida_powershell(orden):
    r = subprocess.run(["powershell", "-NoProfile", "-Command", orden],
                       capture_output=True, text=True, timeout=20, **SIN_VENTANA)
    return r.stdout.strip()


def carpeta_por_defecto():
    """Dónde se propone instalar: en Windows, la carpeta personal (Documentos suele ir a OneDrive y las
    evidencias del alumnado no deben subirse a la nube); en Linux, Documentos."""
    if EN_WINDOWS:
        return Path.home() / "Sauron"
    try:
        carpeta = Path(subprocess.run(["xdg-user-dir", "DOCUMENTS"], capture_output=True,
                                      text=True, timeout=5).stdout.strip())
        if str(carpeta) not in ("", ".") and carpeta.is_dir() and carpeta != Path.home():
            return carpeta / "Sauron"
    except (OSError, subprocess.SubprocessError):
        pass
    for nombre in ("Documentos", "Documents"):
        if (Path.home() / nombre).is_dir():
            return Path.home() / nombre / "Sauron"
    return Path.home() / "Sauron"


def instalacion_existente():
    """Carpeta de Sauron a la que apunta el icono del escritorio (o del menú), si lo hay."""
    candidatos = []
    try:
        if EN_WINDOWS:
            candidatos.append(salida_powershell(
                "$l = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Sauron.lnk'; "
                "if (Test-Path $l) { (New-Object -ComObject WScript.Shell).CreateShortcut($l).WorkingDirectory }"))
        else:
            for carpeta in (escritorio_linux(), menu_linux()):
                fichero = (carpeta or Path("/nonexistent")) / "Sauron.desktop"
                if fichero.is_file():
                    m = re.search(r"^Path=(.+)$", fichero.read_text(encoding="utf-8"), re.M)
                    if m:
                        candidatos.append(m.group(1).strip())
    except (OSError, subprocess.SubprocessError):
        pass
    for c in candidatos:
        if c and (Path(c) / "sauron.py").is_file():
            return Path(c).resolve()
    return None


def version_de(carpeta):
    try:
        return (carpeta / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "?"


def preguntar(texto, defecto=""):
    try:
        respuesta = input(texto).strip()
    except EOFError:  # sin teclado: la opción por defecto
        respuesta = ""
    return respuesta or defecto


def elegir_destino():
    """Pregunta dónde instalar. Devuelve la carpeta elegida."""
    existente = instalacion_existente()
    opciones = []
    if existente and existente != BASE:
        opciones.append((f"Actualizar la instalación que ya hay en {existente} "
                         f"(versión {version_de(existente)}). Sus datos se conservan.", existente))
    if existente == BASE:
        opciones.append((f"Esta misma carpeta, que es la instalada: {BASE}", BASE))
    nueva = carpeta_por_defecto()
    if nueva not in (BASE, existente):
        opciones.append((f"Instalar en {nueva}", nueva))
    if existente != BASE:
        opciones.append((f"Dejar Sauron en esta carpeta, donde está ahora: {BASE}", BASE))
    opciones.append(("Otra carpeta (escribir la ruta)", None))
    print("  ¿Dónde quieres instalar Sauron?")
    for n, (texto, _) in enumerate(opciones, 1):
        print(f"    {n}) {texto}")
    while True:
        eleccion = preguntar("  Escribe el número y pulsa Intro [1]: ", "1")
        if eleccion.isdigit() and 1 <= int(eleccion) <= len(opciones):
            break
        print("  Opción no válida.")
    destino = opciones[int(eleccion) - 1][1]
    if destino is None:
        texto = preguntar("  Carpeta: ").strip('"\'')
        if not texto:
            sys.exit("No se ha indicado ninguna carpeta: no se instala nada.")
        destino = Path(os.path.expandvars(os.path.expanduser(texto)))
        # Una carpeta con otras cosas: Sauron va dentro, en su propia carpeta
        if not (destino / "sauron.py").is_file() and destino.is_dir() and any(destino.iterdir()):
            destino = destino / "Sauron"
    return destino.resolve()


def en_marcha(puerto):
    import socket
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", puerto)) == 0


def esperar_cerrado(destino, segundos=None):
    """
    Antes de sustituir el programa, la instalación de destino no debe estar en marcha. Sin segundos, pregunta
    hasta que se cierre; con segundos (actualización sin preguntas), espera como mucho ese tiempo.
    Devuelve True si está cerrada.
    """
    puerto = int(lee_config(destino / DATOS)["puerto_panel"])
    limite = time.time() + (segundos or 0)
    while en_marcha(puerto):
        if segundos is not None:
            if time.time() > limite:
                return False
            time.sleep(0.5)
            continue
        print(f"  Sauron está abierto (puerto {puerto}). Ciérralo con «Apagar Sauron».")
        if preguntar("  Pulsa Intro cuando esté cerrado (o escribe n para cancelar): ").lower() == "n":
            sys.exit("Instalación cancelada: no se ha cambiado nada.")
    return True


def copiar(origen, destino):
    """
    Copia un fichero o carpeta (sin __pycache__). Solo escribe los ficheros que cambian, y cada uno a través de
    un temporal: así un lanzador en marcha (Sauron.sh, Sauron.bat) no se reescribe por debajo si no ha cambiado.
    """
    if origen.is_dir():
        if origen.name != "__pycache__":
            destino.mkdir(parents=True, exist_ok=True)
            for hijo in origen.iterdir():
                copiar(hijo, destino / hijo.name)
    elif not (destino.is_file() and filecmp.cmp(origen, destino, shallow=False)):
        temporal = destino.with_name(destino.name + ".nuevo")
        shutil.copy2(origen, temporal)
        os.replace(temporal, destino)


def hacer_ejecutables(carpeta):
    if EN_WINDOWS:
        return
    for lanzador in list(carpeta.glob("*.sh")) + [carpeta / "sauron.py"]:
        try:
            lanzador.chmod(0o755)
        except OSError:
            pass


def copia_del_programa(destino):
    """Copia del programa instalado en destino (sin los datos) en DATOS/COPIAS_PROGRAMA/, por si hay que volver atrás."""
    copias = destino / DATOS / COPIAS
    copia = copias / f"programa_v{version_de(destino)}_{datetime.now():%Y%m%d_%H%M%S}"
    copia.mkdir(parents=True)
    for origen in destino.iterdir():
        if origen.name not in NO_PROGRAMA:
            copiar(origen, copia / origen.name)
    for vieja in sorted(copias.glob("programa_v*"), key=lambda c: c.stat().st_mtime)[:-COPIAS_PROGRAMA]:
        shutil.rmtree(vieja, ignore_errors=True)
    return copia


def copiar_programa(destino):
    """Copia el programa (no los datos) a destino y quita los ficheros que ya no se usan."""
    destino.mkdir(parents=True, exist_ok=True)
    for origen in BASE.iterdir():
        if origen.name not in NO_PROGRAMA:
            copiar(origen, destino / origen.name)
    for nombre in OBSOLETOS:
        (destino / nombre).unlink(missing_ok=True)
    shutil.rmtree(destino / "__pycache__", ignore_errors=True)
    hacer_ejecutables(destino)


def avisos_finales():
    print("  Si mueves la carpeta de Sauron, vuelve a ejecutar el instalador.")
    if EN_WINDOWS:
        if not shutil.which("ssh"):
            print("  AVISO: falta el cliente OpenSSH. Instálalo en Configuración > Aplicaciones >")
            print("  Características opcionales > «Cliente OpenSSH» (Windows 10 y 11 lo traen).")
        print("  Para que las VM lleguen al registro: una vez, clic derecho en Preparar_PC_Windows.bat >")
        print("  «Ejecutar como administrador» (abre el puerto en el cortafuegos).")
    else:
        print("  Para el buzón Samba y el cortafuegos: una vez, sudo ./preparar_pc.sh en esta carpeta.")
    print()


def instalar(preguntar_destino=True, sin_navegador=False):
    """
    --instalar: elige la carpeta (la instalación que ya haya, la propuesta u otra), copia allí el programa sin
    tocar los datos, crea el icono y arranca. Si la carpeta es otra, se sigue desde la copia instalada y esta
    función no vuelve.
    """
    print("=" * 66)
    print(f"  Instalación de Sauron {VERSION}")
    print("=" * 66)
    print(f"  Python {sys.version.split()[0]}: correcto")
    destino = elegir_destino() if preguntar_destino else BASE
    if destino != BASE:
        instalada = version_de(destino)
        if numero_version(instalada) > numero_version(VERSION):
            print(f"  OJO: en {destino} hay una versión más moderna ({instalada}) que esta ({VERSION}).")
            if preguntar("  ¿Instalar de todos modos? [s/N]: ").lower() != "s":
                sys.exit("Instalación cancelada: no se ha cambiado nada.")
        esperar_cerrado(destino)
        if (destino / "sauron.py").is_file():
            print(f"  Copia del programa actual: {copia_del_programa(destino)}")
        print(f"  Copiando el programa a {destino} (los datos no se tocan)…")
        copiar_programa(destino)
        print(f"  Hecho. La carpeta descomprimida ({BASE}) ya no hace falta: puedes borrarla.")
        print()
        orden = [sys.executable, str(destino / "sauron.py"), "--instalar", "--aqui"]
        sys.exit(subprocess.call(orden + (["--sin-navegador"] if sin_navegador else []), cwd=destino))
    print(f"  Carpeta del programa: {BASE}")
    try:
        print("  " + crear_acceso_directo().replace("\n", "\n  "))
    except (RuntimeError, OSError) as e:
        print(f"  AVISO: no se ha podido crear el icono ({e}).")
        print("  Sauron funciona igual: se arranca con Sauron.bat (Windows) o Sauron.sh (Linux).")
    avisos_finales()


def actualizar_sin_preguntas(destino, sin_navegador=False):
    """
    --instalar --destino CARPETA: actualiza la instalación de CARPETA con esta versión, sin preguntas, y la arranca.
    La lanza «Actualizar» de la versión ANTERIOR: no cambiar el nombre ni el significado de estas opciones.
    Si algo falla, la instalación se queda (o vuelve) como estaba y se arranca la versión que había.
    """
    print(f"  Instalación de Sauron {VERSION} en {destino}")
    error, copia = None, None
    if not (destino / "sauron.py").is_file():
        sys.exit(f"No hay ningún Sauron en {destino}: no se ha cambiado nada.")
    if numero_version(version_de(destino)) > numero_version(VERSION):
        error = f"la versión instalada ({version_de(destino)}) es más moderna que esta"
    elif not esperar_cerrado(destino, segundos=30):
        error = "Sauron sigue abierto"
    else:
        try:
            copia = copia_del_programa(destino)
            print(f"  Copia del programa actual: {copia}")
            copiar_programa(destino)
        except OSError as e:
            error = f"no se ha podido copiar el programa nuevo ({e})"
            if copia:
                try:
                    copiar(copia, destino)  # vuelve a dejar el programa como estaba
                except OSError as e2:
                    error += f"; tampoco se ha podido volver atrás ({e2}): la copia está en {copia}"
    if error:
        print(f"  NO SE HA ACTUALIZADO: {error}. Sigue la versión {version_de(destino)}.")
    else:
        print(f"  Hecho: Sauron {VERSION} instalado.")
    print()
    orden = [sys.executable, str(destino / "sauron.py"), "--instalar", "--aqui"]
    sys.exit(subprocess.call(orden + (["--sin-navegador"] if sin_navegador else []), cwd=destino))


# ------------------------------------------------------- preparar Windows

REGLA_CORTAFUEGOS = "Sauron - registro del alumnado"


def preparar_windows(quitar=False):
    """
    Preparar_PC_Windows.bat (como administrador): abre el puerto de registro en el cortafuegos solo para la red
    local, activa las rutas largas y comprueba el cliente OpenSSH. Con quitar, borra la regla del cortafuegos.
    """
    if not EN_WINDOWS:
        sys.exit("Esto es solo para Windows. En Linux: sudo ./preparar_pc.sh")
    puerto = lee_config(BASE / DATOS)["puerto_registro"]
    print("=" * 66)
    print(f"  Preparación de Windows para Sauron {VERSION}")
    print("=" * 66)
    subprocess.run(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={REGLA_CORTAFUEGOS}"],
                   capture_output=True)
    if quitar:
        print(f"  Quitada la regla del cortafuegos «{REGLA_CORTAFUEGOS}».")
        return
    r = subprocess.run(["netsh", "advfirewall", "firewall", "add", "rule", f"name={REGLA_CORTAFUEGOS}",
                        "dir=in", "action=allow", "protocol=TCP", f"localport={puerto}",
                        "remoteip=localsubnet", "profile=any"], capture_output=True, text=True)
    if r.returncode:
        print(f"  ERROR al abrir el puerto {puerto} en el cortafuegos: {(r.stdout or r.stderr).strip()}")
    else:
        print(f"  Cortafuegos: abierto el puerto {puerto}/TCP (registro) solo para la red local.")
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem", 0,
                            winreg.KEY_SET_VALUE) as clave:
            winreg.SetValueEx(clave, "LongPathsEnabled", 0, winreg.REG_DWORD, 1)
        print("  Rutas largas de Windows: activadas.")
    except OSError as e:
        print(f"  AVISO: no se han podido activar las rutas largas ({e}).")
    if shutil.which("ssh") and shutil.which("ssh-keygen"):
        print("  Cliente OpenSSH: correcto.")
    else:
        print("  Cliente OpenSSH: NO ESTÁ. Instalándolo (puede tardar unos minutos)…")
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "Add-WindowsCapability -Online -Name (Get-WindowsCapability -Online | "
                            "Where-Object Name -like 'OpenSSH.Client*' | Select-Object -First 1).Name"],
                           capture_output=True, text=True)
        print("  Hecho: cierra esta ventana y vuelve a abrir Sauron." if r.returncode == 0 else
              "  No se ha podido instalar. Hazlo en Configuración > Aplicaciones > Características opcionales"
              " > «Cliente OpenSSH».")
    print()
    print("  La primera vez que arranques Sauron, si Windows pregunta si Python puede usar la red,")
    print("  pulsa «Permitir» (si se cancela, Windows bloquea a Python aunque el puerto esté abierto).")
    print()
