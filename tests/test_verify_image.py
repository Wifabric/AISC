"""Run the image acceptance entry point against a disposable filesystem and command outputs."""
import gzip
import hashlib
from pathlib import Path
import subprocess

import pytest

HERE = Path(__file__).resolve().parents[1] / "scripts/acceptance"


@pytest.fixture
def image(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(HERE))
    import verify_image

    pins = {"CODEX": "1.1.1", "CLAUDE_CODE": "2.2.2", "CC_SWITCH": "3.3.3",
            "YAZI": "4.4.4", "MIHOMO": "5.5.5"}
    commands = {"codex-real": "1.1.1", "claude": "2.2.2", "cc-switch": "3.3.3",
                "yazi": "4.4.4", "mihomo": "Mihomo Meta v5.5.5 linux amd64 with go1.26.12",
                "dpkg": "amd64", "dpkg-query": "installed\t5.9-4+b7\n",
                "zsh": "5.9 1 1\n"}
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(verify_image, "Path", lambda p: Path(str(p).lstrip("/")))
    for source, target in verify_image.FILES.items():
        for path in (Path("qa/container") / source, Path("usr/local") / target):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"matching files")
    Path("qa/config").mkdir()
    Path("qa/config/versions.env").write_text("".join(f"{k}_VERSION={v}\n" for k, v in pins.items()))

    with Path("qa/config/versions.env").open("a") as f:
        f.write("GEODATA_VERSION=20261030\n")
    downloads = Path("qa/container/downloads")
    downloads.mkdir()
    core = Path("usr/local/bin/mihomo")
    core.write_bytes(b"known image core")
    archive = downloads / "mihomo-linux-amd64-v5.5.5.gz"
    archive.write_bytes(gzip.compress(core.read_bytes()))
    Path("qa/container/mihomo-linux.sha256").write_text(
        f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n")
    geo = Path("opt/aisc/mihomo")
    geo.mkdir(parents=True)
    with (downloads / "geodata-20261030.sha256").open("w") as f:
        for name in ("country.mmdb", "geoip.metadb", "geosite.dat"):
            (geo / name).write_bytes(name.encode())
            (downloads / name).write_bytes(name.encode())
            f.write(f"{hashlib.sha256(name.encode()).hexdigest()}  {name}\n")

    def check_output(cmd, **kwargs):
        if cmd[0] == "dpkg-query":
            assert cmd[-1] == "zsh"
            assert "${db:Status-Status}" in cmd[2] and "${Version}" in cmd[2]
        if cmd[0] == "zsh":
            assert kwargs["env"]["ZDOTDIR"] == "/usr/local/share/aisc/zsh"
            assert "-ic" in cmd
            assert "_zsh_autosuggest_start" in cmd[-1] and "_zsh_highlight" in cmd[-1]
        return commands[Path(cmd[0]).name]

    monkeypatch.setattr(subprocess, "check_output", check_output)
    monkeypatch.setattr("shutil.which", lambda name: "/bin/zsh")
    return verify_image.inspect_image, commands


def test_image_records_debian_and_interactive_zsh_versions(image):
    inspect, _ = image
    result = inspect()
    assert "aisc-zshrc" in result["sha256"]
    assert result["versions"]["ZSH"] == "5.9"
    assert result["versions"]["ZSH_DEBIAN"] == "5.9-4+b7"
    assert result["versions"]["CC_SWITCH"] == "3.3.3"


@pytest.mark.parametrize("command,output", [
    ("dpkg-query", "config-files\t5.9-4+b7"),
    ("dpkg-query", "installed\t"),
    ("zsh", "5.9.2 1 1"),
    ("zsh", "5.9 0 1"),
    ("zsh", "5.9 1 0"),
    ("cc-switch", "3.3.4"),
])
def test_image_rejects_missing_packages_plugins_or_version_drift(image, command, output):
    inspect, commands = image
    commands[command] = output
    with pytest.raises(ValueError, match="zsh|CC_SWITCH"):
        inspect()


def test_image_rejects_source_build_shadowing_debian_zsh(image, monkeypatch):
    inspect, _ = image
    monkeypatch.setattr("shutil.which", lambda name: "/usr/local/bin/zsh")
    with pytest.raises(ValueError, match="zsh"):
        inspect()


@pytest.mark.parametrize("file", [
    "usr/local/bin/mihomo", "opt/aisc/mihomo/geosite.dat",
    "qa/container/downloads/mihomo-linux-amd64-v5.5.5.gz",
])
def test_image_rejects_mihomo_resource_drift_even_with_matching_version(image, file):
    inspect, _ = image
    Path(file).write_bytes(b"wrong content")
    with pytest.raises(ValueError, match="mihomo|geosite"):
        inspect()


def test_image_reads_mihomo_digest_and_rejects_cross_arch_output(image):
    inspect, commands = image
    result = inspect()
    assert result["sha256"]["mihomo"] == hashlib.sha256(b"known image core").hexdigest()
    assert result["sha256"]["country.mmdb"] == hashlib.sha256(b"country.mmdb").hexdigest()
    assert result["mihomo_arch"] == "amd64"
    commands["mihomo"] = "Mihomo Meta v5.5.5 linux arm64 with go1.26.12"
    with pytest.raises(ValueError, match="mihomo"):
        inspect()
