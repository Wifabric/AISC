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
}
function Export-VMSnapshot {
    param($VMSnapshot, $Path)
    if ($Case -notin 'ok','reused','failed','outside' -or $VMSnapshot -ne $point) {
        throw 'Unexpected export'
    }
    New-Item -ItemType File -Path "$Path\AISC-QA-Win11\Virtual Machines\guest.vmcx" -Force | Out-Null
}
function Import-VM {
    param($Path,[switch]$Copy,[switch]$GenerateNewId,$VirtualMachinePath,$VhdDestinationPath,
          $SmartPagingFilePath,$SnapshotFilePath)
    if (!$Copy -or !$GenerateNewId -or !(Test-Path -LiteralPath $Path)) { throw 'Unsafe import' }
    foreach ($dir in $VirtualMachinePath,$VhdDestinationPath,$SmartPagingFilePath,$SnapshotFilePath) {
        if (!$dir.StartsWith("$target\")) { throw 'Storage outside clone' }
    }
    if ($Case -eq 'reused') { return $baseline }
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


@pytest.mark.parametrize(("case", "message"), [
    ("reused", "new VM"), ("failed", "isolation check failed"),
    ("outside", "outside the clone"),
])
def test_invalid_import_is_never_reported_ready(tmp_path, case, message):
    result = run(tmp_path, case)
    assert result.returncode != 0
    assert message in result.stderr, result.stderr
