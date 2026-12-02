"""One foreground cc-switch translator with a private provider and HOME per attempt."""
import json
import os
import re
import select
import sqlite3
import subprocess
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path


@contextmanager
def endpoint(agent, provider):
    # Upstream chooses its current provider by app. Keep the real app's DB,
    # native login, daemon socket and live config outside the worker's HOME.
    with tempfile.TemporaryDirectory(prefix="aisc-route-") as tmp:
        root = Path(tmp)
        config = root / ".cc-switch"
        env = {k: v for k, v in os.environ.items()
               if k in {"PATH", "LANG", "SSL_CERT_FILE", "SSL_CERT_DIR", "NO_COLOR"}
               or k.lower() in {"http_proxy", "https_proxy", "all_proxy", "no_proxy"}}
        env.update(HOME=tmp, CC_SWITCH_CONFIG_DIR=str(config), CLAUDE_CONFIG_DIR=str(root / ".claude"),
                   CODEX_HOME=str(root / ".codex"), CODEX_CONFIG_DIR=str(root / ".codex"),
                   XDG_CONFIG_HOME=str(root / ".config"), XDG_STATE_HOME=str(root / ".state"))
        common = dict(env=env, cwd=tmp, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["cc-switch", "provider", "list", "--app", agent], stdout=subprocess.DEVNULL,
                       check=True, timeout=8, **common)
        if agent == "claude":
            settings = {"env": {"ANTHROPIC_BASE_URL": provider["base_url"],
                                provider["key_env"]: provider["api_key"]}}
        else:
            settings = {"config": 'model_provider = "route"\n[model_providers.route]\nname = "route"\n'
                        + "base_url = " + json.dumps(provider["base_url"]) + "\n",
                        "auth": {"OPENAI_API_KEY": provider["api_key"]}}
        with closing(sqlite3.connect(config / "cc-switch.db")) as db, db:
            db.execute("DELETE FROM providers")
            db.execute("""INSERT INTO providers(id,app_type,name,settings_config,meta,is_current)
                          VALUES('route',?,'route',?,?,1)""",
                       (agent, json.dumps(settings),
                        json.dumps({**provider["transport_meta"], "apiFormat": provider["api_format"]})))
        with subprocess.Popen(["cc-switch", "proxy", "serve", "--listen-address", "127.0.0.1",
                               "--listen-port", "0"], stdout=subprocess.PIPE, **common) as worker:
            try:
                deadline = time.monotonic() + 8
                output = b""
                while time.monotonic() < deadline:
                    if select.select([worker.stdout], [], [], max(0, deadline-time.monotonic()))[0]:
                        chunk = os.read(worker.stdout.fileno(), 4096)
                        if not chunk:
                            break
                        output += chunk
                        match = re.search(rb"http://127\.0\.0\.1:(\d+)\b", output)
                        if match:
                            yield "http://127.0.0.1:" + match[1].decode()
                            return
                raise OSError("Isolated provider worker failed to start")
            finally:
                worker.terminate()
                try:
                    worker.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    worker.kill()
                    worker.wait()
