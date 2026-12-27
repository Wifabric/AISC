"""Exercise the guest command with Windows PowerShell 5.1 and synthetic guest APIs."""
import hashlib
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest


pytestmark = pytest.mark.skipif(not shutil.which("powershell.exe"), reason="Windows guest only")
SCRIPT = Path(__file__).resolve().parents[1] / "scripts/acceptance/vm/p01-console.ps1"
RUN = "f0af913d-c442-4eb4-85ce-254b188621b6"
DIR = Path("AISC-QA") / f"p01-{RUN}"


def invoke(tmp_path, operation="Prepare", case="ok", digest="a" * 64, scenario=None):
    # Redirect the fixed guest root in a private copy. No test-only path override on the guest.
    guest = tmp_path / "guest.ps1"
    source = SCRIPT.read_text(encoding="utf-8")
    assert r"C:\AISC-QA" in source
    guest.write_text(source.replace(r"C:\AISC-QA", str(tmp_path / "AISC-QA")), encoding="utf-8-sig")
    fixture = tmp_path / "fixture.ps1"
    fixture.write_text(
        r'''
param($Operation, $Case, $Run, $Digest, $Scenario)
$ErrorActionPreference = 'Stop'
$env:PSModulePath = "$PSHOME\Modules"
Import-Module Microsoft.PowerShell.Management,Microsoft.PowerShell.Utility
$PSModuleAutoLoadingPreference = 'None'
$env:USERNAME = 'qa'
$env:USERDOMAIN = 'VM'
$env:COMPUTERNAME = 'VM'
$env:SESSIONNAME = $null
$env:DOCKER_HOST = $null
$env:DOCKER_CONTEXT = $null
if ($Case -eq 'override') { $env:DOCKER_HOST = 'tcp://example.invalid' }
$uuid = '183e23de-08f6-4485-9281-904d8f234e64'
function Get-CimInstance {
    param($ClassName, $Filter)
    switch ($ClassName) {
        Win32_ComputerSystem {
            $vm = @{Manufacturer='Microsoft Corporation'; Model='Virtual Machine'}
            if ($Case -eq 'physical') { $vm.Model = 'Physical' }
            if ($Case -eq 'vendor') { $vm.Manufacturer = 'Other' }
            $vm
        }
        Win32_ComputerSystemProduct {
            if ($Case -eq 'uuid') { @{UUID=[guid]::Empty} } else { @{UUID=$uuid} }
        }
        Win32_LogicalDisk {
            if ($Filter -ne 'DriveType=4') { throw 'Invalid drive query' }
            if ($Case -eq 'mapped') { @{DriveType=4} }
        }
        Win32_Process {
            @{Name='explorer.exe';SessionId=2}
            if ($Case -eq 'clip') { @{Name='rdpclip.exe';SessionId=2} }
            if ($Case -eq 'extra') { @{Name='explorer.exe';SessionId=3} }
        }
        Win32_UserAccount {
            if ($Filter -eq "SID='S-1-5-21-1-2-3-1001'") {
                @{LocalAccount=$true; Name='qa'; Domain='VM'}
            }
        }
        default { throw 'Unexpected query' }
    }
}
function Get-Service {
    param($Name)
    if ($Name -ne 'vmicrdv') { throw 'Unexpected service' }
    if ($Case -eq 'enhanced') { @{Status='Running'} } else { @{Status='Stopped'} }
}
function quser.exe {
    $global:LASTEXITCODE=0
    ' USERNAME SESSIONNAME ID STATE'
    switch ($Case) {
        remote { ' qa rdp-tcp#1 2 Active' }
        user { ' someone console 2 Active' }
        session { ' qa console 1 Active' }
        default { ' qa console 2 Active' }
    }
    if ($Case -eq 'disconnected') { ' another 3 Disc' }
}
$state = @{Task=$null; Poll=0; Container=$Case.StartsWith('container')}
function docker {
    $global:LASTEXITCODE = 0
    $rid = $Run.ToLower()
    $id = 'b' * 64
    $pipe = 'npipe:////./pipe/dockerDesktopLinuxEngine'
    $args -join ' ' | Out-File "$PSScriptRoot\docker.log" -Append -Encoding ascii
    switch ($args -join ' ') {
        'context show' {
            if ($Case -eq 'context') { return 'default' }
            return 'desktop-linux'
        }
        'context inspect desktop-linux --format {{.Endpoints.docker.Host}}' {
            if ($Case -eq 'endpoint') { return 'tcp://example.invalid' }
            return $pipe
        }
        "--host $pipe info --format {{.OSType}}" { return 'linux' }
        "--host $pipe ps -aq --no-trunc --filter name=^/p01-$rid$" {
            if ($Case -eq 'query-error') { $global:LASTEXITCODE = 1 }
            if ($state.Container) { $id }
            return
        }
        "--host $pipe ps -aq --no-trunc --filter label=io.aisc.p01=$rid" {
            if ($state.Container) { $id }
            return
        }
        "--host $pipe container inspect $id" {
            $info = @{
                Id=$id; Name="/p01-$rid"; Mounts=@(); HostConfig=@{NetworkMode='none'}
                Config=@{Labels=@{'io.aisc.p01'=$rid}}
            }
            switch ($Case) {
                container-network { $info.HostConfig.NetworkMode='bridge' }
                container-label { $info.Config.Labels=@{} }
                container-name { $info.Name='/other' }
                container-id { $info.Id='abc' }
                container-mount { $info.Mounts=@(@{Type='bind'}) }
            }
            return (ConvertTo-Json -InputObject @($info) -Depth 5)
        }
        "--host $pipe rm -f $id" {
            if ($Case -ne 'container-stuck') { $state.Container=$false }
            return $id
        }
        default { throw 'Unexpected Docker command' }
    }
}
function New-ScheduledTaskAction {
    param($Execute, $Argument)
    [pscustomobject]@{Execute=$Execute; Arguments=$Argument}
}
function New-ScheduledTaskPrincipal {
    param($UserId,$LogonType,$RunLevel)
    [pscustomobject]@{UserId=$UserId; LogonType=$LogonType; RunLevel=$RunLevel}
}
function Register-ScheduledTask {
    param($TaskName,$TaskPath,$Action,$Principal,$Description,[switch]$Force)
    if ($state.Task -or $Force) { throw 'Collision' }
    $state.Task = [pscustomobject]@{
        TaskName=$TaskName; TaskPath=$TaskPath; Actions=@($Action)
        Principal=$Principal; Description=$Description; State='Ready'
    }
    if ($Case -eq 'normalized') { $state.Task.Principal.UserId = 'qa' }
    if ($Case -eq 'sid') { $state.Task.Principal.UserId = 'S-1-5-21-1-2-3-1001' }
    if ($Case -eq 'foreign-sid') { $state.Task.Principal.UserId = 'S-1-5-21-1-2-3-1002' }
    $state.Task
}
function Get-ScheduledTask {
    param($TaskPath, $TaskName)
    if ($state.Task) { $state.Task }
}
function Start-ScheduledTask {
    param($TaskName,$TaskPath)
    $t = $state.Task
    "$TaskPath$TaskName $($t.Principal.UserId) $($t.Principal.LogonType) $($t.Principal.RunLevel)" | Out-File "$PSScriptRoot\started" -Encoding ascii
    "$($t.Actions[0].Execute) $($t.Actions[0].Arguments)" | Out-File "$PSScriptRoot\command" -Encoding ascii
    $state.Started = $true
    if ($Case -eq 'start-error') { throw 'private details' }
    if ($Case -eq 'timeout') { $state.Task.State='Running' }
    if ($Case -eq 'replaced') { $state.Task.Actions[0].Execute='another.exe' }
}
function Get-ScheduledTaskInfo {
    param($TaskName,$TaskPath)
    if ($state.Started) { $state.Poll++ }
    if ($state.Poll -lt 2 -or $Case -eq 'timeout') {
        return @{LastRunTime=[datetime]'1999-11-30'; LastTaskResult=0}
    }
    $prefix = if ($Scenario) { $Scenario } else { 'p01' }
    '{}' | Out-File "$PSScriptRoot\AISC-QA\$prefix-$Run\result.json"
    $code = [int]($Case -eq 'failed')
    if ($Case -eq 'stale' -and $state.Poll -ge 3) { $code = 1 }
    @{LastRunTime=[datetime]::Today; LastTaskResult=$code}
}
function Start-Sleep { param($Seconds) }
function Stop-ScheduledTask {
    param($TaskName,$TaskPath)
    "$TaskPath$TaskName" | Out-File "$PSScriptRoot\stopped" -Encoding ascii
    $state.Task.State = 'Ready'
}
function Unregister-ScheduledTask {
    param($TaskName,$TaskPath,[switch]$Confirm)
    if ($Case -eq 'cleanup-error') { throw 'Private failure' }
    "$TaskPath$TaskName" | Out-File "$PSScriptRoot\removed" -Encoding ascii
    $state.Task = $null
}
if ($Case -in 'collision','orphan','unrelated','user') {
    $cmd = "-NoProfile -NonInteractive -WindowStyle Hidden -File ""$PSScriptRoot\AISC-QA\p01-$($Run.ToLower())\run.ps1"""
    $action = New-ScheduledTaskAction 'C:\Program Files\PowerShell\7\pwsh.exe' $cmd
    $principal = New-ScheduledTaskPrincipal 'VM\qa' Interactive Limited
    $null = Register-ScheduledTask "AISC-P01-$Run" '\' $action $principal "AISC P01 $uuid $($Run.ToLower()) $Digest"
    if ($Case -eq 'unrelated') { $action.Arguments = 'unrelated' }
}
try {
    if ($Scenario) { & "$PSScriptRoot\guest.ps1" $uuid $Run $Digest $Operation $Scenario }
    else { & "$PSScriptRoot\guest.ps1" $uuid $Run $Digest $Operation }
}
catch { $_.Exception.Message }
''',
        encoding="utf-8",
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", fixture,
         operation, case, RUN.upper(), digest, *([scenario] if scenario else [])],
        capture_output=True, text=True, errors="replace", timeout=20, check=True,
    )
    return result.stdout.strip()


def test_p02_uses_its_own_single_use_directory_and_never_cleans_containers(tmp_path):
    assert invoke(tmp_path, scenario="P02") == "PREPARED"
    assert (tmp_path / "AISC-QA" / f"p02-{RUN}").is_dir()
    assert not (tmp_path / DIR).exists()
    assert invoke(tmp_path, scenario="P02") == "P02 guest dispatch failed"
    assert invoke(tmp_path, "Cleanup", "container", scenario="P02") == "CLEAN"
    assert not (tmp_path / "docker.log").exists()


def test_prepare_requires_a_fresh_directory(tmp_path):
    assert invoke(tmp_path) == "PREPARED"
    assert (tmp_path / DIR).is_dir()
    assert invoke(tmp_path) == "P01 guest dispatch failed"
    assert not (tmp_path / "docker.log").exists()


@pytest.mark.parametrize("case", [
    "physical", "vendor", "uuid", "mapped", "clip", "extra", "enhanced", "remote",
    "user", "session", "disconnected",
])
def test_refuse_before_creating_directories(tmp_path, case):
    assert invoke(tmp_path, case=case) == "P01 guest dispatch failed"
    assert not (tmp_path / "AISC-QA").exists()


def payload(tmp_path, scenario="P01", declared=None):
    directory = tmp_path / "AISC-QA" / f"{scenario.lower()}-{RUN}"
    directory.mkdir(parents=True)
    archive = directory / "payload.zip"
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("run.ps1", "exit 0")
        request = {"run": RUN, "bios": "183e23de-08f6-4485-9281-904d8f234e64"}
        if (declared or scenario) != "P01":
            request["scenario"] = declared or scenario
        package.writestr("request.json", json.dumps(request))
    return hashlib.sha256(archive.read_bytes()).hexdigest()


def test_p02_dispatches_and_removes_only_the_p02_task(tmp_path):
    digest = payload(tmp_path, "P02")
    assert invoke(tmp_path, "Run", digest=digest, scenario="P02") == "FINISHED"
    assert (tmp_path / "started").read_text().strip() == fr"\AISC-P02-{RUN} VM\qa Interactive Limited"
    assert (tmp_path / "removed").read_text().strip() == fr"\AISC-P02-{RUN}"
    assert not (tmp_path / "docker.log").exists()


@pytest.mark.parametrize(("scenario", "declared"), [("P01", "P02"), ("P02", "P01")])
def test_refuse_cross_scenario_payload_before_task(tmp_path, scenario, declared):
    digest = payload(tmp_path, scenario, declared)
    assert invoke(tmp_path, "Run", digest=digest, scenario=scenario) == f"{scenario} guest dispatch failed"
    assert not (tmp_path / "started").exists()
    assert not (tmp_path / "docker.log").exists()


@pytest.mark.parametrize(("case", "user"), [
    ("ok", r"VM\qa"), ("normalized", "qa"), ("sid", "S-1-5-21-1-2-3-1001"),
])
def test_run_waits_for_a_new_execution_then_cleans_up(tmp_path, case, user):
    assert invoke(tmp_path, "Run", case, payload(tmp_path)) == "FINISHED"
    assert (tmp_path / "started").read_text().strip() == fr"\AISC-P01-{RUN} {user} Interactive Limited"
    assert (tmp_path / "command").read_text().strip() == (
        r'C:\Program Files\PowerShell\7\pwsh.exe -NoProfile -NonInteractive -WindowStyle Hidden '
        f'-File "{tmp_path / DIR / "run.ps1"}"'
    )
    assert (tmp_path / DIR / "result.json").is_file()
    assert (tmp_path / "removed").read_text().strip() == fr"\AISC-P01-{RUN}"
    assert not (tmp_path / "docker.log").exists()


@pytest.mark.parametrize("case", ["timeout", "failed", "start-error", "stale"])
def test_failed_run_removes_only_its_task(tmp_path, case):
    assert invoke(tmp_path, "Run", case, payload(tmp_path)) == "P01 guest dispatch failed"
    assert (tmp_path / "removed").read_text().strip() == fr"\AISC-P01-{RUN}"
    if case == "timeout":
        assert (tmp_path / "stopped").read_text().strip() == fr"\AISC-P01-{RUN}"
    if case == "failed":
        assert (tmp_path / DIR / "result.json").exists()


@pytest.mark.parametrize("case", ["collision", "replaced", "foreign-sid"])
def test_run_leaves_foreign_task_intact(tmp_path, case):
    assert invoke(tmp_path, "Run", case, payload(tmp_path)) == "P01 guest dispatch failed"
    assert not (tmp_path / "removed").exists()


@pytest.mark.parametrize("case", ["orphan", "unrelated", "absent"])
def test_cleanup_preserves_payload_and_checks_ownership(tmp_path, case):
    expected = "P01 guest dispatch failed" if case == "unrelated" else "CLEAN"
    assert invoke(tmp_path, "Cleanup", case, payload(tmp_path)) == expected
    assert (tmp_path / "removed").exists() == (case == "orphan")
    assert (tmp_path / DIR / "payload.zip").is_file()
    assert not (tmp_path / DIR / "run.ps1").exists()


def test_failed_cleanup_never_emits_finished(tmp_path):
    assert invoke(tmp_path, "Run", "cleanup-error", payload(tmp_path)) == "P01 guest dispatch failed"
    assert (tmp_path / DIR / "result.json").is_file()


def test_damaged_payload_is_not_extracted(tmp_path):
    digest = payload(tmp_path)
    with (tmp_path / DIR / "payload.zip").open("ab") as stream:
        stream.write(b"tampered")
    assert invoke(tmp_path, "Run", digest=digest) == "P01 guest dispatch failed"
    assert not (tmp_path / DIR / "run.ps1").exists()


def test_refuse_junction_before_writing(tmp_path):
    target = tmp_path / "other"
    target.mkdir()
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
         "New-Item -ItemType Junction -Path AISC-QA -Target (Resolve-Path other).Path"],
        cwd=tmp_path, check=True, capture_output=True,
    )
    assert invoke(tmp_path) == "P01 guest dispatch failed"
    assert not list(target.iterdir())


@pytest.mark.parametrize("case", ["container", "container-stuck"])
def test_cleanup_removes_only_verified_id_and_rechecks(tmp_path, case):
    expected = "CLEAN" if case == "container" else "P01 guest dispatch failed"
    assert invoke(tmp_path, "Cleanup", case, payload(tmp_path)) == expected
    log = (tmp_path / "docker.log").read_text()
    assert log.count(f"rm -f {'b' * 64}\n") == 1


@pytest.mark.parametrize("case", [
    "override", "context", "endpoint", "query-error", "container-network",
    "container-label", "container-name", "container-id", "container-mount", "user",
])
def test_unsafe_cleanup_never_removes_containers(tmp_path, case):
    assert invoke(tmp_path, "Cleanup", case, payload(tmp_path)) == "P01 guest dispatch failed"
    log = tmp_path / "docker.log"
    if case in ("override", "user"):
        assert not log.exists()
    else:
        assert " rm " not in log.read_text()
    if case == "user":
        assert (tmp_path / "removed").is_file()


@pytest.mark.skipif(not shutil.which("pwsh"), reason="PowerShell 7 guest task")
@pytest.mark.parametrize("case", ["ok", "fresh-changed", "wrong-path", "enhanced", "mapped"])
def test_p02_console_task_guards_session_and_fresh_without_docker(tmp_path, case):
    root = tmp_path / "AISC-QA"
    directory = root / f"{'p01' if case == 'wrong-path' else 'p02'}-{RUN}"
    directory.mkdir(parents=True)
    first = root / "install542-20261227194946/scenario/first.json"
    first.parent.mkdir(parents=True)
    first.write_bytes(b"original")
    request = dict(run=RUN, bios="183e23de-08f6-4485-9281-904d8f234e64", scenario="P02",
                   fresh=first.parent.parent.name, first=hashlib.sha256(first.read_bytes()).hexdigest())
    (directory / "request.json").write_text(json.dumps(request))
    source = SCRIPT.with_name("p01-run.ps1").read_text(encoding="utf-8")
    (directory / "run.ps1").write_text(source.replace(r"C:\AISC-QA", str(root)), encoding="utf-8")
    fixture = directory / "fixture.ps1"
    fixture.write_text(
        r'''
param($Case, $First)
$ErrorActionPreference = 'Stop'
$env:USERNAME = 'qa'
$env:DOCKER_HOST = $null
$env:DOCKER_CONTEXT = $null
function docker { 'called' | Set-Content docker.log; throw 'Unexpected Docker command' }
function Get-Process {
    param($Name,$Id,$ErrorAction)
    if ($Name -ne 'rdpclip') { @{SessionId=2} }
}
function quser.exe { $global:LASTEXITCODE=0; 'header'; ' qa console 2 Active' }
function Get-Service { @{Status=if ($Case -eq 'enhanced') { 'Running' } else { 'Stopped' }} }
function Get-CimInstance {
    param($ClassName,$Filter)
    if ($ClassName -eq 'Win32_ComputerSystemProduct') { @{UUID='183e23de-08f6-4485-9281-904d8f234e64'} }
    elseif ($Case -eq 'mapped') { @{DriveType=4} }
}
function python {
    $args -join ' ' | Set-Content probe.log
    if ($Case -eq 'fresh-changed') { 'changed' | Set-Content -LiteralPath $First }
    '{}' | Set-Content result.json
    $global:LASTEXITCODE = 0
}
& "$PSScriptRoot\run.ps1"
exit $LASTEXITCODE
''',
        encoding="utf8",
    )
    result = subprocess.run(
        ["pwsh", "-NoProfile", "-NonInteractive", "-File", fixture, case, first],
        cwd=directory, capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == (0 if case == "ok" else 1), result.stderr
    assert not (directory / "docker.log").exists()
    if case in ("ok", "fresh-changed"):
        assert (directory / "probe.log").read_text().strip() == r"-I -B -X utf8 .\p02.py"
    else:
        assert not (directory / "probe.log").exists()
    if case != "ok":
        report = json.loads((directory / "result.json").read_bytes())
        assert report["status"] == "FAIL"
        assert report["stage"] == ("postcheck" if case == "fresh-changed" else "console")
