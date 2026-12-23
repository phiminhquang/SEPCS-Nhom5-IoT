@echo off
title Smart EV Parking - Camera Viewer App
cd /d "%~dp0"

echo ================================================================================
echo  SMART EV PARKING ^& CHARGING SAFETY - CAMERA APP
echo ================================================================================

set "PYTHON_EXE=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"

if not exist "%PYTHON_EXE%" (
    where python >nul 2>nul
    if %errorlevel% equ 0 (
        set "PYTHON_EXE=python"
    ) else (
        echo [LOI] Khong tim thay Python! Vui long cai dat Python 3.11 tro len.
        pause
        exit /b 1
    )
)

"%PYTHON_EXE%" -c "import cv2, customtkinter, onnxruntime, PIL, numpy" >nul 2>nul
if %errorlevel% neq 0 (
    echo [*] Phat hien thieu thu vien, dang tu dong cai dat...
    "%PYTHON_EXE%" -m pip install -r requirements.txt
    if %errorlevel% neq 0 (
        echo [LOI] Cai dat thu vien that bai! Vui long kiem tra mang/Python roi thu lai.
        pause
        exit /b 1
    )
)

"%PYTHON_EXE%" tools\restart_clean.py --kill --clear
echo [*] Khoi chay ung dung Camera Vision...    [DANG CHAY]
echo ================================================================================
"%PYTHON_EXE%" app.py
if %errorlevel% neq 0 (
    echo.
    echo [THONG BAO] Ung dung da dong hoac xay ra loi.
    pause
)
