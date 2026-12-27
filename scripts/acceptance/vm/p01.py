"""P01 guest acceptance. Only invoked from the checked Windows console task."""

import base64
import hashlib
import json
import os
import queue
import re
import subprocess as sp
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

ROOT = Path.cwd()
EXE = Path(r"C:\AISC Workbench\aisc.exe")


class ProbeError(ValueError):
    """A failed assertion with a diagnostic assigned by the probe."""


def check(condition, label):
    if not condition:
        raise ProbeError(label)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_installation(request, report):
    base = Path(r"C:\AISC-QA") / request["fresh"]
    first = base / "scenario/first.json"
    manifest = base / "candidate/candidate.json"
    check(
        sha(first) == request["first"]
        and sha(manifest) == request["manifest"]
        and sha(EXE) == request["cli"],
        "artifact digests",
    )
    fresh = json.loads(first.read_bytes())
    candidate = json.loads(manifest.read_bytes())
    check(
        fresh["status"] == "PASS"
        and fresh["unmodified_pass"] is True
        and fresh["suite"] == "full"
        and len(fresh["checks"]) == 14
        and all(c["status"] == "PASS" for c in fresh["checks"])
        and fresh["commit"] == candidate["commit"]
        and candidate["commit"] == request["commit"]
        and candidate["installer_sha256"] == request["installer"]
        and fresh["image"]["id"] == "sha256:" + request["image"]
        and candidate["workbench_version"] == request["version"]
        and candidate["installer_sha256"] == fresh["install"]["sha256"],
        "original Fresh",
    )
    installer = manifest.parent / candidate["installer"]
    check(installer.parent == manifest.parent and installer.name == candidate["installer"], "installer name")
    sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts/acceptance")]
    from collect_evidence import verify_install

    info = verify_install(EXE.parent, installer, EXE.parent / "aisc-bundle")
    check(info["version"] == request["version"] and info["cli"] == fresh["install"]["cli"], "installation")
    report.update(installer=info["sha256"], commit=fresh["commit"])
    return fresh["image"]["id"], info


def verify_original(request, report):
    image, info = verify_installation(request, report)
    check(
        re.fullmatch("sha256:[a-f0-9]{64}", image)
        and docker("image", "inspect", "super-claude:latest", "--format", "{{.Id}}") == image,
        "original image",
    )
    report["image"] = image[7:]
    return image, info["cli"]


def main():
    request = json.loads((ROOT / "request.json").read_bytes())
    report = dict(request=request, status="FAIL", stage="identity", checks={})
    try:
        image, version = verify_original(request, report)
        exercise(report, image, version)
    except Exception as exc:
        # Do not serialize exception text, arbitrary Docker output or terminal bytes.
        log(report["stage"], type(exc).__name__)
        reason = str(exc) if isinstance(exc, ProbeError) else type(exc).__name__
        report["reason"] = reason if re.fullmatch(r"[a-zA-Z0-9 /_-]{1,48}", reason) else "invalid response"
    else:
        report.update(status="PASS", stage="done")
    report["events"] = (ROOT / "audit.txt").read_text(encoding="utf8").splitlines()
    with (ROOT / "result.json").open("x", encoding="utf8") as file:
        json.dump(report, file)
    return int(report["status"] != "PASS")


def log(*parts):
    with (ROOT / "audit.txt").open("a", encoding="utf8") as f:
        print(*parts, file=f)


def docker(*a):
    return sp.check_output(["docker", *a], stderr=sp.PIPE, timeout=35).decode("utf8").strip()


def encode_frame(a):
    return (json.dumps(a, ensure_ascii=True) + "\n").encode()


def cli(i, argv, **kw):
    return dict(id=i, op="cli", args=dict(argv=argv, **kw))


def receive(q, limit):
    return q.get(timeout=max(0.01, limit - time.monotonic()))


def start_reader(fn):
    t = threading.Thread(target=fn, daemon=True)
    t.start()
    return t


@contextmanager
def process(args, **kw):
    p = sp.Popen(args, stdout=sp.PIPE, **kw)
    try:
        yield p
    finally:
        if p.stdin is not None and not p.stdin.closed:
            try:
                p.stdin.close()
            except BrokenPipeError:
                pass
        if p.poll() is None:
            if p.stdin is None:
                p.kill()
            try:
                p.wait(timeout=12)
            except sp.TimeoutExpired:
                p.kill()
                p.wait(timeout=8)


BAD_FRAME = object()


def rows(q, p, parse):
    try:
        for line in p.stdout:
            stamp = time.perf_counter_ns()
            frame = parse(line)
            if not isinstance(frame, dict):
                raise ValueError("non-object frame")
            q.put((stamp, frame))
    except Exception:
        q.put((time.perf_counter_ns(), BAD_FRAME))
    finally:
        q.put((time.perf_counter_ns(), None))


def run_serve(runtime, report):
    ws, rid, cid, name = runtime.ws, runtime.rid, runtime.cid, runtime.name
    checks = report["checks"]
    exe, env, root = EXE, runtime.env, ws.parent
    with (
        (root / "serve.err").open("xb") as errors,
        process([exe, "serve", "--stdio"], cwd=ws, env=env, stdin=sp.PIPE, stderr=errors) as p,
    ):
        q = queue.Queue()
        start_reader(lambda: rows(q, p, json.loads))

        def write(*frames):
            p.stdin.write(b"".join(map(encode_frame, frames)))
            p.stdin.flush()

        results = {}
        exits = {}
        streams = {}
        clock = {}

        def nextframe(deadline):
            stamp, m = receive(q, deadline)
            check(m is not BAD_FRAME, "malformed response")
            if m is None:
                return False
            kind = m["type"]
            if kind == "result":
                i = m["id"]
                check(type(i) is int and i not in results, "duplicate ID " + str(i))
                check(i in range(1, 10), "unexpected ID")
                clock[i] = stamp
                check(m["ok"], "transport ID " + str(i))
                e = m["envelope"]
                meta = e["meta"]
                cmd = [
                    "",
                    "usage",
                    "network",
                    "conversation",
                    "version",
                    "conversation",
                    "conversation",
                    "session.open",
                    "session.open",
                    "session.open",
                ][i]
                log("id", i, cmd, "ok", meta["exit_code"] == 0)
                check(meta["command"] == cmd and meta["exit_code"] == 0, "command/status ID " + str(i))
                results[i] = e["data"]
            elif kind in ("pty.output", "pty.exit"):
                s = m["sid"]
                check(s in streams and s not in exits, "unexpected or late PTY")
                if kind == "pty.exit":
                    exits[s] = m["exit_code"]
                else:
                    streams[s].extend(base64.b64decode(m["data"], validate=True))
            else:
                check(kind == "log", "unexpected frame")
            return True

        def until(fn, secs=35):
            end = time.monotonic() + secs
            while not fn():
                check(time.monotonic() < end, "timeout")
                check(nextframe(end), "early EOF")

        _, ready = receive(q, time.monotonic() + 25)
        check(
            ready["type"] == "ready"
            and ready["serve_protocol"] == 4
            and ready["cli_version"] == runtime.version,
            "serve banner",
        )
        report["stage"] = "fanout"
        where = ["--workspace", str(ws)]
        batch = [
            cli(2, ["network", "nodes", "mode", *where, "--runtime-id", rid]),
            cli(3, ["conversation", "list", *where]),
            dict(id=4, op="version", args={}),
        ]
        with process(
            [
                "docker",
                "events",
                "--since",
                str(int(time.time()) - 3),
                "--filter",
                "container=" + cid,
                "--filter",
                "event=exec_start",
                "--format",
                "{{json .}}",
            ],
            stderr=sp.DEVNULL,
        ) as ev:
            eq = queue.Queue()
            start_reader(lambda: rows(eq, ev, json.loads))
            write(cli(1, ["usage", "overview", *where]))
            end = time.monotonic() + 30
            while True:
                started, event = receive(eq, end)
                check(event is not None and event is not BAD_FRAME, "docker events EOF")
                action = event.get("Action", "")
                if "aisc-cc-provider" in action and "usage" in action and event["Actor"]["ID"] == cid:
                    break
            write(*batch)
            sent = time.perf_counter_ns()
            until(lambda: len(results) >= 4)
        log(
            "exec_start -> sent(us)",
            (sent - started) // 1000,
            "sent -> first reply(us)",
            (min(clock.values()) - sent) // 1000,
        )
        check((min(clock.values()) - sent) >= 1000, "no measurable overlap")
        u = results[1]["workspaces"]
        log(
            "usage workspaces",
            len(u),
            "live",
            len(u) == 1 and u[0].get("source") == "live",
            "direct",
            results[2].get("mode", "").lower() == "direct",
            "empty",
            results[3].get("conversations") == [],
            "version match",
            results[4].get("cli_version") == runtime.version,
        )
        check(
            len(u) == 1
            and u[0]["container"] == name
            and u[0]["source"] == "live"
            and Path(u[0]["workspace_path"]) == ws,
            "usage",
        )
        check(
            results[2]["mode"].lower() == "direct"
            and results[3]["conversations"] == []
            and results[4]["cli_version"] == runtime.version,
            "fanout data",
        )
        log("usage=live mode=direct history=empty version=", runtime.version)
        checks.update(
            live=True,
            direct=True,
            empty=True,
            dispatch_us=(sent - started) // 1000,
            overlap_us=(min(clock.values()) - sent) // 1000,
        )
        report["stage"] = "input"
        sample = "第一行 P01-CLI\n第二行 你好 AISC"
        write(cli(5, ["conversation", "import", *where, "--agent", "claude", "--title", "P01"], stdin=sample))
        until(lambda: 5 in results)
        write(
            cli(
                6,
                [
                    "conversation",
                    "read",
                    *where,
                    "--agent",
                    "claude",
                    "--conversation-id",
                    results[5]["conversation_id"],
                ],
            )
        )
        until(lambda: 6 in results)
        msg = results[6]["messages"]
        check(len(msg) == 1 and msg[0]["role"] == "user" and msg[0]["text"] == sample, "UTF8 readback")
        log("explicit UTF8 LF readback exact", len(sample.encode()), "bytes")
        checks["utf8_bytes"] = len(sample.encode())
        report["stage"] = "serve"
        for i, n in enumerate((0, 7, 130), 7):
            s = str(uuid.uuid4())
            streams[s] = bytearray()
            write(
                dict(
                    id=i,
                    op="session.open",
                    args=dict(session_id=s, runtime_id=rid, workspace=str(ws), agent="bash"),
                )
            )
            until(lambda: i in results)
            check(
                results[i]["session_id"] == s
                and results[i]["agent"] == "bash"
                and results[i]["container"] == name,
                "session identity",
            )

            def send(b):
                write(dict(type="pty.input", sid=s, data=base64.b64encode(b).decode()))

            def wait_for(b):
                until(lambda: b in clean(streams[s]) or s in exits)

            exercise_io(n, send, wait_for, lambda: clean(streams[s]))
            until(lambda: s in exits)
            verify(checks, "serve", n, exits[s], clean(streams[s]))
        checks["ids"] = sorted(results)
        p.stdin.close()
        end = time.monotonic() + 22
        while nextframe(end):
            check(time.monotonic() < end, "EOF timeout")
        check(p.wait(timeout=12) == 0 and set(results) == set(range(1, 10)) and len(exits) == 3, "serve EOF")
        log("EOF unique result IDs 1-9, 3 PTY exits, serve=0")


def clean(b):
    return bytes(b).replace(b"\r", b"")


def exercise_io(n, send, wait_for, read):
    send(b"echo typed=$((2+3))\n")
    wait_for(b"typed=5\n")
    check(b"typed=5\n" in read(), "typed")
    send(b"\x1b[200~echo pasted=$((7+4))\x1b[201~\n")
    wait_for(b"pasted=11\n")
    check(b"pasted=11\n" in read(), "paste")
    if n == 130:
        send(b"echo RUN=$((9+8)); sleep 12\n")
        wait_for(b"RUN=17\n")
        time.sleep(0.35)
        send(b"\x03")
        time.sleep(0.45)
        send(b"rc=$?; echo INTERRUPT=$rc; exit $rc\n")
    else:
        send(
            (
                "printf '第一行=%d\\n第二行=%d\\n' 31 32; seq 1 40000; echo END=$((7*6)); exit "
                + str(n)
                + "\n"
            ).encode()
        )


tail = "第一行=31\n第二行=32\n".encode() + b"".join(f"{i}\n".encode() for i in range(1, 40001)) + b"END=42\n"


def verify(checks, channel, n, rc, b):
    suffix = tail if n != 130 else b"INTERRUPT=130\n"
    log(
        channel,
        "expected",
        n,
        "actual",
        rc,
        "typed",
        b.count(b"typed=5\n"),
        "paste",
        b.count(b"pasted=11\n"),
        "complete",
        b.count(suffix),
        "bytes",
        len(b),
    )
    check(
        type(rc) == int and rc == n and all(b.count(v) == 1 for v in (b"typed=5\n", b"pasted=11\n", suffix)),
        "PTY content/status",
    )
    checks[channel].append(rc)
    checks["input_count"] += 1
    checks["paste_count"] += 1
    checks["tails"] += int(n != 130)


def standalone(runtime, checks, n):
    ws, rid, exe, env, root = runtime.ws, runtime.rid, EXE, runtime.env, runtime.ws.parent
    args = [
        exe,
        "session",
        "open",
        "--runtime-id",
        rid,
        "--session-id",
        str(uuid.uuid4()),
        "--agent",
        "bash",
        "--workspace",
        str(ws),
    ]
    f = root / f"cli-{n}.err"
    with f.open("xb") as stderr, process(args, cwd=ws, env=env, stdin=sp.PIPE, stderr=stderr) as p:
        b = bytearray()

        def collect():
            while chunk := p.stdout.read1(65536):
                b.extend(chunk)

        t = start_reader(collect)

        def send(v):
            p.stdin.write(v)
            p.stdin.flush()

        def wait_for(v):
            end = time.monotonic() + 28
            while v not in clean(b) and t.is_alive() and time.monotonic() < end:
                time.sleep(0.02)

        exercise_io(n, send, wait_for, lambda: clean(b))
        code = p.wait(timeout=45)
        t.join(5)
        check(not t.is_alive(), "incomplete drain")
        verify(checks, "standalone", n, code, clean(b))
    check(b"ReadFile" not in f.read_bytes(), "ReadFile")


def exercise(report, image, version):
    from types import SimpleNamespace

    root = ROOT
    checks = report["checks"]
    checks.update(serve=[], standalone=[], input_count=0, paste_count=0, tails=0, cleanup=False)
    ws = root / "ws"
    ws.mkdir()
    os.environ["AISC_DATA_ROOT"] = str(root / "data")
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("PYTHON", "CLAUDE_", "ANTHROPIC_", "CODEX_", "OPENAI_", "AISC_"))
    }
    env["AISC_DATA_ROOT"] = str(root / "data")
    rid = str(uuid.uuid4())
    run_id = report["request"]["run"]
    name = "p01-" + run_id
    report["stage"] = "fixture"
    cid = docker(
        "run",
        "-d",
        "--rm",
        "--pull=never",
        "--network",
        "none",
        "--cap-drop",
        "ALL",
        "--name",
        name,
        "--label",
        "io.aisc.p01=" + run_id,
        "-e",
        "CLAUDE_CONFIG_DIR=/tmp/testclaude",
        "-e",
        "CC_SWITCH_CONFIG_DIR=/tmp/testcc",
        "-e",
        "CODEX_CONFIG_DIR=/tmp/testcodex",
        "-e",
        "CODEX_HOME=/tmp/testcodex",
        "--entrypoint",
        "/bin/sleep",
        image,
        "480",
    )
    check(len(cid) == 64 and all(c in "0123456789abcdef" for c in cid), "container id")
    try:
        info = json.loads(docker("inspect", cid))[0]
        check(
            info["Image"] == image
            and info["Name"] == "/" + name
            and not info["Mounts"]
            and info["HostConfig"]["NetworkMode"] == "none",
            "runtime isolation",
        )
        context = json.dumps(
            dict(runtime_id=rid, codex_config_dir="/tmp/testcodex", claude_config_dir="/tmp/testclaude")
        )
        docker(
            "exec",
            cid,
            "sh",
            "-ec",
            """mkdir -p /tmp/testclaude /tmp/testcc /tmp/testcodex /run/aisc /run/aisc-mihomo /root/app /tmp/mh /etc/mihomo
printf '%s' "$1" >/run/aisc/runtime-context.json
printf 'mode: direct\nlog-level: error\nrules:\n  - MATCH,DIRECT\n' >/etc/mihomo/config.yaml""",
            "sh",
            context,
        )
        docker(
            "exec",
            "-d",
            cid,
            "mihomo",
            "-d",
            "/tmp/mh",
            "-f",
            "/etc/mihomo/config.yaml",
            "-ext-ctl-unix",
            "/run/aisc-mihomo/control.sock",
        )
        docker(
            "exec",
            cid,
            "sh",
            "-ec",
            "for i in $(seq 1 100); do test -S /run/aisc-mihomo/control.sock && exit 0; sleep .1; done; exit 1",
        )
        check(
            all(
                k in info["Config"]["Env"]
                for k in ["CLAUDE_CONFIG_DIR=/tmp/testclaude", "CC_SWITCH_CONFIG_DIR=/tmp/testcc"]
            ),
            "scope dirs",
        )
        from aisc.adapters.container_registry import register
        from aisc.application.data_root import workspace_state_dir

        register(
            workspace_state_dir(ws),
            name,
            dict(runtime_id=rid, workspace=str(ws), network="direct", scope="temporary"),
        )
        runtime = SimpleNamespace(ws=ws, env=env, name=name, rid=rid, cid=cid, version=version)
        run_serve(runtime, report)
        report["stage"] = "standalone"
        for code in (0, 7, 130):
            standalone(runtime, checks, code)
    finally:
        previous = report["stage"]
        report["stage"] = "cleanup"
        docker("rm", "-f", cid)
        check(not docker("ps", "-aq", "--filter", "id=" + cid), "cleanup")
        checks["cleanup"] = True
        report["stage"] = previous


if __name__ == "__main__":
    sys.exit(main())
