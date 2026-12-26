"""Compare the local image with files in the read-only installed bundle."""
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
    "MIHOMO": ["mihomo", "-v"],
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
    versions.update(inspect_zsh())
    return {"sha256": hashes, "versions": versions}


if __name__ == "__main__":
    print(json.dumps(inspect_image()))
