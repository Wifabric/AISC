"""Windows installed-app probe. Never attach to an existing Workbench."""
import argparse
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
from collect_evidence import failure, verify_install
from aisc.application.runtime import workspace_key_for


def docker(*args):
    return sp.check_output(["docker", *args], text=True, timeout=40).split()


def run(args, report, root):
    install = args.install.resolve(strict=True)
    report["install"] = verify_install(install, args.installer, install / "aisc-bundle")
    if "workbench.exe" in sp.check_output(["tasklist", "/fi", "IMAGENAME eq workbench.exe", "/fo", "csv"]).lower().decode(errors="ignore"):
        raise RuntimeError("Close Workbench before running isolated tests")
    workspace = root / "workspace"
    workspace.mkdir()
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
        "--remote-debugging-port=0 --remote-debugging-address=127.0.0.1 --disable-webgl")
    startup = sp.STARTUPINFO()
    startup.dwFlags |= sp.STARTF_USESHOWWINDOW
    startup.wShowWindow = 1 if args.visible else 0
    app = sp.Popen([install / "workbench.exe", "--aisc-cli", install / "aisc.exe"],
                   env=env, cwd=root, startupinfo=startup, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    try:
        sp.run(["node", HERE / "probe.mjs", root, args.out], check=True, timeout=450)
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
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    report = {"suite": "desktop", "requested_window": "visible" if args.visible else "hidden",
              "renderer": "DOM", "viewport": [1580, 960], "status": "FAIL", "checks": []}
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
        if len(report["checks"]) == 5 and not report["errors"] and all(
                c["status"] == "PASS" for c in report["checks"]):
            report["status"] = "PASS"
    except Exception as exc:
        report["errno"] = getattr(exc, "errno", None)
        report.update(failure(exc, "desktop" if "install" in report else "install"))
        if isinstance(exc, RuntimeError):
            report["error"] = str(exc)
    (args.out / "desktop.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    print(json.dumps(report, indent=2))
    return int(report["status"] != "PASS")


if __name__ == "__main__":
    sys.exit(main())
