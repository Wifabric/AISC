"""D-207. Count observations, including negative cases, without a guest."""
import pytest

from tests.integration.docker.host_matrix import verify


def test_each_receiver_must_see_its_calibration_then_only_its_own_request():
    assert verify([[b"calA", b"reqA"], [b"calB", b"reqB"], [b"calC", b"reqC"]]) == (
        (1, 0, 0), (0, 1, 0), (0, 0, 1),
    )


@pytest.mark.parametrize("first", [
    None, [], [b"reqA"], [b"calA"], [b"calA", b"reqB"], [b"calA", b"reqA", b"reqC"],
    [b"calA", b"reqA", b"reqA"], [b"calA", b"calA", b"reqA"], [b"reqA", b"calA"],
], ids=["no-log", "empty", "uncalibrated", "lost", "wrong", "extra-cross", "duplicate", "double-control", "late-control"])
def test_missing_or_invalid_observations_are_never_success(first):
    with pytest.raises(AssertionError):
        verify([first, [b"calB", b"reqB"], [b"calC", b"reqC"]])


def test_missing_receiver_is_not_zero():
    with pytest.raises(AssertionError):
        verify([[b"calA", b"reqA"], [b"calB", b"reqB"]])


def test_loopback_receivers_count_real_payloads_by_listener():
    import socket
    from tests.integration.docker.host_matrix import Receiver

    with Receiver(socks=False) as direct, Receiver(socks=True) as proxy:
        for dst in [direct, proxy]:
            with socket.create_connection(("127.0.0.1", dst.port), timeout=3) as conn:
                stream = conn.makefile("rb")
                if dst is proxy:
                    conn.sendall(bytes([5, 1, 0]))
                    assert stream.read(2) == bytes([5, 0])
                    conn.sendall(bytes([5, 1, 0, 1, 192, 0, 2, 2, 31, 144]))
                    assert stream.read(10)[:2] == bytes([5, 0])
                conn.sendall(b"reqA")
                assert stream.read(4) == b"pass"
                stream.close()
    assert direct.marks == [b"reqA"]
    assert proxy.marks == [b"reqA"]  # a wrong delivery is still counted


@pytest.mark.parametrize("events,expected", [
    (["exec_create: /usr/bin/python3 -I -c ...", "exec_die"], 0),
    (["exec_create: /usr/bin/python3 -I -c ...", "exec_create: aisc-proxy-nodes list ",
      "exec_start: aisc-proxy-nodes list "], 1),
])
def test_observer_counts_executed_control_commands_once(events, expected):
    from tests.integration.docker.host_matrix import queries

    assert queries(events) == expected
    with pytest.raises(AssertionError):
        queries([])
