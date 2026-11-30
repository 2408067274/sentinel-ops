param(
    [switch]$StopDocker
)

$ErrorActionPreference = "Stop"
$Manager = Join-Path $PSScriptRoot "sentinel-dev.ps1"
& $Manager -Action stop -StopDocker:$StopDocker
exit $LASTEXITCODE
