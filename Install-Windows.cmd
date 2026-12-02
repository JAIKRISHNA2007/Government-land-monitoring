@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install_windows.ps1"
if errorlevel 1 (
    echo Setup did not finish. Check the message above.
    pause
    exit /b 1
)
echo Setup complete. Open Launch-Windows.cmd to start Landwatch.
pause
