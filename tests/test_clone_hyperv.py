"""Host CLI contract. PowerShell receives only synthetic Hyper-V objects."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or not shutil.which("pwsh"), reason="Windows PowerShell 7 required"
)
SCRIPT = Path(__file__).resolve().parents[1] / "scripts/acceptance/vm/clone-hyperv.ps1"


def run(tmp_path, scenario="dry"):
    fixture = tmp_path / "host.ps1"
    fixture.write_text(
        r"""
param($Entry, $Case)
$ErrorActionPreference = 'Stop'
Import-Module Microsoft.PowerShell.Management,Microsoft.PowerShell.Utility
$PSModuleAutoLoadingPreference = 'None'
$id = [guid]'183e23de-08f6-4485-9281-904d8f234e64'
$baseline = [pscustomobject]@{
    Id=$id; Name='AISC-QA-Win11'; State='Off'; Generation=2
    Path="$PSScriptRoot\baseline"
}
$point = [pscustomobject]@{VMId=$id; Name='Clean'; State='Off'}
$clone = [pscustomobject]@{
    Id=[guid]::NewGuid(); State='Off'; AutomaticStartAction='Start'
    Name=$baseline.Name; DynamicMemoryEnabled=$true; Nested=$false
    Path="$PSScriptRoot\clone\guest"; AutomaticCheckpointsEnabled=$false
    SnapshotFileLocation="$PSScriptRoot\clone\guest"; SmartPagingFilePath="$PSScriptRoot\clone\guest"
}
function Get-VM { param($Id) if ($Id -eq $clone.Id) { $clone } else { $baseline } }
if ($Case -eq 'running') { $point.State='Running' }
if ($Case -eq 'live') { $baseline.State='Running' }
if ($Case -eq 'other') { $point.VMId=[guid]::NewGuid() }
if ($Case -eq 'daily') { $baseline.Name='Daily' }
function Get-VMSnapshot { param($VM) $point; if ($Case -eq 'duplicate') { $point } }
function Get-VMNetworkAdapter {
    param($VMSnapshot,$VM)
    if ($Case -eq 'network') { [pscustomobject]@{SwitchName='Default Switch'} }
}
function Get-VMDvdDrive {
    param($VMSnapshot,$VM)
    if ($Case -eq 'iso') { [pscustomobject]@{Path='host.iso'} }
}
function Get-VMHardDiskDrive {
    param($VMSnapshot,$VM)
    $file = if ($VM -and $Case -ne 'outside') { "$target\guest\disks\os.vhdx" }
            else { "$PSScriptRoot\baseline\os.vhdx" }
    [pscustomobject]@{
        Path=$file; SupportPersistentReservations=($Case -eq 'shared')
    }
    if ($VMSnapshot -and $Case -eq 'missing') {
        [pscustomobject]@{Path="$PSScriptRoot\baseline\other.vhdx"; SupportPersistentReservations=$false}
    }
}
function Export-VMSnapshot {
    param($VMSnapshot, $Path)
    if ($Case -notin 'ok','reused','failed','outside','linked','invalid','extra','redirect',
        'config','attached','import','missing','changed' -or $VMSnapshot -ne $point) {
        throw 'Unexpected export'
    }
    New-Item -ItemType File -Path "$Path\AISC-QA-Win11\Virtual Machines\guest.vmcx" -Force | Out-Null
    New-Item -ItemType File -Path "$Path\AISC-QA-Win11\Virtual Hard Disks\os.vhdx" -Force | Out-Null
}
function Get-VHD {
    param($Path)
    $exported = $Path.StartsWith("$target\export\")
    [pscustomobject]@{
        Path=$Path; VhdType='Dynamic'; Attached=($exported -and $Case -eq 'attached')
        ParentPath=if (!$exported -and $Case -eq 'linked') { "$target\export\AISC-QA-Win11\Virtual Hard Disks\os.vhdx" }
    }
}
function Test-VHD {
    param($Path)
    (Test-Path -LiteralPath $Path -PathType Leaf) -and $Case -ne 'invalid'
}
function Import-VM {
    param($Path,[switch]$Copy,[switch]$GenerateNewId,$VirtualMachinePath,$VhdDestinationPath,
          $SmartPagingFilePath,$SnapshotFilePath)
    if (!$Copy -or !$GenerateNewId -or !(Test-Path -LiteralPath $Path)) { throw 'Unsafe import' }
    foreach ($dir in $VirtualMachinePath,$VhdDestinationPath,$SmartPagingFilePath,$SnapshotFilePath) {
        if (!$dir.StartsWith("$target\")) { throw 'Storage outside clone' }
    }
    if ($Case -eq 'reused') { return $baseline }
    if ($Case -eq 'import') { throw 'Import failed' }
    if ($Case -eq 'config') { $clone.Path="$target\export" }
    if ($Case -eq 'extra') { Set-Content "$target\export\keep.txt" 'unexpected' }
    if ($Case -eq 'changed') { Set-Content -LiteralPath $Path -Value 'changed after export' }
    if ($Case -eq 'redirect') {
        New-Item -ItemType Junction -Path "$target\export\redirect" -Target $VirtualMachinePath | Out-Null
    }
    Set-Content -LiteralPath "$VhdDestinationPath\os.vhdx" -Value 'independent'
    $clone
}
function Rename-VM {
    param($VM, $NewName)
    if ($VM -ne $clone) { throw 'Wrong VM' }
    $VM.Name=$NewName
}
function Set-VM {
    param($VM, [switch]$StaticMemory, $AutomaticStartAction, $AutomaticCheckpointsEnabled)
    if ($VM -ne $clone) { throw 'Wrong VM' }
    $VM.DynamicMemoryEnabled=!$StaticMemory
    $VM.AutomaticStartAction=$AutomaticStartAction
}
function Set-VMProcessor {
    param($VM,$ExposeVirtualizationExtensions)
    if ($VM -ne $clone) { throw 'Wrong VM' }
    if ($Case -ne 'failed') { $VM.Nested=$ExposeVirtualizationExtensions }
}
function Get-VMProcessor {
    param($VM)
    [pscustomobject]@{ExposeVirtualizationExtensions=$VM.Nested}
}
$target = "$PSScriptRoot\clone"
if ($Case -eq 'occupied') { New-Item -ItemType Directory $target | Out-Null }
& $Entry -BaselineId $id -Checkpoint Clean -Destination $target -WhatIf:($Case -eq 'dry')
""",
        encoding="utf-8",
    )
    return subprocess.run(
        ["pwsh", "-NoProfile", "-NonInteractive", "-File", fixture, SCRIPT, scenario],
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )


def test_dry_run_checks_snapshot_without_export(tmp_path):
    result = run(tmp_path)
    assert result.returncode == 0, result.stderr
    assert "Clean" in result.stdout
    assert not (tmp_path / "clone").exists()


@pytest.mark.parametrize(("scenario", "error"), [
    ("running", "offline"), ("live", "offline"), ("other", "offline"),
    ("daily", "dedicated"), ("duplicate", "exactly one"), ("occupied", "unused"),
    ("network", "network"), ("iso", "DVD"), ("shared", "disk"),
])
def test_preflight_refuses_unsafe_clones(tmp_path, scenario, error):
    result = run(tmp_path, scenario)
    assert result.returncode != 0
    assert error in result.stderr, result.stderr
    assert "Unexpected export" not in result.stderr


def test_offline_clone_is_unique_and_isolation_is_checked(tmp_path):
    result = run(tmp_path, "ok")
    assert result.returncode == 0, result.stderr
    assert "AISC-disposable-" in result.stdout
    assert "basic session" in result.stdout
    assert not (tmp_path / "clone/export").exists()
    assert (tmp_path / "clone/guest/disks/os.vhdx").read_text().strip() == "independent"
    assert (tmp_path / "host.ps1").is_file()


@pytest.mark.parametrize(("case", "message"), [
    ("reused", "new VM"), ("failed", "isolation check failed"),
    ("outside", "outside the clone"),
])
def test_invalid_import_is_never_reported_ready(tmp_path, case, message):
    result = run(tmp_path, case)
    assert result.returncode != 0
    assert message in result.stderr, result.stderr
    assert (tmp_path / "clone/export/AISC-QA-Win11/Virtual Hard Disks/os.vhdx").is_file()


@pytest.mark.parametrize(("case", "message"), [
    ("linked", "standalone"), ("invalid", "standalone"), ("extra", "Unexpected file"),
    ("redirect", "Unexpected link"), ("config", "isolation check failed"),
    ("attached", "still in use"), ("import", "Import failed"),
    ("missing", "disk count"), ("changed", "contents changed"),
])
def test_export_retained_when_copy_or_cleanup_is_unsafe(tmp_path, case, message):
    result = run(tmp_path, case)
    assert result.returncode != 0, result.stdout
    assert "Offline clone" not in result.stdout
    assert message in result.stderr, result.stderr
    export = tmp_path / "clone/export"
    assert (export / "AISC-QA-Win11/Virtual Hard Disks/os.vhdx").is_file()
    assert (export / "AISC-QA-Win11/Virtual Machines/guest.vmcx").is_file()
    if case != "import":
        assert (tmp_path / "clone/guest/disks/os.vhdx").read_text().strip() == "independent"
    if case == "extra":
        assert (export / "keep.txt").read_text().strip() == "unexpected"
