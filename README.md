# Sauron

Recogida de evidencias en exámenes prácticos desde el PC del profesor: las VM del alumnado se dan de alta con
una orden, el profesor recoge por SSH cada pocos minutos (con la hora de cada cambio) y los alumnos entregan
ficheros en un buzón Samba. Python 3, solo librería estándar.

Funciona en el PC del profesor con Linux o Windows (Python 3.9+ y cliente OpenSSH).

- Descargar: `Sauron_vX.YY.zip` de <https://github.com/jj99211/Sauron/releases/latest> (vale para los dos sistemas).
- Instalar: `Instalar_Sauron.bat` (Windows) o `./Instalar_Sauron.sh` (Linux). Crea el icono y arranca.
- Preparar el PC una vez: `sudo ./preparar_pc.sh` (Linux: buzón Samba y cortafuegos) o, como administrador,
  `Preparar_PC_Windows.bat` (Windows: cortafuegos, rutas largas y OpenSSH; sin buzón por ahora).
- Arrancar: icono «Sauron», `Sauron.bat` o `./Sauron.sh`.
- Versiones nuevas: al arrancar avisa si hay una; se instala desde el panel, en Ayuda > Actualizar.
- Manual: [MANUAL_USUARIO.md](MANUAL_USUARIO.md). Cambios: [CAMBIOS.md](CAMBIOS.md).
- Prueba de seguridad de cada versión: `python3 pruebas/prueba_seguridad.py`.

Licencia CC BY-NC-SA 4.0 (ver LICENCIA.txt).
