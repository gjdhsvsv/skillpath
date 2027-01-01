[CmdletBinding()]
param([switch]$Once)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$PreviousConfig = $env:SP_ENV_FILE
$PreviousEncoding = $env:PYTHONUTF8

Push-Location -LiteralPath (Join-Path $Root 'backend')
try {
    $env:SP_ENV_FILE = (Resolve-Path -LiteralPath (Join-Path $Root '.env.demo.v01')).Path
    $env:PYTHONUTF8 = '1'
    $WorkerArgs = @()
    if ($Once) { $WorkerArgs += '--once' }
    & .\.venv\Scripts\python.exe -m app.worker @WorkerArgs
    if ($LASTEXITCODE -ne 0) { throw 'Please check the local demo and worker settings.' }
} finally {
    $env:SP_ENV_FILE = $PreviousConfig
    $env:PYTHONUTF8 = $PreviousEncoding
    Pop-Location
}
