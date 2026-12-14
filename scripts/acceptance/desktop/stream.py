"""Interactive fixture for the disposable Linux PTY. Never record input text."""
import hashlib
import os
import select
import sys
import termios
import tty


def main():
    fd = sys.stdin.fileno()
    previous = termios.tcgetattr(fd)
    pid = os.getpid()
    sid = os.getsid(0)
    identity = os.environ.get("AISC_TERMINAL_SESSION_ID", "")
    session = hashlib.sha256(identity.encode()).hexdigest()[:8] if identity else "unknown"
    try:
        tty.setcbreak(fd)
        print("QA-START synthetic-private-token /home/test-only")
        print("A\x1b[8$p\x1b[?1007$pB", flush=True)
        pending = b""
        ansi = private = keys = 0
        paused = False
        state = "early quit"
        for step in range(6000):
            if select.select([fd], [], [], 0.1)[0]:
                pending += os.read(fd, 4096)
                if b"q" in pending:
                    break
                if b"p" in pending:
                    paused = True
                    print("QA-PAUSED", flush=True)
                if b"r" in pending:
                    paused = False
                pending = pending.replace(b"p", b"").replace(b"r", b"")
                keys += pending.count(b"k")
                ansi += pending.count(b"\x1b[8;0$y")
                private += pending.count(b"\x1b[?1007;0$y")
                pending = pending.replace(b"k", b"").replace(b"\x1b[8;0$y", b"").replace(b"\x1b[?1007;0$y", b"")[-16:]
            if paused:
                continue
            state = f"sid={sid} pid={pid} step={step} session={session} k={keys} ansi={ansi} private={private}"
            print(state, flush=True)
        print("QA-END", state, flush=True)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, previous)


if __name__ == "__main__":
    main()
