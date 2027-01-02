"""H16, Windows. Run in agent-env with the repository Python interpreter."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

from aisc.application.data_root import DataRootResolver


def rss(pid):
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = wintypes.HANDLE(kernel.OpenProcess(0x410, 0, pid))
    try:
        counters = (ctypes.c_size_t * 11)()
        assert ctypes.windll.psapi.GetProcessMemoryInfo(handle, counters, ctypes.sizeof(counters))
        return round(counters[2] / 2**20, 2)
    finally:
        kernel.CloseHandle(handle)


def row(text):
    return (json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n").encode()


def sample(root):
    data, ws = root / "data", root / "workspace"
    os.environ["AISC_DATA_ROOT"] = str(data)
    data.mkdir()
    ws.mkdir()
    folder = DataRootResolver().resolve(ws).workspace_dir / "claude" / "projects"
    folder.mkdir(parents=True)
    ids = [str(uuid.UUID(int=i+1)) for i in range(1000)]
    for i, uid in enumerate(ids):
        (folder / f"{uid}.jsonl").write_bytes(row(f"question-{i}"))
    timings = {}
    for run in range(20):
        with subprocess.Popen(
            [sys.executable, "-c", "import os,runpy; print(os.getpid(),flush=True); "
             "runpy.run_module('aisc', run_name='__main__')", "serve", "--stdio"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        ) as proc:
            pid = int(proc.stdout.readline())  # venv launcher PID differs on Windows
            banner = json.loads(proc.stdout.readline())
            assert banner["capabilities"]["conversationPaging"] == "aisc.conversation-paging/v1"

            def query(label, index=None, cursor="latest"):
                argv = ["conversation", "list" if index is None else "read",
                        "--workspace", str(ws), "--format", "json"]
                if index is not None:
                    argv += ["--agent", "claude", "--conversation-id", ids[index], "--tail", "100",
                             "--cursor", cursor]
                frame = {"id": str(uuid.uuid4()), "op": "cli", "args": {"argv": argv}}
                start = time.perf_counter()
                proc.stdin.write((json.dumps(frame) + "\n").encode())
                proc.stdin.flush()
                reply = json.loads(proc.stdout.readline())
                timings.setdefault(label, []).append((time.perf_counter() - start)*1000)
                assert reply["id"] == frame["id"] and not reply["envelope"]["errors"]
                return reply["envelope"]["data"]

            assert len(query("cold")["conversations"]) == 1000
            assert len(query("refresh")["conversations"]) == 1000
            if run == 19:
                (folder / f"{ids[1]}.jsonl").write_bytes(row("x" * 270000))
                for i, mb in ((2, 100), (3, 500)):
                    block = b"".join(row(str(n) + "a" * 1000) for n in range(1024))
                    with (folder / f"{ids[i]}.jsonl").open("wb") as fp:
                        for _ in range(mb):
                            fp.write(block)
                    print(mb, fp.name.split(os.sep)[-1], Path(fp.name).stat().st_size)
                mem = []
                for _ in range(20):
                    assert query("normal", 0)["messages"][0]["text"] == "question-0"
                    assert query("segment", 1)["messages"][0]["next_segment"]
                    first = query("100MB", 2)
                    assert len(first["messages"]) == 100
                    assert len(query("earlier", 2, first["earlier"])["messages"]) == 100
                    assert len(query("500MB", 3)["messages"]) == 100
                    mem.append(rss(pid))
                print("Working set MiB:", mem)
            proc.stdin.close()
            proc.wait(timeout=10)
    for label, points in timings.items():
        print(label, "P95 ms", round(sorted(points)[18], 2), "max", round(max(points), 2))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="h16-") as tmp:
        sample(Path(tmp))
