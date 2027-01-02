"""Managed extension transfers through Serve protocol 4 and one-shot CLI."""
from __future__ import annotations

import io
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest import mock

from aisc.cli.commands import serve
from aisc.application import extensions as ext


def test_resident_download_is_frame_local_and_old_adapter_is_not_retried():
    seen = []
    def reject(argv, **options):
        seen.append((argv, options["input_text"]))
        return SimpleNamespace(exit_code=2, stdout="", stderr="unrecognized arguments: --managed-download private-value")

    argv = ["extensions", "skill-search", "--runtime-id", "00000000-0000-4000-8000-000000000000",
            "--query", "sample"]
    body = json.dumps({"market": {"skills": [{"name": "private-value"}]}})
    with mock.patch.object(ext, "resolve_running_container", return_value="fixture"), \
         mock.patch("aisc.adapters.docker_.RealDockerExecutor.run_captured", side_effect=reject):
        result = serve._run_op("cli", {"argv": argv + ["--managed-download"], "stdin": body}, None)
        assert result["envelope"]["errors"][0]["code"] == ext.UNSUPPORTED_OP, result
        assert "private-value" not in json.dumps(result)
        assert len(seen) == 1
        assert "--managed-download" in seen[0][0]
        assert "private-value" not in str(seen[0][0])
        assert json.loads(seen[0][1]) == json.loads(body)
        result = serve._run_op("cli", {"argv": argv + ["--managed-download"]}, None)
        assert result["envelope"]["errors"][0]["code"] == "AISC_ERR_USAGE"
        assert len(seen) == 1
        serve._run_op("cli", {"argv": argv}, None)
        assert len(seen) == 2 and seen[1][1] == ""
        assert "--managed-download" not in seen[1][0]


def test_market_by_resident_serve_and_description_by_child(tmp_path):
    import base64
    import zipfile
    import os
    peer = [sys.executable, str(Path(__file__).with_name("managed_download_peer.py"))]
    env = dict(os.environ, AISC_DATA_ROOT=str(tmp_path / "root"), CC_SWITCH_CONFIG_DIR=str(tmp_path))
    argv = ["--managed-download", "--runtime-id", "00000000-0000-4000-8000-000000000000",
            "--workspace", str(tmp_path / "workspace"), "--format", "json"]
    frames = [
        {"id":"before", "op":"cli", "args":{"argv":["version"]}},
        {"id":"market", "op":"cli", "args":{"argv":["extensions", "skill-search", "--query", "sample", *argv],
            "stdin":json.dumps({"market": {"skills":[{"source":"test/demo","skillId":"good"}]}})}},
        {"id":"after", "op":"cli", "args":{"argv":["version"]}},
    ]
    out = subprocess.run([*peer, "serve", "--stdio"], env=env, capture_output=True, timeout=30,
                         input="".join(json.dumps(f)+"\n" for f in frames).encode())
    banner, *responses = map(json.loads, out.stdout.splitlines())
    assert banner["serve_protocol"] == 4
    assert [f["id"] for f in responses] == ["before","market","after"]
    assert responses[1]["envelope"]["errors"] == []
    assert responses[1]["envelope"]["data"]["items"][0]["id"] == "test/demo:good"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("demo-main/skills/good/SKILL.md", "---\nname: good\ndescription: Synthetic\n---\n")
    body = json.dumps({"archives":{"test/demo":base64.b64encode(buf.getvalue()).decode()}})
    out = subprocess.run([*peer, "extensions", "skill-describe", "--id", "test/demo:good", *argv],
                         input=body.encode(), capture_output=True, timeout=30, env=env)
    assert json.loads(out.stdout)["data"]["items"][0]["description"] == "Synthetic"
    assert b"archives" not in out.stdout + out.stderr
    help_text = subprocess.run([*peer, "extensions", "skill-search", "--help"], capture_output=True, env=env)
    assert help_text.returncode == 0
    assert b"--managed-download" not in help_text.stdout + help_text.stderr
