"""T13. Private offline driver for normal disable, exit and startup."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from host_recovery import fixture_root, read, report, run
from aisc.application.runtime import discover_host_runtimes, reauthorize_host_runtime


def lifecycle(engine, registry, authority, audit, business, ping, original, identities, keys):
    for turn, marker in enumerate(("test", "next", "boot")):
        if turn:
            assert read() == "discover"
            candidates = discover_host_runtimes(engine, mount_docker_sock=False)
            assert candidates == [identities[0]]
            print(json.dumps(candidates[0]), flush=True)
            assert read() == "renew"
            assert reauthorize_host_runtime(
                candidates[0], engine, registry, authority, mount_docker_sock=False,
            )
            assert len(keys) == turn + 1
            print("renewed", flush=True)
            report("same_container=true key_rotated=true")
        assert read() == "fresh"
        audit()
        assert ping() == original
        business(marker)
        print("fresh", flush=True)
        if turn < 2:
            op, port = read().split()
            assert op == "blocked" and port.isdigit()
            business("lost", port)
            assert ping() == original
            report("blocked_request=true direct_refused=true terminal_live=true")
            print("blocked", flush=True)
    assert read() == "stop"


if __name__ == "__main__":
    if os.getenv("AISC_TEST_OFFLINE_GUEST") != "b3-proxy-001" or not sys.flags.isolated:
        raise SystemExit(2)
    with fixture_root("t13-") as root:
        run(root, None, lifecycle=lifecycle)
