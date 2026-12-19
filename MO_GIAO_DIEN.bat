@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PYTHON_EXE=.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    set "PYTHON_EXE=python"
)

echo ============================================================
echo   KHOI CHAY GIAO DIEN WEB - TIKTOK CHILL LYRIC STUDIO
echo ============================================================
echo.

"%PYTHON_EXE%" web\server.py --open-browser %*
pause
