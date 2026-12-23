@echo off
echo Dang xoa bo cau hinh LocalOperation khoi Ezviz Studio...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p = 'C:\Program Files (x86)\Ezviz Studio\config\AppConfig.ini'; if (Test-Path $p) { $c = Get-Content $p -Raw; $c = ($c -replace '(?m)^\s*\[LocalOperation\]\s*\r?\n^\s*Show=1\s*\r?\n?', ''); [IO.File]::WriteAllText($p, $c); Write-Output 'Da xoa bo thanh cong [LocalOperation] Show=1!' } else { Write-Output 'Khong tim thay file AppConfig.ini' }"
if %errorlevel% neq 0 (
    echo [LUU Y] Can chuot phai chon 'Run as administrator' de cap quyen sua file he thong.
)
pause
