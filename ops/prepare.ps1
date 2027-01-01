[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('demo', 'dev', 'test')]
    [string]$Environment
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Environment = $Environment.ToLowerInvariant()
switch ($Environment) {
    'demo' { $Suffix = 'demo-v01'; $Port = '55432' }
    'dev'  { $Suffix = 'dev';      $Port = '55433' }
    'test' { $Suffix = 'test';     $Port = '55434' }
}
$Project = "skillpath-$Suffix"
$Directory = Join-Path $HOME ".skillpath/$Project"
$Config = Join-Path $Root ('.env.' + $Suffix.Replace('-', '.'))
$Template = Get-Content -Raw -Encoding utf8 -LiteralPath (Join-Path $Root '.env.example')
$Content = $Template.Replace('__ENVIRONMENT__', $Environment).Replace('__PROJECT__', $Project)
$Content = $Content.Replace('__PORT__', $Port).Replace('__DATABASE__', $Project.Replace('-', '_'))
$Content = $Content.Replace('__DIRECTORY__', $Directory.Replace('\', '/'))
$Utf8 = New-Object System.Text.UTF8Encoding($false)

if (Test-Path -LiteralPath $Config) {
    $Existing = Get-Content -Raw -Encoding utf8 -LiteralPath $Config
    if ($Existing.Trim().Replace("`r", '') -ne $Content.Trim().Replace("`r", '')) {
        throw "Existing config differs from template. Check $Config before continuing."
    }
}
[void][System.IO.Directory]::CreateDirectory($Directory)
$Names = @('pg_admin', 'db_password')
if ($Environment -eq 'demo') { $Names += 'learner', 'planner' }
$Random = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try {
    foreach ($Name in $Names) {
        $Path = Join-Path $Directory $Name
        if (Test-Path -LiteralPath $Path -PathType Leaf) {
            if ((Get-Item -LiteralPath $Path).Length -lt 16) { throw "Check $Path" }
            continue
        }
        if (Test-Path -LiteralPath $Config) { throw "Missing existing credential. Restore $Path" }
        $Bytes = New-Object byte[] 18
        $Random.GetBytes($Bytes)
        $Secret = [Convert]::ToBase64String($Bytes).Replace('/', '_').Replace('+', '-')
        $File = [System.IO.File]::Open($Path, [System.IO.FileMode]::CreateNew)
        try { $File.Write($Utf8.GetBytes($Secret), 0, $Secret.Length) }
        finally { $File.Dispose() }
    }
}
finally { $Random.Dispose() }

if (-not (Test-Path -LiteralPath $Config)) {
    [System.IO.File]::WriteAllText($Config, $Content, $Utf8)
}
Write-Host "Config: $Config"
Write-Host "Local credentials: $Directory"
