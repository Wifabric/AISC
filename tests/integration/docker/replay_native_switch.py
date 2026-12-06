"""Run only via scripts/replay-native-switch.sh in a fresh, offline container."""
import base64
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pty
import re
import select
import shutil
import socket
import sqlite3
import ssl
import struct
import subprocess
import tarfile
import tempfile
import termios
import threading
import time
import tomllib
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


root = Path(tempfile.mkdtemp(prefix="native-switch-"))
home = root / "home"
workspace = root / "workspace"
cli = root / "bin"
runtime = str(uuid.uuid4())
helper = "/product/aisc-session-wrapper"
hits = []
codex_inputs = []
auth_errors = []
claude_token = "fixture-claude-account"


def encode(obj):
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")


codex_token = ".".join([
    encode({"alg": "none"}), encode({"exp": int(time.time()) + 7200,
        "https://api.openai.com/auth": {"chatgpt_account_id": "fixture", "chatgpt_plan_type": "plus"}}),
    "fixture",
])


def run(*args):
    return subprocess.check_output(args, text=True, timeout=60).strip()


def install():
    for folder in [home, cli, workspace, home / ".claude", home / ".codex", home / ".cc-switch"]:
        folder.mkdir()
    for name in list(os.environ):
        if name.lower() in {"http_proxy", "https_proxy", "all_proxy"}:
            del os.environ[name]
    os.environ.update(HOME=str(home), PATH=f"{cli}:/usr/local/bin:/usr/bin:/bin",
                      CODEX_CONFIG_DIR=str(home / ".codex"), CODEX_HOME=str(home / ".codex"),
                      CC_SWITCH_CONFIG_DIR=str(home / ".cc-switch"), CLAUDE_CONFIG_DIR=str(home / ".claude"),
                      NO_PROXY="*", IS_SANDBOX="1", TERM="xterm-256color", API_MAX_RETRIES="0",
                      CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", DISABLE_AUTOUPDATER="1")
    for archive, suffix, name in [
        ("cc-switch-cli-v5.11.4-linux-x64-musl.tar.gz", "cc-switch", "cc-switch"),
        ("claude-code-linux-x64-2.1.337.tgz", "/claude", "claude"),
        ("codex-linux-x64-0.174.0-linux-x64.tgz", "/bin/codex", "codex"),
    ]:
        dest = cli / (name if name == "cc-switch" else name + "-real")
        with tarfile.open(Path("/bundle") / archive) as tar, dest.open("wb") as output:
            member = next(m for m in tar if m.isfile() and m.name.endswith(suffix))
            shutil.copyfileobj(tar.extractfile(member), output)
        dest.chmod(0o755)
        if name != "cc-switch":
            (cli / name).symlink_to(f"/product/{name}-wrapper")
        print(run(dest, "--version"))
    os.chdir(workspace)
    context = Path("/run/aisc/runtime-context.json")
    context.parent.mkdir(exist_ok=True, parents=True)
    context.write_text(json.dumps(dict(runtime_id=runtime, claude_config_dir=str(home / ".claude"),
        codex_config_dir=str(home / ".codex"), cc_switch_config_dir=str(home / ".cc-switch"))))


def tls_context():
    ca, ca_key, cert, key, csr, ext = [root / name for name in ("ca", "ca.key", "cert", "key", "csr", "ext")]
    run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=offline-test",
        "-addext", "basicConstraints=critical,CA:TRUE", "-days", "1", "-out", ca, "-keyout", ca_key)
    run("openssl", "req", "-new", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=chatgpt.com",
        "-out", csr, "-keyout", key)
    ext.write_text("basicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n"
                   "subjectAltName=DNS:chatgpt.com,DNS:api.openai.com,DNS:api.anthropic.com\n")
    run("openssl", "x509", "-req", "-CA", ca, "-CAkey", ca_key, "-CAcreateserial", "-in", csr,
        "-extfile", ext, "-days", "1", "-out", cert)
    os.environ.update(SSL_CERT_FILE=str(ca), NODE_EXTRA_CA_CERTS=str(ca), CODEX_CA_CERTIFICATE=str(ca))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    return ctx


def reply_events(agent, model, answer):
    if agent == "claude":
        message = dict(id="msg", type="message", role="assistant", model=model, content=[], stop_reason=None,
                       stop_sequence=None, usage=dict(input_tokens=11, output_tokens=2))
        return [
            dict(type="message_start", message=message),
            dict(type="content_block_start", index=0, content_block=dict(type="text", text="")),
            dict(type="content_block_delta", index=0, delta=dict(type="text_delta", text=answer)),
            dict(type="content_block_stop", index=0),
            dict(type="message_delta", delta=dict(stop_reason="end_turn"), usage=dict(output_tokens=2)),
            dict(type="message_stop"),
        ]
    item = dict(id="msg", type="message", role="assistant", status="completed",
                content=[dict(type="output_text", text=answer, annotations=[])])
    response = dict(id="resp", object="response", status="completed", model=model, output=[item],
                    created_at=int(time.time()), usage=dict(input_tokens=11, output_tokens=2, total_tokens=13))
    return [dict(type="response.created", response={**response, "status": "in_progress", "output": []}),
            dict(type="response.output_item.done", output_index=0, item=item),
            dict(type="response.completed", response=response)]


def listen(node, port, models, tls=None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def send_body(self, body, mime="application/json", status=200):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if "/wham/accounts/check" in self.path:
                account = dict(id="fixture", plan_type="plus", workspace_backend_origin="https://chatgpt.com",
                               account_routing_override="NO_CONSTRAINT")
                body = json.dumps(dict(accounts=[account], default_account_id="fixture")).encode()
            elif "/codex/models" in self.path:
                body = models
            else:
                body = b'{"data":[{"id":"demo-model"}]}'
            self.send_body(body)

        def do_POST(self):
            if "/messages" in self.path:
                agent = "claude"
            elif self.path.endswith("/responses"):
                agent = "codex"
            else:
                return self.send_body(b"{}", status=404)
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            if self.headers.get("Content-Encoding") == "zstd":
                buf = ctypes.create_string_buffer(8 * 1024 * 1024)
                n = ctypes.CDLL("libzstd.so.1").ZSTD_decompress(buf, len(buf), raw, len(raw))
                assert 0 < n < len(buf)
                raw = buf.raw[:n]
            body = json.loads(raw)
            if agent == "codex":
                codex_inputs.append(json.dumps(body.get("input", [])))
            bearer = self.headers.get("Authorization")
            expected = claude_token if agent == "claude" else codex_token
            is_account = bearer == "Bearer " + expected
            if (node == "official") != is_account or (
                node != "official" and bearer in {"Bearer " + claude_token, "Bearer " + codex_token}
            ):
                auth_errors.append((agent, node))
            prior = [n for n in ("official", "B") if f"Answer {n}" in str(body)]
            hits.append((agent, node, prior))
            events = reply_events(agent, body["model"], f"Answer {node}")
            self.send_body("".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode(),
                           "text/event-stream")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    if tls:
        server.socket = tls.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()


def switch(agent, target):
    result = json.loads(run("python3", "/product/aisc-cc-provider", "switch", "--agent", agent, "--id", target))
    assert result["ok"], result.get("error")
    if agent == "codex":
        config = tomllib.loads((home / ".codex/config.toml").read_text())
        print("active Codex configuration", target, config.get("model_provider", "openai"),
              sorted(config.get("model_providers", {})))


def providers(agent, shim_port):
    def cc(*args):
        run("cc-switch", "-a", agent, *args)
    url = "http://127.0.0.1:17702" + ("/v1" if agent == "codex" else "")
    cc("provider", "add", "--id", "pB", "--name", "B", "--model", "demo-model",
       "--base-url", url, "--api-key", "fixture-third-party")
    with sqlite3.connect(home / ".cc-switch/cc-switch.db") as db:
        exists = db.execute("SELECT 1 FROM providers WHERE app_type=? AND id=?",
                            (agent, agent + "-official")).fetchone()
    if not exists:
        template = root / f"{agent}.json"
        template.write_text(json.dumps({"env": {}} if agent == "claude" else {"auth": {}, "config": 'model="gpt-5.2"\n'}))
        cc("provider", "add", "--id", agent + "-official", "--name", "Official", "--config-file", str(template))
    # Exercise an actual activation (the first added provider can already be current).
    cc("provider", "add", "--id", "pA", "--name", "A", "--model", "demo-model",
       "--base-url", url.replace("17702", "17701"), "--api-key", "fixture-other")
    cc("provider", "switch", "pA")
    subprocess.Popen(["python3", "/product/aisc-model-shim"], env={
        **os.environ, "AISC_SHIM_AGENT": agent, "AISC_SHIM_LISTEN": str(shim_port),
        "AISC_SHIM_UPSTREAM": str(shim_port - 20)}, stderr=subprocess.DEVNULL)
    for _ in range(80):
        try:
            socket.create_connection(("127.0.0.1", shim_port), timeout=0.1).close()
            break
        except OSError:
            time.sleep(0.1)
    switch(agent, "pB")


def fixture_login(agent):
    # Simulate the user's native login while official is selected. Generate
    # fixture credentials here, without reading or restoring any login file.
    if agent == "claude":
        (home / ".claude/.credentials.json").write_text(json.dumps({"claudeAiOauth": {
            "accessToken": claude_token, "refreshToken": "fixture", "expiresAt": int((time.time()+7200)*1000),
            "scopes": ["user:inference", "user:profile"], "subscriptionType": "max",
            "rateLimitTier": "default_claude_max_5x"}}))
    else:
        (home / ".codex/auth.json").write_text(json.dumps(dict(auth_mode="chatgpt", tokens=dict(
            access_token=codex_token, id_token=codex_token, refresh_token="fixture", account_id="fixture"),
            last_refresh=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))))


def turn(agent, node, conversation=None, previous=None, managed=True, prompt="Hello from the original tab"):
    sid = str(uuid.uuid4())
    args = ["python3", helper, "open", "--runtime-id", runtime, "--session-id", sid, "--agent", agent]
    if conversation:
        args += ["--resume-id", conversation]
    start = len(hits)
    child, fd = pty.fork()
    if child == 0:
        fcntl.ioctl(1, termios.TIOCSWINSZ, struct.pack("HHHH", 42, 150, 0, 0))
        os.execvp(args[0], args)
    os.set_blocking(fd, False)
    sent = False
    out = b""
    try:
        for tick in range(200):
            time.sleep(0.25)
            if select.select([fd], [], [], 0)[0]:
                try:
                    chunk = os.read(fd, 65536)
                except OSError as exc:
                    tail = re.sub(rb"\x1b\[[0-9;?]*[ -/]*[@-~]", b"", out)
                    raise RuntimeError((agent, node, tail[-1200:].decode(errors="replace"))) from exc
                if b"\x1b[6n" in chunk:
                    os.write(fd, b"\x1b[1;1R")
                out = (out + chunk)[-16384:]
            if tick % 3:
                continue
            records = json.loads(run("python3", helper, "list"))
            record = next((r for r in records if r["session_id"] == sid), {})
            if not sent and tick >= 18 and (agent == "codex" or record.get("native_idle")):
                os.write(fd, prompt.encode())
                time.sleep(0.2)
                os.write(fd, b"\r")
                sent = True
            events = hits[start:]
            if not (sent and events and record.get("native_idle")):
                continue
            assert not auth_errors, auth_errors
            assert all(e[:2] == (agent, node) for e in events), events
            assert not previous or any(previous in e[2] for e in events), events
            assert agent != "codex" or record.get("managed_codex") == managed, record
            actual = record["conversation_id"]
            assert conversation is None or actual == conversation, (actual, conversation)
            print(f"PASS {agent} {node} conversation={actual} requests={len(events)} prior={previous}")
            return actual
        raise AssertionError(("turn did not complete", agent, node, hits[start:],
                              re.sub(rb"\x1b\[[0-9;?]*[ -/]*[@-~]", b"", out)[-350:]))
    finally:
        run("python3", helper, "terminate", "--runtime-id", runtime, "--session-id", sid)
        os.waitpid(child, 0)
        os.close(fd)


def refuse_legacy(conversation):
    start = len(hits)
    with subprocess.Popen(["codex-real", "app-server"], text=True, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as server:
        def request(i, method, params):
            server.stdin.write(json.dumps(dict(id=i, method=method, params=params)) + "\n")
            server.stdin.flush()
            for line in server.stdout:
                msg = json.loads(line)
                if msg.get("id") == i:
                    return msg
            raise RuntimeError("Codex closed before replying")
        try:
            assert "result" in request(1, "initialize", {"clientInfo": {"name": "replay", "version": "1"}})
            err = request(2, "thread/resume", dict(threadId=conversation, modelProvider="custom"))["error"]
            assert err["code"] == -32600 and "from `openai` to `custom`" in err["message"], err
            assert len(hits) == start
            print("PASS legacy refusal", err["message"])
        finally:
            server.terminate()


if __name__ == "__main__":
    install()
    models = run("codex-real", "debug", "models", "--bundled").encode()
    listen("official", 443, models, tls_context())
    listen("B", 17702, models)
    (home / ".claude/.claude.json").write_text(json.dumps({"hasCompletedOnboarding": True,
        "bypassPermissionsModeAccepted": True, "theme": "dark",
        "projects": {str(workspace): {"hasTrustDialogAccepted": True}}}))
    providers("claude", 15721)
    sid = turn("claude", "B")
    switch("claude", "claude-official")
    fixture_login("claude")
    turn("claude", "official", sid, "B")
    switch("claude", "pB")
    turn("claude", "B", sid, "official")

    providers("codex", 15722)
    previous_custom = turn("codex", "B", managed=None)
    switch("codex", "official")
    fixture_login("codex")
    legacy = turn("codex", "official", managed=False, prompt="private-unselected-sentence selected-excerpt")
    legacy_path, = (home / ".codex/sessions").rglob(f"rollout-*-{legacy}.jsonl")
    before = hashlib.sha256(legacy_path.read_bytes()).digest()
    run("cc-switch", "settings", "codex-history", "enable")
    assert hashlib.sha256(legacy_path.read_bytes()).digest() == before
    turn("codex", "official", legacy, "official", managed=False)
    turn("codex", "official", previous_custom, "B")
    sid = turn("codex", "official")
    switch("codex", "pB")
    refuse_legacy(legacy)
    before = hashlib.sha256(legacy_path.read_bytes()).digest()
    fresh = []
    for text in ("selected-excerpt", ""):
        start = len(hits)
        first_input = len(codex_inputs)
        result = subprocess.run(["python3", "/product/aisc-cc-provider", "new-thread", "--agent", "codex"],
                                input=json.dumps({"provider": "pB", "context": text}), text=True,
                                capture_output=True, timeout=30)
        envelope = json.loads(result.stdout)
        assert envelope["ok"], envelope.get("error")
        new_id = envelope["conversation_id"]
        assert new_id not in [legacy, sid, *fresh] and len(hits) == start
        fresh.append(new_id)
        turn("codex", "B", new_id, prompt="new-thread-question")
        sent = codex_inputs[first_input:]
        assert any("new-thread-question" in body and "selected-excerpt" in body for body in sent) == bool(text)
        assert all(marker not in body for body in sent for marker in ("private-unselected-sentence", "Answer official", legacy))
        if not text:
            assert all("selected-excerpt" not in body for body in sent)
        assert hashlib.sha256(legacy_path.read_bytes()).digest() == before
        print("PASS new native thread; old hash unchanged; chosen context:", bool(text))
    turn("codex", "B", sid, "official")
    switch("codex", "codex-official")
    restored = json.loads((home / ".codex/auth.json").read_text())
    assert restored["tokens"]["access_token"] == codex_token, "ordinary switch lost the official login"
    turn("codex", "official", sid, "B")
    first_input = len(codex_inputs)
    turn("codex", "official", legacy, "official", managed=False)
    assert any("private-unselected-sentence" in body for body in codex_inputs[first_input:])
    assert all("new-thread-question" not in body for body in codex_inputs[first_input:])
