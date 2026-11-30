param(
    [switch]$InstallFrontend,
    [switch]$OpenBrowser
)

$ErrorActionPreference = "Stop"
$Manager = Join-Path $PSScriptRoot "sentinel-dev.ps1"
& $Manager -Action start -InstallFrontend:$InstallFrontend -OpenBrowser:$OpenBrowser
exit $LASTEXITCODE
