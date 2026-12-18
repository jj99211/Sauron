#!/bin/sh
# Arranca Sauron. Si se abre con doble clic, sin terminal, abre una para que se vea que la
# aplicacion esta en marcha y se pueda cerrar.
#   ./Sauron.sh            arranca y abre el panel en el navegador
#   ./Sauron.sh --icono    crea el icono en el menu de aplicaciones y en el escritorio
#   ./Sauron.sh --instalar copia el programa a su carpeta, crea el icono y arranca (Instalar_Sauron.sh)
cd "$(dirname "$0")" || exit 1
if [ "${1:-}" = "--icono" ]; then
    exec python3 sauron.py --crear-acceso-directo
fi
if [ ! -t 1 ] && [ -z "$SAURON_EN_TERMINAL" ]; then
    export SAURON_EN_TERMINAL=1
    for t in x-terminal-emulator konsole gnome-terminal xfce4-terminal mate-terminal xterm; do
        command -v "$t" >/dev/null 2>&1 || continue
        case "$t" in
            gnome-terminal|mate-terminal) exec "$t" -- "$PWD/Sauron.sh" "$@" ;;
            xfce4-terminal) exec "$t" -x "$PWD/Sauron.sh" "$@" ;;
            *) exec "$t" -e "$PWD/Sauron.sh" "$@" ;;
        esac
    done
fi

esperar() {
    if [ -t 0 ]; then
        printf '\nPulsa Intro para cerrar... '
        read -r _
    fi
}

if ! command -v python3 >/dev/null 2>&1; then
    echo "No se encuentra Python 3. Instalalo (paquete python3) y vuelve a intentarlo."
    esperar
    exit 1
fi
python3 sauron.py "$@" || { esperar; exit 1; }
