@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\sentinel-dev.ps1" -Action start %*
if errorlevel 1 (
    echo.
    echo Failed to start SentinelOps services. Check logs\dev\*.err.log for details.
    pause
    exit /b 1
)
exit /b 0
