#requires -Version 7
# Create one disposable clone, never modify or revert an existing VM.
[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)][string]$Vmrun,
    [Parameter(Mandatory)][string]$Baseline,
    [Parameter(Mandatory)][string]$Snapshot,
    [Parameter(Mandatory)][string]$Destination,
    [switch]$Start
)
$ErrorActionPreference = 'Stop'
$source = (Resolve-Path -LiteralPath $Baseline).Path
$target = [IO.Path]::GetFullPath($Destination)
if ([IO.Path]::GetExtension($source) -ne '.vmx' -or (Test-Path -LiteralPath $target) -or
    !$Snapshot.Trim() -or $target.StartsWith((Split-Path $source) + '\',[StringComparison]::OrdinalIgnoreCase)) {
    throw 'A separate unused destination and explicit Windows baseline snapshot are required'
}
$tool = (Resolve-Path -LiteralPath $Vmrun).Path
if ((Split-Path $tool -Leaf) -ne 'vmrun.exe') { throw 'Expected VMware vmrun.exe' }
if (!(Select-String -LiteralPath $source -Pattern '^\s*guestOS\s*=\s*"(windows(9|10|11)|winnext).*64"' -Quiet)) {
    throw 'Only dedicated Windows 10/11 x64 baselines are allowed'
}
if (!$PSCmdlet.ShouldProcess($target, "Clone Windows snapshot $Snapshot")) { return }
$snapshots = & $tool -T ws listSnapshots $source
if ($LASTEXITCODE -or $Snapshot -notin @($snapshots | Select-Object -Skip 1)) { throw 'Missing snapshot' }
New-Item -ItemType Directory -Path $target -ErrorAction Stop | Out-Null
$vm = Join-Path $target 'aisc-disposable.vmx'
& $tool -T ws clone $source $vm full "-snapshot=$Snapshot"
if ($LASTEXITCODE -or !(Test-Path -LiteralPath $vm -PathType Leaf)) { throw 'Clone failed' }
$settings = [ordered]@{
    'displayName'='AISC-disposable'
    'vhv.enable'='TRUE'
    'isolation.tools.copy.disable'='TRUE'
    'isolation.tools.paste.disable'='TRUE'
    'isolation.tools.dnd.disable'='TRUE'
    'isolation.tools.hgfs.disable'='TRUE'
    'sharedFolder.maxNum'='0'
    'usb.generic.autoconnect'='FALSE'
    'mks.enable3d'='TRUE'
}
$lines = Get-Content -LiteralPath $vm
if ($lines -match '^\s*\.encoding\s*=\s*"(?!UTF-8")') { throw 'Prepare a UTF-8 baseline VMX' }
$updated = @(foreach ($line in $lines) {
    if ($line -match '^\s*([^=\s]+)\s*=' -and ($settings.Contains($Matches[1]) -or $Matches[1] -match '^sharedFolder\d+\.')) { continue }
    $line
})
foreach ($key in $settings.Keys) { $updated += "$key = ""$($settings[$key])""" }
Set-Content -LiteralPath $vm -Value $updated -Encoding utf8NoBOM
Write-Output "Disposable guest: $vm"
if ($Start) {
    & $tool -T ws start $vm gui
    if ($LASTEXITCODE) { throw 'Guest start failed' }
}
