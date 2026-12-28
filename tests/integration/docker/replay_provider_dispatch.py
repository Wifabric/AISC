"""Native multi-tab dispatch. Run in a fresh offline container like replay_native_switch."""
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

import replay_native_switch as replay
from native_sse import stream


def scenario(agent, mode):
    replay.home = Path("/tmp/aisc-home")
    assert agent in ("codex", "claude") and mode in ("direct", "route")
    replay.install()
    # Exercise the product defaults, including native retries on official requests.
    os.environ.pop("API_MAX_RETRIES", None)
    os.environ.pop("CLAUDE_CODE_MAX_RETRIES", None)
    (replay.cli / "cc-switch").replace(replay.cli / "cc-switch-real")
    (replay.cli / "cc-switch").symlink_to("/product/cc-switch-wrapper")
    replay.run("cc-switch", "-a", agent, "provider", "list")
    replay.run("cc-switch", "daemon", "start", "--detach")
    models = replay.run("codex-real", "debug", "models", "--bundled").encode()
    (replay.home / ".claude/.claude.json").write_text(json.dumps({
        "hasCompletedOnboarding": True, "bypassPermissionsModeAccepted": True, "theme": "dark",
        "projects": {str(replay.workspace): {"hasTrustDialogAccepted": True}}}))

    def operation(op, **data):
        result = subprocess.run(["python3", "/product/aisc-cc-provider", op, "--agent", agent,
                                 "--require-provider-isolation"],
                                input=json.dumps(data), capture_output=True, text=True, timeout=30)
        assert not result.returncode, (op, result.returncode)
        return json.loads(result.stdout)

    attempts = []
    down = set()

    def respond(handler, node, body):
        if node != "official":
            key = "fixture-" + node
            headers = handler.headers
            credentials = [value for value in (headers.get("Authorization"), headers.get("X-Api-Key")) if value]
            if not credentials or any(value not in {key, "Bearer " + key} for value in credentials):
                replay.auth_errors.append((agent, node))
        # The automatic title also includes the prompt. Only the interactive
        # call carries tools in these pinned engines. Old prompts remain in history.
        markers = re.findall(r"tangerine(\d+)", json.dumps(body))
        if body.get("tools") and not markers:
            attempts.append((None, node, body["model"], None))
        if markers and body.get("tools"):
            number = int(markers[-1])
            status = 503 if node in down else 200
            attempts.append((number, node, body["model"], status))
            if status != 200:
                if node == "official":
                    down.remove(node)  # only the official control recovers on retry
                return handler.send_body(b'{"error":{"type":"api_error","message":"fixture unavailable"}}',
                                         status=status)
            answer = f"REPLY{number}"
        else:
            answer = "Auxiliary"
        handler.send_body(stream(agent, handler.path, body["model"], answer), "text/event-stream")

    replay.listen("official", 443, models, replay.tls_context(), respond=respond)
    replay.switch(agent, "official")
    operation("routing", action="mode", mode="direct", has_open_tabs=False)
    for i, node in enumerate("abx"):
        port = 17701 + i
        replay.listen(node, port, models, respond=respond)
        url = f"http://127.0.0.1:{port}" + ("/v1" if agent == "codex" else "")
        operation("add", id=node, name=node, mode="custom", base_url=url,
                  api_key="fixture-" + node, model="model-" + node)
    replay.fixture_login(agent)
    login = replay.home / (".codex/auth.json" if agent == "codex" else ".claude/.credentials.json")

    def select(node, live):
        if mode == "direct":
            replay.switch(agent, node)
            return
        order = list("axb" if node == "a" else "bxa")
        if not live:
            for item in order:
                operation("routing", action="eligibility", mode="routing", provider=item,
                          policy="disabled" if item == "x" else "enabled", has_open_tabs=False)
        route = operation("routing", action="reorder", order=order, has_open_tabs=live)["routing"]
        if not live:
            route = operation("routing", action="mode", mode="routing", has_open_tabs=False)["routing"]
        assert [p["id"] for p in route["providers"] if p["enabled"]] == [order[0], order[2]]
        assert route["mode"] == "routing" and route["active"] and not route["sync_pending"]

    def tmux(*args):
        return replay.run("tmux", "-S", str(replay.root / "socket"), *args)

    def launch():
        sid = str(uuid.uuid4())
        tmux("new-session", "-d", "-s", sid, "-c", str(replay.workspace), "-x", "150", "-y", "42",
             "python3", replay.helper, "open", "--runtime-id", replay.runtime, "--session-id", sid,
             "--agent", agent, "--require-provider-isolation")
        for _ in range(100):
            time.sleep(.15)
            screen = tmux("capture-pane", "-p", "-t", sid)
            if "for shortcuts" in screen or "bypass permissions on" in screen:
                return sid
        raise AssertionError("native terminal was not ready")

    def session(sid):
        sessions = json.loads(replay.run("python3", replay.helper, "list"))
        return next(r for r in sessions if r["session_id"] == sid and r["state"] == "running")

    identities = {}
    expected_attempts = []

    def turn(sid, number, expected, fail=False):
        tmux("send-keys", "-t", sid, "-l", f"tangerine{number}")
        time.sleep(.4)
        tmux("send-keys", "-t", sid, "Enter")
        error = "API Error: 503" if agent == "claude" else "■ unexpected status 503"
        terminal = error if fail else f"REPLY{number}"
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            time.sleep(.2)
            screen = tmux("capture-pane", "-p", "-t", sid)
            if terminal in screen and "esc to interrupt" not in screen:
                record = session(sid)
                if fail or record.get("native_idle"):
                    break
        else:
            raise AssertionError(("terminal result missing", number, terminal, attempts))
        if expected == "official":
            assert not replay.auth_errors, replay.auth_errors
            assert [(node, status) for _, node, _, status in attempts] == [("official", 503), ("official", 200)]
            print("PASS official retry", attempts)
            return
        identity = (record["pid"], record["conversation_id"])
        assert identity[1] and identities.setdefault(sid, identity) == identity
        expected_attempts.extend((number, node, "model-" + node, 503 if node in down else 200)
                                 for node in expected)
        if fail:
            time.sleep(1)
        assert not replay.auth_errors, replay.auth_errors
        assert not any(node in ("official", "x") for _, node, _ in replay.hits)
        assert login.read_bytes() == before
        assert attempts == expected_attempts, (attempts, expected_attempts)
        print("DISPATCH=" + json.dumps(dict(agent=agent, mode=mode, turn=number, terminal=terminal,
                                            attempts=attempts[-len(expected):])))

    if mode == "direct":
        down.add("official")
        control = launch()
        turn(control, 9, "official")
        tmux("kill-session", "-t", control)
        attempts.clear()
        replay.hits.clear()

    before = login.read_bytes()
    select("a", False)
    first, second = launch(), launch()
    try:
        turn(first, 10, "a")
        turn(second, 20, "a")
        assert identities[first][1] != identities[second][1]
        select("b", True)
        turn(first, 11, "b")
        turn(second, 21, "b")
        down.add("b")
        if mode == "route":
            turn(first, 12, "ba")
            down.add("a")
            turn(second, 22, "ba", fail=True)
        else:
            turn(first, 12, "b", fail=True)
        print("PASS", agent, mode, "two live tabs, stable sessions, matching keys, official login preserved")
    finally:
        tmux("kill-server")


if __name__ == "__main__":
    scenario(*sys.argv[1:])
