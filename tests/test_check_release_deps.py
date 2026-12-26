"""Exercise the release gate with isolated downloads and no network."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("cc_latest,expected", [("v1.0.0", 0), ("v1.0.1", 1)])
def test_release_checks_cc_switch_but_never_queries_zsh(tmp_path, cc_latest, expected):
    for directory in ("scripts", "config", "vendor", "container/downloads"):
        (tmp_path / directory).mkdir(parents=True)
    script = Path("scripts/check-release-deps.sh")
    pins = "CC_SWITCH_VERSION=v1.0.0\nCODEX_VERSION=2.0.0\nCLAUDE_CODE_VERSION=3.0.0\n"
    pins += "MIHOMO_VERSION=v4.0.0\nGEODATA_VERSION=1\nGEODATA_COMMIT=abc\nYAZI_VERSION=5.0.0\n"
    (tmp_path / "config/versions.env").write_text(pins, newline="\n")
    dockerfile = "".join(f"ARG {pin}\n" for pin in pins.splitlines())
    dockerfile += 'RUN apt-get install -y docker.io zsh; docker --version; codex --version | grep -F "${CODEX_VERSION}"\n'
    (tmp_path / "container/Dockerfile").write_text(dockerfile, newline="\n")
    downloads = ["cc-switch-cli-v1.0.0-linux-x64-musl.tar.gz", "codex-2.0.0.tgz", "claude-code-3.0.0.tgz"]
    for name in downloads:
        (tmp_path / "container/downloads" / name).touch()
    (tmp_path / "vendor/checksums.txt").write_text("".join(f"hash  container/downloads/{n}\n" for n in downloads))
    mock = r"""
unset AISC_GH_API_TOKEN
GH_MIRRORS=https://example.invalid/
python3() { "$AISC_TEST_PYTHON" "$@"; }
curl() {
    echo "$*" >> requests
    case "$*" in
        *cc-switch-cli/releases/latest) echo '{"tag_name":"MOCK_CC_LATEST"}' ;;
        *@openai/codex/latest) echo '{"version":"2.0.0"}' ;;
        *@anthropic-ai/claude-code/latest) echo '{"version":"3.0.0"}' ;;
        */Hello-World/master/README) echo 200 ;;
        *) return 1 ;;
    esac
}
""".replace("MOCK_CC_LATEST", cc_latest)
    (tmp_path / script).write_bytes(mock.encode() + (ROOT / script).read_bytes())
    # Honor PATH on Windows too, where "bash" alone can resolve to the WSL launcher.
    result = subprocess.run([shutil.which("bash"), script.as_posix()], cwd=tmp_path,
                            env={**os.environ, "AISC_TEST_PYTHON": sys.executable},
                            capture_output=True, timeout=30)
    assert result.returncode == expected, (result.stdout + result.stderr).decode()
    assert "zsh" not in (tmp_path / "requests").read_text()
    assert b"zsh" not in result.stdout
    assert b"cc-switch" in result.stdout and cc_latest.encode() in result.stdout
