#requires -Version 7
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Preflight','Fresh','Recovery','ImageRetry','LowSpace')][string]$Scenario,
    [Parameter(Mandatory)][string]$Installer,
    [Parameter(Mandatory)][string]$OutputDir,
    [Parameter(Mandatory)][string]$GuestUUID,
    [string]$InstallDir = 'C:\AISC Workbench',
    [string]$Decision,
    [switch]$Execute
)
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or $env:GITHUB_ACTIONS -or $env:SESSIONNAME -ne 'Console') { throw 'Interactive Windows VM console only' }
$machine = Get-CimInstance Win32_ComputerSystem
$id = (Get-CimInstance Win32_ComputerSystemProduct).UUID
if ($machine.Model -notmatch 'VMware' -or $id -ne $GuestUUID -or $id -notmatch '^[a-f0-9-]{36}$') { throw 'Wrong guest identity' }
if ($env:DOCKER_HOST -or $env:DOCKER_CONTEXT -or (docker context show) -ne 'desktop-linux' -or
    (docker context inspect desktop-linux --format '{{.Endpoints.docker.Host}}') -ne 'npipe:////./pipe/dockerDesktopLinuxEngine') {
    throw 'Dedicated local Docker Desktop engine required'
}
if ((docker info --format '{{.OSType}}') -ne 'linux' -or (docker ps -q) -or $LASTEXITCODE -or (Get-Process workbench -ErrorAction SilentlyContinue)) {
    throw 'Need idle local Linux engine and closed Workbench'
}
$exe = (Resolve-Path -LiteralPath $Installer).Path
$manifest = Get-Content (Join-Path (Split-Path $exe) 'candidate.json') -Raw | ConvertFrom-Json
$version = $manifest.version
if ($version -notmatch '^(\d+\.\d+\.\d+)-preview\.[1-9]\d*$') { throw 'Invalid candidate version' }
$plan = "docs/plans/$($Matches[1])-dev-plans"
if ((Get-FileHash -LiteralPath $exe).Hash -ne $manifest.sha256 -or
    (Split-Path $exe -Leaf) -ne "AISC-Workbench-$version-setup.exe" -or
    (Get-Content -LiteralPath "$exe.sha256" -Raw).Trim() -ne "$($manifest.sha256)  $(Split-Path $exe -Leaf)" -or
    (git rev-parse "refs/tags/v$version^{commit}") -ne $manifest.commit -or $LASTEXITCODE) { throw 'Candidate mismatch' }
if ($Scenario -eq 'Preflight' -or !$Execute) { Write-Output "Preflight OK $version $Scenario. No changes."; return }
if ($InstallDir -notmatch '^[A-Z]:\\AISC Workbench$') { throw 'Dedicated guest location required' }
if ($Scenario -in 'Fresh','LowSpace' -and (Test-Path -LiteralPath $InstallDir)) { throw 'Empty guest required' }
if ($Scenario -eq 'ImageRetry' -and !(Test-Path "$InstallDir/workbench.exe")) { throw 'Install baseline first' }
if ($Scenario -ne 'Recovery') {
    if (!$Decision) { throw 'Explicit guest installation decision required' }
    python scripts/acceptance/decision.py $plan $Decision upgrade $version ($InstallDir.Replace('\','/'))
    if ($LASTEXITCODE) { throw 'Unauthorized guest target' }
}
if ($Scenario -eq 'LowSpace') {
    $vol = Get-Volume -DriveLetter $InstallDir[0]
    if ($vol.FileSystemLabel -ne 'AISC-QA' -or $vol.SizeRemaining -gt 256MB -or $InstallDir.StartsWith($env:SystemDrive)) {
        throw 'Provide a separate capped test drive labelled AISC-QA'
    }
}
New-Item -ItemType Directory -Path $OutputDir -ErrorAction Stop | Out-Null
$oldFlag=$env:AISC_DISPOSABLE_GUEST
$oldId=$env:AISC_GUEST_UUID
$env:AISC_DISPOSABLE_GUEST='YES'
$env:AISC_GUEST_UUID=$id
$record = [ordered]@{scenario=$Scenario;version=$version;commit=$manifest.commit;sha256=$manifest.sha256;status='FAIL'}
try {
    if ($Scenario -eq 'Recovery') {
        foreach ($renderer in 'DOM','WebGL') {
            python -B scripts/acceptance/desktop/run.py $InstallDir $exe "$OutputDir/$renderer" --visible --renderer $renderer --auto-recovery --test-clipboard
            if ($LASTEXITCODE) { throw "Recovery failed: $renderer" }
        }
    } else {
        if ($Scenario -eq 'ImageRetry') {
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
            if ($Scenario -eq 'ImageRetry') {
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
