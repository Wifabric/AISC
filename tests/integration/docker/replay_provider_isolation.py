"""Offline cold starts. Use replay-native-switch.sh's isolated container, one case per run."""
import ast
import json
import re
import ssl
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from urllib.request import Request, urlopen

import replay_native_switch as replay
from native_sse import stream


def scenario(agent, mode, workspace, login_state=None):
    replay.home = Path("/tmp/aisc-home")
    replay.install()
    (replay.cli / "cc-switch").replace(replay.cli / "cc-switch-real")
    (replay.cli / "cc-switch").symlink_to("/product/cc-switch-wrapper")
    replay.run("cc-switch", "daemon", "start", "--detach")
    models = replay.run("codex-real", "debug", "models", "--bundled").encode()
    checks = []
    requests = []
    controls = []
    fault = False

    def probe(request):
        if request.headers.get("X-Control") == "yes":
            controls.append(fault)
            if not fault and request.command == "POST":
                request.send_body(b"{}")
                return False
        else:
            checks.append("timeout" if fault else "visited")
        if fault:
            time.sleep(1)
            return False
        return True

    key = "fixture-" + workspace

    def authenticated(headers):
        values = headers.get_all("Authorization", []) + headers.get_all("X-Api-Key", [])
        return values and all(v in (key, "Bearer " + key) for v in values)

    def respond(handler, node, body):
        markers = re.findall(r"tangerine(\d+)", json.dumps(body))
        number = int(markers[-1]) if markers else 0
        requests.append([number, "main" if body.get("tools") else "aux", node.lower(), 200])
        handler.send_body(stream(agent, handler.path, body["model"], f"Answer {node}"), "text/event-stream")

    replay.listen("official", 443, models, replay.tls_context(), account_probe=probe)
    replay.listen("B", 17702, models, check_auth=authenticated, respond=respond)
    (replay.home / ".claude/.claude.json").write_text(json.dumps({
        "hasCompletedOnboarding": True, "bypassPermissionsModeAccepted": True, "theme": "dark",
        "projects": {str(replay.workspace): {"hasTrustDialogAccepted": True}}}))
    replay.providers(agent)
    replay.switch(agent, "official")
    login = replay.home / (".codex/auth.json" if agent == "codex" else ".claude/.credentials.json")
    if login_state == "logged-out":
        login.unlink(missing_ok=True)
    else:
        replay.fixture_login(agent)
        if login_state == "expired":
            expired = json.loads(login.read_text())
            if agent == "claude":
                expired["claudeAiOauth"]["expiresAt"] = 1
            else:
                token = replay.encode({"alg": "none"}) + "." + replay.encode({"exp": 1}) + ".fixture"
                expired["tokens"].update(access_token=token, id_token=token)
                expired["last_refresh"] = "2000-01-01T00:00:00Z"
            login.write_text(json.dumps(expired))

    def identity():
        if not login.exists():
            return None
        return login.read_bytes(), login.stat().st_ino, login.stat().st_mtime_ns

    before = identity()
    if agent == "codex":
        root = replay.home / ".codex"
        (root / "skills/demo").mkdir(parents=True, exist_ok=True)
        (root / "skills/demo/SKILL.md").write_text("fixture")
        with (root / "config.toml").open("a") as config:
            config.write('\n[mcp_servers.fixture]\ncommand = "/bin/true"\nenabled = false\n'
                         '[tui]\nnotifications = false\n')

    def operation(op, **data):
        result = subprocess.run(["python3", "/product/aisc-cc-provider", op, "--agent", agent,
                                 "--require-provider-isolation"],
                                input=json.dumps(data), capture_output=True, text=True, timeout=30)
        assert not result.returncode, (op, result.returncode)
        return json.loads(result.stdout)

    base = "http://127.0.0.1:17702" + ("/v1" if agent == "codex" else "")
    operation("add", id="b", name="Relay", mode="custom", base_url=base,
              api_key=key, model="demo-model")
    if mode == "direct":
        replay.switch(agent, "b")
    else:
        for action, data in [("eligibility", dict(mode="routing", provider="b", policy="enabled")),
                             ("reorder", dict(order=["b"])), ("mode", dict(mode="routing"))]:
            route = operation("routing", action=action, has_open_tabs=False, **data)["routing"]
        assert route["mode"] == "routing" and route["active"] and not route["sync_pending"]
    assert before == identity(), "provider configuration changed native login"
    status = json.loads(replay.run("python3", "/product/aisc-provider-inspect", agent))
    assert status["auth_status"] == "configured" and status["provider_id"] == "b", status
    homes = set()

    def check_process(record):
        if agent != "codex":
            return
        env = Path(f"/proc/{record['pid']}/environ").read_bytes().split(b"\0")
        active = Path(next(item.split(b"=", 1)[1].decode() for item in env if item.startswith(b"CODEX_HOME=")))
        assert active != replay.home / ".codex", "Codex launched with official identity"
        assert set(json.loads((active / "auth.json").read_text())) == {"OPENAI_API_KEY"}
        assert (active / "sessions").samefile(replay.home / ".codex/sessions")
        assert (active / "skills").samefile(replay.home / ".codex/skills")
        assert (active / "skills/demo/SKILL.md").read_text() == "fixture"
        config = tomllib.loads((active / "config.toml").read_text())
        assert config["mcp_servers"]["fixture"]["command"] == "/bin/true"
        assert config["tui"]["notifications"] is False
        homes.add(active)
        assert len(homes) == 1

    def launch(session_id, args):
        args.append("--require-provider-isolation")
        if phase != "timeout":
            return args
        # Use the actual CLI bridge when the official account is unavailable.
        source = Path("/topic_conversation.py").read_text()
        bridge = next(ast.literal_eval(node.value) for node in ast.parse(source).body
                      if isinstance(node, ast.Assign) and node.targets[0].id == "BRIDGE_SOURCE")
        folder = replay.root / session_id
        folder.mkdir()
        (folder / "context.txt").write_text("fixture-topic")
        (folder / "bridge.py").write_text(bridge.replace("/usr/local/bin/aisc-session-wrapper", replay.helper))
        return ["python3", str(folder / "bridge.py"), *args[2:]]

    managed = False if mode == "route" else None
    def check_both_tabs(record):
        check_process(record)
        second = replay.turn(agent, "B", prompt="tangerine4", managed=managed, verify_process=check_process, launch=launch)
        assert second != record["conversation_id"]
        sessions = json.loads(replay.run("python3", replay.helper, "list"))
        assert any(s["session_id"] == record["session_id"] and s["state"] == "running" for s in sessions)

    phases = (login_state,) if login_state else ("healthy", "timeout", "recovered")
    for number, phase in enumerate(phases, start=1):
        start = time.monotonic()
        fault = phase == "timeout"
        control = Request("https://chatgpt.com/wham/accounts/check" if agent == "codex"
                          else "https://api.anthropic.com/v1/messages",
                          data=None if agent == "codex" else b"{}", headers={"X-Control": "yes"})
        try:
            with urlopen(control, timeout=.5, context=ssl.create_default_context()) as response:
                state = "ok" if response.status == 200 else "invalid"
        except TimeoutError:
            state = "timeout"
        if controls != [fault]:
            state = "invalid"
        controls.clear()
        completed = session = False
        try:
            sid = replay.turn(agent, "B", managed=managed, launch=launch, prompt=f"tangerine{number}",
                              verify_process=check_both_tabs if phase == "recovered" else check_process)
            completed = True
            session = bool(sid) and before == identity()
        except (AssertionError, RuntimeError):
            pass  # Preserve the observed requests without terminal output or user data.
        print("POINT " + json.dumps(dict(engine=agent, mode=mode, case=phase, requests=requests,
              auth=not replay.auth_errors, session=session, completed=completed,
              official=checks[0] if checks else "none", control=state,
              ms=round(1000 * (time.monotonic() - start)))))
        assert state == ("timeout" if fault else "ok") and completed and session and not checks
        requests.clear()


if __name__ == "__main__":
    scenario(*sys.argv[1:])
