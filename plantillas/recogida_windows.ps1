# --- Sauron: recogida de evidencias en Windows (se ejecuta por SSH como administrador)
# Escribe en la salida un ZIP en base64 con los ficheros y la salida de las ordenes. Solo lee: no cambia nada.
# Las variables $FICHEROS, $CAMBIADOS, $EXCLUIR, $ORDENES (nombre -> orden), $DESDE_EPOCH y $MAX_KB las pone
# Sauron delante de este texto.
$ErrorActionPreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.IO.Compression
$desde = [DateTimeOffset]::FromUnixTimeSeconds($DESDE_EPOCH).LocalDateTime
$SAURON_DESDE = $desde
$maxBytes = [int64]$MAX_KB * 1024
$memoria = New-Object IO.MemoryStream
$zip = New-Object IO.Compression.ZipArchive($memoria, [IO.Compression.ZipArchiveMode]::Create, $true)

function Entrada($nombre, [byte[]]$bytes, $fecha) {
    $e = $zip.CreateEntry($nombre, [IO.Compression.CompressionLevel]::Optimal)
    if ($fecha) { $e.LastWriteTime = $fecha }
    $s = $e.Open(); $s.Write($bytes, 0, $bytes.Length); $s.Close()
}
function Texto($nombre, $texto) { Entrada $nombre ([Text.Encoding]::UTF8.GetBytes([string]$texto)) (Get-Date) }
function Fichero($f) {
    # Ruta C:\x\y -> C/x/y. Se abre compartido: los historiales y las grabaciones pueden estar abiertos
    $nombre = $f.FullName.Replace(':', '').Replace('\', '/')
    try {
        $fs = [IO.File]::Open($f.FullName, 'Open', 'Read', 'ReadWrite,Delete')
        $bytes = New-Object byte[] $fs.Length
        $leidos = 0
        while ($leidos -lt $bytes.Length) {
            $n = $fs.Read($bytes, $leidos, $bytes.Length - $leidos)
            if ($n -le 0) { break }
            $leidos += $n
        }
        $fs.Close()
        Entrada $nombre $bytes $f.LastWriteTime
    } catch { }
}

$info = @(
    "fecha=$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
    "hostname=$env:COMPUTERNAME"
    "arranque=$((Get-CimInstance Win32_OperatingSystem).LastBootUpTime)"
    "sistema=$((Get-CimInstance Win32_OperatingSystem).Caption)"
    "ip=$((Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -ne '127.0.0.1' } | ForEach-Object { "$($_.InterfaceAlias) $($_.IPAddress)" }) -join ';')"
) -join "`n"
Texto '_sauron/info.txt' $info

# Las ordenes, una tras otra en este mismo proceso (otro proceso u otro espacio de ejecucion dejaria otra
# transcripcion de PowerShell). Si una se cuelga, la recogida entera se corta a los tiempo_maximo_recogida s.
foreach ($o in $ORDENES) {
    $salida = try { & ([scriptblock]::Create($o[1])) 2>&1 | Out-String -Width 250 } catch { "$_" }
    $s = [string]$salida
    if ($s.Length -gt 2000000) { $s = $s.Substring(0, 2000000) }
    Texto "_sauron/ordenes/$($o[0]).txt" ("PS> $($o[1])`n" + $s)
}

$vistos = @{}
$omitidos = New-Object Collections.Generic.List[string]
function Considera($f, $filtrar) {
    if ($vistos.ContainsKey($f.FullName)) { return }
    $vistos[$f.FullName] = 1
    $r = $f.FullName.Replace('\', '/')
    if ($filtrar -and $EXCLUIR -and $r -match $EXCLUIR) { return }
    if ($f.Length -gt $maxBytes) { $omitidos.Add("$($f.LastWriteTime.ToString('yyyy-MM-dd HH:mm'))  $($f.Length)  $($f.FullName)"); return }
    Fichero $f
}
foreach ($p in $FICHEROS) {
    foreach ($i in (Get-Item -Path $p -Force)) {
        if ($i.PSIsContainer) { Get-ChildItem -LiteralPath $i.FullName -Recurse -File -Force | ForEach-Object { Considera $_ $false } }
        else { Considera $i $false }
    }
}
# Recorrido de las carpetas sin entrar en las excluidas (AppData\Local tiene decenas de miles de ficheros)
function Recorre([IO.DirectoryInfo]$dir) {
    try { $hijos = $dir.GetFileSystemInfos() } catch { return }
    foreach ($x in $hijos) {
        if ($x -is [IO.DirectoryInfo]) {
            if ($x.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }  # uniones como "Datos de programa"
            if ($EXCLUIR -and ($x.FullName.Replace('\', '/') + '/') -match $EXCLUIR) { continue }
            Recorre $x
        } elseif ($x.LastWriteTime -ge $desde -or $x.CreationTime -ge $desde) {
            Considera $x $true
        }
    }
}
foreach ($d in $CAMBIADOS) {
    if (Test-Path -LiteralPath $d) { Recorre (Get-Item -LiteralPath $d -Force) }
}
Texto '_sauron/omitidos.txt' ($omitidos -join "`n")
$zip.Dispose()
[Console]::Out.Write([Convert]::ToBase64String($memoria.ToArray()))
