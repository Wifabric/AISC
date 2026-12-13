#requires -Version 7
<#
.SYNOPSIS
Read-only acceptance for a Windows installation and its local workstation image.
.EXAMPLE
./scripts/acceptance/preview.ps1 -InstallDir 'E:\AISC Workbench' -Installer $installer -Full > report.json
.DESCRIPTION
Requires the adjacent .exe.sha256, pwsh, Python 3.11+ with pytest, Docker Desktop
(Linux containers) and a prebuilt local image. No setup, downloads or real accounts.
-Full adds two 120-second Codex startup fallback probes.
Writes JSON to stdout. A failed check exits nonzero. Use a fresh file for redirection.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$InstallDir,
    [Parameter(Mandatory)][string]$Installer,
    [string]$Image = 'super-claude:latest',
    [string]$Previous,
    [ValidateSet('none','files','config','dependency')][string]$Intervention = 'none',
    [switch]$Full
)
$ErrorActionPreference = 'Stop'
$options = @($InstallDir, $Installer, $Image)
if ($Previous) { $options += @('--previous', $Previous) }
$options += @('--intervention', $Intervention)
if ($Full) { $options += '--full' }
python -B "$PSScriptRoot/collect_evidence.py" @options
exit $LASTEXITCODE
