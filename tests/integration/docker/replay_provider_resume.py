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


def scenario(agent, legacy=False):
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
    requests = []
    details = []

    def respond(handler, node, body):
        if legacy:
            requests.append((node, body))
            if node != "official":
                wire = str(handler.headers) + handler.path + json.dumps(body)
                assert not any(token in wire for token in (
                    "unselected", "edited-away", "REPLY1", "REPLY2", "tangerine1", "tangerine2", "private-branch"))
                details.append({"path": handler.path, "primary": bool(body.get("tools")),
                                "includesExcerpt": "selected final" in wire, "includesQuestion": "tangerine3" in wire})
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
    if legacy:
        sys.path.insert(0, "/src")
        from aisc.application import conversation as records
        from aisc.application.data_root import DataRootResolver
        directory = DataRootResolver().resolve(replay.workspace).workspace_dir
        directory.mkdir(parents=True)
        (directory / "codex").symlink_to(replay.home / ".codex")
    else:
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
    if not legacy:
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

    originals = {}

    def handle(op, sid=None, conversation=None, number=None, **payload):
        if op == "enable-history":
            replay.run("cc-switch", "settings", "codex-history", "enable")
            record, = (replay.home / ".codex/sessions").rglob(f"*{conversation}.jsonl")
            assert json.loads(record.open().readline())["payload"]["model_provider"] == "openai"
            originals[record] = record.read_bytes()
            header = json.loads(originals[record].splitlines()[0])
            child = str(uuid.uuid4())
            header["payload"].update(id=child, history_base={"thread_id": conversation})
            branch = record.with_name(record.name.replace(conversation, child))
            branch.write_text(json.dumps(header) + "\n" + json.dumps({
                "type": "event_msg", "payload": {"type": "user_message", "message": "private-branch"}
            }) + "\n")
            originals[branch] = branch.read_bytes()
            return {}
        if op == "restart-runtime":
            context = Path("/run/aisc/runtime-context.json")
            replay.runtime = str(uuid.uuid4())
            context.write_text(json.dumps({**json.loads(context.read_text()), "runtime_id": replay.runtime}))
            return {}
        if op == "read":
            return records.read_conversation(str(replay.workspace), conversation, agent, **payload)
        if op == "create":
            return operation("new-thread", **payload)
        if op == "audit":
            assert not replay.auth_errors and login.read_bytes() == before
            assert all(path.read_bytes() == saved for path, saved in originals.items())
            sent = [b for n, b in requests if n != "official"]
            assert all(n != "b" for n, _ in requests)
            assert all(m not in json.dumps(sent) for m in (
                "unselected", "edited-away", "REPLY1", "REPLY2", "tangerine1", "tangerine2", conversation))
            if sent:
                primary, = [body for body in sent if body.get("tools")]
                users = [v["content"] for v in primary.get("input", primary.get("messages", []))
                         if v.get("role") == "user"]
                carried = [v if isinstance(v, str) else "".join(chunk["text"] for chunk in v)
                           for v in users]
                assert [v for v in carried if "selected" in v or "tangerine" in v] == [
                    "selected final", "tangerine3"]
            return details
        if op == "list":
            return operation("list")
        if op == "switch":
            return operation("switch", "--id", payload["target"])
        if op == "routing":
            return operation("routing", **payload["request"])["routing"]
        if op == "sessions":
            return {"sessions": sessions()}
        if op == "preflight" and legacy:
            return records.preflight_conversation(str(replay.workspace), conversation, agent)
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
                if payload.get("blocked"):
                    if "Model provider unavailable" in screen:
                        return {"blocked": True}
                    continue
                assert "Model provider unavailable" not in screen
                if "for shortcuts" in screen or "bypass permissions on" in screen:
                    return {}
            raise AssertionError("native terminal was not ready")
        assert op == "turn"
        tmux("send-keys", "-t", sid, "-l", f"tangerine{number}" + payload.get("suffix", ""))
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
                    if legacy and number == 4:
                        last = json.dumps(requests[-1])
                        assert "unselected" in last and "edited-away" in last and "selected final" not in last
                    return {"conversation": native["conversation_id"], "attempts": attempts}
        raise AssertionError(("turn was not completed", attempts))

    print("RESULT " + json.dumps(replay.runtime), flush=True)
    for line in sys.stdin:
        reply = handle(**json.loads(line))
        print("RESULT " + json.dumps(reply), flush=True)


if __name__ == "__main__":
    scenario(sys.argv[1], "legacy" in sys.argv[2:])
