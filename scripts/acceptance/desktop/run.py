"""Windows installed-app probe. Never attach to an existing Workbench."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import shutil
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parents[2] / "src"))
from collect_evidence import candidate_commit, failure, verify_install, verify_image
from aisc.application.runtime import workspace_key_for


def docker(*args):
    return sp.check_output(["docker", *args], text=True, timeout=40).split()


def run(args, report, root):
    install = args.install.resolve(strict=True)
    report["install"] = verify_install(install, args.installer, install / "aisc-bundle")
    commit = candidate_commit(args.installer, report["install"])
    if commit:
        report["commit"] = commit
    if "workbench.exe" in sp.check_output(["tasklist", "/fi", "IMAGENAME eq workbench.exe", "/fo", "csv"]).lower().decode(errors="ignore"):
        raise RuntimeError("Close Workbench before running isolated tests")
    report["image"] = verify_image(install / "aisc-bundle", "super-claude:latest")
    workspace = root / "workspace"
    workspace.mkdir()
    if args.recovery:
        shutil.copyfile(HERE / "stream.py", workspace / "stream.py")
    label = "label=io.aisc.workspace-key=" + workspace_key_for(str(workspace))
    if docker("ps", "-aq", "--filter", label):
        raise RuntimeError("workspace already in use")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(
        ("AISC_", "CLAUDE_", "ANTHROPIC_", "CODEX_", "OPENAI_", "WEBVIEW2_"))}
    for var, name in [("AISC_DATA_ROOT", "data"), ("APPDATA", "roaming"), ("LOCALAPPDATA", "local"),
                      ("WEBVIEW2_USER_DATA_FOLDER", "webview")]:
        (root / name).mkdir()
        env[var] = str(root / name)
    env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = (
        "--remote-debugging-port=0 --remote-debugging-address=127.0.0.1"
        + (" --disable-webgl" if args.renderer == "DOM" else ""))
    startup = sp.STARTUPINFO()
    startup.dwFlags |= sp.STARTF_USESHOWWINDOW
    startup.wShowWindow = 1 if args.visible else 0
    if args.official_refresh:
        config = root / "data/config"
        config.mkdir(exist_ok=True)
        # Match Settings::default so recovery recognizes the preseeded data root.
        (config / "settings.json").write_text(json.dumps({
            "schema_version": 1, "revision": 0, "aisc_cli_path": None,
            "ui": {"language": args.official_refresh},
        }))
    app = sp.Popen([install / "workbench.exe", "--aisc-cli", install / "aisc.exe"],
                   env=env, cwd=root, startupinfo=startup, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    try:
        command = ["node", HERE / "probe.mjs", root, args.out, args.renderer]
        if args.recovery:
            command.append("--auto-recovery" if args.auto_recovery else "--recovery")
            if args.test_clipboard:
                command.append("--test-clipboard")
        if args.official_refresh:
            command.extend(["--official-refresh", args.official_refresh, label, str(app.pid)])
        sp.run(command, check=True, timeout=1800 if args.recovery else 450,
               env=dict(os.environ, AISC_TEST_VERSION=report["install"]["version"]))
        report.update(json.loads((args.out / "webview.json").read_text(encoding="utf8")))
        handle = sp.check_output(["pwsh", "-NoProfile", "-Command",
                                  f"(Get-Process -Id {app.pid}).MainWindowHandle"], timeout=15)
        report["visible_at_end"] = bool(int(handle.strip()))
    finally:
        if app.poll() is None:
            app.terminate()
            app.wait(timeout=20)
        for cid in docker("ps", "-aq", "--filter", label):
            docker("rm", "-f", cid)
        if docker("ps", "-aq", "--filter", label):
            raise RuntimeError("runtime cleanup failed")


def retry_readonly(func, path, info):
    if not isinstance(info[1], PermissionError):
        raise info[1]
    os.chmod(path, 0o700)
    func(path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("install", type=Path)
    parser.add_argument("installer", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--visible", action="store_true")
    parser.add_argument("--renderer", choices=["DOM", "WebGL"], default="DOM")
    parser.add_argument("--recovery", action="store_true", help="interactive fault exercise in the temporary workspace")
    parser.add_argument("--auto-recovery", action="store_true", help="drive isolated stream faults and verify counters")
    parser.add_argument("--test-clipboard", action="store_true", help="dedicated disposable Windows guest only")
    parser.add_argument("--official-refresh", choices=["en-US", "zh-CN"])
    args = parser.parse_args()
    if args.official_refresh and (args.recovery or args.auto_recovery or not args.visible):
        parser.error("official refresh requires its own visible session")
    if args.auto_recovery:
        args.recovery = True
    if args.test_clipboard and (not args.auto_recovery or os.getenv("AISC_DISPOSABLE_GUEST") != "YES"):
        parser.error("dedicated guest and --auto-recovery required")
    if args.test_clipboard:
        identity = HERE.parent / "vm" / "check-identity.ps1"
        check = sp.run(["pwsh", "-NoProfile", "-NonInteractive", "-File", str(identity),
                        "-GuestUUID", os.getenv("AISC_GUEST_UUID", "")], timeout=20)
        if check.returncode:
            parser.error("VM console identity mismatch")
    if args.recovery and not args.visible:
        parser.error("--recovery requires --visible")
    args.out.mkdir(parents=True, exist_ok=False)
    suite = "official-refresh" if args.official_refresh else "recovery" if args.recovery else "desktop"
    report = {"suite": suite, "locale": args.official_refresh,
              "started": datetime.now(timezone.utc).isoformat(), "requested_window": "visible" if args.visible else "hidden",
              "renderer": args.renderer, "viewport": [1580, 960], "status": "FAIL", "checks": []}
    try:
        root = Path(tempfile.mkdtemp(prefix="aisc-ui-")).resolve()
        try:
            run(args, report, root)
        finally:
            for attempt in range(10):
                try:
                    shutil.rmtree("\\\\?\\" + str(root), onerror=retry_readonly)
                    break
                except OSError:
                    if attempt == 9:
                        raise
                    time.sleep(1)
        if args.auto_recovery and (args.out / "exercise.json").exists():
            report["exercise"] = json.loads((args.out / "exercise.json").read_text(encoding="utf8"))
        expected = 4 if args.official_refresh else 6
        if len(report["checks"]) == expected and not report["errors"] and all(
                c["status"] == "PASS" for c in report["checks"]):
            if args.recovery:
                if report.get("faultHits") == {"once": 1, "repeat": 2, "close": 2}:
                    report["status"] = "PENDING"
            elif not args.visible or report["visible_at_end"]:
                report["status"] = "PASS"
    except Exception as exc:
        report["errno"] = getattr(exc, "errno", None)
        report.update(failure(exc, "desktop" if "install" in report else "install"))
        if isinstance(exc, RuntimeError):
            report["error"] = str(exc)
    (args.out / "desktop.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    print(json.dumps(report, indent=2))
    return int(report["status"] == "FAIL")


if __name__ == "__main__":
    sys.exit(main())
