# Sauron - alta de esta maquina Windows en el examen.
# Uso, en PowerShell como administrador:  irm @@SERVIDOR@@/alta.ps1 | iex
# Activa el servidor OpenSSH (lo instala si falta) con la clave del profesor para la cuenta de administrador que
# hace el alta (no crea usuarios), deja un aviso periodico al profesor y graba las sesiones de PowerShell.
& {
$ErrorActionPreference = 'Stop'
$SERVIDOR = '@@SERVIDOR@@'
$CLAVE_PROFESOR = '@@CLAVE@@'
$DIR = Join-Path $env:ProgramData 'Sauron'
$CONF = Join-Path $DIR 'maquina.json'
$SID_ADMINS = 'S-1-5-32-544'
$SID_SYSTEM = 'S-1-5-18'

function Rojo($t) { Write-Host $t -ForegroundColor Red }
function Verde($t) { Write-Host $t -ForegroundColor Green }
function Info($t) { Write-Host "==> $t" -ForegroundColor Cyan }
function Pide($texto, $defecto) {
    $r = ''
    while (-not $r) {
        $p = if ($defecto) { "$texto [$defecto]" } else { $texto }
        $r = (Read-Host $p).Trim()
        if (-not $r) { $r = $defecto }
    }
    return $r
}
function SoloAdmins($ruta) {
    # Solo SYSTEM y Administradores (por SID: los nombres cambian con el idioma de Windows)
    & icacls.exe $ruta /inheritance:r /grant "*${SID_SYSTEM}:(OI)(CI)F" /grant "*${SID_ADMINS}:(OI)(CI)F" | Out-Null
}

$yo = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $yo.IsInRole([Security.Principal.SecurityIdentifier]$SID_ADMINS)) {
    Rojo 'Hay que ejecutarlo en PowerShell como administrador (clic derecho > Ejecutar como administrador).'
    return
}

Write-Host ''
Verde '=== Sauron: alta de esta maquina en el examen ==='
Write-Host ''
Write-Host 'Recuerda: la maquina debe estar en la misma red que el profesor, con la tarjeta'
Write-Host "en 'Adaptador puente' sobre la red por cable (nunca la wifi ni NAT)."
Write-Host ''

# Red: la interfaz por la que se llega al profesor
$hostServidor = ([Uri]$SERVIDOR).Host
$ruta = $null
try { $ruta = Find-NetRoute -RemoteIPAddress $hostServidor -ErrorAction Stop } catch { }
$ip = ($ruta | Where-Object { $_.IPAddress } | Select-Object -First 1).IPAddress
$salto = ($ruta | Where-Object { $_.NextHop } | Select-Object -First 1).NextHop
$indice = ($ruta | Select-Object -First 1).InterfaceIndex
$mac = ''
if ($indice) { $mac = ((Get-NetAdapter -InterfaceIndex $indice -ErrorAction SilentlyContinue).MacAddress -replace '-', ':').ToLower() }
if ($salto -and $salto -ne '0.0.0.0' -and $salto -ne '::') {
    Write-Host ''
    Rojo "ESTA MAQUINA NO ESTA EN LA MISMA RED QUE EL PROFESOR (IP $ip)."
    Rojo 'Esta en NAT o en otra red, y el profesor no podria entrar en ella.'
    Write-Host "  Pon la tarjeta de red de la maquina virtual en 'Adaptador puente' sobre la tarjeta"
    Write-Host '  de red fisica POR CABLE del ordenador (en un portatil, nunca la wifi: usa un'
    Write-Host '  adaptador USB-Ethernet). Despues comprueba la IP con:  ipconfig'
    Write-Host '  y repite la orden de alta.'
    Write-Host ''
    $seguir = Pide 'Seguir de todas formas (solo si el profesor lo dice) s/N' 'n'
    if ($seguir -notmatch '^(s|si)$') { return }
}

$ant = $null
if (Test-Path $CONF) { try { $ant = Get-Content $CONF -Raw | ConvertFrom-Json } catch { } }
$puesto = Pide 'Numero de puesto (el de la mesa)' $ant.PUESTO
$apellido = Pide 'Primer apellido' $ant.APELLIDO
$nombre = Pide 'Nombre' $ant.NOMBRE
$h = $env:COMPUTERNAME
$papelDef = if ($h -match 'cli') { 'cli' } else { 'srv' }
$papel = ''
while ($papel -ne 'srv' -and $papel -ne 'cli') { $papel = Pide 'Es el servidor (srv) o el cliente (cli)' $papelDef }

# Cuenta con la que entrara el profesor: la de este administrador (local o del dominio)
$ident = [Security.Principal.WindowsIdentity]::GetCurrent().Name   # EQUIPO\usuario o DOMINIO\usuario
$dominio, $usuario = $ident.Split('\', 2)
$usuarioSsh = if ($dominio -ieq $env:COMPUTERNAME) { $usuario } else { "$dominio\$usuario" }

# 1. Servidor OpenSSH
$sshd = Get-Service sshd -ErrorAction SilentlyContinue
if (-not $sshd) {
    Info 'Instalando el servidor OpenSSH...'
    try {
        $cap = Get-WindowsCapability -Online -Name 'OpenSSH.Server*' -ErrorAction Stop | Select-Object -First 1
        if ($cap -and $cap.Name) { Add-WindowsCapability -Online -Name $cap.Name -ErrorAction Stop | Out-Null }
    } catch { }
    $sshd = Get-Service sshd -ErrorAction SilentlyContinue
}
if (-not $sshd) {
    # Windows Server 2016 y anteriores, o sin Windows Update: el ZIP oficial de Win32-OpenSSH,
    # primero del PC del profesor y si no de GitHub
    $zip = Join-Path $env:TEMP 'OpenSSH-Win64.zip'
    $origenes = @("$SERVIDOR/openssh.zip",
                  'https://github.com/PowerShell/Win32-OpenSSH/releases/latest/download/OpenSSH-Win64.zip')
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072  # TLS 1.2
    foreach ($o in $origenes) {
        try { Invoke-WebRequest -UseBasicParsing -Uri $o -OutFile $zip -TimeoutSec 120 -ErrorAction Stop; break } catch { }
    }
    if (-not (Test-Path $zip)) {
        Rojo 'No se ha podido descargar OpenSSH (ni del profesor ni de internet). Avisa al profesor.'
        return
    }
    $destino = Join-Path $env:ProgramFiles 'OpenSSH'
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    # Se descomprime dentro de Archivos de programa para que herede sus permisos: si se descomprime en TEMP y se
    # mueve, conserva los permisos privados de TEMP y el proceso sin privilegios de sshd no carga sus DLL
    $tmp = Join-Path $env:ProgramFiles ('OpenSSH.sauron_' + [guid]::NewGuid().ToString('N'))
    [IO.Compression.ZipFile]::ExtractToDirectory($zip, $tmp)
    $interior = Get-ChildItem $tmp -Directory | Select-Object -First 1
    if (Test-Path $destino) { Remove-Item $destino -Recurse -Force }
    Move-Item $interior.FullName $destino
    Remove-Item $tmp, $zip -Recurse -Force -ErrorAction SilentlyContinue
    & icacls.exe $destino /reset /T /Q | Out-Null
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $destino 'install-sshd.ps1') | Out-Null
    $sshd = Get-Service sshd -ErrorAction SilentlyContinue
    if (-not $sshd) { Rojo 'No se ha podido instalar el servidor OpenSSH. Avisa al profesor.'; return }
}
Set-Service sshd -StartupType Automatic
Start-Service sshd -WarningAction SilentlyContinue
if (-not (Get-NetFirewallRule -Name 'Sauron-SSH' -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -Name 'Sauron-SSH' -DisplayName 'Sauron: SSH del profesor' -Direction Inbound `
        -Protocol TCP -LocalPort 22 -Action Allow -Profile Any | Out-Null
}

# 2. Clave del profesor para los administradores y para esta cuenta
$sshDir = Join-Path $env:ProgramData 'ssh'
New-Item -ItemType Directory -Force $sshDir | Out-Null
$ak = Join-Path $sshDir 'administrators_authorized_keys'
if (-not (Test-Path $ak) -or -not (Select-String -Path $ak -SimpleMatch $CLAVE_PROFESOR -Quiet)) {
    Add-Content -Path $ak -Value $CLAVE_PROFESOR -Encoding Ascii
}
& icacls.exe $ak /inheritance:r /grant "*${SID_SYSTEM}:F" /grant "*${SID_ADMINS}:F" | Out-Null
$userSsh = Join-Path $env:USERPROFILE '.ssh'
New-Item -ItemType Directory -Force $userSsh | Out-Null
$uak = Join-Path $userSsh 'authorized_keys'
if (-not (Test-Path $uak) -or -not (Select-String -Path $uak -SimpleMatch $CLAVE_PROFESOR -Quiet)) {
    Add-Content -Path $uak -Value $CLAVE_PROFESOR -Encoding Ascii
}

# 3. Registro en el examen
Info 'Registrando la maquina en el examen...'
$claves = (Get-ChildItem $sshDir -Filter 'ssh_host_*_key.pub' -ErrorAction SilentlyContinue | ForEach-Object { Get-Content $_.FullName }) -join "`n"
$so = Get-CimInstance Win32_OperatingSystem
$boot = ([string](Get-WmiObject Win32_OperatingSystem).LastBootUpTime).Substring(0, 14)  # como lo envia el aviso
$datos = @{ id = "$($ant.ID)"; puesto = $puesto; apellido = $apellido; nombre = $nombre; papel = $papel;
            hostname = $h; mac = $mac; ip = "$ip"; sistema = $so.Caption; boot_id = $boot; puerto_ssh = '22';
            claves_host = $claves; so = 'windows'; usuario_ssh = $usuarioSsh }
try {
    $resp = Invoke-WebRequest -UseBasicParsing -Uri "$SERVIDOR/api/alta" -Method Post -Body $datos -TimeoutSec 15 -ErrorAction Stop
    $texto = $resp.Content
} catch {
    $texto = ''
    if ($_.Exception.Response) {
        $lector = New-Object IO.StreamReader($_.Exception.Response.GetResponseStream())
        $texto = $lector.ReadToEnd()
    }
}
$nuevoId = ([regex]::Match($texto, '(?m)^id=(\S+)')).Groups[1].Value
$token = ([regex]::Match($texto, '(?m)^token=(\S+)')).Groups[1].Value
if (-not $nuevoId -or -not $token) {
    Rojo ('El profesor no ha aceptado el alta: ' + ([regex]::Match($texto, '(?m)^error=(.*)$')).Groups[1].Value)
    Rojo '(Si el registro esta cerrado, pide al profesor que lo abra y repite la orden.)'
    return
}
New-Item -ItemType Directory -Force $DIR | Out-Null
SoloAdmins $DIR
@{ SERVIDOR = $SERVIDOR; ID = $nuevoId; TOKEN = $token; PUESTO = $puesto; APELLIDO = $apellido; NOMBRE = $nombre } |
    ConvertTo-Json | Set-Content -Path $CONF -Encoding Ascii

# 4. Aviso periodico (cada minuto y al arrancar): IP y reinicios. Tarea programada como SYSTEM.
# En JScript y no en PowerShell: cada sesion de PowerShell deja una transcripcion, y esta no es del alumno.
$aviso = @'
// Sauron: avisa al profesor de que esta maquina sigue encendida, con su IP y su arranque.
try {
    var fso = new ActiveXObject("Scripting.FileSystemObject");
    var sh = new ActiveXObject("WScript.Shell");
    var dir = sh.ExpandEnvironmentStrings("%ProgramData%") + "\\Sauron\\";
    var conf = {}, f = fso.OpenTextFile(dir + "maquina.conf", 1);
    while (!f.AtEndOfStream) { var l = f.ReadLine(), k = l.indexOf("="); if (k > 0) conf[l.substr(0, k)] = l.substr(k + 1); }
    f.Close();
    var srv = conf.SERVIDOR.replace(/^https?:\/\//, "").replace(/[:\/].*$/, "");
    function num(ip) { var p = ip.split("."); return ((+p[0] << 24) >>> 0) + (+p[1] << 16) + (+p[2] << 8) + (+p[3]); }
    var wmi = GetObject("winmgmts:\\\\.\\root\\cimv2");
    // IP de la tarjeta que esta en la red del profesor; si ninguna, la de la puerta de enlace
    var ip = "", conGw = "";
    var e = new Enumerator(wmi.ExecQuery("SELECT IPAddress, IPSubnet, DefaultIPGateway FROM Win32_NetworkAdapterConfiguration WHERE IPEnabled = TRUE"));
    for (; !e.atEnd(); e.moveNext()) {
        var a = e.item();
        var ips = a.IPAddress != null ? new VBArray(a.IPAddress).toArray() : [];
        var masks = a.IPSubnet != null ? new VBArray(a.IPSubnet).toArray() : [];
        for (var i = 0; i < ips.length; i++) {
            if (ips[i].indexOf(".") < 0) continue;
            var m = num(masks[i] || "255.255.255.255");
            if (!ip && ((num(ips[i]) & m) >>> 0) == ((num(srv) & m) >>> 0)) ip = ips[i];
            if (!conGw && a.DefaultIPGateway) conGw = ips[i];
        }
    }
    if (!ip) ip = conGw;
    var so = new Enumerator(wmi.ExecQuery("SELECT LastBootUpTime FROM Win32_OperatingSystem")).item();
    var boot = String(so.LastBootUpTime).substr(0, 14);
    var cuerpo = "id=" + encodeURIComponent(conf.ID) + "&token=" + encodeURIComponent(conf.TOKEN) +
                 "&ip=" + encodeURIComponent(ip) + "&boot_id=" + encodeURIComponent(boot);
    var x = new ActiveXObject("MSXML2.ServerXMLHTTP.6.0");
    x.setTimeouts(5000, 5000, 10000, 10000);
    x.open("POST", conf.SERVIDOR + "/api/aviso", false);
    x.setRequestHeader("Content-Type", "application/x-www-form-urlencoded");
    x.send(cuerpo);
} catch (err) { }
'@
Set-Content -Path (Join-Path $DIR 'aviso.js') -Value $aviso -Encoding Ascii
# Configuracion para el aviso en texto simple (JScript no lee JSON)
"SERVIDOR=$SERVIDOR`r`nID=$nuevoId`r`nTOKEN=$token" | Set-Content -Path (Join-Path $DIR 'maquina.conf') -Encoding Ascii
Remove-Item (Join-Path $DIR 'aviso.ps1') -ErrorAction SilentlyContinue
$accion = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\wscript.exe" -Argument "//B //Nologo //E:jscript `"$DIR\aviso.js`""
$cadaMinuto = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 1) `
    -RepetitionDuration (New-TimeSpan -Days 365)
$alArrancar = New-ScheduledTaskTrigger -AtStartup
$ajustes = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'Sauron-aviso' -Action $accion -Trigger @($cadaMinuto, $alArrancar) `
    -Settings $ajustes -User 'SYSTEM' -RunLevel Highest -Force | Out-Null

# 5. Grabacion de las sesiones de PowerShell (transcripcion por directiva)
$trans = Join-Path $DIR 'transcripciones'
New-Item -ItemType Directory -Force $trans | Out-Null
# Los usuarios crean carpetas y ficheros, pero no ven ni tocan los de otros. Con (CI): la carpeta de cada dia
# la crea la primera sesion, quiza de un administrador, y los demas usuarios tienen que poder escribir en ella.
& icacls.exe $trans /inheritance:r /grant "*${SID_SYSTEM}:(OI)(CI)F" /grant "*${SID_ADMINS}:(OI)(CI)F" `
    /grant '*S-1-5-32-545:(CI)(AD,WD,X,RA)' /grant '*S-1-3-0:(OI)(CI)(IO)M' | Out-Null
$pol = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\PowerShell\Transcription'
New-Item -Path $pol -Force | Out-Null
Set-ItemProperty -Path $pol -Name EnableTranscripting -Value 1 -Type DWord
Set-ItemProperty -Path $pol -Name EnableInvocationHeader -Value 1 -Type DWord
Set-ItemProperty -Path $pol -Name OutputDirectory -Value $trans -Type String

# 6. Baja: para quitarlo todo despues del examen
$baja = @'
# Sauron: quita el aviso, la grabacion y el acceso del profesor (las grabaciones se conservan).
# Uso, en PowerShell como administrador:  & "$env:ProgramData\Sauron\sauron-baja.ps1"
Unregister-ScheduledTask -TaskName 'Sauron-aviso' -Confirm:$false -ErrorAction SilentlyContinue
Remove-Item 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\PowerShell\Transcription' -Recurse -ErrorAction SilentlyContinue
foreach ($f in @((Join-Path $env:ProgramData 'ssh\administrators_authorized_keys'), (Join-Path $env:USERPROFILE '.ssh\authorized_keys'))) {
    # Con WriteAllLines: si no queda ninguna linea, Set-Content no reescribiria el fichero
    if (Test-Path $f) { [IO.File]::WriteAllLines($f, [string[]]@(Get-Content $f | Where-Object { $_ -notmatch 'sauron-profesor' })) }
}
Remove-NetFirewallRule -Name 'Sauron-SSH' -ErrorAction SilentlyContinue
Remove-Item (Join-Path $env:ProgramData 'Sauron\maquina.json'), (Join-Path $env:ProgramData 'Sauron\maquina.conf'), (Join-Path $env:ProgramData 'Sauron\aviso.js') -ErrorAction SilentlyContinue
Write-Host 'Sauron quitado de esta maquina (las grabaciones siguen en ProgramData\Sauron\transcripciones).'
'@
Set-Content -Path (Join-Path $DIR 'sauron-baja.ps1') -Value $baja -Encoding Ascii

& "$env:SystemRoot\System32\cscript.exe" //B //Nologo //E:jscript (Join-Path $DIR 'aviso.js')
Write-Host ''
Verde '=== ALTA COMPLETADA ==='
Write-Host "  Puesto: $puesto   Alumno: $apellido $nombre   Maquina: $h ($papel)   IP: $ip"
Write-Host ''
Verde 'IMPORTANTE: cierra esta ventana de PowerShell y abre otra. Desde ahora las sesiones de PowerShell quedan grabadas.'
Write-Host ''
}
