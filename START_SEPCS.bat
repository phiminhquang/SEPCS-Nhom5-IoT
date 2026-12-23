@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
where node >nul 2>nul
if errorlevel 1 (
    echo [LOI] Can cai Node.js 22 tro len.
    pause
    exit /b 1
)
where yarn >nul 2>nul
if errorlevel 1 (
    echo [LOI] Can cai Yarn hoac chay corepack enable.
    pause
    exit /b 1
)
if not exist node_modules (
    call yarn install --frozen-lockfile
    if errorlevel 1 exit /b 1
)
echo [SEPCS] React va Express MVC cung mot ung dung.
echo [SEPCS] Mo http://127.0.0.1:3001
call yarn dev
