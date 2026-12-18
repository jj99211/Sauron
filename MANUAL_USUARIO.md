# Sauron — manual de usuario

Manual de la versión 1.41.

Sauron recoge las evidencias de un examen práctico desde el PC del profesor, sin que el alumnado suba ZIP:
- las máquinas virtuales se dan de alta una vez;
- el profesor las recoge por SSH cada pocos minutos;
- queda guardada la hora de cada cambio.

Además ofrece un buzón Samba para entregar ficheros (solo con Sauron en Linux).

Sauron funciona en dos modos de red:
- **red del instituto**: las VM, en adaptador puente, reciben IP del router del centro;
- **red aislada** (solo con Sauron en Linux): desconectas del switch del aula el cable de subida y tu PC da IP
  al aula y decide si el alumnado sale a internet (véase «Red aislada del aula», más abajo).

Se vigilan VM Linux (Debian/Ubuntu) y Windows (Windows Server o cliente); el ordenador del puesto puede ser
Windows o Linux. Sauron funciona en el PC del profesor con **Linux o Windows**.

## 1. Instalar y preparar el PC (una sola vez)

### Descargar

Descarga `Sauron_vX.YY.zip` de la última versión en <https://github.com/jj99211/Sauron/releases/latest> (el mismo
ZIP vale para Linux y Windows) y descomprímelo en cualquier carpeta, por ejemplo en Descargas.

Hace falta:
- **Python 3.9 o posterior.** En Linux ya viene instalado. En Windows, instálalo desde <https://www.python.org>
  marcando «Add Python to PATH».
- **Cliente OpenSSH** (`ssh` y `ssh-keygen`). En Linux, el paquete `openssh-client`. Windows 10 y 11 lo traen; si
  falta, lo instala `Preparar_PC_Windows.bat`.

### Instalar

- **Windows:** doble clic en `Instalar_Sauron.bat`.
- **Linux:** `./Instalar_Sauron.sh` (o doble clic, si el escritorio lo permite).

El instalador pregunta dónde instalar. Propone la carpeta personal en Windows (`C:\Users\<usuario>\Sauron`, fuera de
OneDrive, para que las evidencias del alumnado no suban a la nube) y `Documentos/Sauron` en Linux. Si ya hay un
Sauron instalado, propone actualizarlo sin tocar sus datos. Copia el programa, crea el icono en el escritorio (y en
el menú) y arranca. Después, la carpeta descomprimida ya no hace falta.

### Preparar el PC

**Linux** (buzón Samba y cortafuegos). En la carpeta de Sauron:

```
sudo ./preparar_pc.sh
```

- Te pide la contraseña del usuario Samba `entregas`. Se guarda en `DATOS/buzon.ini`. El panel la muestra
  (recuadro del buzón y Ayuda) por si se te olvida, y el alumnado la ve en la página de alta mientras el buzón
  esté abierto. Para cambiarla, vuelve a ejecutar el script.
- Configura el recurso `ENTREGAS`.
- Abre en el cortafuegos (ufw) los puertos 445 (Samba) y 8782 (registro), solo para redes privadas.
- Prepara la **red aislada**: instala dnsmasq si falta, el ayudante `/usr/local/lib/sauron/red_aislada` (de
  root) y una regla de sudo para que Sauron lo use sin pedirte la contraseña. La regla vale solo para ese
  programa, que comprueba todo lo que recibe. Tras actualizar Sauron, si el panel lo pide:
  `sudo ./preparar_pc.sh --red` (solo esta parte).
- Para deshacerlo: `sudo ./preparar_pc.sh --quitar`.

**Windows.** Clic derecho en `Preparar_PC_Windows.bat` (carpeta de Sauron) > **Ejecutar como administrador**:

- abre en el Firewall de Windows el puerto 8782 (registro) solo para la red local;
- activa las rutas largas de Windows (las evidencias tienen rutas profundas);
- comprueba el cliente OpenSSH y, si falta, lo instala.

La primera vez que arranques Sauron, si Windows pregunta si Python puede usar la red, pulsa **Permitir**: si se
cancela, Windows bloquea a Python aunque el puerto esté abierto. Para deshacerlo: `Preparar_PC_Windows.bat --quitar`
(también como administrador).

Con Sauron en Windows, **el buzón de entregas todavía no está disponible**: el panel lo indica y no deja abrirlo.
La recogida por SSH funciona igual que en Linux. Los ficheros de las VM con caracteres que Windows no admite
(`: * ? " < > |` o `\`) se guardan con `_` en su lugar; en `cambios.csv` queda la ruta original.

### Arrancar

Icono «Sauron», `Sauron.bat` (Windows) o `./Sauron.sh` (Linux). Si falta el icono: `./Sauron.sh --icono` en Linux,
o vuelve a ejecutar el instalador.

## 2. Antes del examen

1. Arranca Sauron (icono o `./Sauron.sh`).
   - Se abre el panel en el navegador. Solo se puede abrir en este PC.
   - No cierres la ventana de terminal mientras dure el examen.
2. **Nuevo examen**: pon el nombre y elige el perfil de recogida de ese examen (véase el apartado 6). Si el grupo ya se
   dio de alta en otro examen, puedes copiar sus altas.
3. El panel muestra la orden de alta con la IP de tu PC. Si tiene varias IP, elige la de la red del aula.
   - **Vista proyector** (botón junto a «Alta del alumnado»): abre en otra pestaña una página para proyectar, en
     letra grande, con solo la orden de alta, el aviso de red y, con el buzón abierto, la carpeta, el usuario y la
     contraseña de entregas. No muestra alumnos, máquinas ni eventos, y se actualiza sola al abrir o cerrar el
     registro o el buzón. «Pantalla completa» la pone a toda pantalla.
4. El enunciado debe pedir al alumnado, al empezar:
   - poner la tarjeta de red de las VM en **adaptador puente** sobre la tarjeta de red **por cable**: todas las
     máquinas en la misma red que tu PC. En un portátil, nunca sobre la wifi (si no tiene toma de red, con un
     adaptador USB-Ethernet). En NAT no funciona;
   - ejecutar en **cada VM** la orden de alta:
     - Linux: `wget -qO- http://IP-DEL-PROFESOR:8782/alta | sudo bash` (Ubuntu Desktop no trae `curl`; si lo
       tiene, vale `curl -s http://IP-DEL-PROFESOR:8782/alta | sudo bash`);
     - Windows (Windows Server o cliente), en **PowerShell como administrador**:
       `irm http://IP-DEL-PROFESOR:8782/alta.ps1 | iex` (véase «Máquinas virtuales Windows», más abajo);
   - **cerrar la terminal (o PowerShell) y abrir otra**: desde ese momento las terminales quedan grabadas;
   - no dejar sus propios servicios DHCP en la interfaz puente, para no chocar con el router del centro.

   El alta pide el puesto, el primer apellido, el nombre y si la VM es el servidor (`srv`) o el cliente (`cli`).
   - Si la VM no está en la misma red que tu PC (para llegar a él pasa por un router: NAT o wifi), el script lo
     avisa antes de preguntar nada y no sigue, salvo que el alumno responda «s» (solo si tu PC está en otra subred
     del centro).
   - Sauron rechaza el alta si la IP que dice tener la VM no es la IP desde la que llega (está detrás de un NAT) o
     si ya la tiene otra máquina encendida (un clon). El alumno ve el motivo y qué hacer.
   - Nada más darse de alta, cada máquina se recoge una vez: si falla, lo ves al momento en el panel.

### Máquinas virtuales Windows

En un mismo examen puede haber VM Linux y Windows (por ejemplo, un servidor Windows Server y un cliente Linux).
El alta de Windows, en PowerShell como administrador:
- Activa el servidor **OpenSSH**. Si la VM no lo trae (Windows Server 2016, o sin Windows Update), lo descarga
  de tu PC y, si no lo tienes, de internet (GitHub). Para aulas sin internet: **Ayuda > Ayuda y configuración >
  Descargar OpenSSH para Windows**, antes del examen.
- **No crea usuarios** (en un controlador de dominio sería un usuario más en el AD del examen): pone tu clave
  para la cuenta de administrador con la que se hace el alta. Si el alumno cambia su contraseña, no afecta.
- Abre el puerto 22 en el Firewall de Windows y deja una tarea programada que avisa cada minuto.
- Graba las **sesiones de PowerShell** (transcripción por directiva) en `C:\ProgramData\Sauron\transcripciones`.
  Las ventanas de `cmd.exe` no se graban. Cada recogida de Sauron deja también ahí su propia transcripción.

La recogida trae las transcripciones, los historiales de PSReadLine, lo cambiado desde el inicio en `C:\Users`
(sin AppData\Local), `C:\inetpub`, `C:\Windows\System32\dns`, `drivers\etc` y SYSVOL, y la salida de las
órdenes: red, servicios, roles, usuarios, procesos, recursos compartidos, eventos y, si están instalados, Active
Directory, GPO, DNS, DHCP e IIS. Las rutas se guardan como `actual/C/Users/...`.
   Si la VM ya tiene un usuario `user`, se reutiliza: se le añaden la clave del profesor y sudo sin contraseña.
5. Para entregar ficheros desde el ordenador del puesto, el alumno lo registra en `http://IP-DEL-PROFESOR:8782`.

En **Puestos y máquinas** se ven las altas agrupadas por puesto. Pulsa el nombre de un alumno para corregirlo:
sus evidencias se mueven a la carpeta nueva. Si el alumno de un puesto no coincide con el de una máquina,
aparece la etiqueta «dice …».

### Red aislada del aula

Para exámenes sin la red del centro (por ejemplo, para que no haya internet, o en un examen de DHCP). Tu PC
da IP (DHCP) a las VM y a los PC del aula por su tarjeta de cable, y tú decides si salen a internet. Tu PC
sigue saliendo a internet por la wifi (o el móvil) o por una segunda tarjeta de cable (USB-Ethernet). No hay
que activar a mano ningún perfil de red: Sauron pone la IP en la tarjeta de cable sin tocar tu salida a internet
y, al parar, la deja como estaba.

1. Conecta tu tarjeta de cable al switch del aula y **desconecta del switch el cable de subida** (el que va a
   la red del centro).
2. En el panel del examen, **Red aislada del aula**: elige la tarjeta de cable y la red (por defecto
   `10.99.0.0/16`; que no choque con las de las prácticas), marca la casilla del cable y pulsa
   **Arrancar el DHCP**.
   - No arranca si la tarjeta ya tiene IP o si responde otro servidor DHCP: sería la red del centro.
3. Las VM (en adaptador puente) y los PC del aula reciben IP. La orden de alta pasa a usar la IP de tu PC en
   esa red (`10.99.0.1`). Cada VM dada de alta conserva su IP aunque se reinicie: deja de haber cambios de IP.
4. **Internet para el alumnado**: **No**, **Solo los dominios permitidos** (por defecto `educa.madrid.org`,
   con sus subdominios: el aula virtual; añade otros separados por comas) o **Sí**. Los equipos pueden tardar
   hasta un minuto en notar el cambio.
5. La tabla muestra qué equipos han pedido IP y si están dados de alta en el examen.

Sauron comprueba cada 30 s si hay otro servidor DHCP en la red del aula:
- si es la VM de un alumno dada de alta (se le ha quedado su DHCP en la interfaz puente), avisa de quién es;
- si es desconocido (por ejemplo, alguien ha conectado el cable de subida), **para tu DHCP** y muestra una
  alarma, para no dar IP en la red del centro.

Al terminar, pulsa **Parar el DHCP** y vuelve a conectar el cable de subida. Al cerrar Sauron, la red aislada se
para sola.

**Probarla sin aula** (en casa, sin switch ni cable): `sudo ./pruebas/aula_simulada.sh crear` crea un puente
virtual `aula0` que hace de tarjeta de cable conectada al switch del aula. Pon las VM de prueba en
**Adaptador puente** sobre `aula0` (si no aparece, cierra y vuelve a abrir VirtualBox) y, en Sauron, elige
`aula0` y arranca el DHCP. Para quitarlo: **Parar el DHCP** y `sudo ./pruebas/aula_simulada.sh quitar`. No toca
ninguna tarjeta real y desaparece al reiniciar.

## 3. Durante el examen

- **Recogida periódica**: se activa sola al crear el examen. Elige el intervalo (por defecto, 10 minutos; la
  recogida final al terminar se trae todo lo que falte). «Recoger ahora» lanza una
  recogida en todas las VM; «Recoger», en una sola.
- **Registro**: ciérralo cuando todos se hayan dado de alta. Los avisos de las VM siguen llegando.
- **Buzón**: ábrelo cuando se pueda entregar. El alumnado entra en `\\IP-DEL-PROFESOR\ENTREGAS` (en Linux:
  `smb://IP/ENTREGAS`) con el usuario `entregas`.
  - Cada equipo solo ve su propia carpeta.
  - Los ficheros desaparecen a los pocos segundos, porque pasan a `ENTREGAS/<APELLIDO_NOMBRE>/` con el nombre
    sin tildes ni espacios.
  - Si se entrega otra versión con el mismo nombre, se guardan las dos (`_2`, `_3`…).
- Columnas de la tabla:
  - **En línea**: la VM avisa cada minuto. Si deja de avisar más de 2,5 minutos, está apagada o sin red.
  - **Reinicios**: cuenta los arranques de la VM.
  - **Recogida**: OK o el motivo del fallo.
    - *sin conexión*: la VM está apagada o ha cambiado de red.
    - *clave cambiada*: responde otra máquina en esa IP; compruébalo antes de pulsar «Aceptar clave nueva».
    - *sin acceso* o *sin sudo*: hay que repetir el alta.
- **Eventos** anota altas, cambios de IP, reinicios, fallos, entregas y avisos. Por ejemplo, avisa si un
  historial que solo debería crecer encoge: alguien lo ha recortado. La versión anterior queda guardada.

- **Alumnos que terminan antes**: «Finalizar puesto» (en la fila del puesto) o «Finalizar» (en una máquina) hace
  una última recogida y, si sale bien, la deja **finalizada**: no se recoge más, no cuenta como fallo y la
  recogida final del examen se la salta. Después el alumno ya puede apagar. Si la recogida falla, no se finaliza y
  se avisa; si la VM ya está apagada y su última recogida fue buena, marca «Finalizar sin recogida». «Reanudar» lo
  deshace.
- Una VM marcada **«NAT u otra red»** avisa desde una IP distinta de la suya: no se puede recoger hasta que se
  ponga en adaptador puente.

## 4. Al terminar

**Terminar el examen**:
- cierra el registro y el buzón;
- para la recogida periódica;
- hace una recogida final de todas las VM y dice cuáles han fallado.

«Reanudar» lo vuelve a abrir. «Descargar ZIP» descarga todo el examen, sin los tokens ni las claves.

En **Exámenes**, «Borrar» elimina del todo un examen que no esté abierto: evidencias, entregas y registros, sin
dejar copia. Hay que escribir su nombre para confirmarlo. Guarda los exámenes reales (o su ZIP) hasta que pase el
plazo de reclamaciones.

Cada VM conserva la configuración del alta. Para quitarla: `sudo sauron-baja` en Linux (las grabaciones
siguen en `/var/log/sauron`) y `& "$env:ProgramData\Sauron\sauron-baja.ps1"` en PowerShell como
administrador en Windows (OpenSSH se queda instalado, sin la clave del profesor).

## 5. Dónde queda cada cosa

`DATOS/EXAMENES/<fecha>_<nombre>/`:

- `ALUMNOS/<APELLIDO_NOMBRE>/<papel>_<máquina>/` (apellido y nombre se guardan en mayúsculas, sin tildes, con Ñ -> N y
  espacios y signos -> `_`: «Muñoz-Pérez José Ángel» queda `MUNOZ_PEREZ_JOSE_ANGEL`)
  - `actual/`: los ficheros tal como están ahora en la VM, con la misma ruta.
    - `var/log/sauron/terminales/`: una grabación por terminal (`.log`) con sus tiempos (`.tiempos`). Se ve
      con `scriptreplay --log-timing X.tiempos --log-out X.log`.
    - `home/*/.bash_history`: con la hora de cada orden (líneas `#epoch`).
  - `ordenes/`: la última salida de cada orden del perfil.
  - `versiones/`: cada versión distinta de cada fichero, como `ruta@AAAAMMDD-HHMMSS`.
  - `borrados/`: lo que ha desaparecido de la VM.
  - `cambios.csv`: hora de la recogida, ruta, nuevo, modificado, borrado o encoge, tamaño, hora del fichero y
    sha256.
  - `recogidas.csv`: una línea por recogida.
  - `.nombres.json`: con qué nombre se guarda cada fichero. Si dos de la misma carpeta solo se distinguen por las
    mayúsculas o por la forma de codificar las tildes (`Zona.local` y `zona.local`), el segundo se guarda como
    `zona~2.local`, porque Windows y Dropbox no admiten los dos. Los espacios y puntos finales se guardan como `_`.
    Queda un aviso en los eventos, y `cambios.csv` conserva siempre la ruta original.
  - `omitidos.txt`: ficheros no recogidos por tamaño (más de 20 MB).
- `ENTREGAS/<APELLIDO_NOMBRE>/` y `ENTREGAS/entregas.csv`: hora, IP, MAC, puesto, nombre original y final, y
  sha256.
- `eventos.csv`, `maquinas.json`, `puestos.json`.

Se recogen siempre:
- las grabaciones de las terminales y los historiales de bash;
- todo lo creado o modificado desde que se creó el examen en `/etc`, `/home`, `/root`, `/srv`, `/var/www` y
  `/opt`, salvo contraseñas y claves;
- lo que diga el perfil.

## 6. Perfiles de recogida

Los perfiles están en `DATOS/PERFILES/`. Sauron trae el perfil de ejemplo `basico` y, al arrancar, lo copia si
falta; nunca sobrescribe ni borra los tuyos. Los perfiles de cada examen no van en el programa (se publica en
GitHub y desvelarían el examen): se crean en el panel y se quedan en `DATOS/PERFILES/` de cada PC.

Para un examen nuevo:
1. En **Perfiles de recogida**, abre el perfil más parecido (o `basico`), cambia el nombre (por ejemplo
   `SMR2B_SeR_2EV`) y pulsa **Guardar**: queda una copia con el nombre nuevo.
2. Ajusta la descripción, los ficheros y las órdenes al enunciado, y pruébalo antes del examen.
3. En **Nuevo examen**, elige ese perfil. Cuando el examen esté corregido, puedes borrarlo o guardarlo.

Se editan en **Perfiles de recogida**:

```
[ficheros]          ficheros o carpetas (con comodines) que se recogen siempre
[ficheros srv]      solo en el servidor (y [ficheros cli], solo en el cliente)
[cambiados]         carpetas en las que se recoge lo modificado desde el inicio
[excluir]           expresiones regulares de rutas que no se recogen
[ordenes]           nombre = orden   (como root, 30 s como máximo; $SAURON_DESDE = inicio del examen
                    en la hora local de la VM, $SAURON_DESDE_EPOCH = el mismo instante en segundos)
[ordenes srv]       y [ordenes cli]

[ficheros windows]  lo mismo para las VM Windows: [ficheros windows], [cambiados windows],
[ordenes windows]   [excluir windows] y [ordenes windows] (y con srv o cli detrás). Rutas de Windows;
                    órdenes de PowerShell ($SAURON_DESDE = inicio del examen). Sin [ordenes windows] se usan
                    las de serie (red, servicios, roles, usuarios, AD, GPO, DNS, DHCP, IIS...)
```

## 7. Configuración

`DATOS/configuracion.ini` se lee al arrancar:

| Clave | Por defecto | Qué es |
|---|---|---|
| `puerto_panel` | 8781 | Panel, solo en 127.0.0.1 |
| `puerto_registro` | 8782 | Registro del alumnado. Si lo cambias, vuelve a ejecutar `preparar_pc.sh` (o `Preparar_PC_Windows.bat`) |
| `intervalo_recogida` | 600 | Intervalo por defecto, en segundos |
| `recogidas_simultaneas` | 8 | VM que se recogen a la vez |
| `tamano_maximo_mb` | 20 | Tamaño máximo de un fichero recogido |
| `tiempo_maximo_recogida` | 180 | Segundos antes de cortar una recogida |
| `usuario_ssh` | user | Usuario con el que se entra en las VM |
| `buscar_actualizaciones` | si | Al arrancar, mira en GitHub si hay una versión nueva (`no` para no mirar) |

La clave SSH del profesor está en `DATOS/claves/`. Se crea al arrancar Sauron por primera vez y no sale del PC.

## 8. Seguridad

- El panel solo se ve en este PC: escucha en 127.0.0.1, pide el token de la sesión y rechaza los `Host` y
  `Origin` extraños.
- El registro solo escucha con un examen abierto y sin terminar. Solo sirve la página y el script de alta y
  recibe altas (con el registro abierto) y avisos autenticados con el token de cada VM. Nunca devuelve datos de
  otros alumnos.
- Red aislada: desde el aula solo se llega a tu PC por DHCP, DNS, el puerto de registro y Samba; el resto se
  bloquea. El DHCP no arranca si hay otro en la red y se para si aparece uno desconocido.
- Cada versión pasa `python3 pruebas/prueba_seguridad.py`.
- Las capturas de pantalla no están implementadas. Nunca deben usarse en portátiles propios del alumnado.

## 9. Versiones nuevas y «Acerca de»

- La versión instalada se ve siempre en la barra superior del panel, junto a «Sauron», y en el pie.
- **Ayuda > Acerca de**: versión, autor, licencia, sistema, carpeta del programa y dirección de las versiones.
- **Al arrancar**, Sauron mira en GitHub si hay una versión nueva (sin Internet, no pasa nada). Si la hay, lo dice
  en la ventana de Sauron y en el panel, y el menú Ayuda la marca como «nueva».
- **Ayuda > Actualizar** consulta GitHub en ese momento. Si hay una versión nueva, «Actualizar ahora» la descarga,
  apaga Sauron unos segundos, la instala en la misma carpeta y vuelve a abrir el panel en la misma pestaña.
  - Los datos (`DATOS/`: exámenes, evidencias, perfiles, clave SSH, configuración) no se tocan.
  - Antes se guarda una copia del programa en `DATOS/COPIAS_PROGRAMA/` (las tres últimas), por si hubiera que
    volver atrás.
  - No deja actualizar con un examen en marcha (registro, recogida o buzón abiertos): termínalo o ciérralos antes.
  - Si algo falla, Sauron vuelve a arrancar con la versión que había y lo explica en su ventana. También se puede
    actualizar a mano: descarga el ZIP nuevo y ejecuta su instalador, que actualiza la instalación existente.
- Sauron solo pide a GitHub la página de la última versión y, al actualizar, el ZIP. No envía ningún dato.
