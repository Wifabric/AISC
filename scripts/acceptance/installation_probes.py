"""Probe a verified installed baseline using the original candidate, without confirming removal."""
import subprocess


def check_refusal(setup, version, installed, snapshot, run, cancel, *, alternate=None):
    before = snapshot()
    # NSIS consumes the raw remainder of the command line after /D= (including spaces).
    tail = f" /D={alternate}" if alternate else ""
    command = subprocess.list2cmdline([str(setup)])
    for flag in ("/S", "/P", "/UPDATE"):
        if run(f"{command} {flag}{tail}") != 49 or snapshot() != before:
            raise RuntimeError("installed baseline was not protected")
    cancel(command + tail, version, installed)
    if snapshot() != before:
        raise RuntimeError("cancelling removal changed state")
