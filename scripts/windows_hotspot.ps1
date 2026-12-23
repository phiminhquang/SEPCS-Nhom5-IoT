# Bat / tat / xem Mobile Hotspot cua Windows (chia se ket noi internet hien tai), bang tan 2,4 GHz cho camera EZVIZ.
# Dung:  powershell -ExecutionPolicy Bypass -File scripts\windows_hotspot.ps1 -Action start|stop|status
# Khong in mat khau: xem/doi trong Cai dat > Mang & Internet > Diem phat song di dong.
param([ValidateSet("start","stop","status")][string]$Action = "status")
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$t) { $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result }
function AwaitAction($op) { $m = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1; $t = $m.Invoke($null, @($op)); $t.Wait(-1) | Out-Null }
[void][Windows.Networking.Connectivity.NetworkInformation, Windows.Networking.Connectivity, ContentType = WindowsRuntime]
[void][Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager, Windows.Networking.NetworkOperators, ContentType = WindowsRuntime]
$profile = [Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
if (-not $profile) { Write-Output "Khong co ket noi internet de chia se"; exit 1 }
$mgr = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($profile)
if ($Action -eq "start") {
  $cfg = $mgr.GetCurrentAccessPointConfiguration()
  try { $cfg.Band = [Windows.Networking.NetworkOperators.TetheringWiFiBand]::TwoPointFourGigahertz } catch { Write-Output "Khong dat duoc bang tan 2,4 GHz: $($_.Exception.Message)" }
  AwaitAction ($mgr.ConfigureAccessPointAsync($cfg))
  if ($mgr.TetheringOperationalState -ne 'On') {
    $r = Await ($mgr.StartTetheringAsync()) ([Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult])
    Write-Output ("Bat hotspot: " + $r.Status + " " + $r.AdditionalErrorMessage)
  }
} elseif ($Action -eq "stop") {
  $r = Await ($mgr.StopTetheringAsync()) ([Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult])
  Write-Output ("Tat hotspot: " + $r.Status)
}
$c = $mgr.GetCurrentAccessPointConfiguration()
Write-Output ("Chia se tu: " + $profile.ProfileName)
Write-Output ("Trang thai: " + $mgr.TetheringOperationalState + " | Ten mang (SSID): " + $c.Ssid + " | Bang tan: " + $c.Band + " | May dang noi: " + $mgr.ClientCount + "/" + $mgr.MaxClientCount)
foreach ($cl in $mgr.GetTetheringClients()) { Write-Output (" - Thiet bi: MAC " + $cl.MacAddress + " | Ten: " + ($cl.HostNames | ForEach-Object { $_.DisplayName }) -join ", ") }
