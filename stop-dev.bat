@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\sentinel-dev.ps1" -Action stop %*
if errorlevel 1 (
    echo.
    echo Failed to stop SentinelOps services cleanly.
    pause
    exit /b 1
)
exit /b 0
