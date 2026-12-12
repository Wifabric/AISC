"""Run against /qa/container from the installed bundle in an offline container."""
import json
import os
import time
from pathlib import Path

import pytest
from test_model_routes import failover_proxy, routes, shim  # noqa: F401


@pytest.fixture(params=["routing", "aggregate"])
def proxy(request, failover_proxy):
    assert (shim.CONNECT_TIMEOUT, shim.FIRST_RESPONSE_TIMEOUT, shim.IDLE_TIMEOUT) == (10, 120, 600)
    routes.control("codex", {"action": "mode", "mode": request.param})
    return failover_proxy


def receive(proxy, session=""):
    client = proxy.request(session)
    try:
        client.sock.settimeout(665)
        response = client.getresponse()
        return response.status, response.read()
    finally:
        client.close()


def test_idle(proxy):
    delta = b'data: {"type":"response.output_text.delta","delta":"text"}\n\n'
    done = b'data: {"type":"response.completed"}\n\n'

    def stream(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.end_headers()
        handler.wfile.write(delta)
        time.sleep(delay)
        handler.wfile.write(done)

    proxy.replies["A"] = stream
    delay = .35
    assert receive(proxy) == (200, delta + done)
    delay = 605
    start = time.monotonic()
    status, data = receive(proxy, "idle")
    elapsed = time.monotonic() - start
    assert 599 <= elapsed < 605
    assert status == 200 and data.startswith(delta) and b"timed out" in data and done not in data
    status, data = receive(proxy, "idle")
    assert status == 400 and b"timed out" in data
    assert proxy.seen == [("A", "m"), ("A", "m")]
    print("EVIDENCE=" + json.dumps({"elapsed": round(elapsed, 3), "received": proxy.seen}))


def test_first_response(proxy):
    def heartbeat(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.end_headers()
        try:
            for _ in range(255):
                handler.wfile.write(b': alive\n\ndata: {"type":"ping"}\n\n')
                time.sleep(.5)
        except OSError:
            pass

    proxy.replies["A"] = heartbeat
    start = time.monotonic()
    assert receive(proxy) == (200, b"B")
    elapsed = time.monotonic() - start
    assert 119 <= elapsed < 127
    assert proxy.seen == [("A", "m"), ("B", "m")]
    print("EVIDENCE=" + json.dumps({"elapsed": round(elapsed, 3), "received": proxy.seen}))


def test_connect(proxy, tmp_path, monkeypatch):
    # Only A needs the production worker. Its synthetic cc-switch accepts
    # immediately but delays the outgoing socket and the upstream headers.
    local = shim.model_route_worker.endpoint
    monkeypatch.setattr(shim.model_route_worker, "endpoint",
                        lambda agent, row: (proxy.worker if row["id"] == "A" else local)(agent, row))
    proxy.rows["A"][0].update(base_url="http://127.0.0.1", api_key="test", api_format="openai",
                              transport_meta={})
    source = Path("/qa/tests/fixtures/cc-switch/fake-cc-switch").read_text()
    fake = tmp_path / "cc-switch"
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    for delay, expected in ((.05, "A"), (12, "B")):
        marker = tmp_path / expected
        fake.write_text(source.replace("        while True:\n            time.sleep(1)", f"""
        client, _ = srv.accept()
        request = client.recv(8192)
        while not request.endswith(b'}}'):
            chunk = client.recv(8192)
            if not chunk:
                return 1
            request += chunk
        open({str(marker)!r}, 'w').close()
        time.sleep({delay})
        upstream = socket.create_connection(('127.0.0.1', {proxy.ports["A"]}))
        time.sleep(10.5)
        upstream.sendall(request)
        while chunk := upstream.recv(8192):
            client.sendall(chunk)
        client.close()
"""))
        fake.chmod(0o755)
        start = time.monotonic()
        assert receive(proxy) == (200, expected.encode())
        elapsed = time.monotonic() - start
        assert 9 <= elapsed < 14
        assert marker.exists() and proxy.seen == [(expected, "m")]
        proxy.seen.clear()
    print("EVIDENCE=" + json.dumps({"elapsed": round(elapsed, 3), "received": expected}))
