"""Synthetic login marker, invoked only in the private test container."""
import json
import os
from pathlib import Path
import sqlite3
import sys

agent, operation = sys.argv[1:]
assert agent in ("claude", "codex")
codex = agent == "codex"
home = "CODEX_HOME" if codex else "CLAUDE_CONFIG_DIR"
for entry in Path("/proc/1/environ").read_bytes().split(b"\0"):
    key, _, value = entry.partition(b"=")
    if key in (home.encode(), b"CC_SWITCH_CONFIG_DIR"):
        os.environ[key.decode()] = value.decode()
marker = Path(os.environ[home]) / ("auth.json" if codex else ".credentials.json")
synthetic = json.dumps({"qa_probe": "aisc-disposable"})
if operation == "seed" and not marker.exists():
    with marker.open("x") as f:
        f.write(synthetic)
if marker.is_symlink() or (marker.exists() and marker.read_text() != synthetic):
    raise SystemExit("Unexpected credential file")
db_path = Path(os.environ["CC_SWITCH_CONFIG_DIR"]) / "cc-switch.db"
# Codex keeps the default alias after refresh. Select the other fixture
# explicitly in the disposable database before the second UI scenario.
if operation == "explicit":
    with sqlite3.connect(db_path.as_uri()+"?mode=rw", uri=True) as db:
        db.execute("UPDATE providers SET is_current=0 WHERE app_type=?", (agent,))
        changed = db.execute("UPDATE providers SET is_current=1 WHERE app_type=? AND id=?",
                             (agent, agent+"-official"))
        if changed.rowcount != 1:
            raise ValueError("Missing official fixture")
with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as db:
    rows = db.execute("SELECT id FROM providers WHERE app_type=? AND is_current=1", (agent,)).fetchall()
    assert len(rows) == 1 and rows[0][0] in ("default", agent + "-official")
    print(json.dumps(dict(present=marker.exists(), selected=rows[0][0])))
