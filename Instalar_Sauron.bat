@echo off
rem Instala Sauron en este ordenador: comprueba Python, copia el programa a su carpeta,
rem crea el icono del escritorio y del menu Inicio y arranca la aplicacion.
rem Se puede repetir sin riesgo (por ejemplo, para instalar una version nueva encima).
cd /d "%~dp0"
call Sauron.bat --instalar
