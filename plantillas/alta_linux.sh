#!/bin/bash
# Sauron - alta de esta maquina en el examen.
# Uso:  wget -qO- @@SERVIDOR@@/alta | sudo bash      (o: curl -s @@SERVIDOR@@/alta | sudo bash)
# Configura el usuario "user" con la clave del profesor y sudo sin contrasena, instala el
# servidor SSH si falta, deja un aviso periodico al profesor y graba las terminales.
set -u
SERVIDOR="@@SERVIDOR@@"
CLAVE_PROFESOR="@@CLAVE@@"
USUARIO="user"

rojo()  { printf '\033[1;31m%s\033[0m\n' "$*"; }
verde() { printf '\033[1;32m%s\033[0m\n' "$*"; }
info()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }

if [ "$(id -u)" -ne 0 ]; then
    rojo "Hay que ejecutarlo con sudo:  wget -qO- $SERVIDOR/alta | sudo bash"
    exit 1
fi
if ! [ -r /dev/tty ]; then
    rojo "Ejecutalo desde una terminal (necesita preguntar el puesto)."
    exit 1
fi

pide() {  # $1 texto, $2 valor por defecto
    local r
    if [ -n "${2:-}" ]; then printf '%s [%s]: ' "$1" "$2" >/dev/tty; else printf '%s: ' "$1" >/dev/tty; fi
    IFS= read -r r </dev/tty || r=""
    [ -z "$r" ] && r="${2:-}"
    printf '%s' "$r"
}

envia() {  # $1 url, resto: campos clave=valor (urlencode). Escribe la respuesta.
    local url=$1; shift
    if command -v curl >/dev/null 2>&1; then
        local args=()
        for c in "$@"; do args+=(--data-urlencode "$c"); done
        curl -s -m 15 "${args[@]}" "$url"
    else
        local datos="" c k v
        for c in "$@"; do
            k=${c%%=*}; v=${c#*=}
            v=$(printf '%s' "$v" | od -An -tx1 -v | tr -d ' \n' | sed 's/\(..\)/%\1/g')
            datos="${datos:+$datos&}$k=$v"
        done
        wget -qO- -T 15 --post-data="$datos" "$url"
    fi
}

echo
verde "=== Sauron: alta de esta maquina en el examen ==="
echo
echo "Recuerda: la maquina debe estar en la misma red que el profesor, con la tarjeta"
echo "en 'Adaptador puente' sobre la red por cable (nunca la wifi ni NAT)."
echo

# Datos de red: la interfaz por la que se llega al profesor
HOST_SERVIDOR=$(echo "$SERVIDOR" | sed -E 's#^https?://##; s#[:/].*$##')
RUTA=$(ip -o route get "$HOST_SERVIDOR" 2>/dev/null | head -1)
IFAZ=$(echo "$RUTA" | sed -n 's/.* dev \([^ ]*\).*/\1/p')
IP=$(echo "$RUTA" | sed -n 's/.* src \([^ ]*\).*/\1/p')
# Si para llegar al profesor hay que pasar por un router (NAT de VirtualBox, wifi, otra red), el profesor
# no podra entrar en esta maquina (si el profesor esta en otra subred del centro, se puede seguir).
if echo "$RUTA" | grep -q ' via '; then
    echo
    rojo "ESTA MAQUINA NO ESTA EN LA MISMA RED QUE EL PROFESOR (IP $IP)."
    rojo "Esta en NAT o en otra red, y el profesor no podria entrar en ella."
    echo "  Pon la tarjeta de red de la maquina virtual en 'Adaptador puente' sobre la tarjeta"
    echo "  de red fisica POR CABLE del ordenador (en un portatil, nunca la wifi: usa un"
    echo "  adaptador USB-Ethernet). Despues comprueba la IP con:  ip -br a"
    echo "  y repite la orden de alta."
    echo
    SEGUIR=$(pide "Seguir de todas formas (solo si el profesor lo dice) s/N" "n")
    case "$SEGUIR" in s|S|si|SI) ;; *) exit 1 ;; esac
fi

MAQ_CONF=/etc/sauron/maquina.conf
ID=""
[ -f "$MAQ_CONF" ] && ID=$(sed -n 's/^ID=//p' "$MAQ_CONF")
P_ANT=""; A_ANT=""; N_ANT=""
[ -f "$MAQ_CONF" ] && { P_ANT=$(sed -n 's/^PUESTO=//p' "$MAQ_CONF"); A_ANT=$(sed -n 's/^APELLIDO=//p' "$MAQ_CONF"); N_ANT=$(sed -n 's/^NOMBRE=//p' "$MAQ_CONF"); }

PUESTO=""
while [ -z "$PUESTO" ]; do PUESTO=$(pide "Numero de puesto (el de la mesa)" "$P_ANT"); done
APELLIDO=""
while [ -z "$APELLIDO" ]; do APELLIDO=$(pide "Primer apellido" "$A_ANT"); done
NOMBRE=""
while [ -z "$NOMBRE" ]; do NOMBRE=$(pide "Nombre" "$N_ANT"); done
H=$(hostname)
case "$(echo "$H" | tr 'A-Z' 'a-z')" in
    *srv*|*serv*) PAPEL_DEF=srv ;;
    *cli*) PAPEL_DEF=cli ;;
    *) PAPEL_DEF=srv ;;
esac
PAPEL=""
while [ "$PAPEL" != srv ] && [ "$PAPEL" != cli ]; do
    PAPEL=$(pide "Es el servidor (srv) o el cliente (cli)" "$PAPEL_DEF")
done

MAC=""
[ -n "$IFAZ" ] && MAC=$(cat "/sys/class/net/$IFAZ/address" 2>/dev/null)
SISTEMA=$(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-Linux}")
BOOT=$(cat /proc/sys/kernel/random/boot_id)

# 1. Servidor SSH
if ! command -v sshd >/dev/null 2>&1 && ! [ -x /usr/sbin/sshd ]; then
    info "Instalando el servidor SSH..."
    if command -v apt-get >/dev/null 2>&1; then
        DEBIAN_FRONTEND=noninteractive apt-get update -qq >/dev/null 2>&1
        DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openssh-server >/dev/null 2>&1
    elif command -v dnf >/dev/null 2>&1; then
        dnf install -y -q openssh-server >/dev/null 2>&1
    fi
    if ! [ -x /usr/sbin/sshd ]; then
        rojo "No se ha podido instalar openssh-server (hace falta internet). Avisa al profesor."
        exit 1
    fi
fi
systemctl enable --now ssh >/dev/null 2>&1 || systemctl enable --now sshd >/dev/null 2>&1
# En Ubuntu reciente ssh se activa por socket
systemctl enable --now ssh.socket >/dev/null 2>&1 || true
PUERTO_SSH=$( (sshd -T 2>/dev/null || /usr/sbin/sshd -T 2>/dev/null) | awk '$1=="port"{print $2; exit}')
[ -z "$PUERTO_SSH" ] && PUERTO_SSH=22

# 2. Usuario user con la clave del profesor y sudo sin contrasena
if id "$USUARIO" >/dev/null 2>&1; then
    info "El usuario $USUARIO ya existe: se le anade la clave del profesor"
else
    info "Creando el usuario $USUARIO"
    useradd -m -s /bin/bash "$USUARIO"
    usermod -p '*' "$USUARIO"   # sin contrasena valida, pero no bloqueado (entra con clave)
fi
CASA=$(getent passwd "$USUARIO" | cut -d: -f6)
mkdir -p "$CASA/.ssh"
touch "$CASA/.ssh/authorized_keys"
grep -qF "$CLAVE_PROFESOR" "$CASA/.ssh/authorized_keys" || echo "$CLAVE_PROFESOR" >> "$CASA/.ssh/authorized_keys"
chown -R "$USUARIO:" "$CASA/.ssh"
chmod 700 "$CASA/.ssh"; chmod 600 "$CASA/.ssh/authorized_keys"
echo "$USUARIO ALL=(ALL:ALL) NOPASSWD: ALL" > /etc/sudoers.d/90-sauron-user
chmod 440 /etc/sudoers.d/90-sauron-user
if ! visudo -cf /etc/sudoers.d/90-sauron-user >/dev/null 2>&1; then
    rm -f /etc/sudoers.d/90-sauron-user
    rojo "No se ha podido configurar sudo. Avisa al profesor."
    exit 1
fi
AU=$( (sshd -T 2>/dev/null || /usr/sbin/sshd -T 2>/dev/null) | awk '$1=="allowusers"{print $2}')
if [ -n "$AU" ]; then
    rojo "Aviso: sshd tiene AllowUsers ($AU). Puede que el profesor no pueda entrar como $USUARIO."
fi

# 3. Registro en el examen
info "Registrando la maquina en el examen..."
CLAVES_HOST=$(cat /etc/ssh/ssh_host_ed25519_key.pub /etc/ssh/ssh_host_ecdsa_key.pub /etc/ssh/ssh_host_rsa_key.pub 2>/dev/null)
RESP=$(envia "$SERVIDOR/api/alta" "id=$ID" "puesto=$PUESTO" "apellido=$APELLIDO" "nombre=$NOMBRE" \
    "papel=$PAPEL" "hostname=$H" "mac=$MAC" "ip=$IP" "sistema=$SISTEMA" "boot_id=$BOOT" \
    "puerto_ssh=$PUERTO_SSH" "claves_host=$CLAVES_HOST")
NUEVO_ID=$(echo "$RESP" | sed -n 's/^id=//p')
TOKEN=$(echo "$RESP" | sed -n 's/^token=//p')
if [ -z "$NUEVO_ID" ] || [ -z "$TOKEN" ]; then
    rojo "El profesor no ha aceptado el alta: $(echo "$RESP" | sed -n 's/^error=//p')"
    rojo "(Si el registro esta cerrado, pide al profesor que lo abra y repite la orden.)"
    exit 1
fi
mkdir -p /etc/sauron
chmod 700 /etc/sauron
umask 077
cat > "$MAQ_CONF" <<EOF
SERVIDOR=$SERVIDOR
ID=$NUEVO_ID
TOKEN=$TOKEN
PUESTO=$PUESTO
APELLIDO=$APELLIDO
NOMBRE=$NOMBRE
EOF
umask 022

# 4. Aviso periodico (cada minuto y al arrancar): IP y reinicios
cat > /usr/local/sbin/sauron-aviso <<'EOF'
#!/bin/bash
# Sauron: avisa al profesor de que esta maquina sigue encendida, con su IP y su arranque.
. /etc/sauron/maquina.conf 2>/dev/null || exit 0
H=$(echo "$SERVIDOR" | sed -E 's#^https?://##; s#[:/].*$##')
IP=$(ip -o route get "$H" 2>/dev/null | sed -n 's/.* src \([^ ]*\).*/\1/p' | head -1)
B=$(cat /proc/sys/kernel/random/boot_id)
U=$(cut -d' ' -f1 /proc/uptime)
D="id=$ID&token=$TOKEN&ip=$IP&boot_id=$B&uptime=$U"
if command -v curl >/dev/null 2>&1; then
    curl -s -m 10 -d "$D" "$SERVIDOR/api/aviso" >/dev/null
else
    wget -qO- -T 10 --post-data="$D" "$SERVIDOR/api/aviso" >/dev/null
fi
exit 0
EOF
chmod 755 /usr/local/sbin/sauron-aviso
cat > /etc/systemd/system/sauron-aviso.service <<'EOF'
[Unit]
Description=Sauron: aviso al profesor
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/sauron-aviso
EOF
cat > /etc/systemd/system/sauron-aviso.timer <<'EOF'
[Unit]
Description=Sauron: aviso al profesor cada minuto

[Timer]
OnBootSec=15
OnUnitActiveSec=60
AccuracySec=5

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now sauron-aviso.timer >/dev/null 2>&1

# 5. Grabacion de las terminales e historial al momento
mkdir -p /var/log/sauron/terminales
chmod 1733 /var/log/sauron/terminales
if script --help 2>&1 | grep -q -- '--log-timing'; then
    GRABA='script -q -f -e --log-timing "$_sauron_f.tiempos" --log-out "$_sauron_f.log"'
else
    GRABA='script -q -f -e -t"$_sauron_f.tiempos" "$_sauron_f.log"'
fi
cat > /etc/sauron/bash.sh <<EOF
# Sauron: grabacion de las terminales durante el examen e historial al momento.
case \$- in *i*) ;; *) return 0 ;; esac
export HISTTIMEFORMAT='%F %T  '
HISTSIZE=100000
HISTFILESIZE=100000
shopt -s histappend
case ";\${PROMPT_COMMAND:-};" in
    *"history -a"*) ;;
    *) PROMPT_COMMAND="history -a\${PROMPT_COMMAND:+; \$PROMPT_COMMAND}" ;;
esac
if [ -z "\${SAURON_GRABANDO:-}" ] && [ -t 0 ] && [ -t 1 ] && command -v script >/dev/null 2>&1 \\
   && [ -d /var/log/sauron/terminales ] && [ -w /var/log/sauron/terminales ]; then
    export SAURON_GRABANDO=1
    _sauron_f=/var/log/sauron/terminales/\$(date +%Y%m%d-%H%M%S)_\$(id -un)_\$\$
    _sauron_t=\$SECONDS
    $GRABA
    _sauron_r=\$?
    # Si script no ha podido arrancar, se sigue en esta terminal sin grabar
    if [ \$((SECONDS - _sauron_t)) -ge 2 ] || [ \$_sauron_r -eq 0 ]; then exit \$_sauron_r; fi
    unset SAURON_GRABANDO
fi
EOF
chmod 644 /etc/sauron/bash.sh
chmod 755 /etc/sauron
chmod 600 "$MAQ_CONF"
for rc in /etc/bash.bashrc /etc/bashrc; do
    [ -f "$rc" ] || continue
    grep -q '/etc/sauron/bash.sh' "$rc" || printf '\n# Sauron (examen)\n[ -f /etc/sauron/bash.sh ] && . /etc/sauron/bash.sh\n' >> "$rc"
done

# 6. Baja: para quitarlo todo despues del examen
cat > /usr/local/sbin/sauron-baja <<'EOF'
#!/bin/bash
# Sauron: quita el aviso, la grabacion y el acceso del profesor (las grabaciones se conservan).
[ "$(id -u)" -eq 0 ] || { echo "Ejecutalo con sudo"; exit 1; }
systemctl disable --now sauron-aviso.timer >/dev/null 2>&1
rm -f /etc/systemd/system/sauron-aviso.service /etc/systemd/system/sauron-aviso.timer
systemctl daemon-reload
for rc in /etc/bash.bashrc /etc/bashrc; do [ -f "$rc" ] && sed -i '/^# Sauron (examen)$/d; /\/etc\/sauron\/bash.sh/d' "$rc"; done
rm -f /etc/sudoers.d/90-sauron-user /usr/local/sbin/sauron-aviso
C=$(getent passwd user | cut -d: -f6)
[ -n "$C" ] && [ -f "$C/.ssh/authorized_keys" ] && sed -i '/sauron-profesor/d' "$C/.ssh/authorized_keys"
rm -rf /etc/sauron
rm -f /usr/local/sbin/sauron-baja
echo "Sauron quitado de esta maquina (las grabaciones siguen en /var/log/sauron)."
EOF
chmod 755 /usr/local/sbin/sauron-baja

/usr/local/sbin/sauron-aviso
echo
verde "=== ALTA COMPLETADA ==="
echo "  Puesto: $PUESTO   Alumno: $APELLIDO $NOMBRE   Maquina: $H ($PAPEL)   IP: $IP"
echo
verde "IMPORTANTE: cierra esta terminal y abre otra. Desde ahora las terminales quedan grabadas."
echo
