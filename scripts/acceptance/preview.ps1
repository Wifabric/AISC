#requires -Version 7
<#
.SYNOPSIS
Read-only acceptance for a Windows installation and its local workstation image.
.EXAMPLE
./scripts/acceptance/preview.ps1 -InstallDir 'E:\AISC Workbench' -Installer .\AISC-Workbench-2.2.2-preview.4-setup.exe -Full > report.json
.DESCRIPTION
Requires the adjacent .exe.sha256, pwsh, Python 3.11+ with pytest, Docker Desktop
(Linux containers) and a prebuilt local image. No setup, downloads or real accounts.
-Full adds actual 10/120/600 second deadlines and two Codex startup timeouts.
Writes JSON to stdout. A failed check exits nonzero. Use a fresh file for redirection.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$InstallDir,
    [Parameter(Mandatory)][string]$Installer,
    [string]$Image = 'super-claude:latest',
    [switch]$Full
)
$ErrorActionPreference = 'Stop'
$options = @($InstallDir, $Installer, $Image)
if ($Full) { $options += '--full' }
python -B "$PSScriptRoot/collect_evidence.py" @options
exit $LASTEXITCODE
