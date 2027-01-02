"""Run the opt-in Rust SSH probe against an isolated protocol-4 CLI.

Requires OpenSSH, a development aisc launcher on PATH and Paramiko in the
test environment. Only the checkout's version request can cross this fixture.
"""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading

import paramiko


class VersionServer(paramiko.ServerInterface):
    def __init__(self):
        self.ready = threading.Event()

    def check_auth_none(self, username):
        return paramiko.AUTH_SUCCESSFUL if username == "aisc-test" else paramiko.AUTH_FAILED

    def check_channel_request(self, kind, chanid):
        if kind == "session" and chanid == 0:
            return paramiko.OPEN_SUCCEEDED
        return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_exec_request(self, channel, command):
        if command != b"aisc serve --stdio":
            return False
        self.ready.set()
        return True


def serve(listener, key, env):
    # The CLI still implements serve and version. Remove exactly one advertised
    # capability in this child so an equal local version cannot mask the gap.
    code = ("from aisc.domain.models import WORKBENCH_CAPABILITIES as caps;"
            "del caps['session'];from aisc.cli.main import main;main()")
    conn, _ = listener.accept()
    with paramiko.Transport(conn) as transport:
        transport.add_server_key(key)
        server = VersionServer()
        transport.start_server(server=server)
        channel = transport.accept(10)
        if not channel or not server.ready.wait(10):
            raise RuntimeError("SSH command not received")
        channel.settimeout(30)
        with subprocess.Popen([sys.executable, "-c", code, "serve", "--stdio"],
                              env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as peer:
            try:
                channel.sendall(peer.stdout.readline())
                with channel.makefile("rb") as stream:
                    line = stream.readline(4096)
                    frame = json.loads(line)
                    if frame["op"] != "cli" or frame["args"]["argv"] != ["version", "--format", "json"]:
                        raise RuntimeError("unexpected request")
                    peer.stdin.write(line)
                    peer.stdin.flush()
                    channel.sendall(peer.stdout.readline())
                    if stream.readline(4096):
                        raise RuntimeError("blocked operation reached peer")
            finally:
                peer.terminate()


def main():
    repo = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        key = paramiko.RSAKey.generate(2048)
        (Path(tmp) / "known_hosts").write_text(f"[127.0.0.1]:{port} {key.get_name()} {key.get_base64()}\n")
        (Path(tmp) / "config").touch()
        env = dict(os.environ, HOME=tmp, APPDATA=tmp, LOCALAPPDATA=tmp, AISC_TEST_SSH=tmp,
                   AISC_TEST_PORT=str(port), AISC_TEST_CLI=shutil.which("aisc"),
                   AISC_ROOT=str(repo), AISC_DATA_ROOT=str(Path(tmp) / "local"),
                   PYTHONPATH=str(repo / "src"))
        remote = dict(env, AISC_DATA_ROOT=str(Path(tmp) / "remote"))
        done = threading.Event()

        def run_peer():
            serve(listener, key, remote)
            done.set()

        thread = threading.Thread(target=run_peer, daemon=True)
        thread.start()
        subprocess.run(["cargo", "test", "--lib", "ssh_peer_uses_remote_capabilities", "--", "--ignored"],
                       cwd=repo / "workbench/src-tauri", env=env, check=True)
        if not done.wait(10):
            raise RuntimeError("SSH fixture failed to finish")


if __name__ == "__main__":
    main()
