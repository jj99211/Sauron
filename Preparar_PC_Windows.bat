@echo off
rem Sauron - preparacion de un PC con Windows (una sola vez, como administrador):
rem   clic derecho > "Ejecutar como administrador"
rem - Abre en el cortafuegos el puerto de registro (8782) solo para la red local.
rem - Activa las rutas largas de Windows (las evidencias tienen rutas profundas).
rem - Comprueba que esta el cliente OpenSSH.
rem Para deshacerlo: Preparar_PC_Windows.bat --quitar (tambien como administrador).
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
net session >nul 2>nul
if not %errorlevel%==0 (
    echo.
    echo  Hay que ejecutarlo como administrador:
    echo  clic derecho en Preparar_PC_Windows.bat ^> "Ejecutar como administrador".
    echo.
    pause
    exit /b 1
)
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 sauron.py --preparar-windows %*
    goto fin
)
where python >nul 2>nul
if %errorlevel%==0 (
    python sauron.py --preparar-windows %*
    goto fin
)
echo  No se encuentra Python en este ordenador.
echo  Instalalo desde https://www.python.org marcando "Add Python to PATH".
:fin
pause
