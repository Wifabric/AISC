[CmdletBinding(DefaultParameterSetName='Full')]
param(
    [Parameter(ParameterSetName='Scoped')][switch]$Scoped,
    [Parameter(ParameterSetName='Release')][switch]$Release
)
$ErrorActionPreference = 'Stop'
if ($env:AISC_GATE_CAPTURE) { [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false) }
if (!$env:AISC_GATE_CAPTURE) { . "$PSScriptRoot/agent-env.ps1" }
$bash = Join-Path $env:ProgramFiles 'Git/bin/bash.exe'
if (!(Test-Path $bash)) { $bash = (Get-Command bash.exe).Source }
$options = @()
if ($Scoped) { $options += '--scoped' }
if ($Release) { $options += '--release' }
# Keep Windows fixture paths short without deleting another test run's temp files.
$short = 'C:\pt'
try {
    New-Item -ItemType Directory -Path $short -Force | Out-Null
    $env:TMP = $env:TEMP = $short
    $base = Join-Path $short ([guid]::NewGuid().ToString("N").Substring(0, 7))
    if (Test-Path -LiteralPath $base) { throw "Temporary path already exists" }
    # pytest tokenizes PYTEST_ADDOPTS with shlex, which consumes backslashes.
    $base = $base.Replace('\', '/')
    $env:PYTEST_ADDOPTS = "$env:PYTEST_ADDOPTS --basetemp=$base"
} catch { Write-Warning 'Using default temp path. Long fixtures may exceed MAX_PATH.' }
& $bash "$PSScriptRoot/local-gates.sh" @options
exit $LASTEXITCODE
