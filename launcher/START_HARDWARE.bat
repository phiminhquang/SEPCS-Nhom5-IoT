@echo off
setlocal
chcp 65001 >nul
title SEPCS Control Center
cd /d "%~dp0"

set "ARGS=%*"
if "%ARGS%"=="" set "ARGS=--auto-start"

if exist "%~dp0..\SEPCS_Control_Center.exe" (
    start "" "%~dp0..\SEPCS_Control_Center.exe" %ARGS%
    exit /b 0
)

if exist "%~dp0SEPCS_Control_Center.exe" (
    start "" "%~dp0SEPCS_Control_Center.exe" %ARGS%
    exit /b 0
)

set "PYW_EXE=%LOCALAPPDATA%\Programs\Python\Python311\pythonw.exe"
set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"

if not exist "%PY_EXE%" (
    for /f "delims=" %%I in ('where python 2^>nul') do (
        set "PY_EXE=%%I"
        goto :found_py
    )
    echo Khong tim thay Python 3.11.
    pause
    exit /b 1
)

:found_py
if not exist "%PYW_EXE%" (
    for /f "delims=" %%I in ('where pythonw 2^>nul') do (
        set "PYW_EXE=%%I"
        goto :check_deps
    )
    set "PYW_EXE=%PY_EXE%"
)

:check_deps
"%PY_EXE%" -c "import customtkinter, PIL" >nul 2>nul
if %errorlevel% neq 0 (
    echo Dang cai thu vien giao dien...
    "%PY_EXE%" -m pip install --quiet customtkinter pillow pywebview
    if %errorlevel% neq 0 (
        echo Cai thu vien that bai: pip install customtkinter pillow
        pause
        exit /b 1
    )
)

start "" "%PYW_EXE%" "%~dp0sepcs_launcher.py" %ARGS%
exit /b 0
