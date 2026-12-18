# Sauron

Recogida de evidencias en exámenes prácticos desde el PC del profesor: las VM del alumnado se dan de alta con
una orden, el profesor recoge por SSH cada pocos minutos (con la hora de cada cambio) y los alumnos entregan
ficheros en un buzón Samba. Python 3, solo librería estándar.

Funciona en el PC del profesor con Linux o Windows (Python 3.9+ y cliente OpenSSH).

## Qué es Sauron

Sauron es una aplicación para el PC del profesor que vigila los exámenes prácticos de informática y recoge las
evidencias del alumnado sin que nadie tenga que subir nada. Sus funciones principales:

- **Alta en un minuto**: cada máquina virtual se da de alta con una sola orden, Linux (`curl … | sudo bash`)
  o Windows (`irm … | iex`). El alumno indica su puesto, su nombre y el papel de la máquina (servidor o cliente).
- **Recogida automática por SSH** cada pocos minutos, desde el primer momento: ficheros de configuración,
  ficheros cambiados desde el inicio del examen y la salida de órdenes de diagnóstico (red, servicios,
  usuarios, DNS, DHCP, Active Directory, IIS…).
- **Hora de cada cambio**: se guarda un historial de versiones de cada fichero y se ve qué cambió y cuándo.
- **Grabación de las terminales** (bash en Linux, PowerShell en Windows) y de los historiales de órdenes.
- **Perfiles de recogida** por examen, editables desde el panel sin programar: qué ficheros y qué órdenes.
- **Panel en tiempo real**: cada puesto y sus máquinas, si están encendidas, reinicios, cambios de IP, errores
  de recogida y avisos de red mal configurada (NAT, wifi, IP duplicadas).
- **Finalizar por puesto**: recogida final del alumno que termina; deja de vigilarse sin dar errores.
- **Vista proyector**: una página en letra grande con la orden de alta y los datos del buzón para el alumnado.
- **Buzón de entregas Samba**: cada equipo solo ve su carpeta y los nombres de los ficheros se normalizan.
- **Red aislada** (Linux): sin la red del centro, el PC del profesor da IP al aula y decide si hay internet
  (no, solo el aula virtual u otros dominios, o sí); se para solo si aparece otro servidor DHCP.
- **Seguro por diseño**: el panel solo se abre en el PC del profesor y el alumnado no ve datos de otros.
- Funciona en el PC del profesor con Linux o Windows, se instala con un clic y se actualiza desde el panel.

**Por qué es útil para los profesores.** Se acabaron los ZIP que faltan, las entregas en la tarea equivocada,
las versiones distintas del mismo script y las recogidas cortadas al final del examen. El profesor tiene todas
las evidencias organizadas por alumno y por máquina, con la hora de cada cambio, para corregir con datos y
resolver reclamaciones. Durante el examen ve de un vistazo qué máquinas fallan y puede actuar al momento.
Vale para cualquier módulo práctico (redes, servicios, sistemas, seguridad) sin cambiar el programa.

- Descargar: `Sauron_vX.YY.zip` de <https://github.com/jj99211/Sauron/releases/latest> (vale para los dos sistemas).
- Instalar: `Instalar_Sauron.bat` (Windows) o `./Instalar_Sauron.sh` (Linux). Crea el icono y arranca.
- Preparar el PC una vez: `sudo ./preparar_pc.sh` (Linux: buzón Samba y cortafuegos) o, como administrador,
  `Preparar_PC_Windows.bat` (Windows: cortafuegos, rutas largas y OpenSSH; sin buzón por ahora).
- Arrancar: icono «Sauron», `Sauron.bat` o `./Sauron.sh`.
- Versiones nuevas: al arrancar avisa si hay una; se instala desde el panel, en Ayuda > Actualizar.
- Manual: [MANUAL_USUARIO.md](MANUAL_USUARIO.md). Cambios: [CAMBIOS.md](CAMBIOS.md).
- Prueba de seguridad de cada versión: `python3 pruebas/prueba_seguridad.py`.

Licencia CC BY-NC-SA 4.0 (ver LICENCIA.txt).
