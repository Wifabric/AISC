[CmdletBinding(DefaultParameterSetName='Check')]
param(
    [Parameter(Mandatory)][string]$Version,
    [Parameter(Mandatory)][string]$Commit,
    [Parameter(ParameterSetName='Publish', Mandatory)][switch]$Publish,
    [Parameter(ParameterSetName='Publish', Mandatory)][string]$Evidence,
    [Parameter(ParameterSetName='Verify', Mandatory)][switch]$VerifyOnly,
    [string]$Readiness,
    [string]$Decision
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/agent-env.ps1"
$options = @($Version, $Commit)
if ($Publish) { $options += @('--publish', '--evidence', $Evidence) }
if ($VerifyOnly) { $options += '--verify-only' }
if ($Readiness) { $options += @("--readiness", $Readiness) }
if ($Decision) { $options += @('--decision', $Decision) }
& python "$PSScriptRoot/release-preview.py" @options
exit $LASTEXITCODE
