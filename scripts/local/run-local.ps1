[CmdletBinding()]
param(
    [switch]$Bootstrap,
    [switch]$SyncOnly,
    [string]$PythonExe
)

$ErrorActionPreference = 'Stop'
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path

function Add-ConfiguredFfmpegToPath {
    $envFile = Join-Path $RepoRoot '.env'
    if (-not (Test-Path $envFile)) { return }
    $line = Select-String -LiteralPath $envFile -Pattern '^\s*FFMPEG_PATH\s*=' | Select-Object -First 1
    if (-not $line) { return }
    $path = ($line.Line -split '=', 2)[1].Trim().Trim('"').Trim("'")
    if ($path -and (Test-Path -LiteralPath $path -PathType Leaf)) {
        $env:PATH = (Split-Path -Parent $path) + ';' + $env:PATH
    }
}

Add-ConfiguredFfmpegToPath

function Find-Python {
    param([string]$Requested)
    if ($Requested) {
        if (-not (Test-Path $Requested)) { throw "Python executable not found: $Requested" }
        return (Resolve-Path $Requested).Path
    }
    $candidates = @(
        "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe",
        "$env:ProgramFiles\Python312\python.exe",
        "$env:ProgramFiles\Python313\python.exe"
    )
    foreach ($candidate in $candidates) { if (Test-Path $candidate) { return $candidate } }
    $command = Get-Command python -ErrorAction SilentlyContinue
    if ($command -and $command.Source -notmatch 'WindowsApps') { return $command.Source }
    throw 'Python 3.12+ was not found. Install it, then pass -PythonExe with its full path.'
}

$VenvPython = Join-Path $RepoRoot '.venv\Scripts\python.exe'
if ($Bootstrap) {
    if (-not (Test-Path $VenvPython)) {
        $BasePython = Find-Python $PythonExe
        & $BasePython -m venv (Join-Path $RepoRoot '.venv')
    }
    & $VenvPython -m pip install --upgrade pip
    & $VenvPython -m pip install -r (Join-Path $RepoRoot 'requirements.txt')
    if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
        throw 'ffmpeg is missing. Install a trusted Windows build or set FFMPEG_PATH in .env, then run this command again.'
    }
    Write-Host 'Bootstrap complete. ASR models download automatically only when first needed.'
}
if (-not (Test-Path $VenvPython)) {
    throw 'Virtual environment is missing. Run: .\scripts\local\run-local.ps1 -Bootstrap [-PythonExe C:\path\to\python.exe]'
}
$argsForRunner = @((Join-Path $RepoRoot 'scripts\local\local_runner.py'))
if ($SyncOnly) { $argsForRunner += '--sync-only' }
& $VenvPython @argsForRunner
exit $LASTEXITCODE
