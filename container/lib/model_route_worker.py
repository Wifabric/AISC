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
from typing import NamedTuple


class Endpoint(NamedTuple):
    port: int
    pid: int | None = None

    def upstream_connected(self):
        """Only count established outbound TCP sockets of this single-use Linux worker."""
        if self.pid is None:  # Test servers that serve the request directly.
            return True
        proc = Path("/proc") / str(self.pid)
        sockets = set()
        for fd in (proc / "fd").iterdir():
            try:
                sockets.add(os.readlink(fd))
            except FileNotFoundError:
                continue  # fd closed during enumeration
        for family in ("tcp", "tcp6"):
            table = proc / "net" / family
            if not table.exists():
                continue
            with table.open() as rows:
                next(rows, None)
                for row in rows:
                    fields = row.split()
                    if (fields[3] == "01" and int(fields[1].split(":")[1], 16) != self.port
                            and f"socket:[{fields[9]}]" in sockets):
                        return True
        return False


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
            # The native 60/90 s first-byte and 120/180 s idle limits must
            # not preempt the shim. Only the temporary worker DB is touched.
            if db.execute("PRAGMA table_info(proxy_config)").fetchone():
                db.execute("""UPDATE proxy_config SET max_retries=0,
                              streaming_first_byte_timeout=135, streaming_idle_timeout=610,
                              non_streaming_timeout=740 WHERE app_type=?""", (agent,))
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
                            yield Endpoint(int(match[1]), worker.pid)
                            return
                raise OSError("Isolated provider worker failed to start")
            finally:
                worker.terminate()
                try:
                    worker.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    worker.kill()
                    worker.wait()
