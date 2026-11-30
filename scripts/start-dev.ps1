param(
    [switch]$InstallFrontend,
    [switch]$OpenBrowser,
    [switch]$SkipDocker
)

$ErrorActionPreference = "Stop"
$Manager = Join-Path $PSScriptRoot "sentinel-dev.ps1"
& $Manager -Action start -InstallFrontend:$InstallFrontend -OpenBrowser:$OpenBrowser -SkipDocker:$SkipDocker
exit $LASTEXITCODE
