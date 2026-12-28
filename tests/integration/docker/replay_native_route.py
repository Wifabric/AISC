"""Offline docker run --rm --network none -v "$PWD:/source:ro" --entrypoint python3
super-claude:latest /source/tests/integration/docker/replay_native_route.py [claude|codex]
"""
import atexit
from native_sse import NativeReplay
import json
import os
from pathlib import Path
import socket
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

product = Path(__file__).resolve().parents[3] / "container"
agent = sys.argv[1] if len(sys.argv) > 1 else "claude"
assert agent in ("codex", "claude")
codex = agent == "codex"
home = Path(tempfile.mkdtemp())
os.chdir(home)
config = home / ("." + agent)
config.mkdir()
(home / ".claude").mkdir(exist_ok=True)
(home / ".cc-switch").mkdir()
os.environ.update(API_MAX_RETRIES="0", TERM="xterm-256color", HOME=str(home), CC_SWITCH_CONFIG_DIR=str(home / ".cc-switch"),
                  CODEX_HOME=str(home / ".codex"), CLAUDE_CONFIG_DIR=str(home / ".claude"),
                  CODEX_CONFIG_DIR=str(home / ".codex"), NO_PROXY="*", IS_SANDBOX="1",
                  CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", DISABLE_AUTOUPDATER="1")
receipts = []
menus = {}
replay = NativeReplay(agent)
seen, down = replay.seen, replay.down
servers = []


def report_status():
    print("NATIVE_STATUS=" + json.dumps(replay.report()), flush=True)


# Failures before the final receipt (including PASS polling) still leave attribution.
atexit.register(report_status)


class Receipt(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        replay.handle(self, accepted=True)


class ReplayServer(ThreadingHTTPServer):
    # Include accepted connections that have not reached do_POST yet.
    def process_request(self, request, client_address):
        replay.accept()
        try:
            super().process_request(request, client_address)
        except BaseException:
            replay.finish()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            replay.finish()

    def handle_error(self, request, client_address):
        replay.server_error()


def route(action, *, has_open_tabs=False, **kw):
    if codex:
        if "provider" in kw:
            kw["provider"] = kw["provider"].lower()
        if "order" in kw:
            kw["order"] = [pid.lower() for pid in kw["order"]]
    reply = subprocess.run(["python3", product / "aisc-cc-provider", "routing", "--agent", agent],
                           input=json.dumps(dict(action=action, has_open_tabs=has_open_tabs, **kw)), text=True, capture_output=True, timeout=30)
    assert not reply.returncode, (action, reply.returncode)
    return json.loads(reply.stdout)["routing"]


default = "gpt-6.2-astra" if codex else "claude-opus-5"


def request(model=default, port=15702 if codex else 15701):
    seen.clear()
    if codex:
        cfg = tomllib.loads((config / "config.toml").read_text())
        profile = cfg["model_providers"][cfg["model_provider"]]
        assert profile["base_url"] == f"http://127.0.0.1:{port}/v1"
        req = Request(profile["base_url"] + "/responses", json.dumps(dict(model=model, input="hello")).encode(),
                      {"Content-Type": "application/json",
                       "Authorization": "Bearer " + profile["experimental_bearer_token"]})
    else:
        env = json.loads((config / "settings.json").read_text())["env"]
        assert env["ANTHROPIC_BASE_URL"] == f"http://127.0.0.1:{port}"
        body = dict(model=model, messages=[dict(role="user", content="hello")], max_tokens=32)
        req = Request(env["ANTHROPIC_BASE_URL"] + "/v1/messages", json.dumps(body).encode(),
                      {"Content-Type": "application/json", "anthropic-version": "2023-06-01",
                       "Authorization": "Bearer " + env["ANTHROPIC_AUTH_TOKEN"]})
    with urlopen(req, timeout=20) as response:
        assert response.status == 200
    receipts.append(dict(requested=model, received=seen.copy(), status=200))
    print("requested", model, "upstream count", len(seen), flush=True)


assert route("get")["mode"] == "direct"
for pid in "CBA":
    server = ReplayServer(("127.0.0.1", 0), Receipt)
    servers.append(server)
    server.node = pid
    threading.Thread(target=server.serve_forever, args=(.05,), daemon=True).start()
    if codex:
        catalog = {"models": [{"model": m, "contextWindow": 128000}
                              for m in ("model-B", "model-X")]} if pid == "B" else {}
        reply = subprocess.run(["python3", product / "aisc-cc-provider", "add", "--agent", agent],
                               input=json.dumps(dict(id=pid.lower(), name=pid, mode="custom",
                                                     base_url=f"http://127.0.0.1:{server.server_port}/v1",
                                                     api_key="fixture-" + pid, model_catalog=catalog, model="model-" + pid if pid != "C" else "")),
                               capture_output=True, text=True, timeout=30)
        assert not reply.returncode, reply.returncode
    else:
        subprocess.run(["cc-switch", "-a", agent, "provider", "add", "--id", pid, "--name", pid,
                        "--base-url", f"http://127.0.0.1:{server.server_port}", "--api-key", "fixture-" + pid,
                        *(["--model", "model-" + pid] if pid != "C" else [])],
                       stdout=subprocess.DEVNULL, check=True)
    route("eligibility", mode="routing", provider=pid, policy="enabled")
route("reorder", order=list("ABC"))
# Fresh profiles use legacy ports. Defer migration until all tabs close.
def proxy_status():
    return subprocess.check_output(["cc-switch", "proxy", "-a", agent, "show"], text=True)


old = proxy_status()
assert ("configured 15722" if codex else "configured 15721") in old
for flags in ({"has_open_tabs": True}, {}, {"has_open_tabs": None}):
    reply = subprocess.run(["python3", product / "aisc-cc-provider", "routing", "--agent", agent],
                           input=json.dumps(dict(action="mode", mode="routing", **flags)), text=True,
                           capture_output=True, timeout=30)
    assert reply.returncode and route("get")["sync_pending"] and proxy_status() == old
assert route("retry", has_open_tabs=True)["sync_state"] == "waiting_tabs"
assert not route("resume")["sync_pending"]
request()
assert seen == [("A", "model-A")]

# An existing workspace already serving requests through a legacy worker.
legacy = 15722 if codex else 15721
target = 15702 if codex else 15701


def worker_status():
    status = subprocess.check_output(["cc-switch", "daemon", "status"], text=True)
    return next(line for line in status.splitlines()
                if line.strip().startswith(f"worker[{agent}]:") and "(pid " in line)


def start_legacy():
    for args in (["disable"], ["config", "--listen-port", str(legacy)], ["enable"]):
        subprocess.run(["cc-switch", "proxy", "-a", agent, *args], check=True)
    subprocess.run(["cc-switch", "failover", "-a", agent, "enable"], check=True)
    request(port=legacy)
    assert seen == [("A", "model-A")]


def pending_reorder(order, reason, *, has_open_tabs):
    order = list(order.lower() if codex else order)
    result = subprocess.run(["python3", product / "aisc-cc-provider", "routing", "--agent", agent],
                            input=json.dumps(dict(action="reorder", order=order, has_open_tabs=has_open_tabs)), text=True,
                            capture_output=True, timeout=30)
    assert result.returncode and reason in result.stdout, reason
    state = route("get")
    assert state["mode"] == "routing" and state["sync_pending"]
    assert [p["id"] for p in state["providers"]][:3] == order
    request(port=legacy)
    assert seen == [("A", "model-A")]


# The visible order can change twice while a legacy worker still serves A.
start_legacy()
# Exercise the real pre-daemon shell block with a stopped legacy worker.
subprocess.run(["cc-switch", "proxy", "-a", agent, "disable"], check=True)
entrypoint = (product / "entrypoint.sh").read_text()
bootstrap = entrypoint.split("# Capture inherited membership", 1)[1].split("CC_SWITCH_DAEMON_READY=0", 1)[0]
subprocess.run(["bash", "-ec", "# " + bootstrap.replace("/usr/local/bin/lib/model_routes.py",
                                                     str(product / "lib/model_routes.py"))], check=True)
assert f"configured {legacy}" in proxy_status(), "pre-daemon bootstrap overwrote legacy port"
with socket.socket() as blocker:
    blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    blocker.bind(("127.0.0.1", target))
    blocker.listen()
    assert subprocess.run(["python3", product / "aisc-cc-provider", "restore-ports"]).returncode == 1
    state = route("get")
    assert state["sync_state"] == "rolled_back" and state["retries_left"] == 3, state["sync_detail"]
    assert f"configured {legacy}" in proxy_status()
assert not route("auto_retry")["sync_pending"]
request()
assert seen == [("A", "model-A")]
start_legacy()
previous_worker = worker_status()
# Patrolling a recovered daemon has no authoritative session count.
subprocess.run(["python3", product / "lib/cc_switch_preset_providers.py",
                "--config-dir", str(home / ".cc-switch"), "--log", str(home / "patrol.log"),
                "--reconcile"], check=True)
assert route("get")["sync_state"] == "waiting_tabs"
assert worker_status() == previous_worker
for desired in ("CAB", "BAC"):
    pending_reorder(desired, "close all workspace tabs", has_open_tabs=True)
    for action in ("get", "auto_retry", "retry"):
        state = route(action, has_open_tabs=True)
        assert state["sync_state"] == "waiting_tabs" and state["retries_left"] == 0
        assert worker_status() == previous_worker
        request(port=legacy)
        assert seen == [("A", "model-A")]

with socket.socket() as blocker:
    blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    blocker.bind(("127.0.0.1", target))
    blocker.listen()
    state = route("resume")
    assert state["sync_state"] == "rolled_back" and state["retries_left"] == 3
    request(port=legacy)
    assert seen == [("A", "model-A")]
assert route("get")["sync_pending"]
assert not route("auto_retry")["sync_pending"]
request()
assert seen == [("B", "model-B")]

assert not route("reorder", order=list("ABC"))["sync_pending"]
start_legacy()
with socket.socket() as blocker:
    blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    blocker.bind(("127.0.0.1", target))
    blocker.listen()
    pending_reorder("BAC", "previous route verified", has_open_tabs=False)
    for left in (3, 2, 1, 0, 0):
        state = route("get")
        assert state["sync_state"] == "rolled_back" and state["retries_left"] == left
        assert route("auto_retry")["sync_pending"]
assert not route("retry")["sync_pending"]
request()
assert seen == [("B", "model-B")]
assert not route("reorder", order=list("ABC"))["sync_pending"]
start_legacy()

# Interrupt after the queue has moved and the new worker has started.
shim = home / "cc-switch"
shim.write_text(f"""#!/bin/sh
if [ "$*" = "daemon status" ] && [ -e "{home}/failed" ] && [ -e "{home}/unverified" ]; then
    echo unknown
    exit 0
fi
if [ "$*" = "failover -a {agent} enable" ] && [ ! -e "{home}/failed" ]; then
    touch "{home}/failed"
    exit 91
fi
exec "{shutil.which('cc-switch')}" "$@"
""")
shim.chmod(0o700)
original_path = os.environ["PATH"]
try:
    os.environ["PATH"] = f"{home}:{original_path}"
    pending_reorder("BAC", "previous route restored", has_open_tabs=False)
    assert "exit 91" in route("get")["sync_detail"]
    (home / "failed").unlink()
    (home / "unverified").touch()
    pending_reorder("BAC", "rollback failed or unverified", has_open_tabs=False)
    assert route("get")["sync_state"] == "rollback_failed"
finally:
    os.environ["PATH"] = original_path
# Startup applies the saved order, without another edit.
subprocess.run(["python3", product / "aisc-cc-provider", "restore-ports"], check=True)
assert not route("get")["sync_pending"]
request()
assert seen == [("B", "model-B")]
assert not route("reorder", order=list("ABC"))["sync_pending"]

# A read must report a broken CLI route without repairing it.
entry = config / ("config.toml" if codex else "settings.json")
good = entry.read_bytes()
broken = good.replace(b"127.0.0.1:1570", b"127.0.0.1:1572")
assert broken != good
entry.write_bytes(broken)
for _ in range(2):
    assert route("get")["sync_pending"]
    assert entry.read_bytes() == broken
entry.write_bytes(good)
assert not route("reorder", order=list("ABC"))["sync_pending"]

# Simulate an out-of-band native queue change.
subprocess.run(["cc-switch", "failover", "-a", agent, "move", "b" if codex else "B", "up"], check=True)
assert route("get")["sync_pending"]
request()
assert seen == [("B", "model-B")]
assert not route("retry")["sync_pending"]
request()
assert seen == [("A", "model-A")]

# An unreadable daemon status must leave the running queue untouched.
before = proxy_status()
shim = home / "cc-switch"
shim.write_text('#!/bin/sh\nif [ "$*" = "daemon status" ]; then echo unknown; exit 0; fi\nexit 91\n')
shim.chmod(0o700)
original_path = os.environ["PATH"]
try:
    os.environ["PATH"] = f"{home}:{original_path}"
    assert route("get")["sync_pending"]
finally:
    os.environ["PATH"] = original_path
assert proxy_status() == before and route("get")["sync_pending"]
assert not route("reorder", order=list("ABC"))["sync_pending"]

down.add("A")
request()
assert seen == [("A", "model-A"), ("B", "model-B")]
down.add("B")
request()
assert seen == [("A", "model-A"), ("B", "model-B"), ("C", default)]
down.add("C")
try:
    request()
except HTTPError as err:
    receipts.append(dict(requested=default, received=seen.copy(), status=err.code))
    print(err.code, "upstream count", len(seen))
    assert err.code == 503 and seen == [("A", "model-A"), ("B", "model-B"), ("C", default)]
else:
    raise AssertionError("all upstreams failed")
down.clear()
route("reorder", order=list("CBA"))
request()
assert seen == [("C", default)]
route("eligibility", mode="routing", provider="C", policy="disabled")
request("model-A")
assert seen == [("B", "model-B")]
route("eligibility", mode="routing", provider="C", policy="enabled")
request()
assert seen == [("C", default)]

(home / ".claude" / ".claude.json").write_text(json.dumps({
    "theme": "dark", "hasCompletedOnboarding": True,
    "projects": {str(home): {"hasTrustDialogAccepted": True}},
}))


def tmux(*args):
    return subprocess.check_output(["tmux", "-S", str(home / "socket"), *args], text=True)


def wait_for(marker, *, drain=False):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        screen = tmux("capture-pane", "-p")
        if marker in screen and (not drain or not replay.report()["active"]):
            return screen
        time.sleep(.1)
    raise AssertionError(marker)


def show_menu():
    tmux("send-keys", "-l", "/model")
    time.sleep(.4)
    tmux("send-keys", "Enter")
    return wait_for("Select Model and Effort" if codex else "Select model")


# The native config directory belongs to the workspace data root. If the
# synthetic HOME also serves as cwd, Codex treats .codex as an untrusted
# project override when its isolated CODEX_HOME points elsewhere.
workspace = tempfile.mkdtemp() if codex else str(home)


def launch():
    command = "codex --no-daemon" if codex else "claude-real --permission-mode=default"
    tmux("new-session", "-d", "-c", workspace, "-x", "130", "-y", "44", command)
    wait_for("for shortcuts")


route("reorder", order=list("ABC"))
launch()
try:
    for order in ("ABC", "BAC"):
        if codex and order == "BAC":
            # Keep an actual proxy request in flight through the reorder.
            replay.resume_http.clear()
            with ThreadPoolExecutor(1) as pool:
                previous = pool.submit(request)
                try:
                    assert replay.holding.wait(5)
                    route("reorder", order=list(order))
                finally:
                    replay.resume_http.set()
                previous.result()
                assert seen == [("A", "model-A")]
        else:
            route("reorder", order=list(order))
        time.sleep(2)
        screen = show_menu()
        if codex and order == "BAC":
            # Codex caches the menu. Reordering must leave this session alive.
            print("before manual restart", "model-A" in screen, "model-B" in screen)
            request("model-A")
            assert seen == [("B", "model-B")]
            tmux("kill-server")
            time.sleep(.4)
            launch()
            screen = show_menu()
        assert "model-" + order[0] in screen and "model-" + order[1] not in screen, order
        menus[order] = "model-" + order[0]
        print("menu", order, menus[order])
        tmux("send-keys", "Escape")
        time.sleep(.3)
        request()
        assert seen == [(order[0], "model-" + order[0])]

    # Select a non-default entry in the real menu, then leave this session
    # running across both queue changes. Codex caches X, Claude refreshes Haiku.
    show_menu()
    for _ in range(1 if codex else 4):
        tmux("send-keys", "Down")
        time.sleep(.2)
    tmux("send-keys", "Enter")
    time.sleep(.7)
    show_menu()
    selected = "model-X (current)" if codex else "model-B ✔"
    wait_for(selected)
    tmux("send-keys", "Escape")
    time.sleep(.4)
    route("reorder", order=list("ABC"))
    time.sleep(2)
    show_menu()
    refreshed = "model-X (current)" if codex else "model-A ✔"
    wait_for(refreshed)
    print(agent, "selected", selected, "after reorder", refreshed)
    tmux("send-keys", "Escape")
    time.sleep(.5)
    for marker, head, expected in (("42", "A", "model-A"),
                                   ("43", "C", "model-X" if codex else "claude-haiku-4-5")):
        if head == "C":
            time.sleep(2)
        if marker == "42":
            replay.release.clear()
            replay.first_event.clear()
        tmux("send-keys", "-l", "orange" + marker)
        time.sleep(.5)
        tmux("send-keys", "Enter")
        if marker == "42":
            try:
                assert replay.first_event.wait(10)
                status = worker_status()
                # Change membership and order after the first SSE event.
                for policy in ("disabled", "enabled"):
                    assert not route("eligibility", provider="A", mode="routing",
                                     policy=policy, has_open_tabs=True)["sync_pending"]
                    assert worker_status() == status
                for _ in range(2):
                    assert not route("reorder", order=list("CAB"), has_open_tabs=True)["sync_pending"]
                    assert worker_status() == status
            finally:
                replay.release.set()
        wait_for("PASS" + marker, drain=True)
        replay.verify(marker)
        assert [t for t in replay.turns if t[0] == marker] == [(marker, head, expected)]
finally:
    tmux("kill-server")


def restart():
    status = subprocess.check_output(["cc-switch", "daemon", "status"], text=True)
    if "not reachable" not in status:
        subprocess.run(["cc-switch", "daemon", "stop"], check=True)
        time.sleep(.6)
    subprocess.run(["cc-switch", "daemon", "start", "--detach"], check=True)
    time.sleep(.6)
    subprocess.run(["python3", product / "lib/cc_switch_preset_providers.py",
                    "--config-dir", str(home / ".cc-switch"), "--log", str(home / "reconcile.log"),
                    "--reconcile", "--defer-routes"], check=True)
    subprocess.run(["python3", product / "aisc-cc-provider", "restore-ports"], check=True)


route("reorder", order=list("BAC"))
restart()
request()
assert seen == [("B", "model-B")]
for pid in "AB":
    route("eligibility", mode="routing", provider=pid, policy="disabled", has_open_tabs=True)
reply = subprocess.run(["python3", product / "aisc-cc-provider", "routing", "--agent", agent],
                       input=json.dumps(dict(action="eligibility", mode="routing", has_open_tabs=True,
                                             provider="c" if codex else "C", policy="disabled")),
                       text=True, capture_output=True, timeout=30)
assert reply.returncode and "last enabled" in reply.stdout + reply.stderr
request()
assert seen == [("C", default)]
empty = route("eligibility", mode="routing", provider="C", policy="disabled", has_open_tabs=False)
assert empty["mode"] == "routing" and not empty["sync_pending"]
restart()
restored = route("get")
assert restored["mode"] == "routing" and not restored["sync_pending"]
try:
    request()
except OSError:
    assert seen == []
else:
    raise AssertionError("empty queue must not reach an upstream")
route("eligibility", mode="routing", provider="C", policy="enabled")
request()
assert seen == [("C", default)]

# Stop accepting work before the last uniqueness check. Any remaining worker
# makes the run fail closed, without extending the release or PASS deadlines.
for server in servers:
    server.shutdown()
    server.server_close()
for marker in ("42", "43"):
    replay.verify(marker)
atexit.unregister(report_status)
report_status()
print("EVIDENCE=" + json.dumps(dict(http=receipts, menus=menus, selected=selected,
                                   after_reorder=refreshed, cli_turns=replay.turns, empty_queue_hits=0)))
print("native route PASS", agent)
