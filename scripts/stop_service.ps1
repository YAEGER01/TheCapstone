param(
  [string]$ServiceName = "CAUFASystem",
  [string]$StartTime = "22:00",
  [string]$EndTime = "06:00",
  [switch]$Force
)

$ErrorActionPreference = "Stop"

function Test-Elevated {
  $id = [Security.Principal.WindowsIdentity]::GetCurrent()
  $p = New-Object Security.Principal.WindowsPrincipal $id
  $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

if (-not (Test-Elevated)) {
  $startInfo = New-Object System.Diagnostics.ProcessStartInfo
  $startInfo.FileName = (Get-Command powershell.exe).Source
  $startInfo.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -ServiceName `"$ServiceName`" -StartTime `"$StartTime`" -EndTime `"$EndTime`""
  $startInfo.Verb = "runas"
  $startInfo.UseShellExecute = $true
  [System.Diagnostics.Process]::Start($startInfo) | Out-Null
  exit
}

$start = [datetime]::Parse("Today $StartTime")
$end = [datetime]::Parse("Today $EndTime")
if ($end -le $start) { $end = $end.AddDays(1) }
$now = Get-Date

if ($now -lt $start -or $now -gt $end) {
  Write-Host "Outside service stop window ($StartTime-$EndTime). Current: $now. Exiting."
  exit 0
}

$svc = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
if (-not $svc) {
  Write-Host "Service '$ServiceName' not found."
  exit 1
}

if ($svc.Status -eq 'Stopped') {
  Write-Host "Service '$ServiceName' is already stopped."
  exit 0
}

Stop-Service -Name $ServiceName -Force:$Force.IsPresent -ErrorAction Stop
Write-Host "Service '$ServiceName' stopped at $now."
