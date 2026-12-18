#!/bin/bash
# Sauron - preparacion del PC del profesor (una sola vez, con sudo):
#   sudo ./preparar_pc.sh            prepara el buzon Samba, el cortafuegos y la red aislada
#   sudo ./preparar_pc.sh --red      solo la red aislada (p. ej. tras actualizar Sauron)
#   sudo ./preparar_pc.sh --quitar   lo deshace (no borra las entregas ya recogidas)
#
# - Instala Samba si falta.
# - Crea el usuario Samba "entregas" (sin acceso al sistema) con la contrasena que elijas.
# - Define el recurso ENTREGAS: cada equipo entra en una carpeta con su IP y no ve las de los
#   demas; solo deja entrar mientras Sauron tiene el buzon abierto.
# - Abre en ufw (si esta activo) los puertos de registro y de Samba, solo para redes privadas.
# - Red aislada: instala el ayudante (/usr/local/lib/sauron/red_aislada, de root) y una regla de sudo
#   para que Sauron lo ejecute sin contrasena. Solo ese programa; comprueba todo lo que recibe.
set -eu
cd "$(dirname "$0")"
DIR_SAURON=$(pwd)

if [ "$(id -u)" -ne 0 ]; then
    echo "Ejecutalo con sudo:  sudo ./preparar_pc.sh"
    exit 1
fi
PROFESOR=${SUDO_USER:-}
if [ -z "$PROFESOR" ] || [ "$PROFESOR" = root ]; then
    echo "Ejecutalo con sudo desde tu usuario (no como root directamente)."
    exit 1
fi
GRUPO=$(id -gn "$PROFESOR")
BUZON=/var/lib/sauron/buzon
CONF=/etc/samba/sauron.conf
PREEXEC=/usr/local/lib/sauron/buzon_preexec
PUERTO_REGISTRO=$(sed -n 's/^puerto_registro *= *//p' DATOS/configuracion.ini 2>/dev/null | head -1)
PUERTO_REGISTRO=${PUERTO_REGISTRO:-8782}
REDES="10.0.0.0/8 172.16.0.0/12 192.168.0.0/16"
AYUDANTE=/usr/local/lib/sauron/red_aislada
SUDOERS=/etc/sudoers.d/sauron-red

preparar_red() {
    echo "-> Red aislada: ayudante y regla de sudo"
    command -v dnsmasq >/dev/null || { apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq dnsmasq-base; }
    command -v nft >/dev/null || DEBIAN_FRONTEND=noninteractive apt-get install -y -qq nftables
    install -D -o root -g root -m 755 "$DIR_SAURON/ayudante/red_aislada.py" "$AYUDANTE"
    echo "$PROFESOR ALL=(root) NOPASSWD: $AYUDANTE" > "$SUDOERS.tmp"
    chmod 440 "$SUDOERS.tmp"
    if visudo -cf "$SUDOERS.tmp" >/dev/null; then
        mv "$SUDOERS.tmp" "$SUDOERS"
    else
        rm -f "$SUDOERS.tmp"; echo "ERROR: la regla de sudo no es valida"; exit 1
    fi
}

if [ "${1:-}" = "--red" ]; then
    preparar_red
    echo "Listo: la red aislada ya se puede usar desde el panel."
    exit 0
fi

if [ "${1:-}" = "--quitar" ]; then
    sed -i '/^# Sauron: buzon de entregas$/d; \#include = /etc/samba/sauron.conf#d' /etc/samba/smb.conf
    rm -f "$CONF" "$PREEXEC"
    systemctl reload smbd 2>/dev/null || true
    if command -v ufw >/dev/null && ufw status | grep -q 'Status: active'; then
        for red in $REDES; do
            ufw delete allow from "$red" to any port 445 proto tcp >/dev/null 2>&1 || true
            ufw delete allow from "$red" to any port "$PUERTO_REGISTRO" proto tcp >/dev/null 2>&1 || true
        done
    fi
    rm -f "$BUZON/.abierto"
    [ -x "$AYUDANTE" ] && "$AYUDANTE" parar >/dev/null 2>&1 || true
    rm -f "$AYUDANTE" "$SUDOERS"
    echo "Buzon, red aislada y reglas del cortafuegos quitados. El usuario Samba 'entregas' se conserva"
    echo "(para borrarlo: sudo smbpasswd -x entregas; sudo userdel entregas)."
    exit 0
fi

echo "=== Sauron: preparacion del PC del profesor ($PROFESOR) ==="

# 1. Samba
if ! command -v smbd >/dev/null 2>&1; then
    echo "-> Instalando Samba..."
    apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq samba
fi

# 2. Usuario de las entregas
if ! id entregas >/dev/null 2>&1; then
    echo "-> Creando el usuario 'entregas' (solo para Samba, sin acceso al sistema)"
    useradd -r -M -d /nonexistent -s /usr/sbin/nologin entregas
fi
CLAVE=""
if pdbedit -L 2>/dev/null | grep -q '^entregas:'; then
    printf "El usuario Samba 'entregas' ya existe. Nueva contrasena (Intro = no cambiarla): "
    read -r CLAVE
else
    while [ -z "$CLAVE" ]; do
        printf "Contrasena para el usuario Samba 'entregas' (la vera el alumnado; p. ej. examen2026): "
        read -r CLAVE
    done
fi
if [ -n "$CLAVE" ]; then
    printf '%s\n%s\n' "$CLAVE" "$CLAVE" | smbpasswd -s -a entregas >/dev/null
    smbpasswd -e entregas >/dev/null
fi

# 3. Carpeta del buzon y comprobacion de entrada
mkdir -p "$BUZON"
chown "$PROFESOR:$GRUPO" /var/lib/sauron "$BUZON"
chmod 755 /var/lib/sauron "$BUZON"
mkdir -p "$(dirname "$PREEXEC")"
cat > "$PREEXEC" <<EOF
#!/bin/sh
# Sauron: Samba lo ejecuta (como root) al conectarse un equipo al recurso ENTREGAS.
# Solo deja entrar si el buzon esta abierto, y crea la carpeta de esa IP.
ip=\${1#::ffff:}
[ -e "$BUZON/.abierto" ] || exit 1
case "\$ip" in
    *[!0-9a-fA-F.:]*|"") exit 1 ;;
esac
install -d -o "$PROFESOR" -g "$GRUPO" -m 0755 "$BUZON/\$ip"
EOF
chmod 755 "$PREEXEC"

# 4. Recurso Samba
cat > "$CONF" <<EOF
# Sauron: buzon de entregas. Lo genera preparar_pc.sh; no editar a mano.
[ENTREGAS]
   comment = Entregas del examen
   path = $BUZON/%I
   valid users = entregas
   force user = $PROFESOR
   force group = $GRUPO
   read only = no
   browseable = yes
   guest ok = no
   create mask = 0644
   directory mask = 0755
   hide dot files = yes
   veto files = /.abierto/
   root preexec = $PREEXEC %I
   root preexec close = yes
EOF
if ! grep -q 'include = /etc/samba/sauron.conf' /etc/samba/smb.conf; then
    printf '\n# Sauron: buzon de entregas\ninclude = /etc/samba/sauron.conf\n' >> /etc/samba/smb.conf
fi
testparm -s >/dev/null 2>&1 || { echo "ERROR: la configuracion de Samba no es valida (testparm -s)"; exit 1; }
systemctl enable smbd >/dev/null 2>&1 || true
systemctl restart smbd

# 5. Cortafuegos
if command -v ufw >/dev/null && ufw status | grep -q 'Status: active'; then
    echo "-> Abriendo en ufw los puertos 445 (Samba) y $PUERTO_REGISTRO (registro) para redes privadas"
    for red in $REDES; do
        ufw allow from "$red" to any port 445 proto tcp comment 'Sauron: buzon Samba' >/dev/null
        ufw allow from "$red" to any port "$PUERTO_REGISTRO" proto tcp comment 'Sauron: registro' >/dev/null
    done
fi

# 6. Red aislada
preparar_red

# 7. Datos para Sauron (la contrasena se muestra al alumnado en la pagina de alta)
mkdir -p "$DIR_SAURON/DATOS"
INI="$DIR_SAURON/DATOS/buzon.ini"
if [ -n "$CLAVE" ] || [ ! -f "$INI" ]; then
    {
        echo "[buzon]"
        echo "carpeta = $BUZON"
        echo "recurso = ENTREGAS"
        echo "usuario = entregas"
        echo "clave = $CLAVE"
    } > "$INI"
    chown "$PROFESOR:$GRUPO" "$DIR_SAURON/DATOS" "$INI" 2>/dev/null || true
fi

echo
echo "=== Listo ==="
echo "Recurso: \\\\<IP de este PC>\\ENTREGAS   usuario: entregas"
echo "El buzon solo admite conexiones cuando lo abres en el panel de Sauron."
