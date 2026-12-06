#!/usr/bin/env bash
# refresh-offline-deps.sh — 离线 npm 依赖刷新一条命令（D-6 / b14）
#
# 把发布前五步手工流程收敛为一条命令：
#   1) bump config/versions.env + container/Dockerfile ARG（取 npm registry 最新稳定版）
#   2) stage 主包 tgz（scripts/stage-npm.sh --no-companions）
#   3) 更新 vendor/manifest.json（claude-code / codex 版本与文件）
#   4) tools/vendor-refresh.sh 重算 vendor/checksums.txt
#   5) scripts/check-release-deps.sh 复核（判据不变）
#
# 用法：
#   bash scripts/refresh-offline-deps.sh
#
# 环境旋钮：
#   AISC_NPM_REGISTRY   npm registry（默认 registry.npmjs.org；不可用时回落 npmmirror）
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

red()   { printf '\033[31m%s\033[0m\n' "$*" >&2; }
green() { printf '\033[32m%s\033[0m\n' "$*"; }
step()  { printf '\n\033[36m=== %s ===\033[0m\n' "$*"; }

command -v python3 >/dev/null 2>&1 || { red "缺少依赖：python3"; exit 2; }

resolve_latest() {
  python3 - "$1" "${AISC_NPM_REGISTRY:-https://registry.npmjs.org}" <<'PY'
import json, sys, urllib.request

package, registry = sys.argv[1], sys.argv[2].rstrip("/")
registries = [registry]
if registry == "https://registry.npmjs.org":
    registries.append("https://registry.npmmirror.com")
for reg in registries:
    try:
        request = urllib.request.Request(
            f"{reg}/{package}/latest",
            headers={"Accept": "application/json", "User-Agent": "aisc-refresh-deps"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            version = json.load(response).get("version", "")
        if version:
            print(version)
            sys.exit(0)
    except Exception:
        continue
sys.exit(1)
PY
}

step "解析 npm 最新稳定版"
claude_version="$(resolve_latest '@anthropic-ai/claude-code')" \
  || { red "无法解析 @anthropic-ai/claude-code 最新版"; exit 1; }
codex_version="$(resolve_latest '@openai/codex')" \
  || { red "无法解析 @openai/codex 最新版"; exit 1; }
for version in "$claude_version" "$codex_version"; do
  if ! [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    red "解析到的版本不是稳定 semver：$version"
    exit 1
  fi
done
green "claude-code=$claude_version  codex=$codex_version"

step "bump config/versions.env + container/Dockerfile"
python3 - "$root" "$claude_version" "$codex_version" <<'PY'
import re, sys
from pathlib import Path

root, claude, codex = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
targets = [
    (root / "config" / "versions.env", r"(?m)^CLAUDE_CODE_VERSION=.*$", f"CLAUDE_CODE_VERSION={claude}"),
    (root / "config" / "versions.env", r"(?m)^CODEX_VERSION=.*$", f"CODEX_VERSION={codex}"),
    (root / "container" / "Dockerfile", r"(?m)^ARG CLAUDE_CODE_VERSION=.*$", f"ARG CLAUDE_CODE_VERSION={claude}"),
    (root / "container" / "Dockerfile", r"(?m)^ARG CODEX_VERSION=.*$", f"ARG CODEX_VERSION={codex}"),
]
patches = {}
for path, pattern, replacement in targets:
    text = patches.get(path) or path.read_text(encoding="utf-8")
    updated, count = re.subn(pattern, replacement, text)
    if count != 1:
        raise SystemExit(f"expected exactly one match for {pattern!r} in {path} (got {count})")
    patches[path] = updated
for path, text in patches.items():
    path.write_text(text, encoding="utf-8")
PY

step "stage npm 主包（--no-companions）"
bash scripts/stage-npm.sh --no-companions

step "更新 vendor/manifest.json"
python3 - "$root" "$claude_version" "$codex_version" "$(date -u +%F)" <<'PY'
import json, sys
from pathlib import Path

root, claude, codex, generated = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
path = root / "vendor" / "manifest.json"
manifest = json.loads(path.read_text(encoding="utf-8"))
components = {component["name"]: component for component in manifest["components"]}
for name, version in (("claude-code", claude), ("codex", codex)):
    component = components.get(name)
    if component is None:
        raise SystemExit(f"vendor/manifest.json 缺组件：{name}")
    component["version"] = version
    component["files"] = [f"container/downloads/{name}-{version}.tgz"]
manifest["generated"] = generated
path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
PY

step "重算 vendor/checksums.txt"
# vendor-refresh 只对 Git 跟踪文件算 checksum：新 tgz 需先入索引，旧 tgz 删除需出索引。
git add -A container/downloads
bash tools/vendor-refresh.sh

step "复核 check-release-deps"
bash scripts/check-release-deps.sh

green "离线依赖刷新完成：claude-code=$claude_version codex=$codex_version"
