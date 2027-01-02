"""Compare the local image with files in the read-only installed bundle."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

FILES = {
    "codex-wrapper": "bin/codex",
    "claude-wrapper": "bin/claude",
    "entrypoint.sh": "bin/entrypoint.sh",
    "aisc-cc-provider": "bin/aisc-cc-provider",
    "aisc-zshrc": "share/aisc/zsh/.zshrc",
    "lib/default_mcp.py": "bin/lib/default_mcp.py",
    "lib/model_routes.py": "bin/lib/model_routes.py",
    "lib/cc_switch_preset_providers.py": "bin/lib/cc_switch_preset_providers.py",
}
TOOLS = {
    "CODEX": ["codex-real", "--version"],
    "CLAUDE_CODE": ["claude", "--version"],
    "CC_SWITCH": ["cc-switch", "--version"],
    "YAZI": ["yazi", "--version"],
}


def inspect_zsh():
    package = subprocess.check_output(
        ["dpkg-query", "-W", "-f=${db:Status-Status}\t${Version}", "zsh"], text=True, timeout=15,
    )
    # A Debian revision (e.g. 5.9-4+b7) is absent from the shell's own version.
    match = re.fullmatch(r"installed\t((?:\d+:)?(\d+(?:\.\d+)+)(?:[-+~]\S+)?)", package.strip())
    if not match:
        raise ValueError("missing or invalid Debian zsh package")
    debian_version, shell_version = match.groups()
    if shutil.which("zsh") not in ("/bin/zsh", "/usr/bin/zsh"):
        raise ValueError("Debian zsh shadowed on PATH")
    # Start the managed interactive shell just as aisc-session-wrapper does.
    probe = 'print -r -- "$ZSH_VERSION" "${+functions[_zsh_autosuggest_start]}" "${+functions[_zsh_highlight]}"'
    actual = subprocess.check_output(
        ["zsh", "-ic", probe], text=True, timeout=15,
        env={**os.environ, "ZDOTDIR": "/usr/local/share/aisc/zsh"},
    )
    if actual.split() != [shell_version, "1", "1"]:
        raise ValueError("zsh version mismatch or plugins not loaded")
    return {"ZSH": shell_version, "ZSH_DEBIAN": debian_version}


def checked_digest(path, manifest):
    entries = re.findall(rf"^([0-9a-f]{{64}}) +{re.escape(path.name)}$", manifest.read_text(), re.M)
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if entries != [digest]:
        raise ValueError(f"missing or mismatched SHA256: {path.name}")
    return digest


def inspect_mihomo(pins, arch):
    if arch not in ("amd64", "arm64"):
        raise ValueError(f"unsupported mihomo architecture: {arch}")
    version, = re.findall(r"^MIHOMO_VERSION=v?(\d+\.\d+\.\d+)$", pins, re.M)
    snapshot, = re.findall(r"^GEODATA_VERSION=(\d{8})$", pins, re.M)
    bundle = Path("/qa/container")
    downloads = bundle / "downloads"
    archive = downloads / f"mihomo-linux-{arch}-v{version}.gz"
    hashes = {archive.name: checked_digest(archive, bundle / "mihomo-linux.sha256")}
    core = Path("/usr/local/bin/mihomo")
    with core.open("rb") as stream, gzip.open(archive, "rb") as unpacked:
        hashes["mihomo"] = hashlib.file_digest(stream, "sha256").hexdigest()
        if hashes["mihomo"] != hashlib.file_digest(unpacked, "sha256").hexdigest():
            raise ValueError("bundle/image mismatch: mihomo")
    manifest = downloads / f"geodata-{snapshot}.sha256"
    for name in ("country.mmdb", "geoip.metadb", "geosite.dat"):
        checked_digest(downloads / name, manifest)
        hashes[name] = checked_digest(Path("/opt/aisc/mihomo") / name, manifest)
    actual = subprocess.check_output([str(core), "-v"], text=True, timeout=15)
    if not actual.startswith(f"Mihomo Meta v{version} linux {arch} "):
        raise ValueError(f"mihomo version or architecture mismatch: {archive.name}")
    return version, hashes


def inspect_image():
    hashes = {}
    versions = {}
    for source, target in FILES.items():
        installed = (Path("/qa/container") / source).read_bytes()
        if installed != (Path("/usr/local") / target).read_bytes():
            raise ValueError(f"bundle/image mismatch: {source}")
        hashes[source] = hashlib.sha256(installed).hexdigest()
    pins = Path("/qa/config/versions.env").read_text()
    for key, cmd in TOOLS.items():
        expected, = re.findall(rf"^{key}_VERSION=v?(\S+)$", pins, re.M)
        actual = subprocess.check_output(cmd, text=True, timeout=15)
        match = re.search(r"\b[v]?(\d+\.\d+\.\d+)\b", actual)
        if not match or match[1] != expected:
            raise ValueError(f"toolchain version mismatch: {key}")
        versions[key] = match[1]
    arch = subprocess.check_output(["dpkg", "--print-architecture"], text=True, timeout=15).strip()
    versions["MIHOMO"], mihomo_hashes = inspect_mihomo(pins, arch)
    hashes.update(mihomo_hashes)
    versions.update(inspect_zsh())
    return {"sha256": hashes, "versions": versions, "mihomo_arch": arch}


if __name__ == "__main__":
    print(json.dumps(inspect_image()))
