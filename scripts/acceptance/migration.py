"""Destructive NSIS matrix for fresh GitHub-hosted Windows runners only."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import urllib.request

if (sys.platform != "win32" or os.getenv("GITHUB_ACTIONS") != "true"
        or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted" or os.getenv("AISC_DATA_ROOT")):
    raise SystemExit("requires a disposable GitHub-hosted Windows runner")

import winreg

from collect_evidence import verify_install
from installation_probes import check_refusal
from nsis_dialogs import cancel_installed, remove, startup
from release_baselines import FIXED, REPO, PairUnavailable, asset, preview_pair, select
from status import downgrade_deferral, migration_cases, migration_passed, unique_fields

LOCAL = Path(os.environ["LOCALAPPDATA"])
APP = LOCAL / "AISC Workbench"
DATA = LOCAL / "AISC/data"
TEMP = Path(os.environ["RUNNER_TEMP"])
PROJECT = TEMP / "migration-project"
PRODUCT = r"Software\aisc\AISC Workbench"
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\AISC Workbench"
SID = "11191119-1111-4111-8111-000000000001"
ALTERNATE = TEMP / "AISC alternate target"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def registry(name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, name) as key:
            return {n: (v, kind) for n, v, kind in
                    (winreg.EnumValue(key, i) for i in range(winreg.QueryInfoKey(key)[1]))}
    except FileNotFoundError:
        return None


def tree(root):
    if not root.exists():
        return None
    return {p.relative_to(root): digest(p) if p.is_file() else None for p in root.rglob("*")}


def snapshot():
    return (registry(PRODUCT), registry(UNINSTALL), registry("Environment").get("Path"),
            tree(APP), tree(DATA), tree(PROJECT), tree(ALTERNATE))


def silent(exe, expected=0, flag="/S"):
    code = subprocess.run([exe, flag], timeout=180).returncode
    require(code == expected, f"expected {expected}, got {code}")


def install(setup, manifest, identity):
    require(digest(setup) == identity["sha256"], "installer changed")
    silent(setup)
    for relative, expected in manifest["resources"].items():
        require(digest(APP / relative) == expected, "installed resource mismatch")
    info = verify_install(APP, setup, APP / "aisc-bundle", identity)
    require(info["cli"] == info["bundle"] == manifest["cli_version"], "CLI mismatch")
    require((APP / "uninstall-ui.exe").is_file(), "missing UI worker")
    user_path, path_type = registry("Environment")["Path"]
    require(path_type == winreg.REG_EXPAND_SZ and user_path.lower().split(";").count(str(APP).lower()) == 1,
            "missing, duplicate or mistyped user PATH")
    resolved = shutil.which("aisc.exe", path=os.path.expandvars(user_path))
    require(resolved and Path(resolved) == APP / "aisc.exe", "unexpected user PATH resolution")
    subprocess.run([APP / "aisc.exe", "build", "--dry-run", "--tag", "smoke:latest", "--events",
                    "--cc-switch-manifest", APP / "aisc-bundle/config/cc-switch-manifest.json"],
                   check=True, timeout=120, capture_output=True,
                   env=dict(os.environ, AISC_DATA_ROOT=str(TEMP / "build-probes")))


def seed():
    PROJECT.mkdir()
    (PROJECT / "project.txt").write_text("retain project")
    cli = APP / "aisc.exe"
    root = json.loads(subprocess.check_output(
        [cli, "data-root", "doctor", "--workspace", PROJECT, "--format", "json"], timeout=60))["data"]["data_root"]
    require(Path(root["root"]) == DATA, "unexpected default root")
    settings = DATA / "config/settings.json"
    settings.parent.mkdir(exist_ok=True, parents=True)
    settings.write_text('{"schema_version":1,"revision":7,"aisc_cli_path":null,"ui":{"theme":"dark"}}')
    provider = Path(root["workspace_dirs"]["cc-switch"]) / "cc-switch.db"
    provider.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(provider)
    try:
        db.execute("CREATE TABLE providers (id TEXT, app_type TEXT, name TEXT)")
        db.execute("INSERT INTO providers VALUES ('qa','codex','QA')")
        db.commit()
    finally:
        db.close()
    transcript = Path(root["workspace_dirs"]["codex"]) / f"sessions/2026/11/19/rollout-2026-11-19T00-00-00-{SID}.jsonl"
    transcript.parent.mkdir(exist_ok=True, parents=True)
    transcript.write_text(json.dumps(dict(type="session_meta", payload=dict(id=SID, cwd=str(PROJECT)))) + "\n"
                          + json.dumps(dict(type="response_item", timestamp="2026-11-19T00:00:00Z",
                                            payload=dict(type="message", role="user", content=[
                                                dict(type="input_text", text="migration retention probe")]))))
    return {p: digest(p) for p in (settings, provider, transcript, PROJECT / "project.txt")}


def retained(samples):
    require(all(digest(p) == value for p, value in samples.items()), "lost or changed sample")


def removed(samples):
    require(registry(UNINSTALL) is None and not any((APP / name).exists() for name in (
        "workbench.exe", "aisc.exe", "uninstall.exe", "uninstall-ui.exe")), "incomplete removal")
    require(str(APP).lower() not in registry("Environment").get("Path", ("",))[0].lower().split(";"),
            "owned path not removed")
    retained(samples)


def download(baseline, digests):
    name = asset(baseline)
    path = TEMP / name
    urllib.request.urlretrieve(f"https://github.com/{REPO}/releases/download/v{baseline}/{name}", path)
    require(digest(path) == digests[baseline], "baseline SHA256 mismatch")
    return path


def install_baseline(path, baseline):
    silent(path)
    require(registry(UNINSTALL)["DisplayVersion"][0] == baseline, "wrong registered version")
    if baseline not in FIXED:
        windows = json.loads(subprocess.check_output(
            ["pwsh", "-NoProfile", "-File", Path(__file__).with_name("verify-install.ps1"), APP],
            timeout=60))
        require(windows == {"registry": baseline, "product": baseline}, "wrong installed product")


def replace_with_baseline(setup, report, samples, baseline):
    path = download(baseline, report["baseline_sha256"])
    remove(setup, report["install"]["version"])
    removed(samples)
    install_baseline(path, baseline)
    retained(samples)


def run_probe(command):
    return subprocess.run(command, timeout=300).returncode


def require_clean_runner():
    require(not ALTERNATE.exists() and not APP.exists() and not DATA.exists() and registry(PRODUCT) is None
            and registry(UNINSTALL) is None and not PROJECT.exists(), "runner already in use")


def exercise(setup, manifest, report, step, previous, higher):
    version = report["install"]["version"]
    require_clean_runner()
    step("fresh")
    install(setup, manifest, report["install"])
    require(not DATA.exists(), "fresh install or probes changed user data")
    startup(APP / "workbench.exe", os.environ.copy())
    samples = seed()
    # Use a real, recognized offline package. Holding its original open denies
    # rename during the transaction, after earlier staged files were published.
    package = next((APP / "aisc-bundle/container/downloads").glob("codex-*.tgz"))
    saved = TEMP / package.name
    shutil.copyfile(package, saved)
    for baseline in (version, *FIXED, *([previous] if previous else [])):
        # Keep the whole predecessor transaction in its own check, including readback.
        mark = step
        if baseline == previous:
            step("previous_preview")
            mark = lambda _name: None
        if baseline != version:
            mark("confirm_uninstall")
            replace_with_baseline(setup, report, samples, baseline)
        else:
            step("alternate_directory")
            check_refusal(setup, version, APP, snapshot, run_probe, cancel_installed, alternate=ALTERNATE)
        require(registry(UNINSTALL)["DisplayVersion"][0] == baseline, "wrong baseline")
        mark("reject_overwrite")
        before = snapshot()
        for flag in ("/S", "/P", "/UPDATE"):
            silent(setup, 49, flag)
            if baseline == version:
                silent(APP / "uninstall.exe", 50, flag)
            require(snapshot() == before, "refusal changed state")
        mark("cancel_unchanged")
        remove(setup, baseline, cancel=True)
        require(snapshot() == before, "cancel changed state")
        mark("confirm_uninstall")
        remove(setup, baseline, legacy=baseline in FIXED)
        removed(samples)
        if baseline == version:
            step("file_conflict")
            package.parent.mkdir(parents=True, exist_ok=True)
            conflict = package.parent / "codex-user.tgz"
            with conflict.open("xb") as stream:
                stream.write(b"unknown")
            before = snapshot()
            silent(setup, 42)
            require(snapshot() == before, "conflict changed state")
            conflict.unlink()
            standalone = APP / "aisc.exe"
            with standalone.open("xb") as stream:
                stream.write(b"independent CLI marker")
            before = snapshot()
            silent(setup, 42)
            require(snapshot() == before, "standalone CLI changed")
            standalone.unlink()
            step("rollback")
            shutil.copyfile(saved, package)
            before = snapshot()
            with package.open("rb"):
                silent(setup, 44)
            require(snapshot() == before, "rollback changed state")
        mark("separate_install")
        install(setup, manifest, report["install"])
        mark("data_restore")
        retained(samples)
        restored = subprocess.check_output([APP / "aisc.exe", "conversation", "read", "--workspace", PROJECT,
                                            "--agent", "codex", "--conversation-id", SID, "--format", "json"], timeout=90)
        require(b"migration retention probe" in restored, "cannot read restored conversation")
        report["completed_baselines"].append(baseline)

    report["not_run"] = downgrade_deferral(higher)
    print("reject_downgrade NOT RUN:", report["not_run"]["reject_downgrade"], flush=True)


def main(directory, evidence):
    evidence.mkdir()
    manifest = json.loads((directory / "candidate.json").read_bytes())
    setup, = directory.glob("*-setup.exe")
    releases = manifest["releases"]
    previous, higher = select(manifest["workbench_version"], releases)
    checks = dict.fromkeys(migration_cases(previous), "NOT RUN")
    report = dict(suite="migration", commit=manifest["commit"], run_id=manifest["run_id"],
                  run_attempt=manifest["run_attempt"], cli_version=manifest["cli_version"],
                  install=dict(version=manifest["workbench_version"], sha256=digest(setup)),
                  completed_baselines=[], intervention="none", intervened=False,
                  baseline_sha256={**FIXED, **{v: releases[v] for v in (previous, higher) if v}},
                  higher_version=higher, previous_preview=previous or "NOT RUN",
                  previous_reason=None if previous else "no applicable published preview")
    current = "build"

    def step(name):
        nonlocal current
        checks[current] = "PASS"
        current = name
        print(name, flush=True)

    try:
        require((manifest["commit"], manifest["run_id"], manifest["run_attempt"], manifest["workbench_version"],
                 manifest["installer_sha256"]) == (os.environ["GITHUB_SHA"], os.environ["GITHUB_RUN_ID"],
                 os.environ["GITHUB_RUN_ATTEMPT"], os.environ["WORKBENCH_VERSION"], report["install"]["sha256"]),
                "wrong candidate identity")
        exercise(setup, manifest, report, step, previous, higher)
        checks[current] = "PASS"
    except Exception as error:
        checks[current] = "FAIL"
        report["error"] = type(error).__name__
        print(current, type(error).__name__, str(error) if type(error) is RuntimeError else "", file=sys.stderr)
    report["checks"] = [dict(case=k, status=v) for k, v in checks.items()]
    report["first_status"] = report["status"] = next(s for s in ("FAIL", "NOT RUN", "PASS") if s in checks.values())
    (evidence / "migration.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    return int(not migration_passed(checks, previous, higher, report.get("not_run")))


def run_pair(lower, higher, inventory, evidence):
    evidence.mkdir()
    report = dict(suite="preview_pair", repository=REPO, commit=os.environ["GITHUB_SHA"],
                  run_id=os.environ["GITHUB_RUN_ID"], run_attempt=os.environ["GITHUB_RUN_ATTEMPT"],
                  lower_version=lower, higher_version=higher, reject_downgrade="NOT RUN")
    stage = "runner"
    outcome = "FAIL"
    try:
        require(os.environ["GITHUB_REPOSITORY"] == REPO and os.environ["GITHUB_REF"] == "refs/heads/develop"
                and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch", "unexpected Preview pairing context")
        require_clean_runner()
        stage = "inventory"
        releases = json.loads(inventory.read_bytes(), object_pairs_hook=unique_fields)
        digests = preview_pair(lower, higher, releases)
        report["baseline_sha256"] = digests
        stage = "download_higher"
        installed = download(higher, digests)
        stage = "install_higher"
        install_baseline(installed, higher)
        stage = "seed"
        samples = seed()
        stage = "download_lower"
        setup = download(lower, digests)
        stage = "reject_downgrade"
        report["reject_downgrade"] = "FAIL"
        check_refusal(setup, higher, APP, snapshot, run_probe, cancel_installed)
        retained(samples)
        outcome = report["reject_downgrade"] = "PASS"
    except PairUnavailable:
        report["not_run"] = {"reject_downgrade": "missing published installer or SHA256"}
        outcome = "NOT RUN"
    except Exception as error:
        report.update(error=type(error).__name__, failed_stage=stage)
        print(stage, type(error).__name__, file=sys.stderr)
    report["status"] = outcome
    report["first_status"] = outcome if report["run_attempt"] == "1" else None
    (evidence / "preview-pair.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    return int(report["first_status"] != "PASS")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--preview-pair"]:
        _, _, lower, higher, inventory, evidence = sys.argv
        sys.exit(run_pair(lower, higher, Path(inventory), Path(evidence)))
    sys.exit(main(Path(sys.argv[1]).resolve(), Path(sys.argv[2])))
