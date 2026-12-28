"""Offline cold starts. Use replay-native-switch.sh's isolated container, one case per run."""
import ast
import json
import ssl
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from urllib.request import Request, urlopen

import replay_native_switch as replay


def scenario(agent, mode, workspace):
    replay.home = Path("/tmp/aisc-home")
    replay.install()
    (replay.cli / "cc-switch").replace(replay.cli / "cc-switch-real")
    (replay.cli / "cc-switch").symlink_to("/product/cc-switch-wrapper")
    replay.run("cc-switch", "daemon", "start", "--detach")
    models = replay.run("codex-real", "debug", "models", "--bundled").encode()
    checks = []
    fault = False

    def probe(request):
        checks.append(request.headers.get("X-Control") == "yes")
        if fault:
            time.sleep(1)
            return False
        return True

    key = "fixture-" + workspace

    def authenticated(headers):
        return (headers.get("Authorization") == "Bearer " + key
                or headers.get("X-Api-Key") == key)

    replay.listen("official", 443, models, replay.tls_context(), account_probe=probe)
    replay.listen("B", 17702, models, check_auth=authenticated)
    (replay.home / ".claude/.claude.json").write_text(json.dumps({
        "hasCompletedOnboarding": True, "bypassPermissionsModeAccepted": True, "theme": "dark",
        "projects": {str(replay.workspace): {"hasTrustDialogAccepted": True}}}))
    replay.providers(agent)
    replay.switch(agent, "official")
    replay.fixture_login(agent)
    login = replay.home / (".codex/auth.json" if agent == "codex" else ".claude/.credentials.json")

    def identity():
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
        second = replay.turn(agent, "B", managed=managed, verify_process=check_process, launch=launch)
        assert second != record["conversation_id"]
        sessions = json.loads(replay.run("python3", replay.helper, "list"))
        assert any(s["session_id"] == record["session_id"] and s["state"] == "running" for s in sessions)

    for phase in ("healthy", "timeout", "recovered"):
        fault = phase == "timeout"
        control = Request("https://chatgpt.com/wham/accounts/check", headers={"X-Control": "yes"})
        try:
            with urlopen(control, timeout=.3, context=ssl.create_default_context()) as response:
                assert not fault and response.status == 200
        except TimeoutError:
            assert fault
        assert checks.pop()
        replay.hits.clear()
        replay.turn(agent, "B", managed=managed, launch=launch,
                    verify_process=check_both_tabs if phase == "recovered" else check_process)
        assert not checks, "third-party turn queried official account"
        assert before == identity(), "engine changed native login"
        print("PASS", workspace, agent, mode, phase, "B", len(replay.hits), "official", len(checks))


if __name__ == "__main__":
    scenario(*sys.argv[1:])
