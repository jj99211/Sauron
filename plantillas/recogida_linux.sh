# --- Sauron: recogida de evidencias (se ejecuta en la VM con sudo; escribe un tar.gz en la salida)
# Las variables FICHEROS, CAMBIADOS, EXCLUIR, ORDEN_NOMBRE, ORDEN_TEXTO, DESDE_EPOCH y MAX_KB
# las pone Sauron delante de este texto. Solo lee: no cambia nada en la maquina.
umask 077
T=$(mktemp -d /tmp/.sauron.XXXXXX) || exit 3
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/_sauron/ordenes"

# Que el historial de las terminales abiertas este al dia no depende de nosotros
# (PROMPT_COMMAND con history -a lo escribe tras cada orden).
{
    echo "fecha=$(date '+%F %T')"
    echo "hostname=$(hostname)"
    echo "boot_id=$(cat /proc/sys/kernel/random/boot_id 2>/dev/null)"
    echo "uptime=$(uptime)"
    echo "sistema=$(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-}")"
    echo "ip=$(ip -br -4 addr 2>/dev/null | tr '\n' ';')"
} > "$T/_sauron/info.txt"

for i in "${!ORDEN_NOMBRE[@]}"; do
    {
        echo "\$ ${ORDEN_TEXTO[$i]}"
        timeout 30 bash -c "${ORDEN_TEXTO[$i]}" 2>&1 </dev/null | head -c 2000000
        echo "[codigo de salida: ${PIPESTATUS[0]}]"
    } > "$T/_sauron/ordenes/${ORDEN_NOMBRE[$i]}.txt"
done

shopt -s nullglob
LISTA="$T/lista"
{
    for p in "${FICHEROS[@]}"; do
        for q in $p; do
            [ -e "$q" ] && find "$q" -xdev -type f -size -"${MAX_KB}"k -print0 2>/dev/null
        done
    done
    for d in "${CAMBIADOS[@]}"; do
        [ -d "$d" ] && find "$d" -xdev -type f -newermt "@$DESDE_EPOCH" -size -"${MAX_KB}"k -print0 2>/dev/null
    done
} | grep -zvE "$EXCLUIR" | sort -zu | sed -z 's#^/##' > "$LISTA"

# Ficheros que no se recogen por tamano (se anotan)
{
    for p in "${FICHEROS[@]}"; do
        for q in $p; do
            [ -e "$q" ] && find "$q" -xdev -type f -size +"$((MAX_KB - 1))"k -printf '%TY-%Tm-%Td %TH:%TM  %s  %p\n' 2>/dev/null
        done
    done
    for d in "${CAMBIADOS[@]}"; do
        [ -d "$d" ] && find "$d" -xdev -type f -newermt "@$DESDE_EPOCH" -size +"$((MAX_KB - 1))"k \
            -printf '%TY-%Tm-%Td %TH:%TM  %s  %p\n' 2>/dev/null
    done
} | grep -vE "$EXCLUIR" | sort -u > "$T/_sauron/omitidos.txt"

tar -czf - --null --ignore-failed-read --warning=no-file-changed --warning=no-file-removed \
    -C / -T "$LISTA" -C "$T" _sauron 2>/dev/null
r=$?
[ "$r" -le 1 ] && exit 0
exit "$r"
