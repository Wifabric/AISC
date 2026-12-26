#!/usr/bin/env bash
# check-release-deps.sh — 发布前离线软件版本检查（D-28 / b37）
#
# 检查 4 件随镜像出厂的离线依赖：
#   cc-switch（GitHub release）/ codex（npm）/ claude（npm）/ zsh（官方源码）
# 当前版：config/versions.env（并与 container/Dockerfile ARG 交叉校验）
# 最新版：GitHub releases/latest + npm registry latest + zsh.org 源码目录（镜像兜底）
# 并逐个探活 config/gh-mirrors.txt 的备用镜像链 + 直连。
# b20: 另核镜像内嵌 docker CLI（docker.io 必须在 apt 安装行）、Dockerfile
#      ARG ↔ versions.env 全量 pin 一致、构建期 codex/docker 版本自检存在。
#
# 用法：
#   bash scripts/check-release-deps.sh
#
# 退出码：
#   0 = 4 件均为最新（versions.env 与 Dockerfile ARG 一致）+ 至少 1 个镜像源可达
#   1 = 存在版本差 或 版本事实源不一致 或 所有镜像源不可达（阻断发布）
#   2 = 网络不可用，无法取得最新版（NOT RUN；不对版本下结论）
#
# 环境旋钮（与仓库既有解析器同源）：
#   AISC_GH_API_BASE / AISC_GH_API_TOKEN   GitHub API 基址/令牌
#   AISC_NPM_REGISTRY                      npm registry（默认 registry.npmjs.org）
#   GH_MIRRORS                             覆盖 config/gh-mirrors.txt 的镜像链（空格分隔）
#   MIRROR_PROBE_TIMEOUT                   单源探活超时秒数（默认 10）
set -uo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

if [ $# -gt 0 ]; then
    printf 'ERROR: unknown arg: %s\n用法: bash scripts/check-release-deps.sh\n' "$1" >&2
    exit 2
fi

red()    { printf '\033[31m%s\033[0m\n' "$*"; }
green()  { printf '\033[32m%s\033[0m\n' "$*"; }
yellow() { printf '\033[33m%s\033[0m\n' "$*"; }

for bin in curl python3; do
    command -v "$bin" >/dev/null 2>&1 || { red "缺少依赖：$bin"; exit 2; }
done

env_val() {
    grep -E "^$1=" config/versions.env 2>/dev/null | head -n1 | cut -d= -f2-
}
docker_arg() {
    sed -n "s/^ARG $1=//p" container/Dockerfile 2>/dev/null | head -n1
}
norm() { printf '%s' "${1#v}"; }

# current latest -> UP-TO-DATE | DRIFT（最新版更新） | AHEAD（当前版更新）
ver_state() {
    local c l cmp
    c="$(norm "$1")"
    l="$(norm "$2")"
    if [ "$c" = "$l" ]; then
        printf 'UP-TO-DATE'
        return
    fi
    cmp="$(python3 - "$c" "$l" <<'PY'
import re, sys
def key(v):
    m = re.match(r'^(\d+(?:\.\d+)*)', v)
    return tuple(int(x) for x in m.group(1).split('.')) if m else ()
a, b = key(sys.argv[1]), key(sys.argv[2])
print('lt' if a < b else ('gt' if a > b else 'ne'))
PY
)"
    case "$cmp" in
        lt) printf 'DRIFT' ;;
        gt) printf 'AHEAD' ;;
        *)  printf 'DRIFT' ;;
    esac
}

json_field() {
    python3 -c 'import sys,json
try:
    d = json.load(sys.stdin)
    print(d.get(sys.argv[1], ""))
except Exception:
    pass' "$1"
}

resolve_cc_switch_latest() {
    local api_base="${AISC_GH_API_BASE:-https://api.github.com}" token="${AISC_GH_API_TOKEN:-}"
    local bases=("$api_base") base url body tag auth=()
    if [ "$api_base" = "https://api.github.com" ]; then
        # 同 CcSwitchResolver：直连 API 被限流时走已验证可代理 JSON API 的镜像。
        bases+=("https://gh-proxy.com/https://api.github.com")
    fi
    [ -n "$token" ] && auth=(-H "Authorization: Bearer $token")
    for base in "${bases[@]}"; do
        url="${base}/repos/SaladDay/cc-switch-cli/releases/latest"
        body="$(curl -fsSL --connect-timeout 8 --max-time 25 \
            -H 'User-Agent: aisc-release-check' "${auth[@]}" "$url" 2>/dev/null)" || continue
        tag="$(printf '%s' "$body" | json_field tag_name)"
        [ -n "$tag" ] && { printf '%s' "$tag"; return 0; }
    done
    return 1
}

resolve_zsh_latest() {
    # 官方 zsh 只发布源码 tarball、无 GitHub release；从 zsh.org/pub 目录
    # 列表解析 zsh-<ver>.tar.xz，取最大稳定版本（sourceforge 兜底）。
    # 与 ZSH_VERSION（versions.env）同口径。
    local urls=("https://www.zsh.org/pub/" \
                "https://sourceforge.net/projects/zsh/files/zsh/")
    local url body ver
    for url in "${urls[@]}"; do
        body="$(curl -fsSL --connect-timeout 8 --max-time 25 \
            -H 'User-Agent: aisc-release-check' "$url" 2>/dev/null)" || continue
        ver="$(printf '%s' "$body" | python3 -c 'import re, sys
versions = re.findall(r"zsh-(\d+(?:\.\d+)+)\.tar\.xz", sys.stdin.read())
keys = sorted({tuple(int(p) for p in v.split(".")) for v in versions})
print(".".join(map(str, keys[-1])) if keys else "")' 2>/dev/null)"
        [ -n "$ver" ] && { printf '%s' "$ver"; return 0; }
    done
    return 1
}

resolve_npm_latest() {
    local pkg="$1" registry="${AISC_NPM_REGISTRY:-https://registry.npmjs.org}"
    local registries=("$registry") reg body ver
    # 主 registry 不可达时用国内镜像兜底（与构建期 npmmirror 同源）。
    [ "$registry" = "https://registry.npmjs.org" ] && registries+=(https://registry.npmmirror.com)
    for reg in "${registries[@]}"; do
        body="$(curl -fsSL --connect-timeout 8 --max-time 20 \
            -H 'Accept: application/json' "$reg/$pkg/latest" 2>/dev/null)" || continue
        ver="$(printf '%s' "$body" | json_field version)"
        [ -n "$ver" ] && { printf '%s' "$ver"; return 0; }
    done
    return 1
}

# 镜像链单一事实源：config/gh-mirrors.txt（可用环境变量 GH_MIRRORS 覆盖；
# 老 bundle 无该文件时回退到 Dockerfile ARG）。
if [ -n "${GH_MIRRORS:-}" ]; then
    mirrors_raw="$GH_MIRRORS"
elif [ -f config/gh-mirrors.txt ]; then
    mirrors_raw="$(tr '\n' ' ' < config/gh-mirrors.txt)"
else
    mirrors_raw="$(sed -n 's/^ARG GH_MIRRORS="\(.*\)"/\1/p' container/Dockerfile | head -n1)"
fi
read -r -a mirrors <<<"$mirrors_raw"
probe_timeout="${MIRROR_PROBE_TIMEOUT:-10}"
probe_url="https://raw.githubusercontent.com/octocat/Hello-World/master/README"

drift=0
network_fail=0
mirror_ok=0

printf '\n=== 离线件版本检查（当前版 = config/versions.env / Dockerfile ARG） ===\n'
printf '%-12s %-14s %-14s %-11s %s\n' "ITEM" "CURRENT" "LATEST" "STATUS" "SOURCE"
printf '%-12s %-14s %-14s %-11s %s\n' "------------" "--------------" "--------------" "-----------" "------"

check_item() {
    local item="$1" env_key="$2" docker_key="$3"
    shift 3
    local cur dfv latest state source
    cur="$(env_val "$env_key")"
    dfv="$(docker_arg "$docker_key")"
    if [ -z "$cur" ]; then
        red "[$item] config/versions.env 缺 $env_key"
        drift=1
        return
    fi
    if [ "$dfv" != "$cur" ]; then
        red "[$item] 版本事实源不一致：versions.env=$cur Dockerfile=$dfv"
        drift=1
    fi
    if latest="$("$@")" && [ -n "$latest" ]; then
        state="$(ver_state "$cur" "$latest")"
        source="live"
        [ "$state" = "DRIFT" ] && drift=1
    else
        latest="NOT RUN"
        state="NOT RUN"
        source="network"
        network_fail=1
    fi
    printf '%-12s %-14s %-14s %-11s %s\n' "$item" "$cur" "$latest" "$state" "$source"
}

check_item "cc-switch" "CC_SWITCH_VERSION" "CC_SWITCH_VERSION" resolve_cc_switch_latest
check_item "codex"     "CODEX_VERSION"      "CODEX_VERSION"      resolve_npm_latest "@openai/codex"
check_item "claude"    "CLAUDE_CODE_VERSION" "CLAUDE_CODE_VERSION" resolve_npm_latest "@anthropic-ai/claude-code"
check_item "zsh"       "ZSH_VERSION"       "ZSH_VERSION"       resolve_zsh_latest

printf '\n=== pin ↔ downloads ↔ checksums 一致性 ===\n'
# 只改 pin 不 stage 会让 CI 构建在 vendor-verify 报 checksums 指向旧版
# （preview.8 首刷 deps 的教训）：pin 对应的下载件 + checksums 条目必须同步。
check_download() {
    local item="$1" file="$2"
    local path="container/downloads/$file"
    if [ ! -f "$path" ]; then
        red "[$item] 缺下载件：$path（改 pin 后跑 scripts/stage-npm.sh --no-companions / scripts/stage-cc-switch.sh + tools/vendor-refresh.sh）"
        drift=1
        return
    fi
    if ! grep -qF "  $path" vendor/checksums.txt 2>/dev/null; then
        red "[$item] vendor/checksums.txt 缺条目：$path"
        drift=1
        return
    fi
    green "[$item] $file 一致"
}
check_download "cc-switch" "cc-switch-cli-$(env_val CC_SWITCH_VERSION)-linux-x64-musl.tar.gz"
check_download "claude"    "claude-code-$(env_val CLAUDE_CODE_VERSION).tgz"
check_download "codex"     "codex-$(env_val CODEX_VERSION).tgz"

printf '\n=== 内嵌件 pin ↔ Dockerfile ARG（b20） ===\n'
check_arg_pair() {
    local key="$1" cur dfv
    cur="$(env_val "$key")"
    dfv="$(docker_arg "$key")"
    if [ -z "$cur" ]; then
        red "[pin] config/versions.env 缺 $key"
        drift=1
        return
    fi
    if [ "$dfv" != "$cur" ]; then
        red "[pin] $key 版本事实源不一致：versions.env=$cur Dockerfile=$dfv"
        drift=1
        return
    fi
    green "[pin] $key 一致"
}
for key in MIHOMO_VERSION GEODATA_VERSION GEODATA_COMMIT YAZI_VERSION \
           ZSH_SRC_SHA256 ZSH_SRC_BYTES; do
    check_arg_pair "$key"
done

printf '\n=== 内嵌 docker CLI（D-22 / T4，b20） ===\n'
# 容器内 `docker --version`/`docker ps` 依赖镜像里的 docker CLI。docker.io
# 必须在 apt 安装行，且不能被后续 remove/purge；构建期还要自检进最终镜像。
# Dockerfile 是多行续行，先拼续行再判（行内 grep 看不到下一物理行）。
dockerfile_flags="$(python3 - container/Dockerfile <<'PY'
import re, sys
text = open(sys.argv[1], encoding="utf-8").read().replace("\\\n", " ")
apt = r"(?:apt-get|sh /usr/local/bin/lib/build-apt\.sh)\s+"
install = bool(re.search(apt + r"install\b[^;#\n]*\bdocker\.io\b", text))
removed = bool(re.search(apt + r"[^;#\n]*\b(?:remove|purge)\b[^;#\n]*\bdocker\.io\b", text))
print(f"{int(install)} {int(removed)}")
PY
)"
read -r docker_install docker_removed <<<"$dockerfile_flags"
if [ "${docker_install:-0}" = 1 ]; then
    green "[docker] Dockerfile apt 安装 docker.io"
else
    red "[docker] Dockerfile 未 apt 安装 docker.io（容器内 docker 命令会缺失）"
    drift=1
fi
if [ "${docker_removed:-0}" = 1 ]; then
    red "[docker] Dockerfile 后段会 remove/purge docker.io"
    drift=1
fi
if grep -Fq 'docker --version' container/Dockerfile; then
    green "[docker] 构建期 docker --version 自检存在"
else
    red "[docker] Dockerfile 缺构建期 docker --version 自检"
    drift=1
fi

printf '\n=== 内嵌件构建期版本自检（b20 / T5） ===\n'
# 只打印版本无法拦截旧 bundle；Dockerfile 必须用 pin 断言实际装出的版本。
if grep -Fq 'codex --version | grep -F "${CODEX_VERSION}"' container/Dockerfile; then
    green "[codex] 构建期版本自检 = versions.env pin"
else
    red "[codex] Dockerfile 缺 codex 构建期版本自检"
    drift=1
fi

printf '\n=== 备用镜像联通探活（GH_MIRRORS + 直连） ===\n'
probe() {
    local label="$1" prefix="$2" code
    # --http1.1 与 Dockerfile 下载路径一致（绕开 GitHub CDN 的 HTTP/2 流异常）
    code="$(curl -sSL --http1.1 -o /dev/null -w '%{http_code}' \
        --connect-timeout 6 --max-time "$probe_timeout" "${prefix}${probe_url}" 2>/dev/null)"
    if [ "$code" = "200" ]; then
        green "[mirror] $label OK (HTTP 200)"
        mirror_ok=$((mirror_ok + 1))
    else
        red "[mirror] $label FAIL (${code:-no-response})"
    fi
}
for m in "${mirrors[@]}"; do
    [ -n "$m" ] || continue
    label="${m#https://}"; label="${label#http://}"; label="${label%/}"
    probe "$label" "$m"
done
probe "direct" ""

printf '\n'
if [ "$network_fail" = 1 ]; then
    yellow "RELEASE DEPS: NOT RUN（网络不可用，无法取得最新版；镜像结果见上）"
    exit 2
fi
if [ "$drift" = 1 ]; then
    red "RELEASE DEPS: DRIFT（存在版本差或版本事实源不一致，发布前先刷新 pin）"
    exit 1
fi
if [ "$mirror_ok" = 0 ]; then
    red "RELEASE DEPS: ALL MIRRORS DOWN（USE_CN_MIRROR=1 构建会失败）"
    exit 1
fi
green "RELEASE DEPS: OK（离线依赖含 zsh 均为最新；可达镜像源 $mirror_ok 个）"
