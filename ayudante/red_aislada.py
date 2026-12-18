#!/usr/bin/python3 -I
"""Sauron: ayudante de la red aislada. Se ejecuta como root, con sudo.

Lo instala `sudo ./preparar_pc.sh` en /usr/local/lib/sauron/red_aislada, junto a una regla de sudo que deja al
profesor ejecutar este programa (y solo este) sin contraseña. Sauron no corre como root: le pide aqui lo justo y
este programa comprueba todo lo que recibe.

Ordenes (la respuesta, siempre JSON por la salida estandar):
  version
  arrancar INTERFAZ RED PUERTO_REGISTRO   RED privada, de /16 a /24 (p. ej. 10.99.0.0/16); el PC toma la 1.a IP
  parar
  internet no|dominios|si                 con «dominios», los permitidos van por la entrada, uno por linea
  reservas                                «MAC IP» por la entrada, una por linea: IP fija para cada VM
  sondeo                                  servidores DHCP que responden en la interfaz (sin contar el nuestro)

El estado y las concesiones quedan en /run/sauron (legibles por todos): Sauron los lee sin sudo.
"""
import ipaddress
import json
import os
import re
import signal
import socket
import struct
import subprocess
import sys
import time

VERSION = 1
DIR = "/run/sauron"
ESTADO = f"{DIR}/estado.json"
CONF = f"{DIR}/dnsmasq.conf"
PID = f"{DIR}/dnsmasq.pid"
CONCESIONES = f"{DIR}/dnsmasq.leases"
RESERVAS = f"{DIR}/reservas"
REGISTRO = f"{DIR}/dnsmasq.log"
PERFIL_NM = "Sauron-aislado"
TABLA = "sauron"
MAX_DOMINIOS = 40
MAX_RESERVAS = 500
ENTORNO = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C"}


class Error(Exception):
    pass


# ---------------------------------------------------------------- utilidades

def orden(*args, entrada=None, comprobar=True):
    r = subprocess.run(list(args), input=entrada, capture_output=True, text=True, env=ENTORNO, timeout=60)
    if comprobar and r.returncode != 0:
        raise Error(f"{args[0]}: {(r.stderr or r.stdout).strip()[:300]}")
    return r


def ip_json(*args):
    return json.loads(orden("ip", "-j", *args).stdout or "[]")


def lee_estado():
    try:
        with open(ESTADO, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def guarda_estado(e):
    os.makedirs(DIR, mode=0o755, exist_ok=True)
    tmp = ESTADO + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(e, f, ensure_ascii=False, indent=1)
    os.chmod(tmp, 0o644)
    os.replace(tmp, ESTADO)


def valida_interfaz(nombre):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,15}", nombre or "") or nombre == "lo":
        raise Error("Nombre de interfaz no valido")
    base = f"/sys/class/net/{nombre}"
    if not os.path.isdir(base):
        raise Error(f"No existe la interfaz {nombre}")
    if os.path.exists(f"{base}/wireless") or os.path.exists(f"{base}/phy80211"):
        raise Error(f"{nombre} es una tarjeta wifi: el aula va siempre por cable")
    with open(f"{base}/type") as f:
        if f.read().strip() != "1":
            raise Error(f"{nombre} no es una tarjeta Ethernet")
    return nombre


def valida_red(texto):
    try:
        red = ipaddress.IPv4Network(texto, strict=True)
    except ValueError:
        raise Error("Red no valida: escribela como 10.99.0.0/16")
    if not red.is_private or not 16 <= red.prefixlen <= 24:
        raise Error("La red tiene que ser privada y de /16 a /24")
    return red


def salidas_por_defecto():
    return {r.get("dev") for r in ip_json("route", "show", "default")}


def ipv4_de(interfaz):
    datos = ip_json("-4", "addr", "show", "dev", interfaz)
    return [f"{a['local']}/{a['prefixlen']}" for d in datos for a in d.get("addr_info", [])]


def dnsmasq_vivo():
    try:
        with open(PID) as f:
            pid = int(f.read().strip())
        with open(f"/proc/{pid}/comm") as f:
            return pid if f.read().strip() == "dnsmasq" else 0
    except (OSError, ValueError):
        return 0


def gestionada_por_nm(interfaz):
    try:
        r = orden("nmcli", "-t", "-f", "DEVICE,STATE", "device", comprobar=False)
    except (OSError, subprocess.SubprocessError):
        return False
    for linea in r.stdout.splitlines():
        dev, _, est = linea.partition(":")
        if dev == interfaz:
            return "unmanaged" not in est and "externally" not in est
    return False


def conexion_nm_activa(interfaz):
    r = orden("nmcli", "-t", "-f", "GENERAL.CONNECTION", "device", "show", interfaz, comprobar=False)
    valor = r.stdout.strip().partition(":")[2]
    return "" if valor in ("", "--", PERFIL_NM) else valor


# ---------------------------------------------------------------- sondeo DHCP

def _suma(datos):
    if len(datos) % 2:
        datos += b"\0"
    s = sum(struct.unpack(f"!{len(datos) // 2}H", datos))
    s = (s >> 16) + (s & 0xFFFF)
    s += s >> 16
    return ~s & 0xFFFF


def sondeo_dhcp(interfaz, segundos=5.0):
    """Manda un DHCPDISCOVER por la interfaz y devuelve las ofertas (servidor, MAC, IP ofrecida, red, router).
    Va por un socket de paquetes: no necesita IP ni ocupa el puerto 68."""
    with open(f"/sys/class/net/{interfaz}/address") as f:
        mac = bytes.fromhex(f.read().strip().replace(":", ""))
    xid = os.urandom(4)
    bootp = (struct.pack("!BBBB", 1, 1, 6, 0) + xid + struct.pack("!HH", 0, 0x8000) + b"\0" * 16
             + mac + b"\0" * 10 + b"\0" * 192 + bytes([99, 130, 83, 99])
             + bytes([53, 1, 1, 55, 4, 1, 3, 6, 54, 255]))
    udp = struct.pack("!HHHH", 68, 67, 8 + len(bootp), 0) + bootp
    cab = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 0, 0, 64, 17, 0,
                      bytes(4), bytes([255] * 4))
    cab = cab[:10] + struct.pack("!H", _suma(cab)) + cab[12:]
    trama = b"\xff" * 6 + mac + b"\x08\x00" + cab + udp
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0800))
    ofertas = {}
    try:
        s.bind((interfaz, 0x0800))
        s.settimeout(0.3)
        limite = time.time() + segundos
        siguiente = 0
        while time.time() < limite:
            if time.time() >= siguiente:
                s.send(trama)
                siguiente = time.time() + 1.0
            try:
                p = s.recv(4096)
            except socket.timeout:
                continue
            if len(p) < 14 + 20 + 8 + 240 or p[23] != 17:
                continue
            ihl = (p[14] & 0x0F) * 4
            u = 14 + ihl
            if struct.unpack("!H", p[u + 2:u + 4])[0] != 68:
                continue
            b = p[u + 8:]
            if b[0] != 2 or b[4:8] != xid or b[236:240] != bytes([99, 130, 83, 99]):
                continue
            opciones, i = {}, 240
            while i < len(b) and b[i] != 255:
                if b[i] == 0:
                    i += 1
                    continue
                if i + 1 >= len(b):
                    break
                opciones[b[i]] = b[i + 2:i + 2 + b[i + 1]]
                i += 2 + b[i + 1]
            if opciones.get(53) != b"\x02":
                continue
            mac_srv = ":".join(f"{x:02x}" for x in p[6:12])
            servidor = socket.inet_ntoa(opciones[54]) if len(opciones.get(54, b"")) == 4 else socket.inet_ntoa(p[26:30])
            ofertas[mac_srv] = {
                "servidor": servidor, "mac": mac_srv, "ip_ofrecida": socket.inet_ntoa(b[16:20]),
                "mascara": socket.inet_ntoa(opciones[1]) if len(opciones.get(1, b"")) == 4 else "",
                "router": socket.inet_ntoa(opciones[3][:4]) if len(opciones.get(3, b"")) >= 4 else "",
            }
    finally:
        s.close()
    return list(ofertas.values())


# ---------------------------------------------------------------- dnsmasq y nftables

def rango(red):
    if red.prefixlen == 24:
        return red.network_address + 100, red.network_address + 250
    return red.network_address + 256, red.broadcast_address - 1


def escribe_conf(e):
    red = ipaddress.IPv4Network(e["red"])
    pc = red.network_address + 1
    ini, fin = rango(red)
    resolv = "/run/systemd/resolve/resolv.conf"
    if not os.path.exists(resolv):
        resolv = "/etc/resolv.conf"
    lineas = [
        "# Sauron: red aislada del examen. Lo genera el ayudante; no editar.",
        f"interface={e['interfaz']}", "bind-interfaces", "except-interface=lo",
        f"pid-file={PID}", f"dhcp-leasefile={CONCESIONES}", f"dhcp-hostsfile={RESERVAS}",
        f"dhcp-range={ini},{fin},{red.netmask},4h",
        f"dhcp-option=option:router,{pc}", f"dhcp-option=option:dns-server,{pc}",
        "dhcp-authoritative", f"resolv-file={resolv}", "domain-needed", "bogus-priv",
        # Los clientes vuelven a preguntar cada minuto: así el conjunto de IP permitidas se mantiene al día
        "max-ttl=60", "max-cache-ttl=60",
        f"log-facility={REGISTRO}", "user=nobody", "group=nogroup",
    ]
    if e.get("dominios"):
        lineas.append(f"nftset=/{'/'.join(e['dominios'])}/4#ip#{TABLA}#permitidas")
    with open(CONF, "w") as f:
        f.write("\n".join(lineas) + "\n")
    os.chmod(CONF, 0o644)


def arranca_dnsmasq():
    if not os.path.exists(RESERVAS):
        open(RESERVAS, "w").close()
        os.chmod(RESERVAS, 0o644)
    if not os.path.exists(CONCESIONES):
        open(CONCESIONES, "w").close()
    os.chmod(CONCESIONES, 0o644)
    orden("dnsmasq", f"--conf-file={CONF}")
    for _ in range(20):
        if dnsmasq_vivo():
            return
        time.sleep(0.1)
    raise Error("dnsmasq no ha arrancado (mira /run/sauron/dnsmasq.log)")


def para_dnsmasq():
    pid = dnsmasq_vivo()
    if pid:
        os.kill(pid, signal.SIGTERM)
        for _ in range(30):
            if not dnsmasq_vivo():
                break
            time.sleep(0.1)


def reglas_adelante(e):
    i = e["interfaz"]
    reglas = [f'oifname "{i}" ct state established,related accept', f'oifname "{i}" drop']
    if e.get("internet") == "si":
        reglas.append(f'iifname "{i}" accept')
    elif e.get("internet") == "dominios":
        reglas.append(f'iifname "{i}" ip daddr @permitidas accept')
    reglas.append(f'iifname "{i}" drop')
    return reglas


def carga_tabla(e):
    i, red, puerto = e["interfaz"], e["red"], int(e["puerto_registro"])
    adelante = "\n".join("    " + r for r in reglas_adelante(e))
    texto = f"""table ip {TABLA}
delete table ip {TABLA}
table ip {TABLA} {{
  set permitidas {{ type ipv4_addr; }}
  chain entrada {{
    type filter hook input priority filter - 5; policy accept;
    iifname "{i}" ct state established,related accept
    iifname "{i}" udp dport {{ 53, 67 }} accept
    iifname "{i}" tcp dport {{ 53, 139, 445, {puerto} }} accept
    iifname "{i}" icmp type echo-request accept
    iifname "{i}" drop
  }}
  chain adelante {{
    type filter hook forward priority filter - 5; policy accept;
{adelante}
  }}
  chain nat {{
    type nat hook postrouting priority srcnat; policy accept;
    ip saddr {red} oifname != "{i}" masquerade
  }}
}}
"""
    orden("nft", "-f", "-", entrada=texto)


def recarga_adelante(e):
    texto = f"flush chain ip {TABLA} adelante\n" + "".join(
        f"add rule ip {TABLA} adelante {r}\n" for r in reglas_adelante(e))
    orden("nft", "-f", "-", entrada=texto)


def borra_tabla():
    orden("nft", "delete", "table", "ip", TABLA, comprobar=False)


def rellena_permitidas(dominios):
    """Las IP de los dominios mismos, ya: lo demás (subdominios) lo añade dnsmasq al resolver."""
    orden("nft", "flush", "set", "ip", TABLA, "permitidas", comprobar=False)
    ips = set()
    for d in dominios:
        try:
            ips.update(a[4][0] for a in socket.getaddrinfo(d, 443, socket.AF_INET))
        except OSError:
            pass
    if ips:
        orden("nft", "add", "element", "ip", TABLA, "permitidas", "{ " + ", ".join(sorted(ips)) + " }",
              comprobar=False)


# ---------------------------------------------------------------- órdenes

def arrancar(interfaz, texto_red, texto_puerto):
    interfaz = valida_interfaz(interfaz)
    red = valida_red(texto_red)
    if not texto_puerto.isdigit() or not 1024 <= int(texto_puerto) <= 65535:
        raise Error("Puerto de registro no valido")
    e = lee_estado()
    if e.get("activa"):
        raise Error(f"La red aislada ya esta en marcha en {e.get('interfaz')}")
    if interfaz in salidas_por_defecto():
        raise Error(f"{interfaz} es tu salida a internet: elige la tarjeta de cable que va al switch del aula")
    pc = f"{red.network_address + 1}/{red.prefixlen}"
    for r in ip_json("-4", "route"):
        if r.get("dev") != interfaz and r.get("dst") not in (None, "default"):
            try:
                otra = ipaddress.IPv4Network(r["dst"], strict=False)
            except ValueError:
                continue
            if otra.overlaps(red):
                raise Error(f"La red {red} se solapa con {otra} (de {r.get('dev')}): elige otra")
    tiene = [a for a in ipv4_de(interfaz) if a != pc]
    if tiene:
        raise Error(f"La tarjeta {interfaz} tiene la IP {tiene[0]}: esta conectada a otra red (la del centro?). "
                    "Desconecta el cable de subida del switch y espera un momento.")
    orden("ip", "link", "set", interfaz, "up")
    time.sleep(0.5)
    with open(f"/sys/class/net/{interfaz}/carrier") as f:
        if f.read().strip() != "1":
            raise Error(f"La tarjeta {interfaz} no tiene cable conectado (o el switch esta apagado)")
    ofertas = sondeo_dhcp(interfaz)
    if ofertas:
        o = ofertas[0]
        raise Error(f"Ya hay un servidor DHCP en esa red ({o['servidor']}, MAC {o['mac']}, ofrece "
                    f"{o['ip_ofrecida']}): no se arranca. Desconecta el cable de subida del switch.")
    os.makedirs(DIR, mode=0o755, exist_ok=True)
    for f in (CONCESIONES, RESERVAS):
        try:
            os.unlink(f)
        except FileNotFoundError:
            pass
    with open("/proc/sys/net/ipv4/ip_forward") as f:
        reenvio_antes = f.read().strip()
    e = {"version": VERSION, "activa": True, "interfaz": interfaz, "red": str(red), "ip": pc,
         "puerto_registro": int(texto_puerto), "internet": "no", "dominios": [], "desde": time.strftime("%Y-%m-%d %H:%M:%S"),
         "reenvio_antes": reenvio_antes, "nm": gestionada_por_nm(interfaz), "nm_antes": ""}
    guarda_estado({**e, "activa": False})  # si algo falla a medias, «parar» sabe qué deshacer
    try:
        if e["nm"]:
            e["nm_antes"] = conexion_nm_activa(interfaz)
            guarda_estado({**e, "activa": False})
            orden("nmcli", "connection", "delete", PERFIL_NM, comprobar=False)
            orden("nmcli", "connection", "add", "type", "ethernet", "ifname", interfaz, "con-name", PERFIL_NM,
                  "connection.autoconnect", "no", "ipv4.method", "manual", "ipv4.addresses", pc,
                  "ipv4.never-default", "yes", "ipv4.ignore-auto-dns", "yes", "ipv6.method", "disabled")
            orden("nmcli", "connection", "up", PERFIL_NM)
        else:
            orden("ip", "addr", "add", pc, "dev", interfaz, comprobar=False)
        carga_tabla(e)
        with open("/proc/sys/net/ipv4/ip_forward", "w") as f:
            f.write("1")
        escribe_conf(e)
        arranca_dnsmasq()
    except Exception:
        parar()
        raise
    guarda_estado(e)
    return e


def parar():
    e = lee_estado()
    para_dnsmasq()
    borra_tabla()
    interfaz = e.get("interfaz", "")
    if e.get("nm"):
        orden("nmcli", "connection", "down", PERFIL_NM, comprobar=False)
        orden("nmcli", "connection", "delete", PERFIL_NM, comprobar=False)
        if e.get("nm_antes"):
            orden("nmcli", "connection", "up", e["nm_antes"], comprobar=False)
    elif interfaz and e.get("ip"):
        orden("ip", "addr", "del", e["ip"], "dev", interfaz, comprobar=False)
    if e.get("reenvio_antes") in ("0", "1"):
        with open("/proc/sys/net/ipv4/ip_forward", "w") as f:
            f.write(e["reenvio_antes"])
    for f in (ESTADO, CONF, PID, RESERVAS):
        try:
            os.unlink(f)
        except FileNotFoundError:
            pass
    return {"activa": False}


def internet(modo, entrada):
    if modo not in ("no", "dominios", "si"):
        raise Error("Modo de internet no valido")
    e = lee_estado()
    if not e.get("activa"):
        raise Error("La red aislada no esta en marcha")
    dominios = []
    if modo == "dominios":
        for d in re.split(r"[\s,]+", entrada.strip().lower()):
            d = d.strip(".")
            if not d:
                continue
            if not re.fullmatch(r"(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", d):
                raise Error(f"Dominio no valido: {d[:80]}")
            if d not in dominios:
                dominios.append(d)
        if not dominios:
            raise Error("Escribe al menos un dominio permitido")
        if len(dominios) > MAX_DOMINIOS:
            raise Error(f"Como mucho {MAX_DOMINIOS} dominios")
    if dominios != e.get("dominios"):
        e["dominios"] = dominios
        escribe_conf(e)
        para_dnsmasq()
        arranca_dnsmasq()
        rellena_permitidas(dominios)
    e["internet"] = modo
    recarga_adelante(e)
    guarda_estado(e)
    return e


def reservas(entrada):
    e = lee_estado()
    if not e.get("activa"):
        raise Error("La red aislada no esta en marcha")
    red = ipaddress.IPv4Network(e["red"])
    pc = red.network_address + 1
    lineas, usadas = [], set()
    for linea in entrada.splitlines()[:MAX_RESERVAS]:
        partes = linea.split()
        if len(partes) != 2:
            continue
        mac, texto_ip = partes[0].lower(), partes[1]
        if not re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
            continue
        try:
            ip = ipaddress.IPv4Address(texto_ip)
        except ValueError:
            continue
        if ip not in red or ip in (pc, red.network_address, red.broadcast_address) or ip in usadas:
            continue
        usadas.add(ip)
        lineas.append(f"{mac},{ip}")
    with open(RESERVAS + ".tmp", "w") as f:
        f.write("\n".join(lineas) + ("\n" if lineas else ""))
    os.chmod(RESERVAS + ".tmp", 0o644)
    os.replace(RESERVAS + ".tmp", RESERVAS)
    pid = dnsmasq_vivo()
    if pid:
        os.kill(pid, signal.SIGHUP)
    return {"reservas": len(lineas)}


def sondeo():
    e = lee_estado()
    if not e.get("activa"):
        raise Error("La red aislada no esta en marcha")
    with open(f"/sys/class/net/{e['interfaz']}/address") as f:
        propia = f.read().strip().lower()
    pc = e["ip"].split("/")[0]
    otros = [o for o in sondeo_dhcp(e["interfaz"]) if o["mac"] != propia and o["servidor"] != pc]
    return {"otros": otros, "dnsmasq": bool(dnsmasq_vivo())}


def main(args):
    os.umask(0o022)
    if not args:
        raise Error("Falta la orden")
    o, resto = args[0], args[1:]
    if o == "version" and not resto:
        return {"version": VERSION}
    if os.geteuid() != 0:
        raise Error("Hay que ejecutarlo como root (sudo)")
    if o == "arrancar" and len(resto) == 3:
        return arrancar(*resto)
    if o == "parar" and not resto:
        return parar()
    if o == "internet" and len(resto) == 1:
        return internet(resto[0], sys.stdin.read(8192) if resto[0] == "dominios" else "")
    if o == "reservas" and not resto:
        return reservas(sys.stdin.read(64 * 1024))
    if o == "sondeo" and not resto:
        return sondeo()
    raise Error("Orden no valida")


if __name__ == "__main__":
    try:
        print(json.dumps(main(sys.argv[1:]), ensure_ascii=False))
    except Error as ex:
        print(json.dumps({"error": str(ex)}, ensure_ascii=False))
        sys.exit(1)
    except Exception as ex:  # noqa: BLE001 - al panel siempre le llega un JSON
        print(json.dumps({"error": f"{type(ex).__name__}: {ex}"}, ensure_ascii=False))
        sys.exit(2)
