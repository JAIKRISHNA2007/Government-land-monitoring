@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Open Install-Windows.cmd first.
    pause
    exit /b 1
)
set "PYTHONPATH=%~dp0src"
set "PYTHONNOUSERSITE=1"
echo Landwatch is available at http://127.0.0.1:8501 once the server starts.
".venv\Scripts\python.exe" -m streamlit run src\landwatch\ui.py --server.address 127.0.0.1 --server.headless false
if errorlevel 1 (
    echo The dashboard stopped. Check the message above.
    pause
    exit /b 1
)
