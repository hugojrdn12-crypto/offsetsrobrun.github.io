param(
    [string]$Source
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$git = "C:\Program Files\Git\cmd\git.exe"
$ga = "C:\Program Files (x86)\Steam\steamapps\common\Rob Run\GameAssembly.dll"
$meta = "C:\Program Files (x86)\Steam\steamapps\common\Rob Run\Rob Run_Data\il2cpp_data\Metadata\global-metadata.dat"
$dumper = Join-Path $root "2cpp\Il2CppDumper.exe"
$out = Join-Path $root "2cpp\out"

if (-not (Test-Path $dumper)) { throw "Il2CppDumper introuvable: $dumper" }
if (-not (Test-Path $ga)) { throw "GameAssembly.dll introuvable: $ga" }
if (-not (Test-Path $meta)) { throw "global-metadata.dat introuvable: $meta" }

New-Item -ItemType Directory -Force -Path $out | Out-Null
Write-Host "== dump =="
& $dumper $ga $meta $out --no-pause
if ($LASTEXITCODE -ne 0) { throw "Il2CppDumper a echoue (exit $LASTEXITCODE)" }

Write-Host "== sync =="
$syncArgs = @("-ExecutionPolicy", "Bypass", "-File", (Join-Path $root "sync.ps1"))
if ($Source) { $syncArgs += @("-Source", $Source) }
powershell @syncArgs
if ($LASTEXITCODE -ne 0) { throw "sync.ps1 a echoue (exit $LASTEXITCODE)" }

if (Test-Path $git) {
    Write-Host "== git status =="
    & $git -C $root status --short
} else {
    Write-Host "git non trouve (ok)."
}

Write-Host "Termine. Verifie puis commit/push vers GitHub."
