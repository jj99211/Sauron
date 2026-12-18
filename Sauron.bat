@echo off
rem Arranca Sauron en Windows. No cierres esta ventana mientras dure el examen.
rem NO CAMBIAR SIN NECESIDAD: cmd relee este fichero mientras se ejecuta, y "Actualizar" lo sustituye.
chcp 65001 >nul
set PYTHONUTF8=1
title Sauron
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 sauron.py %*
    goto fin
)
where python >nul 2>nul
if %errorlevel%==0 (
    python sauron.py %*
    goto fin
)
echo.
echo  No se encuentra Python en este ordenador.
echo  Instalalo desde https://www.python.org marcando "Add Python to PATH".
echo.
:fin
pause
