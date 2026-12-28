# Windows fixed-name entry that launches the installed versioned release.
$ErrorActionPreference = 'SilentlyContinue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$wanted = ''
$forward = @()
$argsList = @($args)
$i = 0
while ($i -lt $argsList.Count) {
    $item = [string]$argsList[$i]
    if ($item -eq '--update-release' -and ($i + 1) -lt $argsList.Count) {
        $wanted = [string]$argsList[$i + 1]
        $i += 2
        continue
    }
    $forward += $item
    $i++
}
$releaseDir = Join-Path $root '_releases'
if (-not (Test-Path -LiteralPath $releaseDir -PathType Container)) { exit 1 }
$release = $null
if ($wanted) {
    $candidate = Join-Path $releaseDir $wanted
    if (Test-Path -LiteralPath $candidate -PathType Leaf) { $release = $candidate }
}
if (-not $release) {
    $release = Get-ChildItem -LiteralPath $releaseDir -Filter 'WorkBuddy2API-*-windows-x64.exe' -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $release) { exit 1 }
$env:PYINSTALLER_RESET_ENVIRONMENT = '1'
$p = Start-Process -FilePath $release -ArgumentList $forward -WorkingDirectory $root -Wait -PassThru
if ($p) { exit $p.ExitCode }
exit 1
