#requires -Version 7
# Export an offline lab checkpoint. Never restore or boot the baseline.
[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)][guid]$BaselineId,
    [Parameter(Mandatory)][ValidateNotNullOrEmpty()][string]$Checkpoint,
    [Parameter(Mandatory)][string]$Destination
)
$ErrorActionPreference = 'Stop'
if (!$IsWindows) { throw 'Requires Windows with the Hyper-V PowerShell module' }
if ($Destination -notmatch '^[a-z]:[\\/]' -or $Destination.Substring(2) -match '[:*?\[\]]') {
    throw 'Use an absolute local destination without wildcards'
}
$target = [IO.Path]::GetFullPath($Destination).TrimEnd('\')
if ((Test-Path -LiteralPath $target) -or !$target -or
    !(Test-Path -LiteralPath (Split-Path $target) -PathType Container)) {
    throw 'Use an unused destination under an existing directory'
}
for ($dir = Get-Item -LiteralPath (Split-Path $target); $dir; $dir = $dir.Parent) {
    if ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Destination must not traverse reparse points'
    }
}
$baseline = Get-VM -Id $BaselineId
if ($baseline.Id -ne $BaselineId -or $baseline.Generation -ne 2 -or
    $baseline.Name -notmatch '^AISC-QA-[\w-]+$') {
    throw 'Expected a dedicated AISC-QA-* generation 2 VM'
}
if ($target.StartsWith($baseline.Path.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Use a separate destination outside the baseline'
}
$points = @(Get-VMSnapshot -VM $baseline | Where-Object Name -CEQ $Checkpoint)
if ($points.Count -ne 1) { throw 'Expected exactly one matching checkpoint' }
$point = $points[0]
if ($baseline.State -ne 'Off' -or $point.State -ne 'Off' -or $point.VMId -ne $BaselineId) {
    throw 'Expected offline baseline and offline checkpoint of that VM'
}

function Assert-IsolatedHardware([hashtable]$Source, [string]$DiskRoot) {
    if (Get-VMNetworkAdapter @Source | Where-Object SwitchName) { throw 'Disconnect network first' }
    if (Get-VMDvdDrive @Source | Where-Object Path) { throw 'Detach DVD media first' }
    $drives = @(Get-VMHardDiskDrive @Source)
    if (!$drives.Count -or ($drives | Where-Object {
        $_.SupportPersistentReservations -or $_.Path -notmatch '^[a-z]:\\.+\.a?vhdx$'
    })) { throw 'Only local, unshared virtual disks are allowed' }
    foreach ($drive in $drives) {
        if ($DiskRoot -and ![IO.Path]::GetFullPath($drive.Path).StartsWith(
            "$DiskRoot\", [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Imported disk outside the clone'
        }
    }
}
Assert-IsolatedHardware @{VMSnapshot=$point}
if (!$PSCmdlet.ShouldProcess($target, "Copy $($baseline.Name) checkpoint $Checkpoint")) { return }
# Reserve the directory without -Force. Retain the export and any incomplete
# copy on failure for inspection. Do not guess which VM or files to remove.
$export = Join-Path $target 'export'
$copy = Join-Path $target 'guest'
$disks = Join-Path $copy 'disks'
foreach ($path in $target,$export,$copy,$disks) {
    New-Item -ItemType Directory -Path $path | Out-Null
}
Export-VMSnapshot -VMSnapshot $point -Path $export
$config = @(Get-ChildItem -LiteralPath $export -File -Recurse -Filter '*.vmcx' |
    Where-Object { $_.Directory.Name -eq 'Virtual Machines' })
if ($config.Count -ne 1) { throw 'Expected one exported VM configuration' }
$existing = @(Get-VM | Select-Object -ExpandProperty Id)
$clone = Import-VM -Path $config[0].FullName -Copy -GenerateNewId -VirtualMachinePath $copy `
    -VhdDestinationPath $disks -SnapshotFilePath $copy -SmartPagingFilePath $copy
if (!$clone.Id -or $clone.Id -eq $BaselineId -or $clone.Id -in $existing -or $clone.State -ne 'Off') {
    throw 'Import did not yield a new VM in the Off state'
}
Rename-VM -VM $clone -NewName "AISC-disposable-$($clone.Id)"
Set-VM -VM $clone -StaticMemory -AutomaticStartAction Nothing -AutomaticCheckpointsEnabled $false
Set-VMProcessor -VM $clone -ExposeVirtualizationExtensions $true
$guest = Get-VM -Id $clone.Id
if ($guest.State -ne 'Off' -or $guest.AutomaticStartAction -ne 'Nothing' -or
    $guest.DynamicMemoryEnabled -ne $false -or !(Get-VMProcessor -VM $guest).ExposeVirtualizationExtensions) {
    throw 'VM isolation check failed. Leave the clone off for inspection.'
}
Assert-IsolatedHardware @{VM=$guest} $disks
Write-Output "Offline clone $($guest.Name). Use VMConnect basic session only, with no clipboard sharing."
