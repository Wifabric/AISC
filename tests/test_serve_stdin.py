"""Exercise serve over OS pipes with a child that actually reads stdin."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture
def serve_env(tmp_path):
    src = Path(__file__).resolve().parents[1] / "src"
    return dict(os.environ, PYTHONPATH=str(src), AISC_DATA_ROOT=str(tmp_path / "data"))


# A test-only op uses a Python stdin reader in place of docker exec -i.
# Notify the writer after dispatch so serve's buffered reader cannot have
# prefetched the following requests. No Docker daemon or sleeps required.
_SERVER = """
import sys
from aisc.adapters.docker_ import RealDockerExecutor
from aisc.adapters.system import RealProcessRunner
from aisc.cli.commands.serve import OPS, _serve_loop

def probe(args, payload, runtime):
    print('dispatch', flush=True)
    reader = ['-c', 'import sys; print(sys.stdin.buffer.read().hex(), end="")']
    docker = RealDockerExecutor(docker_path=sys.executable)
    if payload.get('mode') == 'system':
        child = RealProcessRunner().run([sys.executable, *reader], timeout=5)
    elif payload.get('mode') == 'events':
        child = docker.run_streaming_captured(reader, lambda *_: None, timeout=5)
    else:
        child = docker.run_captured(reader, input_text=payload.get('stdin'), timeout=5)
    return {'input': bytes.fromhex(child.stdout).decode('utf-8')}, child.exit_code, []

OPS['probe'] = probe
sys.exit(_serve_loop(sys.stdin, sys.stdout))
"""


@pytest.mark.parametrize("payload", [
    {"mode": "events"}, {"mode": "system"},
    {}, {"stdin": ""}, {"stdin": "测试\nsecond line"},
])
def test_child_receives_only_its_input_and_serve_answers_each_request(payload, serve_env, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    with subprocess.Popen(
        [sys.executable, "-c", _SERVER],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        encoding="utf-8", env=serve_env, cwd=workspace,
    ) as server:
        assert json.loads(server.stdout.readline())["type"] == "ready"
        server.stdin.write(json.dumps({"id": 1, "op": "probe", "args": payload}) + "\n")
        server.stdin.flush()
        assert server.stdout.readline().strip() == "dispatch"
        pending = (
            '{"id":2,"op":"cli","args":{"argv":["conversation","list"]}}\n'
            '{"id":3,"op":"version"}\n'
        )
        output, _ = server.communicate(pending, timeout=10)

    assert server.returncode == 0
    results = [json.loads(line) for line in output.splitlines()]
    assert sorted(result["id"] for result in results) == [1, 2, 3]
    by_id = {result["id"]: result["envelope"] for result in results}
    assert all(env["meta"]["exit_code"] == 0 for env in by_id.values())
    assert by_id[1]["data"] == {"input": payload.get("stdin", "")}
    assert by_id[2]["meta"]["command"] == "conversation"
    assert by_id[2]["data"]["conversations"] == []
    assert by_id[3]["meta"]["command"] == "version"
    assert by_id[3]["data"]["cli_version"]


def test_binary_cli_reader_gets_exact_utf8_payload_over_serve(serve_env):
    content = "# 测试\r\nproxies: []\n"
    request = {"id": 1, "op": "cli", "args": {
        "argv": ["network", "subscription", "import-file"], "stdin": content,
    }}
    proc = subprocess.run(
        [sys.executable, "-m", "aisc", "serve", "--stdio"],
        input=json.dumps(request) + "\n", capture_output=True,
        encoding="utf-8", env=serve_env, timeout=10, check=True,
    )
    ready, result = map(json.loads, proc.stdout.splitlines())
    assert ready["type"] == "ready"
    assert result["id"] == 1 and result["ok"], result
    assert result["envelope"]["data"]["config_sha256"] == (
        "sha256:" + hashlib.sha256(content.encode()).hexdigest()
    )
