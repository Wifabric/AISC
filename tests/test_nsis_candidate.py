"""D-107: exercise NSIS event routing without a live dispatch or write token."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/nsis-installer.yml").read_text("utf8"))


@pytest.mark.parametrize("event,ref,lower,higher,build,publish", [
    ("workflow_dispatch", "refs/heads/version", "", "", True, False),
    ("workflow_dispatch", "refs/tags/v2.2.3", "", "", True, False),
    ("workflow_dispatch", "refs/heads/develop", "preview.1", "preview.2", False, False),
    ("workflow_dispatch", "refs/heads/version", "preview.1", "", False, False),
    ("workflow_dispatch", "refs/heads/develop", "", "preview.2", False, False),
    ("push", "refs/tags/v2.2.3", "", "", True, True),
    ("push", "refs/heads/v2", "", "", False, False),
])
def test_candidate_permissions_and_event_routing(event, ref, lower, higher, build, publish):
    jobs = WORKFLOW["jobs"]
    assert "workflow_dispatch" in WORKFLOW[True]
    assert jobs["release"]["needs"] == "nsis"
    assert WORKFLOW["permissions"] == {"contents": "read"}
    assert {name for name, job in jobs.items()
            if job.get("permissions", {}).get("contents") == "write"} == {"release"}
    # Evaluate the permitted predicates only. Never execute arbitrary YAML.
    predicates = {
        "github.event_name == 'workflow_dispatch'": event == "workflow_dispatch",
        "github.event_name == 'push'": event == "push",
        "inputs.lower == ''": not lower,
        "inputs.higher == ''": not higher,
        "startsWith(github.ref, 'refs/tags/v')": ref.lower().startswith("refs/tags/v"),
    }
    for name, expected in (("nsis", build), ("release", publish)):
        condition = jobs[name]["if"]
        assert any(all(predicates[p] for p in group.split(" && "))
                   for group in condition.split(" || ")) == expected
    assert "gh release create" not in str(jobs["nsis"])


SCRIPT = ROOT / "scripts/nsis-candidate.py"


@pytest.fixture
def staged(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, env=os.environ.copy(), text=True).strip()

    git("init", "-q")
    tauri = tmp_path / "workbench/src-tauri"
    for path, data in [
        (tmp_path / "src/aisc/VERSION", "0.4.0\n"),
        (tauri / "tauri.conf.json", json.dumps({"version": "2.2.3", "bundle": {"resources": {
            "nsis/bundle/aisc-bundle": "aisc-bundle", "nsis/wg-transcode.ps1": "wg-transcode.ps1",
        }}})),
        (tauri / "nsis/wg-transcode.ps1", "script"),
        (tauri / "binaries/aisc-x86_64-pc-windows-msvc.exe", "sidecar"),
        (tauri / "nsis/bundle/aisc-bundle/VERSION", "0.4.0"),
        (tauri / "nsis/bundle/aisc-bundle/manifest.json", "{}"),
        (tauri / "nsis/bundle/aisc-bundle/container/data", "abc"),
    ]:
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(data, encoding="utf8")
    git("add", ".")
    git("-c", "user.name=test", "-c", "user.email=test@example.org", "commit", "-qm", "fixture")
    return git("rev-parse", "HEAD")


def candidate(directory, action, commit, *args, error=None):
    # Preserve empty Git config values after Windows tests restore patch.dict.
    result = subprocess.run([
        sys.executable, SCRIPT, action, "output", "--commit", commit, "--run-id", "123",
        "--run-attempt", "2", *args,
    ], cwd=directory, env=os.environ.copy(), text=True, capture_output=True)
    if error:
        assert result.returncode and error in result.stderr, result
    else:
        assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_candidate_records_build_and_download_identity(tmp_path, staged):
    candidate(tmp_path, "prepare", staged)
    output = tmp_path / "output"
    output.mkdir()
    (output / "app-setup.exe").write_bytes(b"abc")
    digest = candidate(tmp_path, "seal", staged)
    record = json.loads((output / "candidate.json").read_text("utf8"))
    resources = record.pop("resources")
    abc_digest = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert record == {
        "commit": staged, "run_id": "123", "run_attempt": "2",
        "workbench_version": "2.2.3", "cli_version": "0.4.0",
        "installer": "app-setup.exe", "installer_sha256": abc_digest,
    }
    assert set(resources) == {"aisc.exe", "wg-transcode.ps1", "aisc-bundle/VERSION",
                              "aisc-bundle/manifest.json", "aisc-bundle/container/data"}
    assert resources["aisc-bundle/container/data"] == abc_digest
    candidate(tmp_path, "verify", staged, "--manifest-sha256", digest)


def test_source_and_resource_mismatch_block_sealing(tmp_path, staged):
    candidate(tmp_path, "prepare", "0" * 40, error="checkout")
    version = tmp_path / "workbench/src-tauri/nsis/bundle/aisc-bundle/VERSION"
    version.write_bytes(b"0.3.2")
    candidate(tmp_path, "prepare", staged, error="CLI version")
    version.write_bytes(b"0.4.0")
    candidate(tmp_path, "prepare", staged)
    candidate(tmp_path, "seal", staged, error="exactly one")
    output = tmp_path / "output"
    output.mkdir()
    (output / "app-setup.exe").write_bytes(b"abc")
    (version.parent / "container/data").write_bytes(b"changed")
    candidate(tmp_path, "seal", staged, error="inputs changed")
    assert not (output / "candidate.json").exists()


def test_download_rejects_mixed_or_incomplete_candidate(tmp_path, staged):
    candidate(tmp_path, "prepare", staged, "--version", "2.2.3-preview.1")
    output = tmp_path / "output"
    output.mkdir()
    installer = output / "app-setup.exe"
    installer.write_bytes(b"abc")
    digest = candidate(tmp_path, "seal", staged, "--version", "2.2.3-preview.1")
    manifest = output / "candidate.json"
    record = json.loads(manifest.read_text("utf8"))
    assert record["workbench_version"] == "2.2.3-preview.1"
    candidate(tmp_path, "verify", "0" * 40, error="commit mismatch")
    installer.write_bytes(b"xyz")
    candidate(tmp_path, "verify", staged, error="installer_sha256 mismatch")
    installer.write_bytes(b"abc")
    del record["resources"]["aisc.exe"]
    manifest.write_text(json.dumps(record), encoding="utf8")
    candidate(tmp_path, "verify", staged, "--manifest-sha256", digest, error="manifest digest")
    candidate(tmp_path, "verify", staged, error="resources")


def test_both_build_paths_validate_same_download_before_acceptance_or_release():
    jobs = WORKFLOW["jobs"]
    steps = jobs["nsis"]["steps"]
    assert steps[0]["with"] == {"ref": "${{ github.sha }}", "persist-credentials": False}

    def index(fragment):
        return next(i for i, step in enumerate(steps) if fragment in step.get("run", ""))

    prepare = index("nsis-candidate.py prepare")
    build = index("npm run tauri build")
    seal = index("nsis-candidate.py seal")
    upload = next(i for i, s in enumerate(steps) if "upload-artifact" in s.get("uses", ""))
    download = next(i for i, s in enumerate(steps) if "download-artifact" in s.get("uses", ""))
    verify = index("nsis-candidate.py verify")
    assert prepare < build < seal < upload < download < verify
    assert index("GITHUB_EVENT_NAME -eq 'push'") < prepare
    assert '--version "$env:WORKBENCH_VERSION"' in steps[prepare]["run"]
    assert "GITHUB_REF_NAME -like" not in steps[build]["run"]
    assert "candidate.json" in steps[upload]["with"]["path"]
    assert steps[upload]["with"]["name"] == steps[download]["with"]["name"]
    assert not any("continue-on-error" in s or "if" in s for s in steps[:verify + 1])
    for job in (jobs["nsis"], jobs["release"]):
        script = next(s["run"] for s in job["steps"] if "nsis-candidate.py verify" in s.get("run", ""))
        assert "--manifest-sha256" in script and "--commit" in script
    release = str(jobs["release"]["steps"])
    assert release.index("nsis-candidate.py verify") < release.index("gh release create")


def test_candidate_checks_built_cli_and_blocks_new_versions_on_legacy_smoke():
    steps = WORKFLOW["jobs"]["nsis"]["steps"]
    lock = next(s["run"] for s in steps if "WORKBENCH_VERSION=$version" in s.get("run", ""))
    assert "version --format json" in lock and ".data.cli_version" in lock
    assert "-internal.$env:GITHUB_RUN_NUMBER" in lock
    assert "--config" in next(s["run"] for s in steps if "npm run tauri build" in s.get("run", ""))
    modern = [s for s in steps if "env.MIGRATION == 'true'" in s.get("if", "")]
    assert "migration.py candidate" in modern[0]["run"]
    assert "candidate.py candidate" in modern[1]["run"]
    assert "always()" in modern[2]["if"] and "upload-artifact" in modern[2]["uses"]
    for step in steps:
        if any(name in step.get("run", "") for name in ("UPGRADE: PASSED", "test-windows-upgrade", "upgrade/matrix")):
            assert step["if"] == "github.event_name == 'push' && env.MIGRATION == 'false'"


def test_empty_manifest_digest_cannot_disable_download_check(tmp_path, staged):
    candidate(tmp_path, "prepare", staged)
    output = tmp_path / "output"
    output.mkdir()
    (output / "app-setup.exe").write_bytes(b"abc")
    candidate(tmp_path, "seal", staged)
    candidate(tmp_path, "verify", staged, "--manifest-sha256", "", error="manifest digest")


@pytest.mark.parametrize("args", [[], ["--preview-pair", "2.2.3-preview.1", "2.2.3-preview.2"]])
def test_migration_refuses_developer_machine(tmp_path, args):
    run = subprocess.run([sys.executable, "scripts/acceptance/migration.py", *args, tmp_path, tmp_path / "out"],
                         env={**os.environ, "GITHUB_ACTIONS": "false"}, capture_output=True, text=True)
    assert run.returncode and "disposable" in run.stderr
    assert not (tmp_path / "out").exists()


def test_preview_pair_is_a_separate_read_only_windows_check():
    inputs = WORKFLOW[True]["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"lower", "higher"} and not any(v.get("required") for v in inputs.values())
    job = WORKFLOW["jobs"]["preview-pair"]
    assert job["if"] == "github.event_name == 'workflow_dispatch' && (inputs.lower != '' || inputs.higher != '')"
    assert "permissions" not in job and job["runs-on"] == "windows-2022"
    steps = job["steps"]
    assert steps[0]["if"] == ("github.repository != 'Wifabric/AISC' || github.ref != 'refs/heads/develop'"
                             " || inputs.lower == '' || inputs.higher == ''")
    assert "throw" in steps[0]["run"] and not steps[0].get("continue-on-error")
    assert steps[1]["with"] == {"ref": "${{ github.sha }}", "persist-credentials": False}
    query, = [s for s in steps if "release_baselines.py" in s.get("run", "")]
    probe, = [s for s in steps if "migration.py --preview-pair" in s.get("run", "")]
    assert steps.index(query) < steps.index(probe)
    assert "GH_TOKEN" in query["env"] and "GH_TOKEN" not in probe["env"]
    assert "${{" not in probe["run"] and "$env:LOWER" in probe["run"] and "$env:HIGHER" in probe["run"]
    assert steps[-1]["if"] == "always()" and steps[-1]["uses"].startswith("actions/upload-artifact@")

def test_release_inventory_locked_before_build_and_retained_on_download(tmp_path, staged):
    inventory = tmp_path / "releases.json"
    inventory.write_text(json.dumps({"2.2.4": "c" * 64}))
    args = ("--releases", str(inventory))
    candidate(tmp_path, "prepare", staged, *args)
    output = tmp_path / "output"
    output.mkdir()
    (output / "app-setup.exe").write_bytes(b"abc")
    inventory.write_text(json.dumps({"2.2.5": "d" * 64}))
    candidate(tmp_path, "seal", staged, *args, error="inputs changed")
    inventory.write_text(json.dumps({"2.2.4": "c" * 64}))
    digest = candidate(tmp_path, "seal", staged, *args)
    candidate(tmp_path, "verify", staged, "--manifest-sha256", digest)
    assert json.loads((output / "candidate.json").read_text())["releases"] == {"2.2.4": "c" * 64}


def test_workflow_collects_independent_baselines_before_lock_and_preserves_blocked_result():
    steps = WORKFLOW["jobs"]["nsis"]["steps"]
    def step(name):
        return next(s for s in steps if name in s.get("run", ""))
    lookup = step("release_baselines.py")
    lock = step("nsis-candidate.py prepare")
    assert steps.index(lookup) < steps.index(lock)
    assert "GH_TOKEN" in lookup["env"] and "GH_TOKEN" not in step("migration.py candidate").get("env", {})
    assert all("--releases" in s["run"] for s in (lock, step("nsis-candidate.py seal")))
    assert "always()" in step("candidate.py candidate")["if"]


def test_development_host_proxy_must_not_enter_installer(tmp_path, staged):
    host = tmp_path / "workbench/src-tauri/nsis/bundle/aisc-bundle/host-proxy"
    host.mkdir()
    (host / "mihomo.exe").write_bytes(b"development fixture")
    candidate(tmp_path, "prepare", staged, error="development-only")
    assert not (tmp_path / ".nsis-inputs.json").exists()
