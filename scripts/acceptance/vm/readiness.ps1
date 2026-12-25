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
    $keys = @(Get-RegisteredInstallation)
    $migration = [version]($Version.Split('-')[0]) -ge [version]'2.2.3'
    if ($InstallDir -notmatch '^[A-Z]:\\AISC Workbench$') { throw 'Dedicated guest location required' }
    if (!(Test-Path -LiteralPath ($InstallDir.Substring(0,3)))) { throw 'Missing guest drive' }
    if (!$keys.Count -and !(Test-Path -LiteralPath $InstallDir)) {
        $volume = Get-Volume -DriveLetter $InstallDir[0] -ErrorAction SilentlyContinue
        if ($volume.FileSystemLabel -eq 'AISC-QA' -and $volume.SizeRemaining -le 256MB -and
            !$InstallDir.StartsWith($env:SystemDrive)) {
            $scenarios.LowSpace = 'AUTH_REQUIRED'
        } else { $scenarios.Fresh = 'AUTH_REQUIRED' }
    } elseif ($keys.Count -eq 1 -and (Test-Path -LiteralPath "$InstallDir/workbench.exe") -and
        (Get-ItemProperty -LiteralPath $keys[0]).InstallLocation.Trim('"').TrimEnd('\') -eq $InstallDir) {
        $product = (Get-Item -LiteralPath "$InstallDir/workbench.exe").VersionInfo.ProductVersion
        $image = docker image ls -q super-claude:latest
        if (!$LASTEXITCODE) {
            if ($IsolatedClipboard -and $product -eq $Version -and $image) { $scenarios.Recovery = 'AUTH_REQUIRED' }
            if ($product -ne $Version -and ($migration -eq (!$image))) { $scenarios.ImageRetry = 'AUTH_REQUIRED' }
        }
    }
}
[ordered]@{
    version = $Version
    checked = (Get-Date).ToUniversalTime().ToString('o')
    environment = $reason
    readOnlyPreflight = if ($ready) {'READY'} else {'MISSING_ENV'}
    scenarios = $scenarios
    fallback = 'CI install and migration reports only. Record remaining gaps for a maintainer decision.'
} | ConvertTo-Json
