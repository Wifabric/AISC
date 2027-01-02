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

function Assert-LocalItem([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    if (!$item -or $item.LinkType -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Unexpected link or missing clone item: $Path"
    }
}

function Assert-IsolatedHardware([hashtable]$Source, [string]$DiskRoot) {
    if (Get-VMNetworkAdapter @Source | Where-Object SwitchName) { throw 'Disconnect network first' }
    if (Get-VMDvdDrive @Source | Where-Object Path) { throw 'Detach DVD media first' }
    $drives = @(Get-VMHardDiskDrive @Source)
    if (!$drives.Count -or ($drives | Where-Object {
        $_.SupportPersistentReservations -or $_.Path -notmatch '^[a-z]:\\.+\.a?vhdx$'
    })) { throw 'Only local, unshared virtual disks are allowed' }
    if (@($drives.Path | Sort-Object -Unique).Count -ne $drives.Count) {
        throw 'Duplicate VM disk path'
    }
    foreach ($drive in $drives) {
        if (!$DiskRoot) { continue }
        $path = [IO.Path]::GetFullPath($drive.Path)
        if ([IO.Path]::GetDirectoryName($path) -ne $DiskRoot) {
            throw 'Imported disk outside the clone'
        }
        Assert-LocalItem $path
        $vhd = Get-VHD -Path $path
        if ($vhd.Path -ne $path -or $vhd.VhdType -notin 'Dynamic','Fixed' -or
            $vhd.ParentPath -or $vhd.Attached -ne $false -or !(Test-VHD -Path $path)) {
            throw 'Imported disk is not a valid standalone offline copy. Export retained.'
        }
    }
    return $drives.Count
}

function Get-ExportManifest([string]$Root, [string]$Name) {
    Assert-LocalItem $Root
    $files = @{}
    foreach ($item in Get-ChildItem -LiteralPath $Root -Recurse -Force) {
        Assert-LocalItem $item.FullName
        $rel = [IO.Path]::GetRelativePath($Root, $item.FullName)
        if ($item.PSIsContainer) {
            if ($rel -notin $Name,"$Name\Virtual Machines","$Name\Virtual Hard Disks","$Name\Snapshots") {
                throw "Unexpected directory in export: $rel"
            }
        } elseif (($item.DirectoryName -eq "$Root\$Name\Virtual Machines" -and
                   $item.Extension -in '.vmcx','.vmgs','.vmrs') -or
                  ($item.DirectoryName -eq "$Root\$Name\Virtual Hard Disks" -and
                   $item.Extension -eq '.vhdx')) {
            $files.Add($item.FullName, $item.Length)
        } else {
            throw "Unexpected file in export: $rel"
        }
    }
    return $files
}

$sourceCount = Assert-IsolatedHardware @{VMSnapshot=$point}
if (!$PSCmdlet.ShouldProcess($target, "Copy $($baseline.Name) checkpoint $Checkpoint and discard the verified temporary export")) { return }
# Reserve the directory without -Force. Retain the export and any incomplete
# copy on failure for inspection. Do not guess which VM or files to remove.
$export = Join-Path $target 'export'
$copy = Join-Path $target 'guest'
$disks = Join-Path $copy 'disks'
foreach ($path in $target,$export,$copy,$disks) {
    New-Item -ItemType Directory -Path $path | Out-Null
}
Export-VMSnapshot -VMSnapshot $point -Path $export
$manifest = Get-ExportManifest $export $baseline.Name
$config = @($manifest.Keys | Where-Object { $_ -like '*.vmcx' })
if ($config.Count -ne 1) { throw 'Expected one exported VM configuration' }
$existing = @(Get-VM | Select-Object -ExpandProperty Id)
$clone = Import-VM -Path $config[0] -Copy -GenerateNewId -VirtualMachinePath $copy `
    -VhdDestinationPath $disks -SnapshotFilePath $copy -SmartPagingFilePath $copy
if (!$clone.Id -or $clone.Id -eq $BaselineId -or $clone.Id -in $existing -or $clone.State -ne 'Off') {
    throw 'Import did not yield a new VM in the Off state'
}
Rename-VM -VM $clone -NewName "AISC-disposable-$($clone.Id)"
Set-VM -VM $clone -StaticMemory -AutomaticStartAction Nothing -AutomaticCheckpointsEnabled $false
Set-VMProcessor -VM $clone -ExposeVirtualizationExtensions $true
$guest = Get-VM -Id $clone.Id
if ($guest.Id -ne $clone.Id -or $guest.Name -ne "AISC-disposable-$($clone.Id)" -or
    $guest.State -ne 'Off' -or $guest.AutomaticStartAction -ne 'Nothing' -or
    $guest.AutomaticCheckpointsEnabled -ne $false -or
    $guest.Path -ne $copy -or $guest.SnapshotFileLocation -ne $copy -or $guest.SmartPagingFilePath -ne $copy -or
    $guest.DynamicMemoryEnabled -ne $false -or !(Get-VMProcessor -VM $guest).ExposeVirtualizationExtensions) {
    throw 'VM isolation check failed. Leave the clone off for inspection.'
}
foreach ($dir in $target,$copy,$disks) { Assert-LocalItem $dir }
$guestCount = Assert-IsolatedHardware @{VM=$guest} $disks
if ($guestCount -ne $sourceCount -or @($manifest.Keys | Where-Object { $_ -like '*.vhdx' }).Count -ne $sourceCount) {
    throw 'Unexpected disk count after import. Export retained.'
}

# Only this invocation's export is disposable. Do not recurse through a tree
# that may have changed during import, or clean up on an error path.
$current = Get-ExportManifest $export $baseline.Name
if ($current.Count -ne $manifest.Count) { throw 'Export contents changed during import' }
foreach ($path in $manifest.Keys) {
    if (!$current.ContainsKey($path) -or $current[$path] -ne $manifest[$path]) {
        throw 'Export contents changed during import'
    }
    if ($path -like '*.vhdx') {
        $disk = Get-VHD -Path $path
        if ($disk.Path -ne $path -or $disk.Attached -ne $false) { throw 'Export disk still in use' }
    }
}
foreach ($path in $manifest.Keys) {
    Remove-Item -LiteralPath $path -ErrorAction Stop
}
$vmRoot = Join-Path $export $baseline.Name
foreach ($dir in "$vmRoot\Virtual Machines","$vmRoot\Virtual Hard Disks","$vmRoot\Snapshots",$vmRoot,$export) {
    if (Test-Path -LiteralPath $dir) { [IO.Directory]::Delete($dir, $false) }
}
Write-Output "Temporary export removed: $export"
Write-Output "Offline clone $($guest.Name). Use VMConnect basic session only, with no clipboard sharing."
