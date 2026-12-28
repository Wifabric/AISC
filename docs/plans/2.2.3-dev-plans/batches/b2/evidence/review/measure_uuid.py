"""Cold application-cache reads of UUID transcripts on real Windows files."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time
import uuid

from aisc.application.conversation import read_conversation
from aisc.application.data_root import DataRootResolver

SID = "c8931e67-2321-492d-8557-4158e3ef2ee7"


def sample(workspace):
    rss = runpy.run_path(str(Path(__file__).parent.parent / "T11/measure.py"))["rss"]
    start = time.perf_counter()
    data = read_conversation(str(workspace), SID, "claude", tail=100, cursor="latest")
    elapsed = (time.perf_counter() - start) * 1000
    assert len(data["messages"]) == 100 and data["messages"][0]["text"] == "x"*150
    print(round(elapsed, 2), rss(os.getpid()))


def measure(root, count):
    ws, data = root / "ws", root / "data"
    ws.mkdir()
    data.mkdir()
    os.environ["AISC_DATA_ROOT"] = str(data)
    path = DataRootResolver().resolve(ws).workspace_dir / "claude" / "projects" / (SID + ".jsonl")
    path.parent.mkdir(parents=True)
    with path.open("wb") as stream:
        for i in range(1, 1000000):
            row = dict(type="user", uuid=str(uuid.UUID(int=i)), message=dict(content="x"*150))
            stream.write((json.dumps(row) + "\n").encode())
            if stream.tell() >= 100 * 1024**2:
                break
    print("bytes", path.stat().st_size, "rows", i, flush=True)
    points = []
    for _ in range(count):
        result = subprocess.check_output([sys.executable, __file__, str(ws)], text=True)
        elapsed, mem = map(float, result.split())
        points.append(elapsed)
        print("ms", elapsed, "MiB", mem, flush=True)
    if count == 20:
        print("P95 ms", sorted(points)[18])
        assert sorted(points)[18] <= 2000


if __name__ == "__main__":
    if len(sys.argv) > 1:
        sample(sys.argv[1])
    else:
        with tempfile.TemporaryDirectory() as directory:
            measure(Path(directory), 20)
