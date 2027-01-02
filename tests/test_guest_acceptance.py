"""PowerShell guest seams. Only boundary fakes, no installations or host changes."""

import hashlib
import json
import os
import runpy
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).parents[1]
VM = ROOT / "scripts/acceptance/vm"
pytestmark = pytest.mark.skipif(not shutil.which("pwsh"), reason="PowerShell 7 required")


def powershell(script, **env):
    return subprocess.run(
        ["pwsh", "-NoProfile", "-NonInteractive", "-Command", "$ErrorActionPreference='Stop';" + script],
        env=dict(os.environ, **env), cwd=ROOT, timeout=60, capture_output=True, text=True, encoding="utf-8",
    )


def test_missing_guest_never_authorizes_internal_candidate():
    result = powershell("& ./scripts/acceptance/vm/readiness.ps1 -Version 2.2.3-internal.537")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["version"] == "2.2.3-internal.537"
    assert report["readOnlyPreflight"] == "MISSING_ENV"
    assert report["scenarios"] == dict.fromkeys(
        ("Fresh", "ImageRetry", "Recovery", "LowSpace"), "MISSING_ENV"
    )


CONSOLE = """
$env:SESSIONNAME = 'Console'
$env:GITHUB_ACTIONS = $null
$uuid = '12345678-1234-4321-8765-0123456789ab'
$machine = @{Manufacturer='Microsoft Corporation'; Model='Virtual Machine'; UUID=$uuid}
function Get-CimInstance { $machine }
"""


@pytest.mark.skipif(os.name != "nt", reason="Windows console only")
def test_hyperv_requires_manufacturer_model_uuid_and_local_console():
    result = powershell(CONSOLE + """
        function check { & ./scripts/acceptance/vm/check-identity.ps1 -GuestUUID $uuid }
        function rejected {
            try { check } catch { return }
            throw 'Unexpected guest authorization'
        }
        check
        $machine.Manufacturer = 'Other'
        rejected
        $machine.Manufacturer = 'Microsoft Corporation'
        $machine.Model = 'Surface'
        rejected
        $machine.Model = 'VMware Virtual Platform'
        check
        $machine.UUID = '22345678-1234-4321-8765-0123456789ab'
        rejected
        $machine.UUID = $uuid
        $env:SESSIONNAME = 'RDP-Tcp#1'
        rejected
    """)
    assert result.returncode == 0, result.stderr


GUEST = CONSOLE + """
$env:DOCKER_CONTEXT=$null
$env:DOCKER_HOST=$null
function Get-Process { }
function docker {
    $global:LASTEXITCODE = 0
    switch ("$args") {
        'context show' { 'desktop-linux' }
        'context inspect desktop-linux --format {{.Endpoints.docker.Host}}' {
            'npipe:////./pipe/dockerDesktopLinuxEngine'
        }
        'info --format {{.OSType}}' { 'linux' }
        'ps -q' { }
        default { throw "Unexpected command $args" }
    }
}
$params = @{GuestUUID=$uuid;Installer=$env:EXE_PATH;Scenario='Preflight';OutputDir=$env:QA_OUT}
$trust = @{Commit='a'*40;RunId='12';RunAttempt='1';ManifestSha256=$env:EXPECTED_DIGEST}
function preflight { & ./scripts/acceptance/vm/guest.ps1 @params @trust }
"""


@pytest.fixture
def internal(tmp_path):
    installer = tmp_path / "AISC Workbench_2.2.3-internal.537_x64-setup.exe"
    installer.write_bytes(b"Not an installer")
    manifest = tmp_path / "candidate.json"
    manifest.write_text(json.dumps(dict(
        workbench_version="2.2.3-internal.537", cli_version="0.3.2",
        installer=installer.name, installer_sha256=hashlib.sha256(installer.read_bytes()).hexdigest(),
        commit="a" * 40, run_id="12", run_attempt="1",
        resources=dict.fromkeys(("aisc.exe", "aisc-bundle/VERSION", "aisc-bundle/manifest.json",
                                 "wg-transcode.ps1"), "b" * 64)
    )), encoding="utf-8")
    return dict(EXE_PATH=str(installer), EXPECTED_DIGEST=hashlib.sha256(manifest.read_bytes()).hexdigest(),
                QA_OUT=str(tmp_path / "reports"))


@pytest.mark.skipif(os.name != "nt", reason="Windows guest only")
def test_guest_preflight_pins_internal_run_manifest_and_selected_exe(internal):
    result = powershell(GUEST + """
        preflight
        foreach ($key in 'Commit','RunId','RunAttempt','ManifestSha256') {
            $original = $trust[$key]
            $trust[$key] = $original.Replace('1','3').Replace('a','b')
            if ($key -eq 'ManifestSha256') { $trust[$key]='c'*64 }
            try { preflight } catch { $trust[$key]=$original; continue }
            throw "Wrong $key was accepted"
        }
        $original = $params.Installer
        $params.Installer = Join-Path (Split-Path $original) 'other.exe'
        Copy-Item $original $params.Installer
        try { preflight } catch { $params.Installer=$original }
        if ($params.Installer -ne $original) { throw 'Other installer accepted' }
        Add-Content -LiteralPath $original 'changed'
        try { preflight } catch { exit 0 }
        throw 'Modified installer accepted'
    """, **internal)
    assert result.returncode == 0, result.stderr
    assert "Preflight OK 2.2.3-internal.537" in result.stdout
    assert not Path(internal["QA_OUT"]).exists()


def test_internal_guest_decision_is_scoped_to_scenario_and_target(tmp_path):
    require = runpy.run_path(str(VM.parent / "decision.py"))["require_decision"]
    version = "2.2.3-internal.537"
    scope = "ImageRetry:C:/AISC Workbench"
    plan = tmp_path / "DECISION.md"
    plan.write_text(f"### D-1\n主开发「测试」\ndecision|D-1|guest|{version}|主开发|{scope}|测试\n",
                    encoding="utf8")
    assert require(tmp_path, "D-1", "guest", version, scope) == scope
    for kind, target in [("guest", "Fresh:C:/AISC Workbench"), ("guest", "ImageRetry:D:/AISC Workbench"),
                         ("upgrade", "C:/AISC Workbench"), ("publish", scope)]:
        with pytest.raises(ValueError):
            require(tmp_path, "D-1", kind, version, target)
    for target in ["ImageRetry:C:/other", "other:C:/AISC Workbench"]:
        plan.write_text(f"### D-1\n主开发「测试」\ndecision|D-1|guest|{version}|主开发|{target}|测试\n",
                        encoding="utf8")
        with pytest.raises(ValueError):
            require(tmp_path, "D-1", "guest", version, target)


@pytest.mark.skipif(os.name != "nt", reason="Windows guest only")
@pytest.mark.parametrize("prior,removed", [
    ("2.2.2", False), ("2.2.2", True), ("2.2.3-internal.537", True),
    ("2.2.4", True), ("", True), ("invalid", True),
])
def test_image_retry_requires_separate_install_after_verified_removal(tmp_path, internal, prior, removed):
    plan = tmp_path / "docs/plans/2.2.3-dev-plans"
    plan.mkdir(parents=True)
    (plan / "DECISION.md").write_text(
        "### D-1\n主开发「测试」\n"
        "decision|D-1|guest|2.2.3-internal.537|主开发|ImageRetry:C:/AISC Workbench|测试\n", encoding="utf8"
    )
    script = GUEST.replace("'ps -q' { }", "'ps -q' { }\n 'image ls -q super-claude:latest' { }")
    result = powershell(script + r"""
        $global:launches = 0
        function Test-Path {
            param([string]$LiteralPath)
            if ($LiteralPath -eq 'C:\') { return $true }
            if ($LiteralPath -like 'HKCU:*') { return $global:launches -eq 0 }
            if ($LiteralPath -like '*workbench.exe') {
                return ($global:launches -ne 1 -or $env:REMOVED -eq 'False')
            }
            return $false
        }
        function Get-ItemProperty { @{InstallLocation='C:\AISC Workbench'} }
        function Start-Process {
            param($FilePath, [switch]$PassThru, [switch]$Wait, $ArgumentList)
            $global:launches++
            @{ExitCode=0}
        }
        function Get-Item {
            $product = if ($global:launches) { '2.2.3-internal.537' } else { $env:PRIOR }
            @{VersionInfo=@{ProductVersion=$product}}
        }
        function Read-Host {
            if ("$args" -match 'INSTALL') { return 'INSTALL' }
            if ("$args" -match 'FAILED') { return 'FAILED' }
            if ("$args" -match 'REBUILT') { return 'REBUILT' }
            throw 'Unexpected prompt'
        }
        function pwsh {
            if ($args -notcontains '-Full') { throw 'Expected full verification' }
            $global:LASTEXITCODE=0
            '{}'
        }
        $entry = (Resolve-Path ./scripts/acceptance/vm/guest.ps1).Path
        Set-Location (Split-Path $env:EXE_PATH)
        $params.Scenario='ImageRetry'
        try {
            & $entry @params @trust -Decision D-1 -Execute
        } finally {
            Write-Output "launches=$global:launches"
        }
    """, REMOVED=str(removed), PRIOR=prior, **internal)
    if prior != "2.2.2":
        assert result.returncode != 0 and "launches=0" in result.stdout, result.stderr
        assert not Path(internal["QA_OUT"]).exists()
        return
    assert f"launches={2 if removed else 1}" in result.stdout, result.stderr
    assert (result.returncode == 0) == removed, result.stderr
    record = json.loads((Path(internal["QA_OUT"]) / "guest.json").read_bytes())
    assert record["status"] == ("PENDING" if removed else "FAIL")
    assert record["run_id"] == "12"
    assert record["manifest_sha256"] == internal["EXPECTED_DIGEST"]
    if removed:
        assert record["firstBuild"] == "FAIL"
        assert record["retry"] == "REBUILT"
    else:
        assert "firstBuild" not in record


@pytest.mark.skipif(os.name != "nt", reason="Windows guest only")
def test_preview_pin_and_missing_internal_trust_remain_mandatory(tmp_path, internal):
    result = powershell(GUEST + """
        try { & ./scripts/acceptance/vm/guest.ps1 @params } catch { exit 0 }
        throw 'Missing trust accepted'
    """, **internal)
    assert result.returncode == 0, result.stderr
    installer = Path(internal["EXE_PATH"]).rename(tmp_path / "AISC-Workbench-2.2.3-preview.1-setup.exe")
    internal["EXE_PATH"] = str(installer)
    digest = hashlib.sha256(installer.read_bytes()).hexdigest()
    (tmp_path / "candidate.json").write_text(json.dumps(dict(
        version="2.2.3-preview.1", commit="a" * 40, sha256=digest
    )), encoding="utf-8")
    (tmp_path / (installer.name + ".sha256")).write_text(f"{digest}  {installer.name}", encoding="utf8")
    result = powershell(GUEST + """
        $global:ref = 'a'*40
        function git {
            if ("$args" -ne 'rev-parse refs/tags/v2.2.3-preview.1^{commit}') { throw 'Unexpected tag' }
            $global:LASTEXITCODE=0
            $global:ref
        }
        & ./scripts/acceptance/vm/guest.ps1 @params
        $global:ref = 'b'*40
        try { & ./scripts/acceptance/vm/guest.ps1 @params } catch { exit 0 }
        throw 'Wrong preview tag accepted'
    """, **internal)
    assert result.returncode == 0, result.stderr
    assert "Preflight OK 2.2.3-preview.1" in result.stdout


@pytest.mark.skipif(os.name != "nt", reason="Windows guest only")
@pytest.mark.parametrize("mode", ["registered", "low", "unreadable", "unknown", "reserved"])
def test_fresh_run_rejects_unsafe_targets_before_launch(tmp_path, internal, mode):
    plan = tmp_path / "docs/plans/2.2.3-dev-plans"
    plan.mkdir(parents=True)
    (plan / "DECISION.md").write_text(
        "### D-1\n主开发「测试」\ndecision|D-1|guest|2.2.3-internal.537|主开发|Fresh:C:/AISC Workbench|测试\n",
        encoding="utf8"
    )
    result = powershell(GUEST + r"""
        function Test-Path {
            param([string]$LiteralPath)
            $LiteralPath -eq 'C:\' -or ($env:MODE -eq 'registered' -and $LiteralPath -like 'HKCU:*')
        }
        function Get-Volume {
            switch ($env:MODE) {
                'low' { @{FileSystemLabel='AISC-QA'; SizeRemaining=100MB} }
                'unreadable' { throw 'No volume' }
                'unknown' { return }
                'reserved' { @{FileSystemLabel='AISC-QA'; SizeRemaining=10GB} }
            }
        }
        function Start-Process { throw 'Unexpected installer invocation' }
        $entry=(Resolve-Path ./scripts/acceptance/vm/guest.ps1).Path
        Set-Location (Split-Path $env:EXE_PATH)
        $params.Scenario='Fresh'
        & $entry @params @trust -Decision D-1 -Execute
    """, MODE=mode, **internal)
    assert result.returncode != 0
    assert "Unexpected installer invocation" not in result.stderr, result.stderr
    assert not Path(internal["QA_OUT"]).exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows guest only")
def test_readiness_distinguishes_installed_candidate_from_missing_image_baseline():
    script = GUEST.replace("'ps -q' { }", "'ps -q' { }\n 'image ls -q super-claude:latest' { $image }")
    result = powershell(script + r"""
        function Test-Path {
            param($LiteralPath)
            return $LiteralPath -notlike 'HKLM:*'
        }
        function Get-ItemProperty { @{InstallLocation='C:\AISC Workbench'} }
        function Get-Item { @{VersionInfo=@{ProductVersion=$product}} }
        function probe {
            (& ./scripts/acceptance/vm/readiness.ps1 -Version 2.2.3-internal.537 -GuestUUID $uuid -IsolatedClipboard | ConvertFrom-Json).scenarios
        }
        $image = 'd19dfefb'
        $product = '2.2.3-internal.537'
        $current = probe
        $image = $null
        $product = '2.2.2'
        $baseline = probe
        @($current, $baseline) | ConvertTo-Json
    """)
    assert result.returncode == 0, result.stderr
    current, baseline = json.loads(result.stdout)
    assert current["Recovery"] == "AUTH_REQUIRED"
    assert current["ImageRetry"] == "MISSING_ENV"
    assert baseline["Recovery"] == "MISSING_ENV"
    assert baseline["ImageRetry"] == "AUTH_REQUIRED"


@pytest.mark.skipif(os.name != "nt", reason="Windows guest only")
def test_internal_recovery_pins_fresh_installation_before_desktop_launch(tmp_path, internal):
    plan = tmp_path / "docs/plans/2.2.3-dev-plans"
    plan.mkdir(parents=True)
    (plan / "DECISION.md").write_text(
        "### D-1\n主开发「测试」\ndecision|D-1|guest|2.2.3-internal.537|主开发|Fresh:C:/AISC Workbench|测试\n",
        encoding="utf8"
    )
    script = GUEST.replace("'ps -q' { }", "'ps -q' { }\n 'image ls -q super-claude:latest' { 'tag' }")
    result = powershell(script + r"""
        $global:installed = $false
        $global:probes = 0
        $global:binary = 'c'*64
        $global:resource = 'b'*64
        function Test-Path {
            param([string]$LiteralPath)
            if ($LiteralPath -eq 'C:\') { return $true }
            return $global:installed -and ($LiteralPath -like 'HKCU:*' -or $LiteralPath -like '*workbench.exe')
        }
        function Get-Volume { @{FileSystemLabel='System'; SizeRemaining=30GB} }
        function Get-ItemProperty { @{InstallLocation='C:\AISC Workbench'} }
        function Get-Item { @{VersionInfo=@{ProductVersion='2.2.3-internal.537'}} }
        function Get-FileHash {
            param($LiteralPath, $Algorithm)
            if ($LiteralPath -like '*workbench.exe') { return @{Hash=$global:binary} }
            if ($LiteralPath -like '*aisc.exe') { return @{Hash=$global:resource} }
            if ($LiteralPath -like '*AISC Workbench\*') { return @{Hash='b'*64} }
            Microsoft.PowerShell.Utility\Get-FileHash -LiteralPath $LiteralPath
        }
        function Start-Process {
            if ($global:installed) { throw 'Unexpected restart' }
            $global:installed = $true
            @{ExitCode=0}
        }
        function pwsh { $global:LASTEXITCODE=0; '{}' }
        $realPython=(Get-Command python).Source
        function python {
            if ($args -contains 'scripts/acceptance/desktop/run.py') {
                $global:probes++
                $global:LASTEXITCODE=0
            } else { & $realPython @args }
        }
        $entry = (Resolve-Path ./scripts/acceptance/vm/guest.ps1).Path
        Set-Location (Split-Path $env:EXE_PATH)
        $params.Scenario='Fresh'
        & $entry @params @trust -Decision D-1 -Execute
        $params.Scenario='Recovery'
        $params.OutputDir += '-recovery'
        function reject {
            try { & $entry @params @trust -IsolatedClipboard -Execute }
            catch { if ($global:probes -eq 0) { return }; throw }
            throw 'Unverified recovery started'
        }
        reject
        $fresh = Get-Content "$env:QA_OUT/guest.json" -Raw | ConvertFrom-Json
        $params.FreshReport = "$env:QA_OUT/altered.json"
        foreach ($field in 'scenario','status','exitCode','installer','run_id','run_attempt','version',
                             'sha256','manifest_sha256','commit','workbench_sha256') {
            $old = $fresh.$field
            $fresh.$field = 'changed'
            $fresh | ConvertTo-Json | Set-Content $params.FreshReport
            reject
            $fresh.$field = $old
        }
        $params.FreshReport = "$env:QA_OUT/guest.json"
        $global:binary = 'e'*64
        reject
        $global:binary = 'c'*64
        $global:resource = 'e'*64
        reject
        $global:resource = 'b'*64
        & $entry @params @trust -IsolatedClipboard -Execute
        Write-Output "probes=$global:probes"
    """, **internal)
    assert result.returncode == 0, result.stderr
    assert "probes=2" in result.stdout
