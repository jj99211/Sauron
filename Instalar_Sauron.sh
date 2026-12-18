#!/bin/sh
# Instala Sauron en este ordenador: comprueba Python, copia el programa a su carpeta,
# crea el icono del escritorio y del menu y arranca la aplicacion.
# Se puede repetir sin riesgo (por ejemplo, para instalar una version nueva encima).
cd "$(dirname "$0")" || exit 1
exec ./Sauron.sh --instalar
