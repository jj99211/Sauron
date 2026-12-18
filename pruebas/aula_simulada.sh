#!/bin/bash
# Sauron - aula simulada para probar la red aislada sin switch ni cable (en casa, por ejemplo).
#
#   sudo ./pruebas/aula_simulada.sh crear    crea el "switch del aula": el puente aula0
#   sudo ./pruebas/aula_simulada.sh quitar   lo quita
#   ./pruebas/aula_simulada.sh estado        dice si existe
#
# aula0 hace de tarjeta de cable del profesor conectada al switch del aula. Un "cable" (pareja veth) le da
# enlace; su otro extremo va a un espacio de red aparte (aula-ns) para que NetworkManager no lo toque.
# Despues:
#   - en VirtualBox, cada VM de prueba: Red > Adaptador puente > Nombre: aula0
#   - en Sauron, "Red aislada del aula": tarjeta aula0 > Arrancar el DHCP
# No toca ninguna tarjeta real y no se guarda al reiniciar.
set -eu
PUENTE=aula0
NS=aula-ns

existe() { ip link show "$PUENTE" >/dev/null 2>&1; }

case "${1:-}" in
    crear)
        [ "$(id -u)" -eq 0 ] || { echo "Ejecutalo con sudo: sudo $0 crear"; exit 1; }
        if existe; then
            echo "El aula simulada ($PUENTE) ya existe."
            exit 0
        fi
        ip link add "$PUENTE" type bridge
        ip netns add "$NS"
        ip link add "$PUENTE-p" type veth peer name "$PUENTE-q"
        ip link set "$PUENTE-q" netns "$NS"
        ip netns exec "$NS" ip link set "$PUENTE-q" up
        ip link set "$PUENTE-p" master "$PUENTE"
        ip link set "$PUENTE-p" up
        ip link set "$PUENTE" up
        echo "Aula simulada creada: $PUENTE."
        echo "  1. VirtualBox, cada VM de prueba: Red > Adaptador puente > Nombre: $PUENTE"
        echo "     (si no aparece, cierra y vuelve a abrir VirtualBox)."
        echo "  2. Sauron, Red aislada del aula: tarjeta $PUENTE > Arrancar el DHCP."
        echo "  Para quitarla: pulsa antes 'Parar el DHCP' y luego: sudo $0 quitar"
        ;;
    quitar)
        [ "$(id -u)" -eq 0 ] || { echo "Ejecutalo con sudo: sudo $0 quitar"; exit 1; }
        if [ -f /run/sauron/estado.json ] && grep -q "\"interfaz\": \"$PUENTE\"" /run/sauron/estado.json \
            && grep -q '"activa": true' /run/sauron/estado.json; then
            echo "La red aislada de Sauron esta en marcha en $PUENTE: pulsa antes 'Parar el DHCP' en el panel."
            exit 1
        fi
        ip netns del "$NS" 2>/dev/null || true
        ip link del "$PUENTE" 2>/dev/null || true
        echo "Aula simulada quitada. Si una VM se queda sin red, vuelve a poner su adaptador como estaba."
        ;;
    estado)
        if existe; then
            echo "El aula simulada existe:"
            ip -br link show "$PUENTE"
        else
            echo "No hay aula simulada."
        fi
        ;;
    *)
        echo "Uso: sudo $0 crear | quitar   ($0 estado, sin sudo)"
        exit 1
        ;;
esac
