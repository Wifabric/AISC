"""Check what the installed Workbench would read, without launching it or Docker."""
import json
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.mark.parametrize("language", ["zh-CN", "en-US"])
def test_official_refresh_starts_with_owned_localized_settings(tmp_path, monkeypatch, language):
    probe = Path(__file__).parents[1] / "scripts/acceptance/desktop/run.py"
    monkeypatch.setattr(sys, "path", sys.path.copy())
    run = runpy.run_path(str(probe))["run"]
    args = SimpleNamespace(install=tmp_path, installer=tmp_path / "setup.exe",
                           recovery=False, renderer="DOM", visible=True, official_refresh=language)

    class LaunchIntercepted(Exception):
        pass

    process = Mock(STARTF_USESHOWWINDOW=1)
    process.STARTUPINFO.return_value.dwFlags = 0
    process.check_output.return_value = b""
    process.Popen.side_effect = LaunchIntercepted
    monkeypatch.setitem(run.__globals__, "sp", process)
    for name in ("verify_install", "candidate_commit", "verify_image", "docker"):
        monkeypatch.setitem(run.__globals__, name, Mock(return_value=None))

    with pytest.raises(LaunchIntercepted):
        run(args, {}, tmp_path)
    data = Path(process.Popen.call_args.kwargs["env"]["AISC_DATA_ROOT"])
    assert data == tmp_path / "data"
    settings = json.loads((data / "config/settings.json").read_text(encoding="utf8"))
    assert settings["ui"]["language"] == language
    # Recovery requires a recognizable owner even when no explicit CLI is selected.
    assert settings["aisc_cli_path"] is None
    assert settings["schema_version"] == 1
    assert settings["revision"] == 0
