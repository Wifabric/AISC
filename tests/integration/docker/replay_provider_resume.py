"""JSON lines bridge for the Workbench switch test. Offline disposable containers only."""
import json
import re
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path

import replay_native_switch as replay
from native_sse import stream


def scenario(agent):
    replay.home = Path("/tmp/aisc-home")
    replay.install()
    (replay.cli / "cc-switch").replace(replay.cli / "cc-switch-real")
    (replay.cli / "cc-switch").symlink_to("/product/cc-switch-wrapper")
    replay.run("cc-switch", "-a", agent, "provider", "list")
    replay.run("cc-switch", "daemon", "start", "--detach")
    models = replay.run("codex-real", "debug", "models", "--bundled").encode()
    (replay.home / ".claude/.claude.json").write_text(json.dumps({
        "hasCompletedOnboarding": True, "bypassPermissionsModeAccepted": True, "theme": "dark",
        "projects": {str(replay.workspace): {"hasTrustDialogAccepted": True}}}))
    attempts = []

    def respond(handler, node, body):
        key = "fixture-" + node
        if node != "official" and handler.headers.get("Authorization") != "Bearer " + key and (
                handler.headers.get("X-Api-Key") != key):
            replay.auth_errors.append((agent, node))
        markers = re.findall(r"tangerine(\d+)", json.dumps(body))
        if body.get("tools") and markers:
            attempts.append([node, int(markers[-1]), "REPLY1" in json.dumps(body)])
            answer = "REPLY" + markers[-1]
        else:
            answer = "Auxiliary"
        handler.send_body(stream(agent, handler.path, body["model"], answer), "text/event-stream")

    def operation(op, *args, **data):
        result = subprocess.run(["python3", "/product/aisc-cc-provider", op, "--agent", agent,
                                 "--require-provider-isolation", *args],
                                input=json.dumps(data), capture_output=True, text=True, timeout=35)
        assert not result.returncode, (op, result.returncode)
        return json.loads(result.stdout)

    replay.listen("official", 443, models, replay.tls_context(), respond=respond)
    replay.switch(agent, "official")
    operation("routing", action="mode", mode="direct", has_open_tabs=False)
    replay.run("cc-switch", "settings", "codex-history", "enable")
    for i, node in enumerate(["a", "b"]):
        port = 17701 + i
        replay.listen(node, port, models, respond=respond)
        url = f"http://127.0.0.1:{port}" + ("/v1" if agent == "codex" else "")
        operation("add", id=node, name=node, mode="custom", base_url=url,
                  api_key="fixture-" + node, model="model-" + node)
    replay.fixture_login(agent)
    login = replay.home / (".codex/auth.json" if agent == "codex" else ".claude/.credentials.json")
    before = login.read_bytes()
    replay.switch(agent, "a")
    # Old mixed configuration: b's transport copy is stale but TOML owns its key.
    if agent == "codex":
        with sqlite3.connect(replay.home / ".cc-switch/cc-switch.db") as db:
            db.execute("""UPDATE providers SET settings_config=json_set(
                settings_config,'$.auth.OPENAI_API_KEY','fixture-a') WHERE app_type='codex' AND id='b'""")

    def tmux(*args):
        return replay.run("tmux", "-S", str(replay.root / "socket"), *args)

    def sessions():
        return json.loads(replay.run("python3", replay.helper, "list"))

    def handle(op, sid=None, conversation=None, number=None, **payload):
        if op == "list":
            return operation("list")
        if op == "switch":
            return operation("switch", "--id", payload["target"])
        if op == "routing":
            return operation("routing", **payload["request"])["routing"]
        if op == "sessions":
            return {"sessions": sessions()}
        if op == "preflight":
            folder = ".claude/projects" if agent == "claude" else ".codex/sessions"
            assert any((replay.home / folder).rglob(f"*{conversation}.jsonl"))
            return {"conversation_id": conversation, "agent": agent}
        if op == "close":
            replay.run("python3", replay.helper, "terminate", "--runtime-id", replay.runtime, "--session-id", sid)
            return {"reason": "user_close", "exit_code": None, "finished_at_ms": 1}
        if op == "open":
            uuid.UUID(sid)
            args = ["--resume-id", conversation] if conversation else []
            tmux("new-session", "-d", "-s", sid, "-c", str(replay.workspace), "-x", "150", "-y", "42",
                 "python3", replay.helper, "open", "--runtime-id", replay.runtime, "--session-id", sid,
                 "--agent", agent, "--require-provider-isolation", *args)
            for _ in range(120):
                time.sleep(.2)
                screen = tmux("capture-pane", "-p", "-t", sid)
                assert "Model provider unavailable" not in screen
                if "for shortcuts" in screen or "bypass permissions on" in screen:
                    return {}
            raise AssertionError("native terminal was not ready")
        assert op == "turn"
        tmux("send-keys", "-t", sid, "-l", f"tangerine{number}")
        time.sleep(.4)
        tmux("send-keys", "-t", sid, "Enter")
        for _ in range(120):
            time.sleep(.25)
            screen = tmux("capture-pane", "-p", "-t", sid)
            assert "Model provider unavailable" not in screen
            if f"REPLY{number}" in screen and "esc to interrupt" not in screen:
                native = next(row for row in sessions() if row["session_id"] == sid)
                if native.get("native_idle"):
                    assert not replay.auth_errors and login.read_bytes() == before
                    return {"conversation": native["conversation_id"], "attempts": attempts}
        raise AssertionError(("turn was not completed", attempts))

    print("RESULT " + json.dumps(replay.runtime), flush=True)
    for line in sys.stdin:
        reply = handle(**json.loads(line))
        print("RESULT " + json.dumps(reply), flush=True)


if __name__ == "__main__":
    scenario(sys.argv[1])
