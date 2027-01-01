[CmdletBinding()]
param(
    [ValidateSet('demo', 'dev', 'test')]
    [string]$Environment = 'demo',
    [switch]$PrepareOnly
)

$ErrorActionPreference = 'Stop'
$Environment = $Environment.ToLowerInvariant()
$Root = Split-Path -Parent $PSScriptRoot
$Config = if ($Environment -eq 'demo') { '.env.demo.v01' } else { ".env.$Environment" }
$PreviousConfig = $env:SP_ENV_FILE
$PreviousEncoding = $env:PYTHONUTF8
$Web = $null

function Assert-CommandSuccess([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "$Step failed (exit $LASTEXITCODE)." }
}

Push-Location -LiteralPath $Root
try {
    $Uv = Join-Path $Root '.tools\uv\bin\uv.exe'
    if (-not (Test-Path -LiteralPath $Uv -PathType Leaf)) {
        $Uv = (Get-Command uv -CommandType Application -ErrorAction Stop).Source
    }
    $Node = (Get-Command node -CommandType Application -ErrorAction Stop).Source
    if (-not $PrepareOnly -and $Environment -ne 'test') {
        $Bound = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
        if ($Bound.Port -contains 5173 -or $Bound.Port -contains 8000) {
            throw 'Ports 5173 and 8000 must be free. Stop any previous demo before starting.'
        }
    }

    & (Join-Path $PSScriptRoot 'prepare.ps1') -Environment $Environment
    $env:SP_ENV_FILE = (Resolve-Path -LiteralPath $Config).Path
    $env:PYTHONUTF8 = '1'
    docker compose --env-file $Config -f compose.yaml -f compose.dev.yaml up -d --wait db
    Assert-CommandSuccess 'PostgreSQL startup'

    Push-Location -LiteralPath backend
    try {
        & $Uv sync --locked
        Assert-CommandSuccess 'Python dependency sync'
        $Sample = @()
        if ($Environment -eq 'demo') { $Sample = @('--sample', 'prototype') }
        & $Uv run --locked python -m app.manage bootstrap @Sample
        Assert-CommandSuccess 'Bootstrap'
    } finally { Pop-Location }

    $Lock = (Get-FileHash -LiteralPath 'frontend/package-lock.json' -Algorithm SHA256).Hash
    $Stamp = Join-Path $Root 'frontend/node_modules/.skillpath-lock'
    if (-not (Test-Path -LiteralPath $Stamp) -or (Get-Content -LiteralPath $Stamp) -ne $Lock) {
        npm.cmd --prefix frontend ci --prefer-offline --no-fund --no-audit
        Assert-CommandSuccess 'Web dependency install'
        Set-Content -LiteralPath $Stamp -Value $Lock -Encoding ascii
    }
    if ($PrepareOnly) { return }

    if ($Environment -eq 'test') {
        & $Uv run --directory backend --locked ruff check app tests migrations
        Assert-CommandSuccess 'Python lint'
        & $Uv run --directory backend --locked pyright app tests
        Assert-CommandSuccess 'Python types'
        & $Uv run --directory backend --locked pytest -q
        Assert-CommandSuccess 'PostgreSQL and API tests'
        npm.cmd --prefix frontend test
        Assert-CommandSuccess 'Frontend tests'
        npm.cmd --prefix frontend run build
        Assert-CommandSuccess 'Frontend build'
        return
    }

    $Web = Start-Process -FilePath $Node -ArgumentList 'node_modules/vite/bin/vite.js' -WorkingDirectory (Join-Path $Root 'frontend') -WindowStyle Hidden -PassThru
    Start-Sleep -Milliseconds 1200
    if ($Web.HasExited) { throw 'Vite startup failed. Check node version and port 5173.' }
    Write-Host 'Open http://127.0.0.1:5173/ after the API starts. Press Ctrl+C to stop.'
    & $Uv run --directory backend --locked uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
    Assert-CommandSuccess 'API'
} finally {
    if ($null -ne $Web -and -not $Web.HasExited) { Stop-Process -InputObject $Web }
    $env:SP_ENV_FILE = $PreviousConfig
    $env:PYTHONUTF8 = $PreviousEncoding
    Pop-Location
}
