"""P03 offline guest. Only the self-test runs independently of the Rust owner."""
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import zipfile


class Request(socketserver.StreamRequestHandler):
    timeout = 5

    def handle(self):
        if self.server.socks:
            read = self.rfile.read
            assert read(1) == b"\x05"
            assert 0 in read(read(1)[0])
            self.wfile.write(b"\x05\x00")
            assert read(3) == b"\x05\x01\x00"
            kind = read(1)[0]
            if kind == 1:
                host = socket.inet_ntoa(read(4))
            else:
                assert kind == 3
                host = read(read(1)[0]).decode("ascii")
            port = int.from_bytes(read(2), "big")
            self.wfile.write(b"\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x00")
            if (host, port) == ("192.0.2.2", 8080):
                self.server.events.append(read(4).decode("ascii"))
                self.wfile.write(b"pass")
                return
            assert (host, port) in [("127.0.0.1", self.server.origin), ("images.example", 80)]
        self.http()

    def http(self):

        line = self.rfile.readline(8192)
        if not line and not self.server.socks:
            return  # Browser preconnect, closed before a request.
        method, raw, _ = line.split()
        path = raw.decode("ascii").lower()
        assert method == b"GET"
        for _ in range(64):
            header = self.rfile.readline(8192)
            if header == b"\r\n":
                break
            assert header and not header.lower().startswith(
                (b"authorization:", b"proxy-authorization:", b"cookie:"))
        else:
            raise ValueError("invalid request")
        self.server.events.append(path)
        data = {
            "/atom": b"<entry><id>test/v2.0.0</id></entry>",
            "/v2.0.0/src/aisc/version": b"0.4.0",
            "/sha": hashlib.sha256(b"package").hexdigest().encode(),
            "/setup": b"package",
            "/import": b"sample",
            "/refresh": b"sample",
            "/image.gif": b"GIF89a\x01\0\x01\0\x80\0\0\0\0\0\xff\xff\xff,\0\0\0\0\x01\0\x01\0\0\x02\x01L\0;",
            "/servers?q=sample&pagesize=10": b'{"servers":[{"name":"sample-server"}]}',
            "/api/search?q=sample&limit=200": b'{"skills":[{"source":"test/repo","skillId":"demo"}]}',
        }
        if path == "/test/repo/zip/head":
            archive = io.BytesIO()
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("repo-main/skills/demo/SKILL.md", "---\nname: demo\ndescription: Synthetic\n---\n")
            data[path] = archive.getvalue()
        body = data.get(path, b"control")
        mime = "image/gif" if path == "/image.gif" else "text/plain"
        reply = (f"HTTP/1.1 200 OK\r\nContent-Type: {mime}\r\n"
                 f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n")
        self.wfile.write(reply.encode() + body)


class Outlet(socketserver.ThreadingTCPServer):
    def __init__(self, *, socks, origin=None):
        super().__init__(("127.0.0.1", 0), Request)
        self.socks, self.origin = socks, origin
        self.port = self.server_address[1]
        self.events = []
        self.errors = 0
        self.thread = threading.Thread(target=self.serve_forever, args=(0.05,))
        self.thread.start()

    def handle_error(self, request, client_address):
        self.errors += 1

    def verify(self, expected):
        assert self.thread.is_alive() and self.errors == 0, "receiver failed"
        assert self.events == expected, f"expected={len(expected)} observed={len(self.events)}"

    def __exit__(self, *args):
        self.shutdown()
        self.thread.join()
        super().__exit__(*args)
        assert not self.errors


def self_test():
    # Independent observations count wrong destinations and duplicates too.
    with Outlet(socks=True) as selected, Outlet(socks=False) as origin:
        with socket.create_connection(("127.0.0.1", selected.port), timeout=3) as sock:
            sock.sendall(b"\x05\x01\x00")
            stream = sock.makefile("rb")
            assert stream.read(2) == b"\x05\x00"
            sock.sendall(b"\x05\x01\x00\x01\xc0\x00\x02\x02\x1f\x90")
            assert stream.read(10)[:2] == b"\x05\x00"
            sock.sendall(b"demo")
            assert stream.read(4) == b"pass"
        selected.verify(["demo"])
        from http.client import HTTPConnection
        http = HTTPConnection("127.0.0.1", origin.port, timeout=3)
        http.request("GET", "/atom")
        assert http.getresponse().read() == b"<entry><id>test/v2.0.0</id></entry>"
        origin.verify(["/atom"])
        origin.events.clear()
        origin.verify([])
        for expected in ([], ["demo", "demo"], ["other"]):
            try:
                selected.verify(expected)
            except AssertionError:
                continue
            raise AssertionError("unexpected delivery accepted")


def run(*args, timeout=40):
    result = subprocess.run(args, capture_output=True, timeout=timeout)
    assert result.returncode == 0, "isolated control failed"
    return result.stdout


def snapshot():
    # Hash in memory only. Never print raw proxy settings, DNS or routes.
    script = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$inet = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings'
$winhttp = netsh.exe winhttp show proxy
if ($LASTEXITCODE -ne 0 -or !$winhttp) { throw 'WinHTTP unavailable' }
$dns = Get-DnsClientServerAddress | Sort-Object InterfaceIndex,AddressFamily |
       Select-Object InterfaceIndex,AddressFamily,ServerAddresses
$routes = Get-NetRoute | Sort-Object InterfaceIndex,DestinationPrefix,NextHop,RouteMetric |
          Select-Object InterfaceIndex,DestinationPrefix,NextHop,RouteMetric
if (!$dns -or !$routes) { throw 'network observations unavailable' }
@{
    WinINET = $inet | Select-Object ProxyEnable,ProxyServer,ProxyOverride,AutoConfigURL
    WinHTTP = $winhttp
    DNS = $dns
    Routes = $routes
} | ConvertTo-Json -Compress -Depth 6
"""
    settings = json.loads(run("powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script))
    engine = json.loads(run("docker", "info", "--format", "{{json .}}"))
    keys = {key.lower(): key for key in engine}
    settings["Docker"] = [engine[keys[k]] for k in ("httpproxy", "httpsproxy", "noproxy")]
    return {k: hashlib.sha256(json.dumps(v, sort_keys=True).encode()).digest()
            for k, v in settings.items()}


def applications(root, port, stage):
    url = f"http://127.0.0.1:{port}"
    run(sys.executable, "-I", "-B", "-c",
        "import sys,urllib.request; assert urllib.request.urlopen(sys.argv[1], timeout=8).read()==b'control'",
        f"{url}/python-{stage}")
    edge = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft/Edge/Application/msedge.exe"
    with tempfile.TemporaryDirectory(dir=root) as profile:
        dom = run(str(edge), "--headless", "--disable-gpu", "--disable-sync",
                  "--no-first-run", "--disable-background-networking", "--dump-dom",
                  "--user-data-dir=" + profile, f"{url}/edge-{stage}")
        assert b"control" in dom


def prepare_adapter(cid):
    from host_matrix import docker, report

    dest = "/usr/local/bin/aisc-extensions-adapter"
    expected = "361a1546d9f91dfda0e5cc6d86e6dd6c639372e8aa1b386650b208a5cb40b4f3"
    old = "270ed38026273f91a584c182f22985269672061622d70034d10993d14a34542a"
    current = docker("exec", cid, "sha256sum", dest).split()[0]
    if current != expected:
        assert current == old
        src = Path(__file__).resolve().parents[3] / "container/aisc-extensions-adapter"
        assert hashlib.sha256(src.read_bytes()).hexdigest() == expected
        docker("cp", str(src), cid + ":" + dest)
        docker("exec", "--user", "0", cid, "chmod", "755", dest)
        assert docker("exec", cid, "sha256sum", dest).split()[0] == expected
        report("temporary_adapter=updated")


UPDATES = ["/atom", "/v2.0.0/src/aisc/version", "/sha", "/setup", "/import", "/refresh"]
MANAGED = UPDATES + ["/image.gif", "/servers?q=sample&pagesize=10",
                     "/api/search?q=sample&limit=200", "/test/repo/zip/head"]


def observe(root, rid):
    from host_matrix import (Receiver, Workspace, dispatch, docker, queries, report, workspace)
    from host_recovery import BUSINESS

    baseline = snapshot()
    report("baseline=WinINET+WinHTTP+DNS+routes+Docker")
    expectations = [[], [], [], [], [], []]
    origin_log, direct_log, first_log, second_log, a_log, b_log = expectations
    with (
        Outlet(socks=False) as origin, Outlet(socks=False) as rule,
        Outlet(socks=True, origin=origin.port) as one, Outlet(socks=True, origin=origin.port) as two,
        Receiver(socks=False) as direct, Receiver(socks=True) as proxy,
    ):
        def verify():
            for receiver, expected in zip((origin, rule, one, two), expectations):
                receiver.verify(expected)
            assert not direct.task.done() and not proxy.task.done()
            assert direct.marks == a_log and proxy.marks == b_log

        print(origin.port, rule.port, one.port, two.port, flush=True)
        with (
            workspace(root, "direct") as a,
            workspace(root, "proxy", proxy.port, gateway=a.gateway) as b,
        ):
            assert a.check() == b.check()
            original = None
            stages = ["base", "prepare", "one1", "off1", "two2"]
            if os.environ["AISC_TEST_SCOPE"] == "core":
                stages.extend(["lost", "new3"])
            for stage in stages + ["done"]:
                line = sys.stdin.readline()
                if not line:
                    return
                action, cid = line.split()
                assert action == stage
                if stage == "done":
                    assert cid == original
                    assert not docker("ps", "-aq", "--filter", "label=io.aisc.runtime-id=" + rid)
                    break
                if stage == "prepare":
                    c = Workspace(rid, cid, root / "workspace", "host_proxy")
                    assert len({a.cid, b.cid, cid}) == 3 and c.check() == a.check()
                    original = cid
                    prepare_adapter(cid)
                    print("verified", flush=True)
                    continue
                if stage != "base":
                    assert cid == original
                if stage in ("base", "off1"):
                    origin_log.extend(UPDATES)
                if stage != "lost":
                    direct_log.append("/direct")
                a_log.append(("a" + stage[1:]).encode())
                b_log.append(("b" + stage[1:]).encode())
                if stage in ("one1", "two2", "new3"):
                    selected = first_log if stage == "one1" else second_log
                    selected.extend(MANAGED + [stage])
                    dispatch([a, b, c], [a_log[-1], b_log[-1], stage.encode()], direct.port)
                else:
                    dispatch([a, b], [a_log[-1], b_log[-1]], direct.port)
                    if stage != "base":
                        docker("exec", cid, "/usr/bin/python3", "-I", "-c", BUSINESS, "lost", str(rule.port))
                applications(root, origin.port, stage)
                origin_log.extend(["/python-" + stage, "/edge-" + stage])
                verify()
                if stage == "two2":
                    assert snapshot() == baseline, "network changed while enabled"
                report(f"stage={stage} cumulative_origin_direct_first_second_A_B={list(map(len, expectations))}")
                print("verified", flush=True)
            time.sleep(2)
            lines = docker("events", "--since", "20m", "--until", "1s",
                           "--filter", "container=" + a.cid, "--format", "{{json .Action}}")
            assert queries([json.loads(line) for line in lines.splitlines()]) == 0
            verify()
    assert [origin.events, rule.events, one.events, two.events, direct.marks, proxy.marks] == expectations
    assert snapshot() == baseline, "network changed after shutdown"
    report("extra=0 direct_node_queries=0 snapshots_equal=true")
    print("verified", flush=True)


def main():
    if not __debug__ or not sys.flags.isolated:
        raise SystemExit(2)
    if sys.argv[1:] == ["--self-test"]:
        return self_test()
    if os.getenv("AISC_TEST_OFFLINE_GUEST") != "b3-proxy-001":
        raise SystemExit(2)
    root = Path.cwd()
    if not root.name.startswith("p16-") or root.parent != Path(os.environ["AISC_TEST_ROOT"]):
        raise SystemExit(2)
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    os.environ.update(AISC_DATA_ROOT=str(root / "data"), APPDATA=str(root / "cfg"),
                      XDG_CONFIG_HOME=str(root / "cfg"))
    if sys.argv[1] == "cli":
        from aisc.cli.main import main as cli
        del sys.argv[1]
        return cli()
    assert sys.argv[1] == "observe"
    rid = sys.argv[2]
    try:
        observe(root, rid)
    finally:
        from host_matrix import docker
        # On failure, a plain CLI cannot issue a private revocation. Only
        # clean this fixture when both its recorded identity and label match.
        remaining = docker("ps", "--no-trunc", "-aq", "--filter", "label=io.aisc.runtime-id=" + rid)
        if remaining:
            from host_matrix import Workspace
            assert len(remaining) == 64
            Workspace(rid, remaining, root / "workspace", "host_proxy").check()
            docker("rm", "-f", remaining)
            assert not docker("ps", "-aq", "--filter", "label=io.aisc.runtime-id=" + rid)


if __name__ == "__main__":
    main()
