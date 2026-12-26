#requires -Version 7
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Preflight','Fresh','Recovery','ImageRetry','LowSpace')][string]$Scenario,
    [Parameter(Mandatory)][string]$Installer,
    [Parameter(Mandatory)][string]$OutputDir,
    [Parameter(Mandatory)][string]$GuestUUID,
    [string]$InstallDir = 'C:\AISC Workbench',
    [string]$Decision,
    [string]$Commit,
    [string]$RunId,
    [string]$RunAttempt,
    [string]$ManifestSha256,
    [string]$FreshReport,
    [switch]$IsolatedClipboard,
    [switch]$Execute
)
$ErrorActionPreference = 'Stop'
& "$PSScriptRoot/environment.ps1" -GuestUUID $GuestUUID
$exe = (Resolve-Path -LiteralPath $Installer).Path
$directory = Split-Path -LiteralPath $exe
$manifest = Get-Content -LiteralPath (Join-Path $directory 'candidate.json') -Raw | ConvertFrom-Json
if ($manifest.workbench_version -or $Commit -or $RunId -or $RunAttempt -or $ManifestSha256) {
    # Supply these independently from the trusted Actions run, never from the download.
    if ($Commit -cnotmatch '^[a-f0-9]{40}$' -or $RunId -notmatch '^[1-9]\d*$' -or
        $RunAttempt -notmatch '^[1-9]\d*$' -or $ManifestSha256 -cnotmatch '^[a-f0-9]{64}$') {
        throw 'Internal candidate requires Commit, RunId, RunAttempt and ManifestSha256'
    }
    python "$PSScriptRoot/../../nsis-candidate.py" verify $directory --commit $Commit --run-id $RunId --run-attempt $RunAttempt --manifest-sha256 $ManifestSha256
    if ($LASTEXITCODE -or (Split-Path $exe -Leaf) -cne $manifest.installer) { throw 'Internal candidate mismatch' }
    $version = $manifest.workbench_version
    $digest = $manifest.installer_sha256
    if ($version -cnotmatch '^(\d+\.\d+\.\d+)-internal\.[1-9]\d*$') { throw 'Invalid internal version' }
} else {
    $version = $manifest.version
    $digest = $manifest.sha256
    if ($version -cnotmatch '^(\d+\.\d+\.\d+)-preview\.[1-9]\d*$') { throw 'Invalid preview version' }
    if ((Get-FileHash -LiteralPath $exe).Hash -ne $digest -or
        (Split-Path $exe -Leaf) -ne "AISC-Workbench-$version-setup.exe" -or
        (Get-Content -LiteralPath "$exe.sha256" -Raw).Trim() -ne "$digest  $(Split-Path $exe -Leaf)" -or
        (git rev-parse "refs/tags/v$version^{commit}") -ne $manifest.commit -or $LASTEXITCODE) { throw 'Candidate mismatch' }
}
$plan = "docs/plans/$($Matches[1])-dev-plans"
$migration = [version]$Matches[1] -ge [version]'2.2.3'
if ($Scenario -eq 'Preflight' -or !$Execute) { Write-Output "Preflight OK $version $Scenario. No changes."; return }
. "$PSScriptRoot/registration.ps1"
if ((Get-GuestScenario $version $InstallDir $IsolatedClipboard) -ne $Scenario) {
    throw 'Guest drive, registration, installed version, clipboard or image does not match scenario'
}
if ($Scenario -ne 'Recovery') {
    if (!$Decision) { throw 'Explicit guest installation decision required' }
    $scope = $InstallDir.Replace('\','/')
    $kind = 'upgrade'
    if ($RunId) {
        $kind = 'guest'
        $scope = "$($Scenario):$scope"
    }
    python "$PSScriptRoot/../decision.py" $plan $Decision $kind $version $scope
    if ($LASTEXITCODE) { throw 'Unauthorized guest target' }
}
$record = [ordered]@{scenario=$Scenario;version=$version;commit=$manifest.commit;sha256=$digest;status='FAIL'}
if ($RunId) {
    $record.installer = $manifest.installer
    $record.install_dir = $InstallDir
    $record.run_id = $RunId
    $record.run_attempt = $RunAttempt
    $record.manifest_sha256 = $ManifestSha256
}

function Get-VerifiedWorkbenchDigest {
    # Same staged resource table as the isolated Windows migration job.
    foreach ($file in $manifest.resources.PSObject.Properties) {
        $path = Join-Path $InstallDir $file.Name
        if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $file.Value) {
            throw "Installed resource mismatch: $($file.Name)"
        }
    }
    $hash = (Get-FileHash -LiteralPath "$InstallDir\workbench.exe" -Algorithm SHA256).Hash
    if ($hash -notmatch '^[a-f0-9]{64}$') { throw 'Installed program digest unavailable' }
    return $hash.ToLowerInvariant()
}

if ($RunId -and $Scenario -eq 'Recovery') {
    if (!$FreshReport) { throw 'Internal recovery requires the Fresh guest.json' }
    $fresh = Get-Content -LiteralPath $FreshReport -Raw | ConvertFrom-Json -AsHashtable
    # Fresh is PENDING only after the installer and full installed checks finish.
    if ($fresh.scenario -cne 'Fresh' -or $fresh.status -cne 'PENDING' -or
        $fresh.exitCode -isnot [long] -or $fresh.exitCode -ne 0) {
        throw 'Missing successful Fresh installation'
    }
    $record.workbench_sha256 = Get-VerifiedWorkbenchDigest
    foreach ($field in 'version','sha256','commit','installer','install_dir','run_id','run_attempt',
                       'manifest_sha256','workbench_sha256') {
        if ($fresh[$field] -isnot [string] -or $fresh[$field] -cne $record[$field]) {
            throw "Fresh identity mismatch: $field"
        }
    }
}
New-Item -ItemType Directory -Path $OutputDir -ErrorAction Stop | Out-Null
$oldFlag=$env:AISC_DISPOSABLE_GUEST
$oldId=$env:AISC_GUEST_UUID
$env:AISC_DISPOSABLE_GUEST='YES'
$env:AISC_GUEST_UUID=$GuestUUID
try {
    if ($Scenario -eq 'Recovery') {
        foreach ($renderer in 'DOM','WebGL') {
            python -B scripts/acceptance/desktop/run.py $InstallDir $exe "$OutputDir/$renderer" --visible --renderer $renderer --auto-recovery --test-clipboard
            if ($LASTEXITCODE) { throw "Recovery failed: $renderer" }
        }
    } else {
        if ($Scenario -eq 'ImageRetry' -and $migration) {
            # The new installer never rebuilds a retained image. Start with a missing
            # test tag so the app can exercise the initial build and Rebuild action.
            Write-Output 'Confirm removal of the previous installation. Keep data and toolchains.'
            $remove = Start-Process -FilePath $exe -PassThru -Wait -ArgumentList "/D=$InstallDir"
            $record.uninstallExitCode = $remove.ExitCode
            if ($remove.ExitCode) { throw 'Uninstall failed' }
            foreach ($name in 'workbench.exe','aisc.exe','uninstall.exe','uninstall-ui.exe') {
                if (Test-Path -LiteralPath "$InstallDir\$name") { throw 'Incomplete uninstall' }
            }
            if (Get-RegisteredInstallation) { throw 'Uninstall registration remains' }
            if ((Read-Host 'Type INSTALL to launch a separate installation') -cne 'INSTALL') {
                throw 'Separate installation not confirmed'
            }
            & "$PSScriptRoot/environment.ps1" -GuestUUID $GuestUUID
            if ((Get-FileHash -LiteralPath $exe).Hash -ne $digest) { throw 'Installer changed' }
        } elseif ($Scenario -eq 'ImageRetry') {
            $record.oldImage = docker image inspect super-claude:latest --format '{{.Id}}'
            if ($LASTEXITCODE) { throw 'Missing baseline image' }
            Write-Output 'Stop this guest Docker Desktop during the rebuild, then dismiss the failure dialog.'
        }
        $proc = Start-Process -FilePath $exe -PassThru -Wait -ArgumentList "/D=$InstallDir"
        $record.exitCode = $proc.ExitCode
        if ($Scenario -eq 'LowSpace') {
            if (!$proc.ExitCode -or (Test-Path "$InstallDir/workbench.exe")) { throw 'Unexpected low-space result' }
        } else {
            if ($proc.ExitCode -or (Get-Item "$InstallDir/workbench.exe").VersionInfo.ProductVersion -ne $version) { throw 'Unexpected installation result' }
            if ($RunId -and $Scenario -eq 'Fresh') {
                $record.workbench_sha256 = Get-VerifiedWorkbenchDigest
            }
            if ($Scenario -eq 'ImageRetry' -and $migration) {
                Write-Output 'Open the installed Workbench. Start the missing image build, interrupt Docker in this disposable VM during the build and capture the failure and Rebuild action.'
                if ((Read-Host 'Type FAILED only after observing the build failure and Rebuild action') -cne 'FAILED') {
                    throw 'Missing failure evidence'
                }
                $record.firstBuild = 'FAIL'
                if ((Get-Item -LiteralPath "$InstallDir/workbench.exe").VersionInfo.ProductVersion -ne $version) {
                    throw 'Program not retained after failure'
                }
                Write-Output 'Restart Docker, choose Rebuild for the same tag, verify the restored workspace marker, capture the result and fully exit Workbench.'
                if ((Read-Host 'Type REBUILT only after verifying recovery') -cne 'REBUILT') {
                    throw 'Retry not confirmed'
                }
                $record.retry = 'REBUILT'
                & "$PSScriptRoot/environment.ps1" -GuestUUID $GuestUUID
            } elseif ($Scenario -eq 'Fresh' -and $migration) {
                $image = docker image ls -q super-claude:latest
                if ($LASTEXITCODE) { throw 'Could not check installed image' }
                if (!$image) {
                    Read-Host 'Open the installed Workbench, build the missing image, fully exit and press Enter'
                }
                & "$PSScriptRoot/environment.ps1" -GuestUUID $GuestUUID
            } elseif ($Scenario -eq 'ImageRetry') {
                if ((Get-ItemProperty 'HKCU:/Software/aisc/AISC Workbench').DockerHint -ne 'rebuild_pending') { throw 'Missing pending retry' }
                Read-Host 'Restart guest Docker Desktop and press Enter'
                if ((docker image inspect super-claude:latest --format '{{.Id}}') -ne $record.oldImage) { throw 'Old image lost' }
                Read-Host 'Cancel once, restart, confirm retry, reopen workspace, verify marker and close Workbench. Press Enter'
                if ((Get-ItemProperty 'HKCU:/Software/aisc/AISC Workbench').DockerHint -ne 'rebuild_complete') { throw 'Retry incomplete' }
            }
            pwsh -NoProfile -File scripts/acceptance/preview.ps1 -InstallDir $InstallDir -Installer $exe -Full > "$OutputDir/first.json"
            if ($LASTEXITCODE) { throw 'Installed checks failed' }
        }
    }
    $record.status='PENDING'
} finally {
    $env:AISC_DISPOSABLE_GUEST=$oldFlag
    $env:AISC_GUEST_UUID=$oldId
    $record | ConvertTo-Json | Set-Content -LiteralPath "$OutputDir/guest.json"
}
