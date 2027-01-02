#requires -Version 7
# Read-only. No installation, fault injection, clipboard access or VM changes.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^\d+\.\d+\.\d+-(preview|internal)\.[1-9]\d*$')][string]$Version,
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
    . "$PSScriptRoot/registration.ps1"
    $available = Get-GuestScenario $Version $InstallDir $IsolatedClipboard
    if ($available) { $scenarios[$available] = 'AUTH_REQUIRED' }
}
[ordered]@{
    version = $Version
    checked = (Get-Date).ToUniversalTime().ToString('o')
    environment = $reason
    readOnlyPreflight = if ($ready) {'READY'} else {'MISSING_ENV'}
    scenarios = $scenarios
    fallback = 'CI install and migration reports only. Record remaining gaps for a maintainer decision.'
} | ConvertTo-Json
