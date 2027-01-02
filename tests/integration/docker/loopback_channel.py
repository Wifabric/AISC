"""Windows-only SS2022 client fixture. No Docker, TUN, OS resolver or external targets."""
import contextlib
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys
import tempfile
import uuid


def reserve(stack, kind):
    sock = stack.enter_context(socket.socket(socket.AF_INET, kind))
    sock.bind(("127.0.0.1", 0))
    return sock.getsockname()


def run(home):
    # The parent verifies this exact bundle before starting the fixture.
    bundle = Path(os.environ["AISC_TEST_HOST_BUNDLE"]) / "host-proxy"
    for name in ("country.mmdb", "geoip.metadb", "geosite.dat"):
        shutil.copyfile(bundle / name, home / name)
    forward = runpy.run_path("container/aisc-workspace-forward")
    print(json.dumps(dict(runtime_id=str(uuid.uuid4()), container_id="a"*64,
                          workspace_key="b"*64)), flush=True)
    grant = json.loads(sys.stdin.buffer.readline(1024))
    assert grant["resolver"] == "192.0.2.53"
    with contextlib.ExitStack() as stack:
        dns = reserve(stack, socket.SOCK_DGRAM)
        cfg = forward["configuration"]("127.0.0.1", grant, dns[1])
        cfg["tun"] = {"enable": False}
        # The only substitution for a Linux TUN is local port mapping.
        def tunnel(target, network="tcp"):
            addr = reserve(stack, socket.SOCK_STREAM if network == "tcp" else socket.SOCK_DGRAM)
            cfg["tunnels"].append({"network": [network], "address": f"127.0.0.1:{addr[1]}",
                                   "target": target, "proxy": "workbench"})
            return addr

        check = tunnel(f"192.0.2.1:{grant['health']}")
        tcp = tunnel("192.0.2.2:8080")
        udp = tunnel("192.0.2.3:8080", "udp")
        ipv6 = tunnel("[2001:db8::2]:8080")
    with subprocess.Popen([bundle / "mihomo.exe", "-d", home, "-f", "-"], cwd=home,
                          creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.PIPE,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          env={"SystemRoot": os.environ["SystemRoot"]}) as client:
        try:
            with client.stdin as pipe:
                pipe.write(json.dumps(cfg).encode("ascii"))
            forward["probe"](client, grant, check)
            with socket.create_connection(tcp, timeout=6) as conn:
                conn.sendall(b"test")
                assert conn.makefile("rb").read(4) == b"pass"
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as conn:
                conn.settimeout(6)
                conn.sendto(b"echo", udp)
                assert conn.recvfrom(512) == (b"pong", udp)
                query = b"\x12\x34\x01\0\0\x01\0\0\0\0\0\0\x05probe\x04test\0\0\x01\0\x01"
                conn.sendto(query, dns)
                reply, origin = conn.recvfrom(512)
                assert origin == dns and reply[:4] == b"\x12\x34\x81\x80"
                assert reply[-4:] == socket.inet_aton("192.0.2.42")
            with socket.create_connection(ipv6, timeout=6) as conn:
                conn.sendall(b"ipv6")
                assert conn.makefile("rb").read(4) == b"pass"
        finally:
            client.kill()


if __name__ == "__main__":
    if not sys.flags.isolated or os.name != "nt" or os.getenv("AISC_TEST_CHANNEL_DUAL_STACK") != "1":
        raise SystemExit(2)
    with tempfile.TemporaryDirectory(prefix="aisc-loopback-") as directory:
        run(Path(directory))
