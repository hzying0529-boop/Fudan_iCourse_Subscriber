[CmdletBinding()]
param(
    [ValidatePattern('^([01]\d|2[0-3]):[0-5]\d$')]
    [string]$Time = '19:36',
    [string]$TaskName = 'Fudan iCourse Subscriber (Local)'
)

$ErrorActionPreference = 'Stop'
$Launcher = (Resolve-Path (Join-Path $PSScriptRoot 'run-local.ps1')).Path
$Action = "powershell.exe -NoProfile -File `"$Launcher`""
schtasks.exe /Create /TN $TaskName /SC DAILY /ST $Time /TR $Action /F | Out-Host
Write-Host "Scheduled '$TaskName' daily at $Time. Keep this computer powered on and connected to campus network or the official VPN."
