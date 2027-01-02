"""Synthetic installer and snapshot boundary. Never start Windows installers here."""
from pathlib import Path
import runpy

import pytest


def probe():
    return runpy.run_path(str(Path("scripts/acceptance/installation_probes.py")))["check_refusal"]


def test_alternate_directory_is_the_final_unquoted_argument():
    calls = []
    probe()(r"C:\work dir\setup.exe", "2.2.3", r"C:\original dir", lambda: (),
            lambda cmd: calls.append(cmd) or 49,
            lambda *args: calls.append(args), alternate=r"C:\other dir")
    assert calls == [
        r'"C:\work dir\setup.exe" /S /D=C:\other dir',
        r'"C:\work dir\setup.exe" /P /D=C:\other dir',
        r'"C:\work dir\setup.exe" /UPDATE /D=C:\other dir',
        (r'"C:\work dir\setup.exe" /D=C:\other dir', "2.2.3", r"C:\original dir"),
    ]


@pytest.mark.parametrize("result,mutation", [(0, None), (49, "silent"), (49, "cancel")])
def test_no_downgrade_if_refusal_or_cancellation_changes_state(result, mutation):
    state = []
    with pytest.raises(RuntimeError):
        probe()("setup.exe", "2.3.0", "original", lambda: tuple(state),
                lambda cmd: (state.append(cmd) if mutation == "silent" else None) or result,
                lambda *args: state.append(args) if mutation == "cancel" else None)
