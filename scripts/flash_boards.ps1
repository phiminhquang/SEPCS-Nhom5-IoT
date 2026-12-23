# Nap firmware da bien dich san (firmware/build/) len ESP32 va ESP8266.
# Dung:
#   powershell -ExecutionPolicy Bypass -File scripts\flash_boards.ps1                 # chi kiem tra, KHONG nap
#   powershell -ExecutionPolicy Bypass -File scripts\flash_boards.ps1 -Esp32Port COM5 -Esp8266Port COM3 -Flash
#   powershell -ExecutionPolicy Bypass -File scripts\flash_boards.ps1 -Esp32Port COM5 -Flash   # chi nap ESP32
# An toan: esptool tu tu choi neu cam nham chip (ESP8266 vao cong ESP32 va nguoc lai).
# File .bin chua mat khau Wi-Fi (tu Secrets.h) -> nam trong firmware/build/ (da .gitignore), khong dua len git.
param(
  [string]$Esp32Port = "",
  [string]$Esp8266Port = "",
  [switch]$Flash
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$cli = Join-Path $env:LOCALAPPDATA "Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"
$cfg = Join-Path $env:USERPROFILE ".arduinoIDE\arduino-cli.yaml"
$boards = @(
  @{ Name = "ESP32 (Slave, esp_slave.ino)";        Fqbn = "esp32:esp32:esp32";          Src = "firmware\esp32\esp_slave";     Build = "firmware\build\esp32";   Bin = "esp_slave.ino.bin";            Port = $Esp32Port },
  @{ Name = "ESP8266 (Master, esp_master.ino)";    Fqbn = "esp8266:esp8266:nodemcuv2"; Src = "firmware\esp8266\esp_master"; Build = "firmware\build\esp8266"; Bin = "esp_master.ino.bin"; Port = $Esp8266Port }
)

if (-not (Test-Path $cli)) { Write-Output "Khong thay arduino-cli: $cli"; exit 2 }
Write-Output "== Cong COM dang cam =="
& $cli --config-file $cfg board list

$ok = $true
foreach ($b in $boards) {
  $bin = Join-Path $root (Join-Path $b.Build $b.Bin)
  Write-Output ""
  Write-Output "== $($b.Name) =="
  if (-not (Test-Path $bin)) { Write-Output "  THIEU file $bin -> bien dich lai truoc"; $ok = $false; continue }
  $binTime = (Get-Item $bin).LastWriteTime
  # Tinh ca cac module trong src/ (.ino/.h/.cpp/.c)
  $newest = Get-ChildItem (Join-Path $root $b.Src) -File -Recurse -Include *.ino,*.h,*.cpp,*.c | Sort-Object LastWriteTime -Descending | Select-Object -First 1
  $fresh = $binTime -ge $newest.LastWriteTime
  Write-Output ("  Ban dung: {0} ({1:N0} byte, {2})" -f $b.Bin, (Get-Item $bin).Length, $binTime)
  Write-Output ("  Ma nguon moi nhat: {0} ({1}) -> {2}" -f $newest.Name, $newest.LastWriteTime, $(if ($fresh) { "ban dung MOI, nap duoc" } else { "ban dung CU, phai bien dich lai" }))
  if (-not $fresh) { $ok = $false; continue }
  if (-not $Flash) { continue }
  if (-not $b.Port) { Write-Output "  Bo qua: chua chi dinh cong COM"; continue }
  Write-Output "  Dang nap len $($b.Port)..."
  & $cli --config-file $cfg upload -b $b.Fqbn -p $b.Port --input-dir (Join-Path $root $b.Build)
  if ($LASTEXITCODE -ne 0) { Write-Output "  NAP LOI (ma $LASTEXITCODE) - kiem tra dung cong/chip"; $ok = $false } else { Write-Output "  NAP XONG" }
}
if (-not $Flash) { Write-Output ""; Write-Output "Chi kiem tra. Them -Flash va cong COM de nap." }
if (-not $ok) { exit 1 }
