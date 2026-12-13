param(
    [string]$Source,
    [string]$DumpOut,
    [string]$DumpedAt,
    [switch]$NoDumpSync
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

# 1) Sync raw Il2CppDumper output (dump.cs/script.json/il2cpp.h/stringliteral.json) when present.
$dumpCandidates = @(
    $DumpOut
    (Join-Path $root "2cpp\out")
    (Join-Path $root "2cpp_new\out")
) | Where-Object { $_ -and $_.Trim() -ne "" } | Select-Object -Unique

$dumpDir = $null
foreach ($c in $dumpCandidates) {
    if ((Test-Path $c) -and (Test-Path (Join-Path $c "dump.cs"))) { $dumpDir = (Resolve-Path $c).Path; break }
}
if ($NoDumpSync) {
    Write-Host "dump sync: ignore (-NoDumpSync)."
} elseif ($dumpDir) {
    $targetDump = Join-Path $root "dump"
    New-Item -ItemType Directory -Force -Path $targetDump | Out-Null
    foreach ($name in @("dump.cs", "script.json", "il2cpp.h", "stringliteral.json")) {
        $from = Join-Path $dumpDir $name
        if (Test-Path $from) { Copy-Item $from (Join-Path $targetDump $name) -Force }
    }
    Write-Host ("dump synced: {0} -> {1}" -f $dumpDir, $targetDump)
} else {
    Write-Host "dump: aucun dossier out Il2CppDumper trouve (ok si tu ne veux sync que les offsets)."
}

# 2) Sync selected offsets (offsets.h format attendu par le site).
$candidates = @(
    $Source
    (Join-Path (Split-Path -Parent $root) "offset-dumper\dump\offsets.h")
    (Join-Path $root "2cpp\out\offsets.h")
    (Join-Path $root "2cpp_new\out\offsets.h")
    (Join-Path $root "dump\offsets.h")
    (Join-Path $root "offsets.h")
) | Where-Object { $_ -and $_.Trim() -ne "" } | Select-Object -Unique

$src = $null
foreach ($c in $candidates) {
    if (Test-Path $c) { $src = (Resolve-Path $c).Path; break }
}
if (-not $src) {
    $checked = ($candidates | ForEach-Object { " - $_" }) -join "`n"
    Write-Warning "offsets.h (format site) introuvable. Les fichiers dump/ ont ete mis a jour si presents, mais offsets.hpp/json/api n'ont pas ete regeneres."
    Write-Warning "Chemins verifies:`n$checked"
    Write-Warning "Passe le chemin: .\sync.ps1 -Source 'C:\chemin\vers\offsets.h'"
    return
}
Write-Host ("source offsets: {0}" -f $src)
$ga = "C:\Program Files (x86)\Steam\steamapps\common\Rob Run\GameAssembly.dll"
$text = [IO.File]::ReadAllText($src)
$when = if ($DumpedAt) { $DumpedAt } elseif (Test-Path $ga) { (Get-Item $ga).LastWriteTime.ToString("yyyy-MM-dd HH:mm") } else { (Get-Date).ToString("yyyy-MM-dd HH:mm") }
$banner = @"
#pragma once
/* rob run offsets
   dumped: $when
   dumper: Il2CppDumper 3.2.1
*/

"@
$body = $text -replace '(?s)^#pragma once\s*', ''
$hpp = $banner + $body
[IO.File]::WriteAllText((Join-Path $root "offsets.hpp"), $hpp)
[IO.File]::WriteAllText((Join-Path $root "Offsets.h"), $hpp)
$rx = [regex]'constexpr\s+std::uintptr_t\s+(\w+)\s*=\s*([^;]+);(?:\s*//\s*(.*))?'
$offs = [ordered]@{}
foreach ($m in $rx.Matches($text)) {
    $note = if ($m.Groups[3].Success) { $m.Groups[3].Value.Trim() } else { "" }
    $offs[$m.Groups[1].Value] = [ordered]@{
        value = $m.Groups[2].Value.Trim()
        note  = $note
    }
}
$doc = [ordered]@{
    Game = "Rob Run"
    "Dumped At" = $when
    "Dumped With" = "Il2CppDumper"
    "Dumper Version" = "3.2.1"
    "Total Offsets" = $offs.Count
    Offsets = $offs
}
$json = $doc | ConvertTo-Json -Depth 6
[IO.File]::WriteAllText((Join-Path $root "offsets.json"), $json)
$flat = [ordered]@{}
foreach ($name in $offs.Keys) {
    $raw = [string]$offs[$name].value
    if ($raw.StartsWith("0x") -or $raw.StartsWith("0X")) {
        $flat[$name] = [int64]::Parse($raw.Substring(2), [Globalization.NumberStyles]::AllowHexSpecifier)
    } else {
        $flat[$name] = [int64]$raw
    }
}
$api = [ordered]@{
    game = "Rob Run"
    active = $true
    dumped_at = $when
    count = $flat.Count
    offsets = $flat
}
$apiDir = Join-Path $root "api"
New-Item -ItemType Directory -Force -Path $apiDir | Out-Null
[IO.File]::WriteAllText((Join-Path $apiDir "offsets.json"), ($api | ConvertTo-Json -Depth 6))
Write-Host ("sdk {0} offsets, dumped {1}" -f $offs.Count, $when)
