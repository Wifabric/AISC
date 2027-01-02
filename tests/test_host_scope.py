"""P03. Exercise real loopback deliveries without a guest or a Docker daemon."""
import socket

import pytest

from tests.integration.docker.host_scope import Outlet, self_test


def test_host_and_workspace_receivers_reject_missing_duplicate_or_misrouted_requests():
    self_test()


def test_socks_delivery_is_counted_only_at_the_selected_receiver():
    with Outlet(socks=False) as origin, Outlet(socks=True, origin=origin.port) as selected:
        with socket.create_connection(("127.0.0.1", selected.port), timeout=3) as sock:
            with sock.makefile("rb") as stream:
                sock.sendall(b"\x05\x01\x00")
                assert stream.read(2) == b"\x05\x00"
                sock.sendall(b"\x05\x01\x00\x01\x7f\x00\x00\x01" + origin.port.to_bytes(2, "big"))
                assert stream.read(10)[:2] == b"\x05\x00"
                sock.sendall(b"GET /setup HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
                assert stream.read().endswith(b"\r\n\r\npackage")
        selected.verify(["/setup"])
        origin.verify([])
    with pytest.raises(AssertionError):
        origin.verify([])  # a stopped observer cannot establish zero
