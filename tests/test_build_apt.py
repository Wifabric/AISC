"""Exercise the Dockerfile's apt commands with isolated files and no network."""
from pathlib import Path
import re
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
MIRROR = "mirrors.tuna.tsinghua.edu.cn"
OFFICIAL = "deb.debian.org"
HELPER = "/usr/local/bin/lib/build-apt.sh"
STAGES = ("docker.io", "python3-pip", "zsh-autosuggestions", "libncurses-dev")

# Report success only for packages fetched with indexes from the current host.
APT = r"""
set -eu
source=official
if grep -Fq tuna sources.list.d/debian.sources sources.list 2>/dev/null; then source=mirror; fi
echo "$source $*" >> calls
case " $* " in
    *' update '*)
        case " $* " in *' APT::Update::Error-Mode=any '*) ;; *) exit 90 ;; esac
        if [ "$failure" = signature ]; then echo 'BADSIG' >&2; exit 100; fi
        if [ "$failure" = dns ]; then echo 'Could not resolve' >&2; exit 100; fi
        if [ "$source" = official ] && [ -f lists/mirror ]; then exit 91; fi
        if [ "$source:$failure" = mirror:index ]; then echo '403 Forbidden' >&2; exit 100; fi
        touch "lists/$source" ;;
    *' install '*|*' download '*)
        test -f "lists/$source"
        if [ "$source:$failure" = mirror:package ]; then
            if [ "$1" = download ]; then touch zsh-autosuggestions_partial.deb; fi
            echo '403 Forbidden' >&2
            exit 100
        fi
        if [ "$failure" = transient ] && [ ! -f retry ]; then touch retry; exit 100; fi
        test ! -f zsh-autosuggestions_partial.deb
        echo "$source" >> installed ;;
    *) exit 92 ;;
esac
"""


def run_apt(tmp_path, stages, failure, host=MIRROR, legacy=False):
    dockerfile = (ROOT / "container/Dockerfile").read_text(encoding="utf-8")
    assert f"COPY container/lib/build-apt.sh {HELPER}" in dockerfile
    commands = re.sub(r"\\\n\s*", " ", dockerfile).split(";")
    script = ['set -eu', 'export PATH="$PWD:$PATH"', f'export failure={failure}']
    (tmp_path / "lists").mkdir()
    sources = tmp_path / ("sources.list" if legacy else "sources.list.d/debian.sources")
    sources.parent.mkdir(exist_ok=True)
    template = ("deb [signed-by=/keys/debian.gpg] http://HOST/debian bookworm main\n"
                "deb [signed-by=/keys/debian.gpg] http://HOST/debian-security bookworm-security main\n"
                if legacy else
                "URIs: http://HOST/debian\nSigned-By: /keys/debian.gpg\n\n"
                "URIs: http://HOST/debian-security\nSigned-By: /keys/debian.gpg\n")
    sources.write_text(template.replace("HOST", host))
    for stage in stages:
        command = next(c.strip() for c in commands if c.strip().startswith(f"sh {HELPER} ") and stage in c)
        if " download " in command:  # The plugin step follows a successful main install.
            script.append("touch lists/mirror")
        script.append(command.replace(HELPER, "./build-apt.sh"))
    helper = (ROOT / "container/lib/build-apt.sh").read_text(encoding="utf-8")
    assert not re.search("allow-unauthenticated|allow-insecure|trusted=yes", helper, re.I)
    for name, body in {
        "apt-get": "#!/bin/sh\n" + APT, "sleep": "#!/bin/sh\n:",
        "run.sh": "\n".join(script),
        "build-apt.sh": helper.replace("/etc/apt/", "./").replace("/var/lib/apt/lists/", "./lists/"),
    }.items():
        path = tmp_path / name
        path.write_text(body, encoding="utf-8", newline="\n")
        path.chmod(0o755)
    result = subprocess.run(["bash", "run.sh"], cwd=tmp_path, capture_output=True, timeout=30)
    log = result.stderr.decode()
    calls = (tmp_path / "calls").read_text().splitlines()
    active = OFFICIAL if any(c.startswith("official") for c in calls) else host
    assert sources.read_text() == template.replace("HOST", active)
    if failure in ("dns", "signature"):
        assert result.returncode != 0 and not (tmp_path / "installed").exists()
    else:
        assert result.returncode == 0, log
        assert (tmp_path / "installed").read_text().splitlines() == [
            "official" if active == OFFICIAL else "mirror"
        ] * len(stages)
    return calls, log


@pytest.mark.parametrize("stage", STAGES)
def test_package_403_retries_then_refreshes_official_indexes(tmp_path, stage):
    calls, log = run_apt(tmp_path, [stage], "package")
    assert sum(stage in c and c.startswith("mirror") for c in calls) == 3
    assert calls[-2].startswith("official ") and calls[-2].endswith(" update")
    assert "403 Forbidden" in log and MIRROR in log and OFFICIAL in log


def test_index_403_stays_on_official_in_later_layers(tmp_path):
    calls, _ = run_apt(tmp_path, ["python3-pip", "libncurses-dev"], "index", legacy=True)
    assert sum(c.startswith("mirror") for c in calls) == 3
    assert all(c.startswith("official") for c in calls[3:])


@pytest.mark.parametrize("failure,attempts", [("none", 1), ("transient", 2)])
def test_healthy_or_transient_mirror(tmp_path, failure, attempts):
    calls, _ = run_apt(tmp_path, ["python3-pip"], failure)
    assert all(c.startswith("mirror") for c in calls)
    assert sum("python3-pip" in c for c in calls) == attempts


@pytest.mark.parametrize("host,count", [(MIRROR, 6), (OFFICIAL, 3)])
@pytest.mark.parametrize("failure,reason", [("signature", "BADSIG"), ("dns", "Could not resolve")])
def test_unverified_or_unreachable_indexes_block_install(tmp_path, host, count, failure, reason):
    calls, log = run_apt(tmp_path, ["python3-pip"], failure, host)
    assert len(calls) == count and all(c.endswith(" update") for c in calls)
    assert reason in log
