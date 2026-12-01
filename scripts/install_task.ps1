<#
  Rejestruje w Harmonogramie zadań Windows zadanie "gpu-price-bot" uruchamiane co 4 godziny
  (run_local.ps1). Uruchom raz, w zwykłym oknie PowerShell (bez administratora).
  Usunięcie zadania:  Unregister-ScheduledTask -TaskName gpu-price-bot -Confirm:$false
#>
param(
    [int]$EveryHours = 4,
    [switch]$PushData
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$script = Join-Path $root "scripts\run_local.ps1"
$args = "-NoProfile -ExecutionPolicy Bypass -File `"$script`"" + $(if ($PushData) { " -PushData" } else { "" })

$action  = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $args -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) -RepetitionInterval (New-TimeSpan -Hours $EveryHours)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName "gpu-price-bot" -Action $action -Trigger $trigger -Settings $settings -Description "Monitor cen zestawu PC (gpu-price-bot)" -Force | Out-Null
Write-Host "Zadanie 'gpu-price-bot' zarejestrowane: co $EveryHours h, pierwszy start za ~5 minut."
Write-Host "Webhook: ustaw zmienną użytkownika DISCORD_WEBHOOK_URL (setx) albo plik .env w katalogu projektu."
