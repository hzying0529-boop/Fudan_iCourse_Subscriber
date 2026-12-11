[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$LogDir = Join-Path $RepoRoot 'logs'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

# A scheduled run must never compete with a manually-started runner: both
# update the same local SQLite database before publishing it to GitHub.
$active = Get-CimInstance Win32_Process | Where-Object {
    $_.CommandLine -match '(?i)local_runner\.py'
}
if ($active) {
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    "[$stamp] Skipped: local runner is already active (PID(s): $($active.ProcessId -join ', '))." |
        Out-File -FilePath (Join-Path $LogDir "scheduled-skip-$stamp.log") -Encoding utf8
    exit 0
}

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$outLog = Join-Path $LogDir "scheduled-run-$stamp.out.log"
$errLog = Join-Path $LogDir "scheduled-run-$stamp.err.log"
$runnerArgs = @(
    '-NoProfile',
    '-ExecutionPolicy', 'Bypass',
    '-File', (Join-Path $PSScriptRoot 'run-local.ps1')
)
& (Join-Path $PSHOME 'pwsh.exe') @runnerArgs *>> $outLog 2>> $errLog
exit $LASTEXITCODE
