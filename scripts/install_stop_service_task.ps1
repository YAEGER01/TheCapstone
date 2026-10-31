param(
  [string]$ProjectRoot = (Split-Path -Parent $PSScriptRoot),
  [string]$ServiceName = "CAUFASystem",
  [string]$StartTime = "22:00",
  [string]$EndTime = "06:00"
)

$ErrorActionPreference = "Stop"
$powerShell = (Get-Command powershell.exe).Source
$script = Join-Path $ProjectRoot "scripts\stop_service.ps1"
$common = "-NoProfile -ExecutionPolicy Bypass -File"

$action = New-ScheduledTaskAction -Execute $powerShell -Argument "$common `"$script`" -ServiceName `"$ServiceName`" -StartTime `"$StartTime`" -EndTime `"$EndTime`""
$trigger = New-ScheduledTaskTrigger -Daily -At $StartTime
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName "CAUFA Stop Service" -Action $action -Trigger $trigger -Settings $settings -Description "Stops service $ServiceName daily within $StartTime-$EndTime window (requires admin)." -Force | Out-Null
Write-Host "Scheduled task installed. Run Get-ScheduledTask -TaskName 'CAUFA Stop Service' to inspect it."
