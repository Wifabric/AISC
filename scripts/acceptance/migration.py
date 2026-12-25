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
from nsis_dialogs import remove, startup
from status import MIGRATION

LOCAL = Path(os.environ["LOCALAPPDATA"])
APP = LOCAL / "AISC Workbench"
DATA = LOCAL / "AISC/data"
TEMP = Path(os.environ["RUNNER_TEMP"])
PROJECT = TEMP / "migration-project"
PRODUCT = r"Software\aisc\AISC Workbench"
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\AISC Workbench"
SID = "11191119-1111-4111-8111-000000000001"
BASELINES = {
    "2.1.19": "c790ed32e2360964813500382f578952617cd76b7dd4a9344f39427fc82be60d",
    "2.2.2": "2bfaff5e5f06076a1f72bbb30294fd490d29d95ddde7f519e7d85fe068cf45ca",
}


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
    return {p.relative_to(root): digest(p) if p.is_file() else None for p in root.rglob("*")}


def snapshot():
    return (registry(PRODUCT), registry(UNINSTALL), registry("Environment").get("Path"),
            tree(APP), tree(DATA), tree(PROJECT))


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


def exercise(setup, manifest, report, step):
    version = report["install"]["version"]
    require(not APP.exists() and not DATA.exists() and registry(PRODUCT) is None
            and registry(UNINSTALL) is None and not PROJECT.exists(), "runner already in use")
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
    for baseline in (version, *BASELINES):
        if baseline != version:
            step("confirm_uninstall")
            remove(setup, version)
            removed(samples)
            asset = f"AISC-Workbench-{baseline}-setup.exe"
            path = TEMP / asset
            urllib.request.urlretrieve(f"https://github.com/Wifabric/AISC/releases/download/v{baseline}/{asset}", path)
            require(digest(path) == BASELINES[baseline], "baseline SHA256 mismatch")
            silent(path)
        require(registry(UNINSTALL)["DisplayVersion"][0] == baseline, "wrong baseline")
        step("reject_overwrite")
        before = snapshot()
        for flag in ("/S", "/P", "/UPDATE"):
            silent(setup, 49, flag)
            if baseline == version:
                silent(APP / "uninstall.exe", 50, flag)
            require(snapshot() == before, "refusal changed state")
        step("cancel_unchanged")
        remove(setup, baseline, cancel=True)
        require(snapshot() == before, "cancel changed state")
        step("confirm_uninstall")
        remove(setup, baseline, legacy=baseline != version)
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
        step("separate_install")
        install(setup, manifest, report["install"])
        step("data_restore")
        retained(samples)
        restored = subprocess.check_output([APP / "aisc.exe", "conversation", "read", "--workspace", PROJECT,
                                            "--agent", "codex", "--conversation-id", SID, "--format", "json"], timeout=90)
        require(b"migration retention probe" in restored, "cannot read restored conversation")
        report["completed_baselines"].append(baseline)


def main(directory, evidence):
    evidence.mkdir()
    manifest = json.loads((directory / "candidate.json").read_bytes())
    setup, = directory.glob("*-setup.exe")
    checks = dict.fromkeys(MIGRATION, "NOT RUN")
    report = dict(suite="migration", commit=manifest["commit"], run_id=manifest["run_id"],
                  run_attempt=manifest["run_attempt"], cli_version=manifest["cli_version"],
                  install=dict(version=manifest["workbench_version"], sha256=digest(setup)),
                  completed_baselines=[], baseline_sha256=BASELINES, intervention="none", intervened=False,
                  previous_preview="NOT RUN")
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
        exercise(setup, manifest, report, step)
        checks[current] = "PASS"
    except Exception as error:
        checks[current] = "FAIL"
        report["error"] = type(error).__name__
        print(current, type(error).__name__, str(error) if type(error) is RuntimeError else "", file=sys.stderr)
    report["checks"] = [dict(case=k, status=v) for k, v in checks.items()]
    report["first_status"] = report["status"] = next(s for s in ("FAIL", "NOT RUN", "PASS") if s in checks.values())
    (evidence / "migration.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    return int(report["status"] != "PASS")


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]).resolve(), Path(sys.argv[2])))
