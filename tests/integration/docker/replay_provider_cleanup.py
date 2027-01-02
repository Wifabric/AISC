"""Run three times in the same disposable offline container. No mounted state."""
import os
from pathlib import Path
import sys

sys.path.insert(0, "/product/lib")
from codex_home import engine

counter = Path("/tmp/restart")
index = int(counter.read_text()) if counter.exists() else 0
assert not list(Path("/dev/shm").glob("aisc-codex-*"))
homes = []
for name in ("first", "second"):
    native = Path("/tmp") / name
    if not index:
        native.mkdir()
        (native / "config.toml").write_text('openai_base_url="http://127.0.0.1:17702/v1"\n')
        (native / "auth.json").write_text(name)
        (native / "sessions").mkdir()
        (native / "sessions/history").write_text(name)
    private = engine(native)
    assert private == engine(native) and private != native and private not in homes
    assert not (private / "previous").exists()
    assert (native / "auth.json").read_text() == name
    assert (private / "sessions/history").read_text() == name
    (private / "previous").touch()
    homes.append(private)
counter.write_text(str(index + 1))
print("CLEAN", index, flush=True)
if index == 1:
    os._exit(77)
