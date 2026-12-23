@echo off
setlocal
chcp 65001 >nul
title SEPCS - Dong goi SEPCS_Control_Center.exe
cd /d "%~dp0"

set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not exist "%PY_EXE%" (
    for /f "delims=" %%I in ('where python 2^>nul') do (
        set "PY_EXE=%%I"
        goto :check_pyi
    )
    echo [LOI] Khong tim thay Python!
    pause
    exit /b 1
)

:check_pyi
"%PY_EXE%" -c "import PyInstaller" >nul 2>nul
if %errorlevel% neq 0 (
    echo [BUILD] Dang cai dat PyInstaller...
    "%PY_EXE%" -m pip install --quiet pyinstaller
    if %errorlevel% neq 0 (
        echo [LOI] Khong cai duoc PyInstaller.
        pause
        exit /b 1
    )
)

echo [BUILD] Dang dong goi SEPCS_Control_Center.exe kem bieu tuong sepcs_icon.ico...
"%PY_EXE%" -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --windowed ^
    --name "SEPCS_Control_Center" ^
    --icon "%~dp0sepcs_icon.ico" ^
    --add-data "%~dp0sepcs_icon.ico;." ^
    --collect-data customtkinter ^
    --distpath "%~dp0.." ^
    --workpath "%~dp0build" ^
    --specpath "%~dp0build" ^
    --exclude-module cv2 ^
    --exclude-module numpy ^
    --exclude-module onnxruntime ^
    --exclude-module torch ^
    --exclude-module scipy ^
    --exclude-module matplotlib ^
    --exclude-module pandas ^
    --exclude-module PyQt5 ^
    --exclude-module PyQt6 ^
    --exclude-module PySide6 ^
    --exclude-module webview ^
    --exclude-module pythonnet ^
    --exclude-module clr ^
    --exclude-module clr_loader ^
    "%~dp0sepcs_launcher.py"

if %errorlevel% neq 0 (
    echo [LOI] Dong goi that bai!
    pause
    exit /b 1
)

if exist "%~dp0build" rmdir /s /q "%~dp0build"
echo.
echo [OK] Da tao thanh cong: "%~dp0..\SEPCS_Control_Center.exe"
"%PY_EXE%" "%~dp0sepcs_launcher.py" --create-shortcut
echo.
pause
exit /b 0
