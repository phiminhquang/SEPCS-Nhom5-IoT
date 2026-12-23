@echo off
setlocal
chcp 65001 >nul
title SEPCS · Stop
cd /d "%~dp0"

set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not exist "%PY_EXE%" (
    for /f "delims=" %%I in ('where python 2^>nul') do (
        set "PY_EXE=%%I"
        goto :run_stop
    )
    echo Khong tim thay Python.
    pause
    exit /b 1
)

:run_stop
"%PY_EXE%" "%~dp0sepcs_launcher.py" --stop-all
echo SEPCS da dung.
timeout /t 2 >nul
exit /b 0
