# Cambios de Sauron

## 1.41 (18/12/2026)

- **Nombres que chocan**: si dos ficheros o carpetas de una VM solo se distinguen por las mayúsculas o por la forma de
  codificar las tildes, el segundo se guarda con un sufijo (`zona~2.local`). Antes daban conflictos en Dropbox y, con
  Sauron en Windows, uno podía sobrescribir al otro.
  - En Linux, los espacios y puntos finales, que Dropbox no admite, se guardan como `_`.
  - Queda un aviso en los eventos; `cambios.csv` conserva la ruta original y `.nombres.json`, el nombre asignado.
  - Los exámenes empezados con una versión anterior se adaptan en la siguiente recogida.
  - Prueba nueva: `pruebas/prueba_nombres.py`.
- **Red aislada**: error claro si un dominio permitido no es válido; la lista solo se guarda si se aplica.
- `pruebas/aula_simulada.sh`: prueba la red aislada en un solo PC, sin switch.

## 1.40 (18/12/2026)

- **Red aislada del aula** (Sauron en Linux): con el cable de subida del switch desconectado, el PC del profesor
  da IP (DHCP) al aula por su tarjeta de cable y decide si el alumnado sale a internet: no, solo los dominios
  permitidos (por defecto el aula virtual de EducaMadrid) o sí.
  - No arranca si la tarjeta ya tiene IP o si responde otro servidor DHCP. Mientras está en marcha comprueba la
    red cada 30 s: si aparece un DHCP desconocido, se para; si es el de una VM dada de alta, avisa de quién es.
  - Cada VM dada de alta conserva su IP. La tabla muestra qué equipos han pedido IP y si tienen alta.
  - Desde el aula solo se llega al PC del profesor por DHCP, DNS, el registro y Samba.
  - Sin perfiles de red a mano: Sauron pone la IP en la tarjeta de cable sin tocar la salida a internet del
    profesor y al parar la deja como estaba. Al cerrar Sauron, la red se para.
  - `sudo ./preparar_pc.sh` (o `--red`) instala el ayudante con permisos de root y su regla de sudo.

## 1.30 (18/12/2026)

- **Máquinas virtuales Windows** (Windows Server o cliente), solas o mezcladas con Linux en el mismo examen:
  - Alta en PowerShell como administrador: `irm http://IP:8782/alta.ps1 | iex`. Mismas preguntas y comprobaciones
    de red que en Linux.
  - Activa OpenSSH; si falta (Windows Server 2016, o sin Windows Update), lo instala desde el PC del profesor o,
    si no lo tiene, desde GitHub. **Ayuda > Descargar OpenSSH para Windows** lo deja en el PC del profesor para
    las aulas sin internet.
  - No crea usuarios: la clave del profesor va a la cuenta de administrador que hace el alta.
  - Graba las sesiones de PowerShell (transcripción) y avisa cada minuto (tarea programada, sin PowerShell para
    no llenar las transcripciones).
  - Recogida por SSH con PowerShell: transcripciones, historiales de PSReadLine, ficheros cambiados y órdenes de
    serie (red, servicios, roles, usuarios, procesos, recursos compartidos, eventos, Active Directory, GPO, DNS,
    DHCP, IIS). Secciones `[... windows]` en los perfiles.
  - Baja: `sauron-baja.ps1`.
  - Probado con Windows Server 2016 y Windows 10 (en español), con y sin internet, con administradores y
    usuarios normales.

## 1.20 (18/12/2026)

- **Vista proyector**: botón en «Alta del alumnado». Página para proyectar al alumnado, en letra grande, con solo
  la orden de alta, el aviso de red y los datos del buzón (carpeta, usuario y contraseña, solo con el buzón
  abierto). Sin alumnos, máquinas ni eventos; se actualiza sola. Solo se abre en el PC del profesor.
- **Finalizar un puesto o una máquina** sin esperar a que termine el examen: última recogida y, si sale bien, la
  máquina queda «finalizada» (no se recoge más, no cuenta como fallo y la recogida final se la salta). Si la
  recogida falla, no se finaliza y se avisa. Opción de finalizar sin recogida y «Reanudar» para deshacerlo.
- La **recogida periódica se activa al crear el examen**, y cada máquina se recoge en cuanto se da de alta (así
  se ve al momento si el profesor no puede entrar en ella).
- **Comprobaciones de red en el alta**:
  - El script de alta avisa, antes de preguntar nada, si la VM no está en la misma red que el profesor (NAT o
    wifi) y no sigue salvo que se le diga.
  - Sauron rechaza el alta si la VM está detrás de un NAT (dice una IP y llega desde otra) o si su IP ya la usa
    otra máquina encendida, con el motivo y qué hacer.
  - Una VM ya dada de alta que avisa desde otra IP sale marcada «NAT u otra red» y se anota en Eventos.
- Aviso de red (adaptador puente sobre la tarjeta por cable, nunca la wifi ni NAT) en el panel, en la página de
  alta, en la vista proyector y en el script de alta.

## 1.10 (18/12/2026)

- **Sauron funciona también en Windows** (el PC del profesor). El mismo ZIP sirve para Linux y Windows:
  - `Instalar_Sauron.bat` / `Instalar_Sauron.sh`: instalador que pregunta la carpeta (en Windows, la personal, fuera
    de OneDrive), copia el programa sin tocar los datos de una instalación anterior, crea el icono en el escritorio
    y en el menú y arranca. `Sauron.bat` arranca Sauron en Windows.
  - `Preparar_PC_Windows.bat` (como administrador): abre el puerto de registro en el Firewall de Windows solo para la
    red local, activa las rutas largas y comprueba (o instala) el cliente OpenSSH.
  - IP y MAC de las máquinas, clave SSH protegida, «Abrir carpeta» y ficheros de las VM con caracteres que Windows
    no admite, adaptados a Windows.
  - Con Sauron en Windows, el buzón de entregas (Samba) todavía no está disponible: el panel lo indica.
- **Actualizaciones desde GitHub**: al arrancar, Sauron mira si hay una versión nueva y lo avisa en su ventana y
  en el panel. **Ayuda > Actualizar** la descarga, la instala en la misma carpeta (con copia del programa anterior
  en `DATOS/COPIAS_PROGRAMA/`) y vuelve a arrancar en la misma pestaña. No deja actualizar con un examen en marcha.
  Se desactiva con `buscar_actualizaciones = no` en `configuracion.ini`.
- La **versión** se ve destacada en la barra superior del panel. Menú **Ayuda** con «Ayuda y configuración»,
  «Acerca de» y «Actualizar».
- Icono nuevo para el escritorio (`web/sauron.png` y `web/sauron.ico`).
- Los perfiles de los exámenes de la 1EV ya no van en el programa (se publica en GitHub): solo `basico`. Los que
  hay en `DATOS/PERFILES` de cada PC no se tocan.
- Recogida: rutas con espacios bien pasadas a `ssh`.

## 1.03 (15/12/2026)

- Botón **Borrar** en la lista de **Exámenes**, junto a «Descargar ZIP». Borra un examen que no esté abierto, con
  sus evidencias y entregas y sin dejar copia. Hay que escribir el nombre del examen para confirmarlo.
- **Apellido y nombre del alumnado normalizados** al guardarlos (alta en la VM, registro del ordenador y edición en
  el panel): mayúsculas, sin tildes, Ñ -> N, y espacios, guiones y otros signos -> `_`. Ejemplo: «Muñoz-Pérez» y
  «José Ángel» quedan `MUNOZ_PEREZ` y `JOSE_ANGEL`, en la carpeta `MUNOZ_PEREZ_JOSE_ANGEL`.
- Intervalo de recogida por defecto: 10 minutos (antes, 2). En una instalación que ya existe, se cambia en
  `DATOS/configuracion.ini` (`intervalo_recogida = 600`).

## 1.02 (15/12/2026)

- **Arreglado:** si una máquina virtual se registraba primero como «ordenador del puesto» desde su navegador y
  después con la orden `wget`, el alta fallaba con «Error del servidor». La máquina aparecía en el panel, pero sin
  token, así que no enviaba avisos. Ahora queda como máquina virtual, con su token, y se anota un aviso. Repetir la
  orden de alta la arregla.
- La página de alta no deja registrar como ordenador del puesto una máquina virtual (VirtualBox, QEMU/KVM,
  VMware, Hyper-V, Parallels, Xen) ni una máquina ya dada de alta como VM, y avisa de que se hace desde el
  navegador del propio ordenador.

## 1.01 (15/12/2026)

- Perfiles de los exámenes de la 1EV revisados (desde la 1.10 ya no van en el programa).
- Manual: de dónde salen los perfiles y cómo preparar el de un examen nuevo.

## 1.00 (15/12/2026)

- **Hora de inicio del examen en la zona horaria de cada VM.** Las órdenes de los perfiles que leen registros
  (`journalctl --since "$SAURON_DESDE"`: DHCP, DNS, SSH) recibían la hora del PC del profesor como texto. En
  una VM con otra zona horaria (por ejemplo, UTC) salían vacías o les faltaba la primera parte. Ahora la VM la
  calcula a partir del instante exacto. Nueva variable `$SAURON_DESDE_EPOCH`.
- Perfiles de las recuperaciones de la 1EV, probados en VM (desde la 1.10 ya no van en el programa).
- La orden de alta que muestran el panel y la página del alumnado es ahora la de `wget`, porque Ubuntu
  Desktop no trae `curl`. La de `curl` sigue valiendo. Probados el alta con `wget` en una VM sin `curl` y la
  copia de las altas de otro examen.

## 0.10 (15/12/2026) — primera versión utilizable

Modo «red del instituto» (las VM reciben IP del router del centro), solo VM Linux.

- **Panel** en `http://127.0.0.1:8781`, solo en el PC del profesor: token de sesión al abrirlo desde el
  lanzador, comprobación de `Host` y `Origin`. Estética de EuroCHACEL.
- **Exámenes**: cada uno con su carpeta en `DATOS/EXAMENES/`, su perfil de recogida y sus altas (se pueden
  copiar de otro examen). Terminar hace una recogida final; se puede reanudar. Descarga en ZIP.
- **Registro del alumnado** en el puerto 8782, solo con un examen abierto: página con las instrucciones,
  script de alta (`curl -s http://IP:8782/alta | sudo bash`) y registro del ordenador del puesto.
- **Alta de las VM Linux**: usuario `user` (se reutiliza si existe) con la clave del profesor y sudo sin
  contraseña, servidor SSH, aviso cada minuto y al arrancar (IP y reinicios), grabación de cada terminal con
  `script` (con tiempos) e historial al momento con hora. `sudo sauron-baja` lo quita.
- **Recogida por SSH** periódica (1–10 min), a petición o final: copia actual, cada versión de cada fichero con
  su hora, ficheros borrados, `cambios.csv` y `recogidas.csv`. Aviso si un historial o una grabación encoge.
  Detecta la clave SSH cambiada (otra máquina con la misma IP), sin conexión o sin sudo.
- **Perfiles de recogida** editables en el panel: `basico` y `SRI_DNS_DHCP` (adaptado de recoge_examen.sh).
- **Buzón Samba** `ENTREGAS` (`preparar_pc.sh`): cada equipo ve solo su carpeta, solo se entra con el buzón
  abierto, los ficheros se mueven a `ENTREGAS/<APELLIDO_NOMBRE>/` con el nombre normalizado y sin pisar.
  El usuario y la contraseña del buzón se ven en el panel (en el recuadro del buzón y en Ayuda).
- Prueba automática `pruebas/prueba_seguridad.py`: el panel no responde desde las IP de la red, sin sesión no
  se ve nada, el registro no da datos de otros. Probado además con dos VM Debian 13 (qemu).
