@echo off
setlocal
chcp 65001 >nul
title SEPCS - Tao loi tat Desktop
cd /d "%~dp0"

set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not exist "%PY_EXE%" (
    for /f "delims=" %%I in ('where python 2^>nul') do (
        set "PY_EXE=%%I"
        goto :run_sc
    )
    echo [LOI] Khong tim thay Python!
    pause
    exit /b 1
)

:run_sc
"%PY_EXE%" "%~dp0sepcs_launcher.py" --create-shortcut
echo.
pause
exit /b 0
