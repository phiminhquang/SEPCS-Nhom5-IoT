@echo off
chcp 65001 >nul
title SEPCS · Serial ESP32
cd /d "%~dp0"
set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=python"
"%PY_EXE%" "%~dp0doc_serial_esp32.py" COM3 120
timeout /t 10 >nul
