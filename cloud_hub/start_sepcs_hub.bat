@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul
title SEPCS Unified Hub (Camera AI + EMQX + ESP32 + Supabase)
cd /d "%~dp0"

set "DEFAULT_EMQX_PASS="
set "DEFAULT_SB_KEY="

if not exist ".env.local" (
  echo ============================================================
  echo   XAC NHAN CAU HINH SEPCS CLOUD HUB (nhan Enter de giu san)
  echo ============================================================
  set "INPUT_EMQX_PASS=!DEFAULT_EMQX_PASS!"
  set "INPUT_SB_KEY=!DEFAULT_SB_KEY!"
  set /p "INPUT_EMQX_PASS=Mat khau EMQX sepcs_device [Enter = mac dinh]: "
  set /p "INPUT_SB_KEY=Khoa Supabase sb_publishable [Enter = mac dinh]: "
  (
    echo EMQX_HOST=m116b616.ala.asia-southeast1.emqxsl.com
    echo EMQX_PORT=8883
    echo EMQX_USER=sepcs_device
    echo EMQX_PASS=!INPUT_EMQX_PASS!
    echo SUPABASE_URL=https://sqadoiwublxjkuuubyku.supabase.co
    echo SUPABASE_KEY=!INPUT_SB_KEY!
    echo SEPCS_TOPIC_PREFIX=sepcs/v1/lot1
    echo SEPCS_HTTP_PORT=18891
  ) > .env.local
  echo Da luu cau hinh vao .env.local!
)

set "PYTHON_EXE="
where python >nul 2>nul
if !errorlevel! equ 0 (
  set "PYTHON_EXE=python"
) else (
  where py >nul 2>nul
  if !errorlevel! equ 0 (
    set "PYTHON_EXE=py -3"
  )
)

if "!PYTHON_EXE!"=="" (
  echo [LOI] Khong tim thay Python 3.9+ trong PATH! Vui long cai dat Python truoc.
  pause
  exit /b 1
)

!PYTHON_EXE! sepcs_cloud_hub.py
pause
