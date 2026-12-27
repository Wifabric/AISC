"""Run the host entry point with synthetic Hyper-V and PowerShell Direct boundaries."""

import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32" or not shutil.which("pwsh"), reason="Windows host")
ROOT = Path(__file__).resolve().parents[1]
VM = "de9448cb-8415-4762-b70d-cd5268cd9e00"
BIOS = "77797126-2f74-400f-9317-85de9b25032d"
VERSION = "2.2.3-internal.123"
SCOPE = f"P01:{VM}:{BIOS}:install123-20260101112233:" + ":".join(c * 64 for c in "abc")
ACL = "\n".join(
    f"1000|Outbound|Deny|ANY||{ip}|||||"
    for ip in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::/1", "8000::/1")
)
SCOPE += ":" + ":".join([hashlib.sha256(ACL.encode()).hexdigest(), "f" * 40, "d" * 64, "e" * 64])


def run(tmp_path, case, decision="D-1", *, approved="P01", scenario=""):
    shutil.copyfile(ROOT / "tests/fixtures/p01-events.txt", tmp_path / "events.txt")
    plan = tmp_path / "plans/2.2.3-dev-plans"
    plan.mkdir(parents=True)
    (plan / "DECISION.md").write_text(
        f"### D-1 · {approved}\n「允许一次」\ndecision|D-1|{approved.lower()}|{VERSION}|主开发|"
        f"{SCOPE.replace('P01:', approved + ':')}|允许一次\n",
        encoding="utf8",
    )
    script = tmp_path / "fixture.ps1"
    script.write_text(
        r"""
param($Entry,$Case,$VmId,$Bios,$Version,$Decision,$Scenario)
$ErrorActionPreference='Stop'
# Exercise real git archive independently of the parent test runner's Git overrides.
$env:GIT_CONFIG_COUNT='0'
Import-Module Microsoft.PowerShell.Management,Microsoft.PowerShell.Utility
function Get-VM { param($Id)
    $name=if ($Case -eq 'base') {'AISC-QA-Win11'} else {"AISC-disposable-$Id"}
    [pscustomobject]@{Name=$name;Id=$Id;Generation=2;State='Running';AutomaticStartAction='Nothing'}
}
function Get-CimInstance { [pscustomobject]@{
    BIOSGUID=$Bios;VirtualSystemType='Microsoft:Hyper-V:System:Realized';InstanceID="Microsoft:$VmId"
} }
function Get-VMNetworkAdapter {
    [pscustomobject]@{Connected=$true;SwitchName='Default Switch'}
    if ($Case -eq 'drift' -and (Test-Path "$PSScriptRoot/trace")) {
        [pscustomobject]@{Connected=$true;SwitchName='Other'}
    }
}
function Get-VMNetworkAdapterExtendedAcl {
    if ($Case -eq 'open') {return}
    if ($Case -eq 'extra') {[pscustomobject]@{Weight=2000;Action='Allow';Direction='Outbound'}}
    foreach($ip in '10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','::/1','8000::/1'){
        [pscustomobject]@{RemoteIPAddress=$ip;Action='Deny';Direction='Outbound';Protocol='ANY';Weight=1000}
    }
}
function New-PSSession {
    if ($Case -notin 'transfer','swapped','drift','clean','orphan') {throw 'UNEXPECTED_SESSION'}
    'mock'
}
function Invoke-Command {param($Session,$FilePath,$ArgumentList,$ScriptBlock)
    if ($ScriptBlock -and $Case -in 'clean','orphan') {
        $req = Get-Content "$PSScriptRoot/evidence/request.json" -Raw | ConvertFrom-Json
        return (@{request=$req;status='PASS';stage='done';commit=$req.commit;image=$req.image
            events=@(Get-Content "$PSScriptRoot/events.txt")
            installer=$req.installer;checks=@{ids=@(1..9);live=$true;direct=$true;empty=$true
            utf8_bytes=39;serve=@(0,7,130);standalone=@(0,7,130);input_count=6;paste_count=6
            tails=4;cleanup=$true;dispatch_us=25;overlap_us=1200}
        } | ConvertTo-Json -Depth 5 -Compress)
    }
    if($ScriptBlock){return '{"status":"PASS","token":"private-error"}'}
    if ($Scenario -eq 'P02' -and $ArgumentList[4] -cne 'P02') {throw 'wrong task'}
    $ArgumentList[3] | Add-Content "$PSScriptRoot/trace"
    if ($ArgumentList[3] -eq 'Cleanup' -and $Case -eq 'orphan') {throw 'private-error'}
    switch ($ArgumentList[3]) {Prepare {'PREPARED'} Run {'FINISHED'} Cleanup {'CLEAN'}}
}
function Copy-Item {param($LiteralPath,$Destination,$ToSession)
    if ($Scenario -eq 'P02' -and $Destination -notlike 'C:\AISC-QA\p02-*\payload.zip') {throw 'wrong dir'}
    'copy'|Add-Content "$PSScriptRoot/trace"
    if ($Case -eq 'transfer') {throw 'private-error'}
}
function Remove-PSSession {param($Session) 'closed'|Add-Content "$PSScriptRoot/trace"}
$opts=@{VMId=$VmId;GuestUUID=$Bios;Decision=$Decision;Version=$Version;Plan="$PSScriptRoot/plans/2.2.3-dev-plans"}
if ($Case -eq 'wrong') {$opts.GuestUUID=[guid]::NewGuid()}
if ($Scenario) {$opts.Scenario=$Scenario}
if ($Case -in 'transfer','swapped','account','drift','clean','orphan') {
    $user=if ($Case -eq 'account') {'other'} else {'AiscQA'}
    $opts.Credential=[pscredential]::new($user,(ConvertTo-SecureString 'fixture' -AsPlainText -Force))
    $opts.OutputDir="$PSScriptRoot/evidence"
    $opts.Execute=$true
}
& $Entry @opts
""",
        encoding="utf8",
    )
    return subprocess.run(
        [
            "pwsh",
            "-NoProfile",
            "-File",
            script,
            ROOT / "scripts/acceptance/vm/p01-hyperv.ps1",
            case,
            VM,
            BIOS,
            VERSION,
            decision,
            scenario,
        ],
        capture_output=True,
        text=True,
        encoding="utf8",
        errors="replace",
        timeout=35,
    )


def test_preflight_without_session(tmp_path):
    result = run(tmp_path, "dry")
    assert result.returncode == 0, result.stderr
    assert "P01 READY" in result.stdout


def test_p02_dry_run(tmp_path):
    result = run(tmp_path, "dry", approved="P02", scenario="P02")
    assert result.returncode == 0 and "P02 READY" in result.stdout


@pytest.mark.parametrize(("approved", "scenario"), [("P01", "P02"), ("P02", ""), ("P02", "other")])
def test_no_cross_authorization(tmp_path, approved, scenario):
    result = run(tmp_path, "transfer", approved=approved, scenario=scenario)
    assert result.returncode and not (tmp_path / "evidence").exists()


def test_p02_transfer_is_separate_and_failure_still_cleans(tmp_path):
    result = run(tmp_path, "transfer", approved="P02", scenario="P02")
    assert result.returncode and "private-error" not in result.stderr
    assert (tmp_path / "trace").read_text().splitlines() == ["Prepare", "copy", "Cleanup", "closed"]
    with zipfile.ZipFile(tmp_path / "evidence/payload.zip") as payload:
        assert json.loads(payload.read("request.json"))["scenario"] == "P02"
        assert "p02.py" in payload.namelist()
        assert not any(name.endswith(".clixml") for name in payload.namelist())


@pytest.mark.parametrize("case", ["base", "wrong", "open", "unapproved"])
def test_reject_before_session(tmp_path, case):
    result = run(tmp_path, case, "D-2" if case == "unapproved" else "D-1")
    assert result.returncode and "UNEXPECTED_SESSION" not in result.stderr


def test_transport_failure_cleans_up_without_exposing_error(tmp_path):
    result = run(tmp_path, "transfer")
    assert result.returncode != 0
    assert "private-error" not in result.stderr + result.stdout
    assert (tmp_path / "trace").read_text().splitlines() == ["Prepare", "copy", "Cleanup", "closed"]


def test_unbound_guest_success_is_not_evidence(tmp_path):
    result = run(tmp_path, "swapped")
    assert result.returncode != 0
    assert "private-error" not in result.stderr + result.stdout
    assert (tmp_path / "trace").read_text().splitlines() == ["Prepare", "copy", "Run", "Cleanup", "closed"]
    assert not (tmp_path / "evidence/result.json").exists()


@pytest.mark.parametrize("case", ["extra", "account"])
def test_drift_or_wrong_account(tmp_path, case):
    result = run(tmp_path, case)
    assert result.returncode and not (tmp_path / "trace").exists() and "Connect" not in result.stderr


def test_recheck_network_after_session(tmp_path):
    result = run(tmp_path, "drift")
    assert result.returncode and "Network" in (tmp_path / "evidence/host-failure.txt").read_text()


@pytest.mark.parametrize("case", ["clean", "orphan"])
def test_final_result_depends_on_cleanup(tmp_path, case):
    result = run(tmp_path, case)
    assert (result.returncode == 0) == (case == "clean")
    assert "private-error" not in result.stderr + result.stdout
    report = json.loads((tmp_path / "evidence/result.json").read_bytes())
    assert report["status"] == ("PASS" if case == "clean" else "FAIL")
    assert ("P01 PASS" in result.stdout) == (case == "clean")
    assert (tmp_path / "trace").read_text().splitlines()[-2:] == ["Cleanup", "closed"]
