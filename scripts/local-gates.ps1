[CmdletBinding(DefaultParameterSetName='Full')]
param(
    [Parameter(ParameterSetName='Scoped')][switch]$Scoped,
    [Parameter(ParameterSetName='Release')][switch]$Release
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/dev-env.ps1"
$bash = Join-Path $env:ProgramFiles 'Git/bin/bash.exe'
if (!(Test-Path $bash)) { $bash = (Get-Command bash.exe).Source }
$options = @()
if ($Scoped) { $options += '--scoped' }
if ($Release) { $options += '--release' }
# Keep Windows fixture paths short without deleting another test run's temp files.
$short = Join-Path 'C:\' ('pt' + $PID)
try {
    New-Item -ItemType Directory -Path $short -Force | Out-Null
    $env:TMP = $env:TEMP = $short
} catch { Write-Warning 'Using default temp path. Long fixtures may exceed MAX_PATH.' }
& $bash "$PSScriptRoot/local-gates.sh" @options
exit $LASTEXITCODE
