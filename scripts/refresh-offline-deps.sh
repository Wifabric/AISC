#!/usr/bin/env bash
# refresh-offline-deps.sh — 离线 npm 依赖刷新一条命令（D-6 / b14）
#
# 把发布前五步手工流程收敛为一条命令：
#   1) bump config/versions.env + container/Dockerfile ARG（npm registry + GitHub release）
#   2) stage 主包 tgz（scripts/stage-npm.sh --no-companions）+ cc-switch release
#   3) 更新 vendor/manifest.json（claude-code / codex / cc-switch 版本与文件）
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

resolve_cc_switch_latest() {
  local api_base="${AISC_GH_API_BASE:-https://api.github.com}" token="${AISC_GH_API_TOKEN:-}"
  local bases=("$api_base") base url body tag auth=()
  if [ "$api_base" = "https://api.github.com" ]; then
    bases+=("https://gh-proxy.com/https://api.github.com")
  fi
  [ -n "$token" ] && auth=(-H "Authorization: Bearer $token")
  for base in "${bases[@]}"; do
    url="${base}/repos/SaladDay/cc-switch-cli/releases/latest"
    body="$(curl -fsSL --connect-timeout 8 --max-time 25 \
        -H 'User-Agent: aisc-refresh-deps' "${auth[@]}" "$url" 2>/dev/null)" || continue
    tag="$(printf '%s' "$body" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("tag_name") or "")' 2>/dev/null)"
    [ -n "$tag" ] && { printf '%s' "$tag"; return 0; }
  done
  return 1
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

cc_switch_version="$(resolve_cc_switch_latest)" \
  || { red "无法解析 cc-switch 最新版（GitHub API，可设 AISC_GH_API_BASE/AISC_GH_API_TOKEN）"; exit 1; }
if ! [[ "$cc_switch_version" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  red "解析到的 cc-switch 版本不是稳定 tag：$cc_switch_version"
  exit 1
fi
green "cc-switch=$cc_switch_version"

step "bump config/versions.env + container/Dockerfile"
python3 - "$root" "$claude_version" "$codex_version" "$cc_switch_version" <<'PY'
import re, sys
from pathlib import Path

root, claude, codex, cc_switch = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
targets = [
    (root / "config" / "versions.env", r"(?m)^CLAUDE_CODE_VERSION=.*$", f"CLAUDE_CODE_VERSION={claude}"),
    (root / "config" / "versions.env", r"(?m)^CODEX_VERSION=.*$", f"CODEX_VERSION={codex}"),
    (root / "container" / "Dockerfile", r"(?m)^ARG CLAUDE_CODE_VERSION=.*$", f"ARG CLAUDE_CODE_VERSION={claude}"),
    (root / "container" / "Dockerfile", r"(?m)^ARG CODEX_VERSION=.*$", f"ARG CODEX_VERSION={codex}"),
    (root / "config" / "versions.env", r"(?m)^CC_SWITCH_VERSION=.*$", f"CC_SWITCH_VERSION={cc_switch}"),
    (root / "container" / "Dockerfile", r"(?m)^ARG CC_SWITCH_VERSION=.*$", f"ARG CC_SWITCH_VERSION={cc_switch}"),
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

step "stage cc-switch（GitHub release）"
bash scripts/stage-cc-switch.sh "$cc_switch_version"

step "更新 vendor/manifest.json"
python3 - "$root" "$claude_version" "$codex_version" "$cc_switch_version" "$(date -u +%F)" <<'PY'
import json, sys
from pathlib import Path

root, claude, codex, cc_switch, generated = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
path = root / "vendor" / "manifest.json"
manifest = json.loads(path.read_text(encoding="utf-8"))
components = {component["name"]: component for component in manifest["components"]}
for name, version in (("claude-code", claude), ("codex", codex)):
    component = components.get(name)
    if component is None:
        raise SystemExit(f"vendor/manifest.json 缺组件：{name}")
    component["version"] = version
    component["files"] = [f"container/downloads/{name}-{version}.tgz"]
# cc-switch：GitHub release 资产命名不同（cc-switch-cli-<ver>-linux-x64-musl.tar.gz）
cc_switch_component = components.get("cc-switch-cli")
if cc_switch_component is None:
    raise SystemExit("vendor/manifest.json 缺组件：cc-switch-cli")
cc_switch_component["version"] = cc_switch
cc_switch_component["files"] = [f"container/downloads/cc-switch-cli-{cc_switch}-linux-x64-musl.tar.gz"]
manifest["generated"] = generated
path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
PY

step "重算 vendor/checksums.txt"
# vendor-refresh 只对 Git 跟踪文件算 checksum：新 tgz 需先入索引，旧 tgz 删除需出索引。
git add -A container/downloads
bash tools/vendor-refresh.sh

step "复核 check-release-deps"
bash scripts/check-release-deps.sh

green "离线依赖刷新完成：claude-code=$claude_version codex=$codex_version cc-switch=$cc_switch_version"
