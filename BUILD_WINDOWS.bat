@echo off
chcp 65001 >nul
title Dong goi phan mem Windows - Tan So Dem Studio Pro
cd /d "%~dp0"

echo ==============================================================
echo   DONG GOI PHAN MEM WINDOWS (.EXE + INSTALLER)
echo   Kenh: Tan So Dem (@tansodem.fm)
echo ==============================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Dang tao moi truong ao .venv ...
    python -m venv .venv
    if errorlevel 1 (
        echo [LOI] Khong tim thay Python 3.10+ tren may!
        pause
        exit /b 1
    )
)

echo [2/4] Dang cai dat thu vien he thong va PyInstaller + PyWebView ...
call ".venv\Scripts\python.exe" -m pip install --upgrade pip
call ".venv\Scripts\pip.exe" install -r requirements.txt
call ".venv\Scripts\pip.exe" install -r desktop\requirements_desktop.txt
if errorlevel 1 (
    echo [LOI] Cai dat thu vien that bai.
    pause
    exit /b 1
)

echo [3/4] Dang dong goi TanSoDemStudio.exe va ban Portable ZIP ...
call ".venv\Scripts\python.exe" desktop\build_windows.py --zip
if errorlevel 1 (
    echo [LOI] PyInstaller dong goi that bai.
    pause
    exit /b 1
)

echo [4/4] Kiem tra Inno Setup de tao file cai dat TanSoDemStudio_Setup.exe ...
set "ISCC="
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if "%ISCC%"=="" (
    for /f "delims=" %%i in ('where iscc 2^>nul') do set "ISCC=%%i"
)

if not "%ISCC%"=="" (
    echo Dang bien dich Installer bang Inno Setup...
    "%ISCC%" desktop\installer.iss
    if errorlevel 1 (
        echo [CANH BAO] Bien dich Inno Setup bi loi, nhung ban Portable da san sang.
    ) else (
        echo [OK] Da tao file cai dat: dist\TanSoDemStudio_Setup.exe
    )
) else (
    echo [THONG BAO] May chua cai Inno Setup 6 - bo qua buoc tao Setup.exe.
    echo Ban co the chay ngay: dist\TanSoDemStudio\TanSoDemStudio.exe
    echo Hoac giai nen file:  dist\TanSoDemStudio-Windows-Portable.zip
)

echo.
echo ==============================================================
echo   HOAN TAT DONG GOI!
echo   - App chay ngay : dist\TanSoDemStudio\TanSoDemStudio.exe
echo   - Ban Portable  : dist\TanSoDemStudio-Windows-Portable.zip
echo   - File cai dat  : dist\TanSoDemStudio_Setup.exe (neu co Inno Setup)
echo ==============================================================
pause
