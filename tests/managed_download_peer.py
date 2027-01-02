"""Offline CLI test peer. Only Docker inspection and exec are substituted."""
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from aisc.application import extensions as ext
from aisc.cli.main import main


def adapter(argv, *, timeout, input_text):
    args = argv[argv.index(ext.ADAPTER_PATH) + 1:]
    assert "--managed-download" in args, "Workspace must not issue downloads"
    assert not any("private" in value or "archives" in value for value in args)
    result = subprocess.run([sys.executable, "-I", str(ROOT / "container/aisc-extensions-adapter"), *args],
                            timeout=timeout, capture_output=True, input=input_text.encode("utf-8"))
    return SimpleNamespace(exit_code=result.returncode, stdout=result.stdout.decode("utf-8"),
                           stderr=result.stderr.decode("utf-8"))


if __name__ == "__main__":
    with mock.patch.object(ext, "resolve_running_container", return_value="synthetic"), \
         mock.patch("aisc.adapters.docker_.RealDockerExecutor.run_captured", side_effect=adapter):
        main()
