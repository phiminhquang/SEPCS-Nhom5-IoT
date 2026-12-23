@echo off
chcp 65001 >nul
title SEPCS · Firmware
cd /d "%~dp0"
set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=python"
"%PY_EXE%" "%~dp0nap_va_chay_lai.py"
timeout /t 15 >nul
