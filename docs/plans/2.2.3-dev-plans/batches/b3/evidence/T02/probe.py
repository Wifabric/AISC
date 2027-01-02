"""仅在一次性 network=none 容器内复验代理 P01。old 使用镜像原核。"""
import hashlib
import http.client
import http.server
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time

sys.path.insert(0, "/qa/accept")
from verify_image import inspect_mihomo

if not Path("/.dockerenv").exists() or os.listdir("/sys/class/net") != ["lo"]:
    raise SystemExit("仅允许在断网 Docker 容器运行")
pins = Path("/qa/config/versions.env").read_text()
arch = sys.argv[1]
if arch == "old":
    arch = subprocess.check_output(["dpkg", "--print-architecture"], text=True).strip()
else:
    assert arch in ("amd64", "arm64")
    pins = pins.replace("MIHOMO_VERSION=v1.19.33", "MIHOMO_VERSION=v1.19.36")
    env = dict(re.findall(r"^(MIHOMO_VERSION|GEODATA_VERSION|GEODATA_COMMIT)=(\S+)$", pins, re.M))
    root = Path("/qa/container")
    shutil.copytree(root / "downloads", "/tmp/dl")
    shutil.copy(root / "mihomo-linux.sha256", "/tmp")
    dockerfile = (root / "Dockerfile").read_text().replace("\\\n", " ")
    # 在 amd64 用户空间模拟 arm64 的 dpkg 选择。实际校验摘要和运行目标架构文件。
    for marker in ("/usr/local/bin/mihomo -v", "mkdir -p /opt/aisc/mihomo"):
        block, = [s[4:] for s in dockerfile.splitlines() if s.startswith("RUN ") and marker in s]
        if arch == "arm64":
            block = "dpkg() { echo arm64; }; " + block
        subprocess.run(["sh", "-c", block], env={**os.environ, **env}, check=True, capture_output=True)

version, hashes = inspect_mihomo(pins, arch)
print(json.dumps({"version": version, "arch": arch, "sha256": hashes}), flush=True)
data = Path("/tmp/t02")
shutil.copytree("/opt/aisc/mihomo", data)
source = data / "source.yaml"
config = data / "config.yaml"
source.write_text("mode: rule\ngeo-auto-update: false\ndns:\n  enable: false\nrules:\n"
                  "  - GEOSITE,cn,DIRECT\n  - GEOIP,CN,DIRECT\n  - MATCH,DIRECT\n")
subprocess.run(["node", "/usr/local/bin/mihomo-build-config.js", source, config], check=True)
cmd = ["mihomo", "-d", data, "-f", config]
subprocess.run(cmd + ["-t"], check=True, timeout=30)
# 不提供 NET_ADMIN 或 TUN 设备。运行态只关掉 TUN，实际验证容器 mixed-port。
text = config.read_text()
assert "tun:\n  enable: true" in text
config.write_text(text.replace("tun:\n  enable: true", "tun:\n  enable: false"))
print("config_sha256", hashlib.sha256(config.read_bytes()).hexdigest(), flush=True)


class Receiver(http.server.BaseHTTPRequestHandler):
    count = 0
    health_count = 0

    def do_HEAD(self):
        Receiver.health_count += 1
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        Receiver.count += 1
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        pass


with http.server.HTTPServer(("127.0.0.1", 0), Receiver) as receiver:
    threading.Thread(target=receiver.serve_forever, daemon=True).start()
    with subprocess.Popen(cmd, stdout=subprocess.DEVNULL) as core:
        try:
            url = f"http://127.0.0.1:{receiver.server_port}/"
            # 先直连验证合成接收方，再经代理独立探活。业务 GET 只发送一次。
            check = http.client.HTTPConnection("127.0.0.1", receiver.server_port, timeout=2)
            check.request("HEAD", "/ready")
            assert check.getresponse().status == 204 and Receiver.health_count == 1
            check.close()
            failures = 0
            for _ in range(200):
                assert core.poll() is None
                check = http.client.HTTPConnection("127.0.0.1", 7890, timeout=2)
                try:
                    check.request("HEAD", url + "ready")
                    status = check.getresponse().status
                    if status == 204 and Receiver.health_count > 1:
                        break
                    print("health status", status)
                    failures += 1
                except ConnectionRefusedError:
                    pass
                finally:
                    check.close()
                time.sleep(.1)
            else:
                raise RuntimeError("代理未就绪")
            conn = http.client.HTTPConnection("127.0.0.1", 7890, timeout=5)
            conn.request("GET", url)
            status = conn.getresponse().status
            print("mixed-port", status, "receives", Receiver.count, "health failures", failures)
            assert status == 204 and Receiver.count == 1
            conn.close()
        finally:
            core.terminate()
            core.wait(timeout=10)
            receiver.shutdown()
