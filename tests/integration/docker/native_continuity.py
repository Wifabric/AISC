"""Offline PTYs for the Workbench continuity test. Only use in disposable containers."""
import base64
import json
import os
import pty
import re
import sqlite3
import subprocess
import sys
import termios
import threading
import uuid
from pathlib import Path

import replay_native_switch as replay
from native_sse import stream

output_lock = threading.Lock()
tasks = {}
arrivals = []
cancelled = []
finished = {}
invalidated = {}
input_bytes = {}


def emit(**data):
    with output_lock:
        print("RESULT " + json.dumps(data), flush=True)


def respond(handler, node, body):
    agent = "claude" if "/messages" in handler.path else "codex"
    key = f"fixture-{sys.argv[1]}-{agent}-{node}"
    if node != "official" and handler.headers.get("Authorization") != "Bearer " + key and (
            handler.headers.get("X-Api-Key") != key):
        replay.auth_errors.append((agent, node))
    markers = re.findall(r"tangerine(\d+)", json.dumps(body))
    answer = "Auxiliary"
    if body.get("tools") and markers:
        number = int(markers[-1])
        arrivals.append([agent, node, number])
        answer = "REPLY" + str(number)
        if number % 10 == 9:
            # The engine must cancel this streaming request itself.
            handler.send_response(200)
            handler.send_header("Content-Type", "text/event-stream")
            handler.end_headers()
            first = stream(agent, handler.path, body["model"], "UNEXPECTED").split(b"\n\n", 1)[0]
            handler.wfile.write(first + b"\n\n")
            handler.wfile.flush()
            handler.connection.settimeout(40)
            try:
                if handler.connection.recv(1) == b"":
                    cancelled.append(number)
            except ConnectionResetError:
                cancelled.append(number)
            return
        if number % 10 == 1:
            answer = "".join(f"中文LINE{i:03}\n" for i in range(1, 201)) + answer
    handler.send_body(stream(agent, handler.path, body["model"], answer), "text/event-stream")


def operation(agent, op, *args, **payload):
    result = subprocess.run(["python3", "/product/aisc-cc-provider", op, "--agent", agent,
                             "--require-provider-isolation", *args],
                            input=json.dumps(payload), capture_output=True, text=True, timeout=35)
    if result.returncode and agent in invalidated:
        assert op in ("switch", "routing")
        return {"fixture_failure": op}
    assert not result.returncode, (agent, op, result.returncode)
    return json.loads(result.stdout)


def install():
    replay.home = Path("/tmp/aisc-home")
    replay.install()
    (replay.cli / "cc-switch").replace(replay.cli / "cc-switch-real")
    (replay.cli / "cc-switch").symlink_to("/product/cc-switch-wrapper")
    replay.run("cc-switch", "-a", "codex", "provider", "list")
    replay.run("cc-switch", "daemon", "start", "--detach")
    models = replay.run("codex-real", "debug", "models", "--bundled").encode()
    (replay.home / ".claude/.claude.json").write_text(json.dumps({
        "hasCompletedOnboarding": True, "bypassPermissionsModeAccepted": True, "theme": "dark",
        "projects": {str(replay.workspace): {"hasTrustDialogAccepted": True}}}))
    replay.listen("official", 443, models, replay.tls_context(), respond=respond)

    for i, node in enumerate(["a", "b"]):
        replay.listen(node, 17701 + i, models, respond=respond)
    for agent in ["codex", "claude"]:
        replay.switch(agent, "official")
        operation(agent, "routing", action="mode", mode="direct", has_open_tabs=False)
        if agent == "codex":
            replay.run("cc-switch", "settings", "codex-history", "enable")
        for i, node in enumerate(["a", "b"]):
            url = f"http://127.0.0.1:{17701+i}" + ("/v1" if agent == "codex" else "")
            operation(agent, "add", id=node, name=node, mode="custom", base_url=url,
                      api_key=f"fixture-{sys.argv[2]}-{agent}-{node}", model="model-" + node)
        replay.fixture_login(agent)
        replay.switch(agent, "a")


def start(sid, agent, resume):
    uuid.UUID(sid)
    master, slave = pty.openpty()
    termios.tcsetwinsize(slave, (32, 140))
    args = ["setsid", "-c", "python3", replay.helper, "open", "--runtime-id", replay.runtime,
            "--session-id", sid, "--agent", agent, "--require-provider-isolation"]
    if resume:
        args.extend(["--resume-id", resume])
    process = subprocess.Popen(args, stdin=slave, stdout=slave, stderr=slave)
    tasks[sid] = master
    os.close(slave)

    def drain():
        while True:
            try:
                data = os.read(master, 65536)
            except OSError:
                break
            if not data:
                break
            emit(sid=sid, event=dict(type="output", bytes=base64.b64encode(data).decode()))
        finished[sid] = process.wait()
        tasks.pop(sid)
        os.close(master)
        emit(sid=sid, event=dict(type="exit", reason="process_exit", exitCode=finished[sid]))

    threading.Thread(target=drain, daemon=True).start()


def handle(cmd, sessionId=None, agent=None, **args):
    if cmd == "identity_control":
        return dict(arrivals=arrivals, wrong=sorted({agent for agent, node in replay.auth_errors}))
    if sys.argv[1] == sys.argv[2]:
        assert not replay.auth_errors, replay.auth_errors
    if cmd in ("invalidate_on_switch", "restore_credentials"):
        # In the disposable workspace only, invalidate both selected and
        # destination rows after preflight. Keep the original worker alive.
        with sqlite3.connect(replay.home / ".cc-switch/cc-switch.db") as db:
            if cmd == "invalidate_on_switch":
                rows = db.execute("SELECT settings_config, id FROM providers WHERE app_type=? AND id IN ('a','b')",
                                  (agent,)).fetchall()
                assert len(rows) == 2 and agent not in invalidated
                invalidated[agent] = rows
                db.execute("UPDATE providers SET settings_config=? WHERE app_type=? AND id IN ('a','b')",
                           (json.dumps({"env": {"ANTHROPIC_BASE_URL": "http://127.0.0.1"}}), agent))
            else:
                db.executemany("UPDATE providers SET settings_config=? WHERE id=? AND app_type=?",
                               [(raw, pid, agent) for raw, pid in invalidated.pop(agent)])
        return
    if cmd == "open_session":
        start(sessionId, agent, args.get("resumeConversationId"))
    elif cmd == "write_session":
        if sessionId in tasks:
            written = os.write(tasks[sessionId], bytes(args["bytes"]))
            input_bytes[sessionId] = input_bytes.get(sessionId, 0) + written
    elif cmd == "live_session_conversations":
        return dict(sessions=json.loads(replay.run("python3", replay.helper, "list")),
                    arrivals=arrivals, finished=finished, cancelled=cancelled, input_bytes=input_bytes)
    elif cmd == "resize_session":
        if sessionId in tasks:
            termios.tcsetwinsize(tasks[sessionId], (args["rows"], args["cols"]))
    elif cmd == "conversation_preflight":
        cid = args["conversationId"]
        folder = ".claude/projects" if agent == "claude" else ".codex/sessions"
        assert any((replay.home / folder).rglob(f"*{cid}.jsonl"))
        return dict(conversation_id=cid, agent=agent)
    elif cmd == "cc_switch_switch":
        return operation(agent, "switch", "--id", args["providerId"])
    elif cmd == "cc_switch_routing":
        result = operation(agent, "routing", **args["request"])
        return result if "fixture_failure" in result else result["routing"]
    elif cmd == "close_session":
        replay.run("python3", replay.helper, "terminate", "--runtime-id", replay.runtime, "--session-id", sessionId)
        return dict(reason="user_close", exit_code=None, finished_at_ms=1)
    elif cmd == "cc_switch_providers":
        return operation(agent, "list")
    else:
        raise ValueError(cmd)


if __name__ == "__main__":
    assert sys.argv[1] in ("main", "other") and sys.argv[2] in ("main", "other")
    install()
    emit(runtime=replay.runtime)
    for line in sys.stdin:
        request = json.loads(line)
        emit(id=request.pop("id"), result=handle(**request))
