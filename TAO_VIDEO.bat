@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PYTHON_EXE=.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    set "PYTHON_EXE=python"
)

echo ============================================================
echo   HE THONG TAO VIDEO TIKTOK LYRIC CHILL TU DONG (1-CLICK)
echo ============================================================
echo.

"%PYTHON_EXE%" run_auto.py %*
set "EXIT_CODE=%ERRORLEVEL%"

echo.
if "%EXIT_CODE%"=="0" (
    echo [OK] Da hoan tat! Mo thu muc "output" de lay video.
) else (
    echo [LOI] Qua trinh chay gap loi (Ma loi: %EXIT_CODE%).
)
echo.
pause
exit /b %EXIT_CODE%
