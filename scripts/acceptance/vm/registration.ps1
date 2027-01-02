function Get-RegisteredInstallation {
    foreach ($hive in 'HKCU:', 'HKLM:') {
        $key = "$hive\Software\Microsoft\Windows\CurrentVersion\Uninstall\AISC Workbench"
        if (Test-Path -LiteralPath $key) { $key }
    }
}

# Re-evaluate on execution. A prior readiness report never authorizes a launch.
function Get-GuestScenario([string]$Version, [string]$InstallDir, [bool]$IsolatedClipboard) {
    if ($InstallDir -notmatch '^[A-Z]:\\AISC Workbench$') { throw 'Dedicated guest location required' }
    if (!(Test-Path -LiteralPath ($InstallDir.Substring(0,3)))) { throw 'Missing guest drive' }
    $keys = @(Get-RegisteredInstallation)
    if (!$keys.Count -and !(Test-Path -LiteralPath $InstallDir)) {
        $vol = Get-Volume -DriveLetter $InstallDir[0] -ErrorAction SilentlyContinue
        if (!$vol -or $null -eq $vol.SizeRemaining) { return }
        if ($vol.FileSystemLabel -eq 'AISC-QA') {
            if ($vol.SizeRemaining -le 256MB -and !$InstallDir.StartsWith($env:SystemDrive, [StringComparison]::OrdinalIgnoreCase)) {
                return 'LowSpace'
            }
        } elseif ($vol.SizeRemaining -gt 256MB) { return 'Fresh' }
        return
    }
    if ($keys.Count -ne 1 -or !(Test-Path -LiteralPath "$InstallDir/workbench.exe")) { return }
    $location = (Get-ItemProperty -LiteralPath $keys[0]).InstallLocation
    if (!$location -or $location.Trim('"').TrimEnd('\') -ne $InstallDir) { return }
    $installed = (Get-Item -LiteralPath "$InstallDir/workbench.exe").VersionInfo.ProductVersion
    $tag = docker image ls -q super-claude:latest
    if ($LASTEXITCODE) { return }
    if ($IsolatedClipboard -and $installed -ceq $Version -and $tag) { return 'Recovery' }
    if ($installed -cnotmatch '^\d+\.\d+\.\d+(-(preview|internal)\.[1-9]\d*)?$' -or
        !($installed -as [semver]) -or [semver]$installed -ge [semver]$Version) { return }
    $migration = [version]($Version.Split('-')[0]) -ge [version]'2.2.3'
    if ($migration -eq (!$tag)) { return 'ImageRetry' }
}
