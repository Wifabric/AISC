[CmdletBinding(DefaultParameterSetName='Full')]
param(
    [Parameter(ParameterSetName='Scoped')][switch]$Scoped,
    [Parameter(ParameterSetName='Full')][switch]$Full,
    [Parameter(ParameterSetName='Smoke')][switch]$Smoke,
    [string]$BaseImage='super-claude:latest'
)
$ErrorActionPreference = 'Stop'
$mode = $PSCmdlet.ParameterSetName.ToLowerInvariant()
python "$PSScriptRoot/dev-test.py" $mode --base $BaseImage
exit $LASTEXITCODE
