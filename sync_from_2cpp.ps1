param(
    [switch]$Apply,
    [string]$DumpOut,
    [string]$Map
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$dump = if ($DumpOut) { $DumpOut } else { Join-Path $root "2cpp\out" }
$map = if ($Map) { $Map } else { Join-Path $root "offset-map.json" }

if (-not (Test-Path (Join-Path $dump "dump.cs"))) {
    throw "dump.cs introuvable dans $dump"
}

$tmp = Join-Path $env:TEMP ("offsets-from-2cpp-{0}.h" -f [guid]::NewGuid().ToString("N"))
$py = Join-Path $root "sync_from_2cpp.py"

& python $py --root $root --dump $dump --map $map --emit $tmp
if ($LASTEXITCODE -ne 0) {
    Remove-Item $tmp -ErrorAction SilentlyContinue
    exit $LASTEXITCODE
}

if (-not $Apply) {
    Remove-Item $tmp -ErrorAction SilentlyContinue
    Write-Host ""
    Write-Host "[dry-run] rien n'a ete ecrit. Relance avec -Apply pour regenerer Offsets.h / offsets.hpp / offsets.json / api/offsets.json."
    exit 0
}

$when = (Get-Item (Join-Path $dump "dump.cs")).LastWriteTime.ToString("yyyy-MM-dd HH:mm")
& (Join-Path $root "sync.ps1") -Source $tmp -DumpedAt $when -NoDumpSync
$rc = $LASTEXITCODE
Remove-Item $tmp -ErrorAction SilentlyContinue
if ($rc -ne 0) { exit $rc }
Write-Host "termine."
