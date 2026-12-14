#requires -Version 7
# Read-only. No installation, fault injection, clipboard access or VM changes.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^\d+\.\d+\.\d+-preview\.[1-9]\d*$')][string]$Version,
    [string]$GuestUUID,
    [switch]$IsolatedClipboard,
    [string]$InstallDir = 'C:\AISC Workbench'
)
$ErrorActionPreference = 'Stop'
$ready = $false
$reason = 'No dedicated baseline supplied'
if ($GuestUUID) {
    try {
        & "$PSScriptRoot/environment.ps1" -GuestUUID $GuestUUID
        $ready = $true
        $reason = 'VM and idle engine verified'
    } catch { $reason = 'VM or Docker preflight failed' }
}
$scenarios = [ordered]@{
    Fresh = 'MISSING_ENV'
    Recovery = 'MISSING_ENV'
    ImageRetry = 'MISSING_ENV'
    LowSpace = 'MISSING_ENV'
}
if ($ready) {
    if ($InstallDir -notmatch '^[A-Z]:\\AISC Workbench$') { throw 'Dedicated guest location required' }
    if (!(Test-Path -LiteralPath ($InstallDir.Substring(0,3)))) { throw 'Missing guest drive' }
    if (!(Test-Path -LiteralPath $InstallDir)) {
        $scenarios.Fresh = 'AUTH_REQUIRED'
        $volume = Get-Volume -DriveLetter $InstallDir[0] -ErrorAction SilentlyContinue
        if ($volume.FileSystemLabel -eq 'AISC-QA' -and $volume.SizeRemaining -le 256MB -and
            !$InstallDir.StartsWith($env:SystemDrive)) { $scenarios.LowSpace = 'AUTH_REQUIRED' }
    } elseif (Test-Path -LiteralPath "$InstallDir/workbench.exe") {
        $scenarios.ImageRetry = 'AUTH_REQUIRED'
        if ($IsolatedClipboard) { $scenarios.Recovery = 'AUTH_REQUIRED' }
    }
}
[ordered]@{
    version = $Version
    checked = (Get-Date).ToUniversalTime().ToString('o')
    environment = $reason
    readOnlyPreflight = if ($ready) {'READY'} else {'MISSING_ENV'}
    scenarios = $scenarios
    fallback = 'CI install/upgrade reports only. Record remaining gaps for a maintainer decision.'
} | ConvertTo-Json
