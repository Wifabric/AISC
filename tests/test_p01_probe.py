"""P01 guest CLI, wire traffic and host evidence replay. No real Docker or Hyper-V."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

VM = Path(__file__).resolve().parents[1] / "scripts/acceptance/vm"


def test_missing_original_fails_before_docker(tmp_path):
    request = {"fresh": "install1-20251212121212", "first": "1" * 64}
    (tmp_path / "request.json").write_text(json.dumps(request))
    result = subprocess.run(
        [sys.executable, "-I", "-B", VM / "p01.py"], cwd=tmp_path, timeout=8, capture_output=True
    )
    assert result.returncode == 1
    report = json.loads((tmp_path / "result.json").read_bytes())
    assert report["status"] == "FAIL"
    assert report["stage"] == "identity"
    assert str(tmp_path) not in json.dumps(report)


@pytest.mark.parametrize(
    "bad", ["", "dup", "cmd", "mode", "late", "paste", "utf8", "tail", "exit", "broken", "null"]
)
def test_wire_results_through_eof(tmp_path, monkeypatch, bad):
    monkeypatch.chdir(tmp_path)
    tmp_path = tmp_path / "ws"
    tmp_path.mkdir()
    import base64, queue, runpy
    from types import SimpleNamespace

    module = runpy.run_path(str(VM / "p01.py"))

    class Stream:
        def __init__(self):
            self.q = queue.Queue()
            self.stdout = iter(self.q.get, None)
            self.stdin = self
            self.s = 0
            self.closed = False

        def wait(self, timeout):
            return 0

        def poll(self):
            return 0

        def put(self, obj):
            self.q.put(json.dumps(obj).encode() + b"\n")

        def flush(self):
            pass

        def close(self):
            self.closed = True
            if bad == "late" and self is server:
                self.put(self.last)
            if bad in ("broken", "null") and self is server:
                self.q.put(b"bad\n" if bad == "broken" else b"null\n")
                self.put(self.last)
            self.q.put(None)

        def result(self, i, op, data):
            self.last = dict(
                type="result", ok=True, id=i, envelope=dict(meta=dict(command=op, exit_code=0), data=data)
            )
            self.put(self.last)
            if bad == "dup" and i == 2:
                self.put(self.last)

        def write(self, b):
            for line in b.splitlines():
                x = json.loads(line)
                i = x.get("id")
                if not i:
                    d = base64.b64decode(x["data"])
                    if b"typed" in d:
                        z = b"typed=5\n"
                    elif b"pasted" in d:
                        assert d.startswith(b"\x1b[200~") and d.endswith(b"\x1b[201~\n")
                        z = b"pasted=11\n" * (2 if bad == "paste" else 1)
                    elif b"RUN=" in d:
                        z = b"RUN=17\n"
                    elif b"seq" in d:
                        z = (
                            "第一行=31\n第二行=32\n" + "\n".join(map(str, range(1, 40001))) + "\nEND=42\n"
                        ).encode()
                        if bad == "tail":
                            z = z[:-1]
                    elif b"exit" in d:
                        z = b"INTERRUPT=130\n"
                    else:
                        assert d == b"\x03"
                        continue
                    self.put(dict(type="pty.output", data=base64.b64encode(z).decode(), sid=x["sid"]))
                    if b"exit" in d:
                        self.put(
                            dict(
                                type="pty.exit",
                                exit_code=1 if bad == "exit" else (0, 7, 130)[self.s - 7],
                                sid=x["sid"],
                            )
                        )
                elif i == 1:
                    events.put(
                        dict(Actor=dict(ID="cid"), Action="exec_start: /usr/local/bin/aisc-cc-provider usage")
                    )
                elif i == 2:
                    self.result(
                        1,
                        "usage",
                        dict(
                            workspaces=[
                                dict(container="example", source="live", workspace_path=str(tmp_path))
                            ]
                        ),
                    )
                    self.result(2, "network", dict(mode="rule" if bad == "mode" else "direct"))
                elif i == 3:
                    self.result(3, "version" if bad == "cmd" else "conversation", dict(conversations=[]))
                elif i == 4:
                    self.result(4, "version", dict(cli_version="0.3.2"))
                elif i == 5:
                    self.text = x["args"]["stdin"]
                    self.result(5, "conversation", dict(conversation_id="test"))
                elif i == 6:
                    self.result(
                        6,
                        "conversation",
                        dict(messages=[dict(role="user", text="bad" if bad == "utf8" else self.text)]),
                    )
                else:
                    self.s = i
                    self.result(
                        i,
                        "session.open",
                        dict(session_id=x["args"]["session_id"], agent="bash", container="example"),
                    )

    events = Stream()
    server = Stream()
    server.put(dict(type="ready", cli_version="0.3.2", serve_protocol=4))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kw: events if args[0] == "docker" else server)
    report = {"stage": "fanout", "checks": {"input_count": 0, "paste_count": 0, "tails": 0, "serve": []}}
    runtime = SimpleNamespace(ws=tmp_path, rid="runtime", cid="cid", name="example", env={}, version="0.3.2")
    try:
        if bad:
            with pytest.raises(ValueError):
                module["run_serve"](runtime, report)
        else:
            module["run_serve"](runtime, report)
            assert report["checks"]["ids"] == list(range(1, 10))
            assert report["checks"]["serve"] == [0, 7, 130]
    finally:
        events.q.put(None)


def test_wrong_runtime_network_is_removed(monkeypatch, tmp_path):
    import runpy

    monkeypatch.chdir(tmp_path)
    module = runpy.run_path(str(VM / "p01.py"))
    calls = []

    def docker(*args):
        calls.append(args)
        if args[0] == "run":
            assert "--rm" in args and args[args.index("--network") + 1] == "none"
            assert "CC_SWITCH_CONFIG_DIR=/tmp/testcc" in args
            return "f" * 64
        if args[0] == "inspect":
            return json.dumps(
                [
                    {
                        "Name": "/" + calls[0][calls[0].index("--name") + 1],
                        "Image": "original",
                        "HostConfig": {"NetworkMode": "bridge"},
                        "Mounts": [],
                    }
                ]
            )
        return ""

    monkeypatch.setitem(module["exercise"].__globals__, "docker", docker)
    report = {"checks": {}, "request": {"run": "abc"}}
    with pytest.raises(ValueError, match="isolation"):
        module["exercise"](report, "original", "0.3.2")
    assert ("rm", "-f", "f" * 64) in calls
    assert report["checks"]["cleanup"] is True


def test_package_contains_checked_console_entry_and_no_host_data(tmp_path, monkeypatch):
    # Match the host fixture. The enclosing gate may pass incomplete Git overrides.
    monkeypatch.setenv("GIT_CONFIG_COUNT", "0")
    import zipfile

    scope = "P01:vm:bios:install1-20260211111111:first:manifest:cli:acl:commit:installer:image"
    subprocess.run(
        [sys.executable, VM / "p01-package.py", "pack", tmp_path, "2.2.3-internal.1", "D-1", scope, "run"],
        check=True,
    )
    with zipfile.ZipFile(tmp_path / "payload.zip") as z:
        assert {"run.ps1", "p01.py", "request.json", "src/aisc/VERSION"} <= set(z.namelist())
        assert not any("secrets/" in name or name.endswith(".clixml") for name in z.namelist())


def test_report_rejects_other_image_and_never_leaks_guest_output(tmp_path):
    request = {"commit": "a" * 40, "installer": "b" * 64, "image": "c" * 64}
    (tmp_path / "request.json").write_text(json.dumps(request))
    report = dict(
        request=request,
        **request,
        status="PASS",
        stage="done",
        checks=dict(
            ids=list(range(1, 10)),
            live=True,
            direct=True,
            empty=True,
            utf8_bytes=39,
            serve=[0, 7, 130],
            standalone=[0, 7, 130],
            input_count=6,
            paste_count=6,
            tails=4,
            cleanup=True,
            dispatch_us=25,
            overlap_us=1200,
        ),
        untrusted="do not export",
    )

    def run(value):
        return subprocess.run(
            [sys.executable, VM / "p01-package.py", "collect", tmp_path],
            input=json.dumps(value),
            text=True,
            capture_output=True,
            timeout=5,
        )

    assert run(dict(report, image="d" * 64)).returncode != 0
    assert run(report).returncode != 0
    events = (Path(__file__).parent / "fixtures/p01-events.txt").read_text().splitlines()
    assert run(dict(report, events=events[:-1])).returncode != 0
    assert run(dict(report, events=[events[1], *events[1:]])).returncode != 0
    assert run(dict(report, events=[s.replace("1200", "1234") for s in events])).returncode != 0
    report["events"] = events
    assert not (tmp_path / "result.json").exists()
    failed = tmp_path / "failed"
    failed.mkdir()
    (failed / "request.json").write_text(json.dumps(request))
    result = subprocess.run(
        [sys.executable, VM / "p01-package.py", "failed", failed],
        input=json.dumps(report),
        text=True,
        capture_output=True,
        timeout=5,
    )
    assert result.returncode == 1
    assert json.loads((failed / "result.json").read_bytes())["status"] == "FAIL"
    assert run(report).returncode == 0
    assert "do not export" not in (tmp_path / "result.json").read_text()
    assert "standalone" in (tmp_path / "audit.txt").read_text()


@pytest.mark.parametrize("reason", ["typed", "paste", "no measurable overlap"])
def test_task_failure_preserves_cause_and_filtered_guest_events(tmp_path, reason):
    (tmp_path / "request.json").write_text("{}")
    report = dict(request={}, status="FAIL", stage="serve", reason=reason,
                  events=["id 2 network ok True", "id 3 private-error", "private-error"])
    result = subprocess.run(
        [sys.executable, VM / "p01-package.py", "failed", tmp_path],
        input=json.dumps(report), text=True, capture_output=True, timeout=5,
    )
    assert result.returncode == 1
    log = (tmp_path / "audit.txt").read_text()
    assert reason in log and "id 2 network ok True" in log and "private-error" not in log
    assert "private-error" not in (tmp_path / "result.json").read_text()
