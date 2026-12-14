[CmdletBinding(DefaultParameterSetName='Full')]
param(
    [Parameter(ParameterSetName='Scoped')][switch]$Scoped,
    [Parameter(ParameterSetName='Scoped')][string]$Base,
    [Parameter(ParameterSetName='Release')][switch]$Release
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/agent-env.ps1"
$options = @()
if ($Scoped -or $Base) { $options += '--scoped' }
if ($Base) { $options += @('--base', $Base) }
if ($Release) { $options += '--release' }
& python "$PSScriptRoot/agent-gates.py" @options
exit $LASTEXITCODE
