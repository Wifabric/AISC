"""Compare the local image with files in the read-only installed bundle."""
import hashlib
import json
from pathlib import Path
import re
import subprocess

FILES = {
    "codex-wrapper": "codex",
    "claude-wrapper": "claude",
    "entrypoint.sh": "entrypoint.sh",
    "aisc-cc-provider": "aisc-cc-provider",
    "lib/default_mcp.py": "lib/default_mcp.py",
    "lib/model_routes.py": "lib/model_routes.py",
    "lib/cc_switch_preset_providers.py": "lib/cc_switch_preset_providers.py",
}
TOOLS = {
    "CODEX": ["codex-real", "--version"],
    "CLAUDE_CODE": ["claude", "--version"],
    "CC_SWITCH": ["cc-switch", "--version"],
    "ZSH": ["zsh", "--version"],
    "YAZI": ["yazi", "--version"],
    "MIHOMO": ["mihomo", "-v"],
}


def inspect_image():
    hashes = {}
    versions = {}
    for source, target in FILES.items():
        installed = (Path("/qa/container") / source).read_bytes()
        if installed != (Path("/usr/local/bin") / target).read_bytes():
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
    return {"sha256": hashes, "versions": versions}


if __name__ == "__main__":
    print(json.dumps(inspect_image()))
