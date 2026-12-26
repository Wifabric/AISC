"""Independent CLI interactive sessions must keep the Docker exec status."""

import os
import sys
from unittest.mock import Mock

import docker
import pytest

from aisc.adapters.docker_ import RealDockerExecutor


class PipeEnd(Exception):
    """pywintypes.error from Docker SDK NpipeSocket.recv on Windows."""

    winerror = 109
    funcname = "ReadFile"


@pytest.fixture
def api(monkeypatch):
    client = Mock()
    client.api.exec_create.return_value = {"Id": "exec"}
    monkeypatch.setattr(docker, "from_env", lambda: client)
    monkeypatch.delenv("AISC_RESIZE_FILE", raising=False)
    with open(os.devnull, "rb") as stdin:
        monkeypatch.setattr(sys, "stdin", stdin)
        yield client.api


@pytest.mark.parametrize("code", [0, 7, 130])
def test_pipe_end_preserves_confirmed_status_and_output(api, capfdbinary, code):
    output = "中文\n末行".encode()
    api.exec_start.return_value.recv.side_effect = [output, PipeEnd()]
    api.exec_inspect.return_value = {"Running": False, "ExitCode": code}

    result = RealDockerExecutor().open_interactive("workspace", ["bash"])

    assert result.exit_code == code
    assert result.stderr == ""
    assert capfdbinary.readouterr().out == output


@pytest.mark.parametrize("invalid", [
    {},
    {"Running": False},
    {"Running": None, "ExitCode": 0},
    {"Running": False, "ExitCode": None},
])
def test_pipe_end_without_confirmed_exit_fails(api, invalid):
    api.exec_start.return_value.recv.side_effect = PipeEnd()
    api.exec_inspect.return_value = invalid

    result = RealDockerExecutor().open_interactive("workspace", ["bash"])

    assert result.exit_code == -1
    assert result.stderr


def test_pipe_break_does_not_wait_for_unrelated_late_exit(api):
    api.exec_start.return_value.recv.side_effect = PipeEnd()
    api.exec_inspect.side_effect = [
        *[{"Running": True, "ExitCode": 0}] * 9,
        {"Running": False, "ExitCode": 0},
    ]

    result = RealDockerExecutor().open_interactive("workspace", ["bash"])

    assert result.exit_code == -1
    assert "109" in result.stderr


def test_pipe_end_can_precede_exit_status(api):
    api.exec_start.return_value.recv.side_effect = PipeEnd()
    api.exec_inspect.side_effect = [
        {"Running": True, "ExitCode": 0},
        {"Running": False, "ExitCode": 7},
    ]

    result = RealDockerExecutor().open_interactive("workspace", ["bash"])

    assert result.exit_code == 7


def test_unexpected_read_failure_is_not_an_exit(api):
    api.exec_start.return_value.recv.side_effect = OSError("connection reset")
    api.exec_inspect.return_value = {"Running": False, "ExitCode": 0}

    result = RealDockerExecutor().open_interactive("workspace", ["bash"])

    assert result.exit_code == -1
    assert "connection reset" in result.stderr


def test_input_failure_does_not_disappear_with_pipe_end(api, monkeypatch, tmp_path):
    data = tmp_path / "input.txt"
    data.write_bytes(b"hello")
    api.exec_start.return_value.recv.side_effect = PipeEnd()
    api.exec_start.return_value.sendall.side_effect = BrokenPipeError("write failed")
    api.exec_inspect.return_value = {"Running": False, "ExitCode": 0}
    with data.open("rb") as stdin:
        monkeypatch.setattr(sys, "stdin", stdin)
        result = RealDockerExecutor().open_interactive("workspace", ["bash"])

    assert result.exit_code == -1
    assert "write failed" in result.stderr


def test_inspect_pipe_failure_is_not_eof(api):
    api.exec_start.return_value.recv.side_effect = PipeEnd()
    api.exec_inspect.side_effect = PipeEnd("engine unavailable")

    result = RealDockerExecutor().open_interactive("workspace", ["bash"])

    assert result.exit_code == -1
    assert "engine unavailable" in result.stderr


def test_plain_socket_eof_still_preserves_exit(api):
    api.exec_start.return_value.recv.return_value = b""
    api.exec_inspect.return_value = {"Running": False, "ExitCode": 7}

    result = RealDockerExecutor().open_interactive("workspace", ["bash"])

    assert result.exit_code == 7
