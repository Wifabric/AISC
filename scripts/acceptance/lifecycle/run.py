"""Opt-in socket policy test against a verified installed CLI and local image."""
import argparse
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import sys
import tempfile

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE.parent), str(ROOT / "src")]
from collect_evidence import failure, verify_image, verify_install


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("install", type=Path)
    parser.add_argument("installer", type=Path)
    parser.add_argument("--allow-test-socket", required=True, action="store_true")
    args = parser.parse_args()
    report = {"suite": "lifecycle", "status": "FAIL", "not_run": ["installed rollback injection"]}
    phase = "install"
    stream = io.StringIO()
    try:
        install = args.install.resolve(strict=True)
        bundle = install / "aisc-bundle"
        report["install"] = verify_install(install, args.installer, bundle)
        phase = "image"
        report["image"] = verify_image(bundle, "super-claude:latest")
        phase = "lifecycle"
        exercise = runpy.run_path(str(ROOT / "tests/integration/docker/test_docker_socket_restart.py"))
        base = tempfile.mkdtemp(prefix="aisc-lc-")
        try:
            with pytest.MonkeyPatch.context() as patch, redirect_stdout(stream):
                exercise["_exercise_restart"](Path(base), patch, install / "aisc.exe")
        finally:
            shutil.rmtree(("\\\\?\\" if os.name == "nt" else "") + base)
        report["status"] = "PASS"
    except (Exception, pytest.skip.Exception) as exc:
        report.update(failure(exc, phase))
    report["checks"] = [s.split() for s in stream.getvalue().splitlines() if s.startswith(("True ", "False "))]
    print(json.dumps(report, indent=2))
    return int(report["status"] != "PASS")


if __name__ == "__main__":
    sys.exit(main())
