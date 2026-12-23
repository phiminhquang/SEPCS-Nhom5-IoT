@echo off
chcp 65001 >nul
title SEPCS · LAN 3001

net session >nul 2>&1
if %errorlevel% neq 0 (
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

netsh advfirewall firewall delete rule name="SEPCS Web 3001 LAN" >nul 2>&1
netsh advfirewall firewall add rule name="SEPCS Web 3001 LAN" dir=in action=allow protocol=TCP localport=3001 remoteip=localsubnet profile=any >nul
echo.
ipconfig | findstr /C:"IPv4"
echo.
pause
