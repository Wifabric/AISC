"""Offline docker run --rm --network none -v "$PWD:/source:ro" --entrypoint python3
super-claude:latest /source/tests/integration/docker/replay_native_route.py
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

home = Path(tempfile.mkdtemp())
os.chdir(home)
config = home / ".claude"
config.mkdir()
(home / ".cc-switch").mkdir()
os.environ.update(HOME=str(home), CC_SWITCH_CONFIG_DIR=str(home / ".cc-switch"),
                  CLAUDE_CONFIG_DIR=str(config), CODEX_CONFIG_DIR=str(home / ".codex"), NO_PROXY="*", IS_SANDBOX="1",
                  CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", DISABLE_AUTOUPDATER="1")
seen = []
down = set()


class Receipt(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        model = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["model"]
        seen.append((self.server.node, model))
        self.send_response(503 if self.server.node in down else 200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"type":"message","role":"assistant","content":[]}')


def route(action, **kw):
    reply = subprocess.run(["python3", "/source/container/aisc-cc-provider", "routing", "--agent", "claude"],
                           input=json.dumps(dict(action=action, **kw)), text=True, capture_output=True, timeout=30)
    assert not reply.returncode, (reply.stdout, reply.stderr)
    return json.loads(reply.stdout)["routing"]


def request(model="claude-opus-5"):
    seen.clear()
    env = json.loads((config / "settings.json").read_text())["env"]
    assert env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:15701", env
    body = dict(model=model, messages=[dict(role="user", content="hello")], max_tokens=32)
    req = Request(env["ANTHROPIC_BASE_URL"] + "/v1/messages", json.dumps(body).encode(),
                  {"Content-Type": "application/json", "anthropic-version": "2023-06-01",
                   "Authorization": "Bearer " + env["ANTHROPIC_AUTH_TOKEN"]})
    with urlopen(req, timeout=10) as response:
        assert response.status == 200
    print("requested", model, "received", seen, flush=True)


for pid in "CBA":
    server = ThreadingHTTPServer(("127.0.0.1", 0), Receipt)
    server.node = pid
    threading.Thread(target=server.serve_forever, daemon=True).start()
    subprocess.run(["cc-switch", "-a", "claude", "provider", "add", "--id", pid, "--name", pid,
                    "--base-url", f"http://127.0.0.1:{server.server_port}", "--api-key", "fixture-" + pid,
                    *(["--model", "model-" + pid] if pid != "C" else [])],
                   stdout=subprocess.DEVNULL, check=True)
    route("eligibility", mode="routing", provider=pid, policy="enabled")
route("mode", mode="routing")
request()
assert seen == [("A", "model-A")]

down.add("A")
request()
assert [pid for pid, _ in seen] == list("AB")
down.add("B")
request()
assert [pid for pid, _ in seen] == list("ABC")
down.add("C")
try:
    request()
except HTTPError as err:
    print(err.code, seen)
    assert [pid for pid, _ in seen] == list("ABC")
else:
    raise AssertionError("all upstreams failed")
down.clear()
route("reorder", order=list("CBA"))
request()
assert seen == [("C", "claude-opus-5")]
route("eligibility", mode="routing", provider="C", policy="disabled")
request("model-A")
assert seen[0][0] == "B"
route("eligibility", mode="routing", provider="C", policy="enabled")
request()
assert seen[0][0] == "C"

(config / ".claude.json").write_text(json.dumps({
    "theme": "dark", "hasCompletedOnboarding": True,
    "projects": {str(home): {"hasTrustDialogAccepted": True}},
}))


def tmux(*args):
    return subprocess.check_output(["tmux", "-S", str(home / "socket"), *args], text=True)


def wait_for(marker):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        screen = tmux("capture-pane", "-p")
        if marker in screen:
            return screen
        time.sleep(.1)
    raise AssertionError(screen)


route("reorder", order=list("ABC"))
tmux("new-session", "-d", "-x", "130", "-y", "44", "claude-real --permission-mode=default")
try:
    wait_for("for shortcuts")
    for order in ("ABC", "BAC"):
        route("reorder", order=list(order))
        time.sleep(2)
        tmux("send-keys", "-l", "/model")
        time.sleep(.4)
        tmux("send-keys", "Enter")
        screen = wait_for("Select model")
        assert "model-" + order[0] in screen and "model-" + order[1] not in screen, screen
        print([row for row in screen.splitlines() if "Custom" in row])
        tmux("send-keys", "Escape")
        time.sleep(.3)
        request()
        assert seen[0][0] == order[0]
finally:
    tmux("kill-server")



def restart():
    status = subprocess.check_output(["cc-switch", "daemon", "status"], text=True)
    if "not reachable" not in status:
        subprocess.run(["cc-switch", "daemon", "stop"], check=True)
        time.sleep(.6)
    subprocess.run(["cc-switch", "daemon", "start", "--detach"], check=True)
    time.sleep(.6)
    subprocess.run(["python3", "/source/container/lib/cc_switch_preset_providers.py",
                    "--config-dir", str(home / ".cc-switch"), "--log", str(home / "reconcile.log"), "--reconcile"], check=True)
    subprocess.run(["python3", "/source/container/aisc-cc-provider", "shim-heal"], check=True)


restart()
request()
assert seen[0][0] == "B"
for pid in "ABC":
    route("eligibility", mode="routing", provider=pid, policy="disabled")
restart()
try:
    request()
except OSError:
    assert seen == []
else:
    raise AssertionError("empty queue must not reach an upstream")
route("eligibility", mode="routing", provider="C", policy="enabled")
request()
assert seen[0][0] == "C"
