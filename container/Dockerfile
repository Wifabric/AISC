# Version pins: see config/versions.env for all dependency versions
# Override via: docker build --build-arg MIHOMO_VERSION=v1.20.0 ...
# Manual builds pin the official digest in NODE_IMAGE; host builds override it
# with their verified local alias. FROM does not append NODE_IMAGE_DIGEST.

# 使用官方轻量级 Node 镜像；国内网络可通过 --build-arg NODE_IMAGE=... 替换拉取源
# USE_CN_MIRROR=1 时自动使用国内镜像加速（docker.1ms.run）
ARG USE_CN_MIRROR=1
ARG NODE_IMAGE=node:26.13.0-bookworm-slim@sha256:bc0a2afd3b74ce12222fc8bab99271e66257f021078f5f4a5d687a77d280c1d9
FROM ${NODE_IMAGE}
LABEL org.aisc.codex-tmpfs="1"

# 是否使用国内镜像源（apt 清华 / npm 淘宝）。1=用（默认），0=用官方源。
# 启动脚本会按交互选择传入 --build-arg USE_CN_MIRROR=0/1
ARG USE_CN_MIRROR=1
# BuildKit 自动填充目标平台架构；用于选择架构对应的 release 资产。
ARG TARGETARCH

# ==========================================
# 容器内建 Mihomo (Clash Meta) TUN 透明代理核心
#   - MIHOMO_VERSION: pin 版本（可 --build-arg 覆盖）；asset = mihomo-linux-<arch>-<ver>.gz
#   - GH_PROXY: GitHub release 加速前缀。留空=直连；USE_CN_MIRROR=1 时自动用 GH_MIRRORS（可显式覆盖）
# ==========================================
ARG MIHOMO_VERSION=v1.19.33
ARG GH_PROXY=
# b37: canonical pool is config/gh-mirrors.txt (one mirror per line). The
# ARG below stays a literal for manual `docker build`, but
# tests/test_build_network_contracts.py asserts it equals that file, so the
# two cannot drift. The runtime adapter reads the same file.
# b36 (D-27): expanded backup pool + every source is probed at build time
# (see the gh-mirror-probe stage below). Order is preference only; the
# probe filters unreachable sources so one dead relay cannot mask the chain.
ARG GH_MIRRORS="https://ghfast.top/ https://gh-proxy.com/ https://github.moeyy.xyz/ https://ghproxy.net/ https://mirror.ghproxy.com/ https://ghproxy.cfd/ https://gh.llkk.cc/ https://ghproxy.cc/ https://ghp.ci/ https://gh-proxy.top/"

# cc-switch-cli 版本（Claude/Codex provider 与 skills 的统一管理工具）
# Stage 8b (CS-01/CS-02): `aisc build` resolves the release on the HOST and
# injects CC_SWITCH_RESOLVED_VERSION/RELEASE_COMMIT/ASSET_URL/ASSET_SHA256/
# ASSET_NAME/BUILD_MANIFEST. The fallback below only serves MANUAL
# `docker build` invocations (no checksum pin — non-reproducible by design).
# PP r4 (2026-09-03): keep in lockstep with the resolver channel — a manual
# `docker build` silently shipped 5.9.0 over 5.10.x once and the 5.9.0 binary
# cannot even OPEN a db the desktop cc-switch has migrated (daemon dead,
# provider add/switch/edit all refused). Asset names carry the version tag
# since ~5.10 — the old pattern 404s.
ARG CC_SWITCH_VERSION=v5.13.0
ARG CC_SWITCH_RESOLVED_VERSION=
ARG CC_SWITCH_RELEASE_COMMIT=
ARG CC_SWITCH_ASSET_URL=
ARG CC_SWITCH_ASSET_SHA256=
ARG CC_SWITCH_ASSET_NAME=
ARG CC_SWITCH_BUILD_MANIFEST=

# Claude Code npm 版本（@anthropic-ai/claude-code）——A5：随 versions.env 出厂 pin（node>=22）
ARG CLAUDE_CODE_VERSION=2.1.346

# Codex CLI npm 版本（@openai/codex）——A5：随 versions.env 出厂 pin
ARG CODEX_VERSION=0.177.3

# AISC geodata snapshot date (not an upstream tag); immutable payload commit.
ARG GEODATA_VERSION=20261030
ARG GEODATA_COMMIT=10f120b9f0cd1bcae8b8ff88b3f999237b919702

# ==========================================
# 1. 网络环境优化：按 USE_CN_MIRROR 决定 apt 源
# ==========================================
RUN if [ "$USE_CN_MIRROR" = "1" ]; then \
        sed -i 's/deb.debian.org/mirrors.tuna.tsinghua.edu.cn/g' /etc/apt/sources.list.d/debian.sources 2>/dev/null || \
        sed -i 's/deb.debian.org/mirrors.tuna.tsinghua.edu.cn/g' /etc/apt/sources.list 2>/dev/null || true ; \
        echo "apt: 清华镜像" ; \
    else echo "apt: 官方源" ; fi

# 安装必要的系统工具：
#   git/curl/tmux      — Claude Code 常用底层依赖
#   iptables/iproute2  — Mihomo TUN auto-route 操纵 iptables 与路由表所必需
#   ca-certificates    — mihomo/geodata 经 https 下载所需
#   neovim/ripgrep    — v2.1.8 T2 Bash 体验增强（编辑器/快速搜索）
#   zsh 插件           — 幽灵文本 + 语法高亮（2.1.8 D-4）；zsh 本体见下方
#                        release 二进制段（D-16/b13，不在 apt 安装）
#   file               — yazi mime 探测硬依赖（缺失时所有预览永远 "Loading..."，
#                        2026-08-30 PTY 装置实证；Debian slim 默认不带）
#   procps             — ps/pgrep/pkill：容器内排障必需（entrypoint 进程判活
#                        曾因缺 pgrep 误报，2026-08-19 实测）
#   docker.io          — D-22：工作区容器内置 docker CLI；运行时由宿主经
#                        -v /var/run/docker.sock 透传 daemon（开关
#                        defaults.mount_docker_sock，默认开）。
# T8d (2.1.9 D-9): apt 无重试 → 外层 3 次重试包住（瞬时抖动兜底；镜像源
#   本身已由 USE_CN_MIRROR 选清华）。if 条件语境天然豁免 set -e。
RUN set -eux; \
    apt_ok=0; \
    for apt_try in 1 2 3; do \
        if apt-get update && apt-get install -y git curl tmux iptables iproute2 ca-certificates \
                neovim ripgrep unzip procps file gh docker.io; then \
            apt_ok=1; break; \
        fi; \
        echo "⚠️  apt 第 ${apt_try} 次失败，重试..."; sleep 3; \
    done; \
    [ "$apt_ok" = "1" ] || { echo "❌ apt 安装失败（连续 3 次；可检查网络，或 --build-arg USE_CN_MIRROR=0 切官方源重试）"; exit 1; }; \
    docker --version; \
    # D-16 (b13): zsh 本体改走 release 二进制（见下方 zsh 段）。这里只取两个
    # zsh 插件的文件；apt-get download 不解析依赖，故不会拉入未 pin 的
    # Debian zsh。dpkg -x 只解包，不执行安装脚本。
    mkdir -p /tmp/zsh-plugins; cd /tmp/zsh-plugins; \
    apt-get download zsh-autosuggestions zsh-syntax-highlighting; \
    for deb in *.deb; do dpkg -x "$deb" /; done; \
    cd /; rm -rf /tmp/zsh-plugins; \
    rm -rf /var/lib/apt/lists/*

# ==========================================
# 运行身份
#   容器始终以 root 运行，规避 Windows → WSL2 → Docker bind mount 中文件
#   显示为 root:root 时的读写错误。IS_SANDBOX 告知 AI CLI 当前处于隔离容器。
# ==========================================
ENV IS_SANDBOX=1
USER root

# b37: ship the mirror pool as a build-context file so the runtime adapter
# reads the same single source as the build (see config/gh-mirrors.txt).
COPY config/gh-mirrors.txt /opt/aisc/gh-mirrors.txt

# ==========================================
# D-27 (b36): GitHub proxy-chain health probe.
#   Probe every configured proxy prefix, record the reachable ones, and let
#   every download segment below use that healthy set. This is the difference
#   between "proxy-compatible" (fall back to direct) and "proxy-usable"
#   (proxy is the transport path; an unreachable chain fails closed):
#     GH_PROXY set      -> explicit proxy prefix, proxy-only
#     USE_CN_MIRROR=1   -> GH_MIRRORS backup chain, proxy-only
#     USE_CN_MIRROR=0   -> official/direct
#   Local container/downloads presets are still checked first in each segment,
#   so a fully offline build needs no reachable proxy at all.
# ==========================================
RUN set -eu; \
    mkdir -p /opt/aisc; \
    : > /opt/aisc/gh-mirrors.healthy; \
    probe_arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    case "$probe_arch" in \
        amd64|arm64) ;; \
        aarch64) probe_arch=arm64 ;; \
        x86_64) probe_arch=amd64 ;; \
        *) echo "[gh-mirror-probe] unsupported arch $probe_arch"; exit 1 ;; \
    esac; \
    probe_url="https://github.com/MetaCubeX/mihomo/releases/download/${MIHOMO_VERSION}/mihomo-linux-${probe_arch}-${MIHOMO_VERSION}.gz"; \
    if [ -n "${GH_PROXY:-}" ]; then candidates="$GH_PROXY"; proxy_mode=1; \
    elif [ "$USE_CN_MIRROR" = "1" ]; then candidates="$GH_MIRRORS"; proxy_mode=1; \
    else candidates=""; proxy_mode=0; fi; \
    printf '%s\n' "$proxy_mode" > /opt/aisc/gh-mirrors.proxy; \
    echo "[gh-mirror-probe] proxy_mode=$proxy_mode probe_url=$probe_url"; \
    for m in $candidates; do \
        if curl -fsSLI --http1.1 --connect-timeout 5 --max-time 12 -A "AISC-build-probe" "$m$probe_url" -o /dev/null 2>/dev/null \
           || curl -fsSL --http1.1 --connect-timeout 5 --max-time 12 -A "AISC-build-probe" -r 0-0 "$m$probe_url" -o /dev/null 2>/dev/null; then \
            echo "[gh-mirror-probe] OK   $m"; printf '%s\n' "$m" >> /opt/aisc/gh-mirrors.healthy; \
        else \
            echo "[gh-mirror-probe] FAIL $m"; \
        fi; \
    done; \
    echo "[gh-mirror-probe] healthy=$(wc -l < /opt/aisc/gh-mirrors.healthy)"; \
    sed 's/^/[gh-mirror-probe]   /' /opt/aisc/gh-mirrors.healthy; \
    if [ "$proxy_mode" = "1" ] && [ ! -s /opt/aisc/gh-mirrors.healthy ]; then \
        echo "[gh-mirror-probe] WARNING: no configured GitHub proxy reachable; online downloads will fail closed (presets may still allow an offline build)"; \
    fi

# ==========================================
# 1b/1c. Mihomo + geodata —— 容器内建 TUN 透明代理核心
#   优先用构建上下文 downloads/ 里预放的本地文件（离线/网络差时，由 stage-mihomo.sh 下载）；
#   否则多镜像轮询下载（ghfast.top 实测稳）+ 强制 --http1.1（绕开 curl/GitHub CDN 的 HTTP/2 流异常）
#   + 短 connect-timeout 快失败；代理模式下只走上表探活的镜像，断代理即失败（D-26）。
#   mihomo → /usr/local/bin/mihomo（root:root 755），geodata → /opt/aisc/mihomo。
#   注意：mihomo 是 ELF 二进制，绝不能 sed 处理（同 claude-real 教训）。
# ==========================================
COPY container/downloads/ /tmp/dl/
RUN set -eux; \
    arch="$(dpkg --print-architecture)"; \
    case "$arch" in amd64) mih_arch=amd64;; arm64|aarch64) mih_arch=arm64;; *) echo "unsupported arch $arch for mihomo"; exit 1;; esac; \
    # 1) 优先本地预置
    if [ -f "/tmp/dl/mihomo-linux-${mih_arch}-${MIHOMO_VERSION}.gz" ]; then \
        echo "📦 使用本地预置 mihomo: mihomo-linux-${mih_arch}-${MIHOMO_VERSION}.gz"; \
        cp "/tmp/dl/mihomo-linux-${mih_arch}-${MIHOMO_VERSION}.gz" /tmp/mihomo.gz; \
        rm -f "/tmp/dl/mihomo-linux-${mih_arch}-${MIHOMO_VERSION}.gz"; \
    else \
        base="https://github.com/MetaCubeX/mihomo/releases/download/${MIHOMO_VERSION}/mihomo-linux-${mih_arch}-${MIHOMO_VERSION}.gz"; \
        if [ -f /opt/aisc/gh-mirrors.proxy ] && [ "$(cat /opt/aisc/gh-mirrors.proxy)" = "1" ]; then mirrors="$(tr '\n' ' ' < /opt/aisc/gh-mirrors.healthy 2>/dev/null || true)"; allow_direct=0; \
        elif [ -n "${GH_PROXY:-}" ]; then mirrors="${GH_PROXY}"; allow_direct=0; \
        elif [ "$USE_CN_MIRROR" = "1" ]; then mirrors="${GH_MIRRORS}"; allow_direct=0; \
        else mirrors=""; allow_direct=1; fi; \
        if [ "$allow_direct" = "1" ]; then set -- ""; else set -- $mirrors; fi; \
        ok=0; \
        for m in "$@"; do \
            u="${m}${base}"; echo "⬇️  mihomo try: $u"; \
            if curl -fSL --http1.1 --retry 2 --retry-delay 1 --retry-all-errors \
                    --connect-timeout 8 --max-time 300 "$u" -o /tmp/mihomo.gz; then ok=1; break; fi; \
        done; \
        [ "$ok" = "1" ] || { echo "❌ mihomo 下载失败（可运行 bash stage-mihomo.sh 预下载到 downloads/ 后重建，或 --build-arg GH_PROXY=<镜像前缀>）"; exit 1; }; \
    fi; \
    gunzip -f /tmp/mihomo.gz; \
    mv /tmp/mihomo /usr/local/bin/mihomo; \
    chmod +x /usr/local/bin/mihomo; \
    /usr/local/bin/mihomo -v

RUN set -eux; \
    mkdir -p /opt/aisc/mihomo; \
    checksums="/tmp/dl/geodata-${GEODATA_VERSION}.sha256"; \
    test -f "$checksums"; \
    [ "${#GEODATA_COMMIT}" = 40 ]; \
    case "$GEODATA_COMMIT" in *[!0-9a-fA-F]*) echo "invalid geodata commit"; exit 1;; esac; \
    if [ -f /opt/aisc/gh-mirrors.proxy ] && [ "$(cat /opt/aisc/gh-mirrors.proxy)" = "1" ]; then mirrors="$(tr '\n' ' ' < /opt/aisc/gh-mirrors.healthy 2>/dev/null || true)"; allow_direct=0; \
    elif [ -n "${GH_PROXY:-}" ]; then mirrors="${GH_PROXY}"; allow_direct=0; \
    elif [ "$USE_CN_MIRROR" = "1" ]; then mirrors="${GH_MIRRORS}"; allow_direct=0; \
    else mirrors=""; allow_direct=1; fi; \
    for f in geoip.metadb geosite.dat country.mmdb; do \
        expected="$(awk -v file="$f" '$2 == file { n++; digest=$1 } END { if (n != 1 || length(digest) != 64) exit 1; print digest }' "$checksums")"; \
        case "$expected" in *[!0-9a-fA-F]*) echo "invalid geodata checksum"; exit 1;; esac; \
        if [ -f "/tmp/dl/$f" ]; then \
            echo "📦 使用本地预置 geodata: $f"; cp "/tmp/dl/$f" "/opt/aisc/mihomo/$f"; \
        else \
            url="https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/${GEODATA_COMMIT}/$f"; \
            if [ "$allow_direct" = "1" ]; then set -- ""; else set -- $mirrors; fi; \
            ok=0; \
            for m in "$@"; do \
                u="${m}${url}"; \
                if curl -fSL --http1.1 --retry 2 --retry-delay 1 --retry-all-errors \
                        --connect-timeout 8 --max-time 120 "$u" -o "/opt/aisc/mihomo/$f"; then ok=1; break; fi; \
            done; \
            [ "$ok" = "1" ] || { echo "geodata $f download failed"; exit 1; }; \
        fi; \
        printf '%s  %s\n' "$expected" "/opt/aisc/mihomo/$f" | sha256sum -c -; \
        rm -f "/tmp/dl/$f"; \
    done
    # T8c (2.1.9 D-9): 这里原来的 rm -rf /tmp/dl 会删掉尚未消费的 npm/yazi
    #   预置包——各段改为只删自己消费的文件，最终清场挪到 yazi 段。

# ==========================================
# 容器内 UTF-8 locale：解决 ls / 中文文件名八进制转义乱码 (no.5)
# debian-slim/glibc 内置 C.UTF-8，无需 locale-gen
# ==========================================
ENV LANG=C.UTF-8 \
    LC_ALL=C.UTF-8

# b8（2026-10-22 手测 #4）: 工厂 npm 装到 /opt/aisc/factory-npm（绝不在
# /opt/aisc/toolchain 下——project 模式该路径被宿主挂载遮蔽，b7 把工厂装
# 挪进 toolchain 后 claude-real/codex-real 运行时 not found）。运行时
# NPM_CONFIG_PREFIX 仍指 toolchain，更新跨容器持久不受影响。
# b1 (2.1.16 反馈 #10): codex/claude CLI 内自更新执行 npm install -g。出厂把
# /usr/local/bin/{codex,claude} 换成注入 wrapper，npm 默认 prefix(/usr/local)
# 建 bin link 必然 EEXIST。镜像层统一重定向到 toolchain 布局（与 entrypoint
# D-RUNTIME-09 契约一致）：docker exec 会话（Workbench 页签）继承本 ENV；
# entrypoint 树按 scope 覆盖（project 持久 / temporary 同路径）。PATH 把
# toolchain npm-global/cargo 追加在系统路径之后——/usr/local/bin wrapper 永远
# 先被解析，settings.json 注入不因更新旁路；新装二进制由 wrapper 感知解析。
ENV NPM_CONFIG_PREFIX="/opt/aisc/toolchain/npm-global"
ENV PATH="/opt/aisc/toolchain/bin:${PATH}:/opt/aisc/factory-npm/bin:/opt/aisc/toolchain/npm-global/bin:/opt/aisc/toolchain/cargo/bin"
RUN mkdir -p /opt/aisc/toolchain/npm-global /opt/aisc/toolchain/bin /opt/aisc/toolchain/cargo/bin

# 替换 NPM 源（按 USE_CN_MIRROR）并全局安装 Claude Code 和 Codex CLI
# 版本校验：防止镜像源返回损坏 tarball 导致装出的二进制 segfault
# T8c (2.1.9 D-9): npmmirror 单源无兜底 → ① downloads/ 预置 tgz 离线安装
#   （scripts/stage-npm.sh 预下载主包+linux 伴生包——原生二进制在伴生包里，
#   codex 平台包还是 npm alias，file: 清单按别名键装才能全离线；实测
#   node:20-slim + file: 清单零 registry 通过）；② 外层重试 ×2 + 显式
#   --fetch-retries（npm 内建默认仅 2 次且仅限单请求）。
# b20（T5）：装完必须自检版本 == versions.env pin。此前只打印版本，旧
# bundle 里 codex 0.166 的镜像照样构建成功；现在不匹配即整层失败。
RUN set -eux; \
    if [ "$USE_CN_MIRROR" = "1" ]; then \
        npm config set registry https://registry.npmmirror.com/ ; echo "npm: 淘宝镜像" ; \
    else echo "npm: 官方源" ; fi ; \
    case "$(dpkg --print-architecture)" in amd64) npm_arch=x64;; arm64|aarch64) npm_arch=arm64;; *) echo "unsupported npm arch"; exit 1;; esac; \
    if node -e ' \
        const fs = require("fs"), cp = require("child_process"); \
        const [claudePin, codexPin, arch] = process.argv.slice(1); \
        const deps = {}; \
        const read = file => JSON.parse(cp.execFileSync("tar", ["-xzOf", file, "package/package.json"], {encoding:"utf8"})); \
        const exact = version => typeof version === "string" && /^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?$/.test(version); \
        try { \
            for (const [name, prefix, pin] of [["@anthropic-ai/claude-code", "claude-code", claudePin], ["@openai/codex", "codex", codexPin]]) { \
                if (!exact(pin)) throw Error("online version selection required"); \
                const mainFile = `/tmp/dl/${prefix}-${pin}.tgz`, main = read(mainFile); \
                if (main.name !== name || main.version !== pin || Object.keys(main.dependencies || {}).length) throw Error("main identity/closure mismatch"); \
                const key = `${name}-linux-${arch}`, spec = (main.optionalDependencies || {})[key]; \
                if (typeof spec !== "string") throw Error("platform companion not declared"); \
                let nativeName = key, nativeVersion = spec; \
                if (spec.startsWith("npm:")) { \
                    const at = spec.lastIndexOf("@"); \
                    nativeName = spec.slice(4, at); nativeVersion = spec.slice(at + 1); \
                    if (nativeName !== name) throw Error("unexpected alias package"); \
                } \
                if (!exact(nativeVersion)) throw Error("companion is not an exact version"); \
                const nativeFile = `/tmp/dl/${prefix}-linux-${arch}-${nativeVersion}.tgz`, native = read(nativeFile); \
                if (native.name !== nativeName || native.version !== nativeVersion || Object.keys(native.dependencies || {}).length) throw Error("companion identity/closure mismatch"); \
                if (native.cpu && (!Array.isArray(native.cpu) || !native.cpu.includes(arch))) throw Error("companion CPU mismatch"); \
                if (native.os && (!Array.isArray(native.os) || !native.os.includes("linux"))) throw Error("companion OS mismatch"); \
                deps[name] = `file:${mainFile}`; deps[key] = `file:${nativeFile}`; \
            } \
            fs.writeFileSync("/tmp/aisc-offline-npm.json", JSON.stringify({name:"aisc-offline-npm", private:true, dependencies:deps})); \
        } catch (error) { console.error(`Offline closure unavailable: ${error.message}`); process.exit(1); } \
    ' "$CLAUDE_CODE_VERSION" "$CODEX_VERSION" "$npm_arch"; then \
        echo "📦 使用版本及架构匹配的 npm 离线闭包"; \
        mkdir -p /opt/aisc/npm && cd /opt/aisc/npm; \
        cp /tmp/aisc-offline-npm.json package.json; \
        npm install --offline --no-audit --no-fund --loglevel=warn; \
        ln -sf /opt/aisc/npm/node_modules/.bin/claude /usr/local/bin/claude; \
        ln -sf /opt/aisc/npm/node_modules/.bin/codex /usr/local/bin/codex; \
        rm -f /tmp/aisc-offline-npm.json; \
        cd /; \
    else \
        npm_ok=0; \
        for npm_try in 1 2; do \
            if NPM_CONFIG_PREFIX=/opt/aisc/factory-npm npm install -g --fetch-retries=5 --fetch-retry-mintimeout=10000 \
                    "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
                    "@openai/codex@${CODEX_VERSION}"; then \
                npm_ok=1; break; \
            fi; \
            echo "⚠️  npm 安装第 ${npm_try} 次失败，重试..."; sleep 3; \
        done; \
        [ "$npm_ok" = "1" ] || { echo "❌ npm 安装失败（可运行 bash scripts/stage-npm.sh 预下载离线包到 container/downloads/ 后重建，或检查 npmmirror 可达性）"; exit 1; }; \
    fi; \
    claude --version | grep -F "${CLAUDE_CODE_VERSION}" \
    && codex --version | grep -F "${CODEX_VERSION}" \
    && echo "✔ 出厂 CLI 版本与 versions.env pin 一致（claude ${CLAUDE_CODE_VERSION} / codex ${CODEX_VERSION}）"

# ==========================================
# Claude/Codex 出厂目录：/opt/aisc/factory（不会被 /root bind mount 遮蔽）
#   - 让 Claude CLI 自己生成原生结构（projects/todos/statsig/plugins/shell-snapshots…）
#   - 再叠加我们的全局 skills + CLAUDE.md + claude.json
#   - 项目模式整目录拷贝到 /root/app/.claude（宿主工作区）
# ==========================================
# 跳过首次启动联网 onboarding（绕过 api.anthropic.com 检查）。
# 新版 CLI 核心状态在 .claude.json（非 config.json）；缺失会报
# "Claude configuration file not found"。先写入完整 onboarding 状态，
# 再跑一次 CLI 让它补全 machineID / userID / migrationVersion 等运行字段。
RUN mkdir -p /opt/aisc/factory/.claude \
    && echo '{'                                           >  /opt/aisc/factory/.claude/.claude.json \
    && echo '  "hasCompletedOnboarding": true,'           >> /opt/aisc/factory/.claude/.claude.json \
    && echo '  "acceptedTos": true,'                      >> /opt/aisc/factory/.claude/.claude.json \
    && echo '  "autoUpdates": false,'                     >> /opt/aisc/factory/.claude/.claude.json \
    && echo '  "installMethod": "npm",'                   >> /opt/aisc/factory/.claude/.claude.json \
    && echo '  "firstStartTime": "2025-01-01T00:00:00Z"'  >> /opt/aisc/factory/.claude/.claude.json \
    && echo '}'                                           >> /opt/aisc/factory/.claude/.claude.json \
    && echo '{ "hasCompletedOnboarding": true }'          >  /opt/aisc/factory/.claude/config.json

# 触发 CLI 初始化：补全 .claude.json 运行字段并生成原生目录（projects/sessions/backups…）
RUN CLAUDE_CONFIG_DIR=/opt/aisc/factory/.claude claude -p "init" >/dev/null 2>&1 || true \
    && CLAUDE_CONFIG_DIR=/opt/aisc/factory/.claude claude --version >/dev/null 2>&1 || true

# 初始化 Codex 全局出厂目录。codex --version 不会生成 CODEX_HOME，
# 因此显式创建可复制的原生目录骨架与合法空配置。
RUN mkdir -p /opt/aisc/factory/.codex/skills \
             /opt/aisc/factory/.codex/rules \
             /opt/aisc/factory/.codex/sessions \
             /opt/aisc/factory/.codex/shell_snapshots \
             /opt/aisc/factory/.codex/tmp \
    && : > /opt/aisc/factory/.codex/config.toml

# 创建技能目录与项目挂载点
RUN mkdir -p /opt/aisc/factory/.claude/skills

# 1. 注入全局 CLAUDE.md
COPY container/global-claude.md /opt/aisc/factory/.claude/CLAUDE.md

# b23: /models 自定义 slash 命令（聚合候选池去重并集，纯显示入口）。
# entrypoint 已把工厂 .claude/commands 增量同步到项目态。
COPY container/claude-commands/ /opt/aisc/factory/.claude/commands/

# b2 (2.2.0 D-3): the image presets no skills/MCP/plugins. Extension
# configuration is installed explicitly through the extension market at runtime.
# The official plugin marketplace catalog stays bundled offline so search/install
# works without network; entrypoint rewrites installLocation to the active
# CLAUDE_CONFIG_DIR. Factory installs stay EMPTY.
COPY container/_bundle/plugins/marketplaces/claude-plugins-official/ /opt/aisc/factory/.claude/plugins/marketplaces/claude-plugins-official/
RUN mkdir -p /opt/aisc/factory/.claude/skills /opt/aisc/factory/.claude/plugins \
    && echo '{"version":2,"plugins":{}}' > /opt/aisc/factory/.claude/plugins/installed_plugins.json
RUN printf '%s\n' \
       '{' \
       '  "claude-plugins-official": {' \
       '    "source": {"source": "github", "repo": "anthropics/claude-plugins-official"},' \
       '    "installLocation": "/opt/aisc/factory/.claude/plugins/marketplaces/claude-plugins-official",' \
       '    "lastUpdated": "2026-10-23T00:00:00.000Z"' \
       '  }' \
       '}' > /opt/aisc/factory/.claude/plugins/known_marketplaces.json

# Codex 使用同一套 SKILL.md 格式；预置到镜像的完整 .codex，项目模式整目录复制。
COPY container/global-claude.md /opt/aisc/factory/.codex/AGENTS.md
RUN sed -i -e 's/Super Claude/Super Codex/' \
           -e 's/Claude Code/Codex/g' /opt/aisc/factory/.codex/AGENTS.md \
    && find /opt/aisc/factory/.codex/skills /opt/aisc/factory/.codex/AGENTS.md /opt/aisc/factory/.codex/config.toml \
        -type f 2>/dev/null | sort | xargs sha1sum 2>/dev/null | sha1sum | cut -d' ' -f1 \
        > /opt/aisc/factory/.codex/.factory-version

# 3c. 解引用 .claude 内所有符号链接 → 真文件
#     Windows 绑定挂载(grpcfuse)不支持创建 symlink，cp -r 会失败导致项目复制残缺。
#     在镜像内把 symlink 替换为内容，使 cp -r 在任何宿主上都成功。
RUN find /opt/aisc/factory/.claude -type l | while read -r l; do \
        t="$(readlink -f "$l")"; \
        if [ -e "$t" ]; then cp -f --remove-destination "$t" "$l"; fi; \
    done

# 5. CLI settings.json：无预置插件/marketplace/状态栏（b2：扩展全部经市场安装）
COPY container/claude-settings.json /opt/aisc/factory/.claude/settings.json

# 7. 默认 settings.local.json 放入 CLI 原生目录（随 .claude 一并复制到项目）
RUN echo '{ "enableAllProjectMcpServers": true }' > /opt/aisc/factory/.claude/settings.local.json

# 8. 出厂版本戳（内容哈希）：项目模式据此检测镜像是否更新
#    仅哈希出厂内容（skills/plugins/commands/CLAUDE.md/settings*），排除 .claude.json
#    （含每次构建随机的 machineID，会无谓变动）
RUN find /opt/aisc/factory/.claude/skills /opt/aisc/factory/.claude/plugins /opt/aisc/factory/.claude/commands \
        /opt/aisc/factory/.claude/CLAUDE.md /opt/aisc/factory/.claude/settings.json /opt/aisc/factory/.claude/settings.local.json \
        -type f 2>/dev/null | sort | xargs sha1sum 2>/dev/null | sha1sum | cut -d' ' -f1 \
        > /opt/aisc/factory/.claude/.factory-version \
    && echo "factory-version: $(cat /opt/aisc/factory/.claude/.factory-version)"

# 共享库脚本（entrypoint / claude-wrapper 复用 env 注入与路径/权限逻辑）
COPY container/lib/ /usr/local/bin/lib/
RUN chmod +x /usr/local/bin/lib/*.sh

# 拷贝并赋予 entrypoint 脚本执行权限
COPY container/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

# Mihomo 配置构建器：原始订阅 → mihomo 配置（格式自动转换 yaml/base64订阅/URI直链/JSON
#   + 强制注入 TUN/DNS）。entrypoint 调用，Node 运行，无外部依赖。
COPY container/mihomo-build-config.js /usr/local/bin/mihomo-build-config.js

# Claude 包装器：每次启动前从 settings.json 注入 env，并默认追加
# --dangerously-skip-permissions（跳过权限确认，容器内自动流）。
# IS_SANDBOX=1 标记当前 root 进程运行在隔离容器内。
# b1: 出厂真实二进制统一 readlink 归一——离线直装(/opt/aisc/npm)与在线
# npm -g(toolchain prefix)两种形态都收敛到 *-real 符号链接；wrapper 仍
# COPY 占据 /usr/local/bin/claude。
RUN ln -sf "$(readlink -f "$(command -v claude)")" /usr/local/bin/claude-real \
    && rm -f /usr/local/bin/claude
COPY container/claude-wrapper /usr/local/bin/claude
RUN chmod +x /usr/local/bin/claude

# Codex 包装器：类似 Claude，从配置注入环境变量
RUN ln -sf "$(readlink -f "$(command -v codex)")" /usr/local/bin/codex-real \
    && rm -f /usr/local/bin/codex
COPY container/codex-wrapper /usr/local/bin/codex
RUN chmod +x /usr/local/bin/codex

# AISC session wrapper（Workbench S0.3）：docker exec 接入的容器内 session 数据面。
# 从 /run/aisc/runtime-context.json 重建 scope 环境，以独立进程组启动受控 Agent，
# 原子维护 /run/aisc/sessions/<id>.json (0600)，负责 wait/reap 与 terminate 清理。
COPY container/aisc-session-wrapper /usr/local/bin/aisc-session-wrapper
RUN chmod +x /usr/local/bin/aisc-session-wrapper

# AISC provider inspector（Workbench S0.4）：docker exec 读取容器内 provider 配置，
# 输出 secret-free 的 provider 状态（route_mode/auth_status），供 aisc provider current。
COPY container/aisc-provider-inspect /usr/local/bin/aisc-provider-inspect
RUN chmod +x /usr/local/bin/aisc-provider-inspect

# AISC cc-switch provider adapter（Stage 8d）：aisc.cc-switch-provider/v1 数据面。
# list=只读 SQLite 快照；add/edit/delete=官方非交互 CLI（secret 只走 stdin），
# edit=switch-away→delete→re-add 舞步。stdout 全部经 redaction 后才出信封。
COPY container/aisc-cc-provider /usr/local/bin/aisc-cc-provider
# b5 (2.1.16): skills/MCP/plugins 统一管理适配器（同 provider 模式）。
COPY container/aisc-extensions-adapter /usr/local/bin/aisc-extensions-adapter
COPY --chmod=755 container/aisc-proxy-nodes /usr/local/bin/aisc-proxy-nodes
# P3 热切换：模型映射 shim（15711/15712 → 15721/15722，见 entrypoint）
COPY container/aisc-model-shim /usr/local/bin/aisc-model-shim
# b23: /models 的数据面——聚合候选池模型去重并集；派发仍由 aisc-model-shim 负责。
COPY container/aisc-model-list /usr/local/bin/aisc-model-list
RUN chmod +x /usr/local/bin/aisc-cc-provider /usr/local/bin/aisc-extensions-adapter \
        /usr/local/bin/aisc-model-shim /usr/local/bin/aisc-model-list

# AISC web 服务访问（svc-1，docs/plans/container-service-access.md）：
#   aisc-web-gateway  容器内 0.0.0.0:45871，按 Host: p<port>.localhost 把字节流
#                     双向转发到容器内 127.0.0.1:<port>（HTTP/WebSocket，不改写）；
#   aisc-web-expose / aisc-web-unexpose / aisc-web-list
#                     注册三件套，写 /run/aisc/web-services/<port>.json（0600 原子写）。
#   共享注册逻辑在 container/lib/aisc_web_registry.py（随上面 lib/ COPY 一并装入）。
#   （py_compile 可执行性冒烟在下方 Python 运行时段——此处 python3 尚未安装。）
COPY container/aisc-web-gateway /usr/local/bin/aisc-web-gateway
COPY container/aisc-web-expose /usr/local/bin/aisc-web-expose
COPY container/aisc-web-unexpose /usr/local/bin/aisc-web-unexpose
COPY container/aisc-web-list /usr/local/bin/aisc-web-list
RUN chmod +x /usr/local/bin/aisc-web-gateway /usr/local/bin/aisc-web-expose \
        /usr/local/bin/aisc-web-unexpose /usr/local/bin/aisc-web-list

# 防御：若构建上下文来自 Windows（CRLF），脚本 shebang 会变成 "#!/bin/bash\r"，
# 导致 "cannot execute: required file not found"。统一剥离 CR，确保镜像内脚本可执行。
# 注意：只处理文本脚本，绝不能 sed claude-real/codex-real —— 那些是原生 ELF 二进制，
# sed -i 会破坏其结构导致运行时 segfault。
RUN sed -i 's/\r$//' \
        /usr/local/bin/entrypoint.sh \
        /usr/local/bin/claude \
        /usr/local/bin/codex \
        /usr/local/bin/aisc-session-wrapper \
        /usr/local/bin/aisc-provider-inspect \
        /usr/local/bin/aisc-cc-provider \
        /usr/local/bin/aisc-extensions-adapter \
        /usr/local/bin/aisc-model-shim \
        /usr/local/bin/aisc-model-list \
        /usr/local/bin/aisc-web-gateway \
        /usr/local/bin/aisc-web-expose \
        /usr/local/bin/aisc-web-unexpose \
        /usr/local/bin/aisc-web-list \
        /usr/local/bin/lib/aisc_web_registry.py \
        /usr/local/bin/mihomo-build-config.js \
        /usr/local/bin/lib/env-inject.sh \
        /usr/local/bin/lib/writable.sh \
        /usr/local/bin/cc-switch 2>/dev/null || true

# ==========================================
# Python 运行时：python3 + pip + venv + python-is-python3
#   Claude Code 可直接用 python/pip。放靠后，避免使前面 npm/claude 重型层缓存失效。
#   Debian 12 PEP 668 限制系统 pip install → 建默认 venv并挂 PATH 头。
# ==========================================
RUN set -eux; \
    apt_ok=0; \
    for apt_try in 1 2 3; do \
        if apt-get update && apt-get install -y --no-install-recommends \
                python3 python3-pip python3-venv python-is-python3; then \
            apt_ok=1; break; \
        fi; \
        echo "⚠️  apt(python) 第 ${apt_try} 次失败，重试..."; sleep 3; \
    done; \
    [ "$apt_ok" = "1" ] || { echo "❌ apt(python) 安装失败（连续 3 次）"; exit 1; }; \
    rm -rf /var/lib/apt/lists/*

# svc-1 可执行性冒烟：web gateway/注册三件套/共享注册库在此 py_compile
#   （语法层校验；运行时行为由宿主测试与 Docker 集成测试覆盖）。
RUN python3 -m py_compile /usr/local/bin/lib/aisc_web_registry.py \
        /usr/local/bin/aisc-web-gateway /usr/local/bin/aisc-web-expose \
        /usr/local/bin/aisc-web-unexpose /usr/local/bin/aisc-web-list

# 2.1.9 T3b (R1): 容器侧 aisc 桥（仅 artifact record）。镜像不装完整 aisc
#   （拒绝嵌套），但登记链路此前因此从未通过（探针定性，decisions D-2）。
#   shim 与宿主 CLI 写同一 JSONL registry（挂载自 <data-root>/artifacts）。
COPY container/lib/aisc_shim.py /usr/local/bin/lib/aisc_shim.py
RUN sed -i 's/\r$//' /usr/local/bin/lib/aisc_shim.py \
    && printf '#!/bin/sh\nexec python3 /usr/local/bin/lib/aisc_shim.py "$@"\n' \
        > /usr/local/bin/aisc \
    && chmod +x /usr/local/bin/aisc \
    && python3 -m py_compile /usr/local/bin/lib/aisc_shim.py /usr/local/bin/aisc-model-list

# 设置工作目录；宿主工作区挂载到 /root/app。
WORKDIR /root/app

# git 系统配置：core.autocrlf=input（/root 会被宿主工作区挂载覆盖）
#   commit 时 CRLF→LF（仓库永远干净 LF），checkout 不转（保持仓库原样）。
#   跨平台(Win 宿主 + Linux 容器)场景避免 CRLF 噪音进历史；.gitattributes 优先于此。
RUN git config --system core.autocrlf input

# 默认 Python venv（root 可写，pip install 不受 PEP 668 限制）
#   python/pip → venv（PATH 优先）；pip install 直达，无需 --break-system-packages。
#   venv 在镜像内（--rm 容器每次重启重置为出厂；如需持久化包，加 requirements.txt + 启动安装）。
# T8b (2.1.9 D-9): pip 升级曾直连 pypi.org——CN 网络下无镜像无重试的硬失败
#   点。现 CN 走清华源；升级失败软放过（venv 自带 pip 足够，不值得毁构建）。
RUN python3 -m venv /opt/aisc/venv \
    && if [ "$USE_CN_MIRROR" = "1" ]; then \
           /opt/aisc/venv/bin/python -m pip install --upgrade pip --quiet \
               -i https://pypi.tuna.tsinghua.edu.cn/simple \
               || echo "⚠️  pip 升级失败，沿用内置版本"; \
       else \
           /opt/aisc/venv/bin/python -m pip install --upgrade pip --quiet \
               || echo "⚠️  pip 升级失败，沿用内置版本"; \
       fi
ENV PATH="/opt/aisc/venv/bin:${PATH}"

# ==========================================
# cc-switch-cli（Rust 二进制）：Claude/Codex provider 与 skills 的唯一管理工具
#   Stage 8b：resolver 注入 URL/SHA-256 时强校验（fail closed）；仅手动
#   docker build（无 resolver 产物）走 tag 拼 URL 回退，无校验并显式警告。
#   复用 mihomo 的 GH_PROXY 多镜像 fallback；musl 静态版兼容 glibc/musl。
#   0.1.1：downloads/ 预置口（对齐 mihomo/npm/yazi 模式）——CN 网络 buildkit
#   TLS 被掐时免网构建；预置文件在 pinned 分支仍过 sha256 强校验（与在线
#   同强度），fallback 分支与在线回退同权无校验。
# ==========================================
RUN set -eux; \
    arch="$(dpkg --print-architecture)"; \
    case "$arch" in amd64) cs_arch=x64;; arm64|aarch64) cs_arch=arm64;; *) echo "unsupported cc-switch arch $arch"; exit 1;; esac; \
    ccs_preset=""; \
    if [ -n "${CC_SWITCH_ASSET_URL}" ]; then \
        case "${CC_SWITCH_ASSET_NAME}" in *-linux-${cs_arch}-musl.tar.gz) ;; *) echo "cc-switch resolver asset architecture mismatch"; exit 1;; esac; \
        test -n "${CC_SWITCH_ASSET_SHA256}"; \
        if [ -f "/tmp/dl/${CC_SWITCH_ASSET_NAME}" ]; then ccs_preset="/tmp/dl/${CC_SWITCH_ASSET_NAME}"; fi; \
    else \
        if [ -f "/tmp/dl/cc-switch-cli-${CC_SWITCH_VERSION}-linux-${cs_arch}-musl.tar.gz" ]; then \
            ccs_preset="/tmp/dl/cc-switch-cli-${CC_SWITCH_VERSION}-linux-${cs_arch}-musl.tar.gz"; \
        fi; \
    fi; \
    if [ -n "$ccs_preset" ]; then \
        echo "📦 使用本地预置 cc-switch: $ccs_preset"; \
        if [ -n "${CC_SWITCH_ASSET_SHA256}" ]; then \
            echo "${CC_SWITCH_ASSET_SHA256}  $ccs_preset" | sha256sum -c - || { echo "❌ cc-switch 预置文件 sha256 mismatch"; exit 1; }; \
        else \
            echo "⚠️  预置文件无 pin 校验（fallback 形态）"; \
        fi; \
        cp "$ccs_preset" /tmp/ccs.tar.gz; rm -f "$ccs_preset"; \
    elif [ -n "${CC_SWITCH_ASSET_URL}" ]; then \
        base="${CC_SWITCH_ASSET_URL}"; \
        case "${CC_SWITCH_ASSET_NAME}" in \
            *-linux-${cs_arch}-musl.tar.gz) ;; \
            *) echo "❌ cc-switch asset ${CC_SWITCH_ASSET_NAME} does not match build arch ${cs_arch}"; exit 1 ;; \
        esac; \
        if [ -f /opt/aisc/gh-mirrors.proxy ] && [ "$(cat /opt/aisc/gh-mirrors.proxy)" = "1" ]; then mirrors="$(tr '\n' ' ' < /opt/aisc/gh-mirrors.healthy 2>/dev/null || true)"; allow_direct=0; \
        elif [ -n "${GH_PROXY:-}" ]; then mirrors="${GH_PROXY}"; allow_direct=0; \
        elif [ "$USE_CN_MIRROR" = "1" ]; then mirrors="${GH_MIRRORS}"; allow_direct=0; \
        else mirrors=""; allow_direct=1; fi; \
        if [ "$allow_direct" = "1" ]; then set -- ""; else set -- $mirrors; fi; \
        ok=0; \
        for m in "$@"; do \
            u="${m}${base}"; echo "⬇️  cc-switch try: $u"; \
            if curl -fSL --http1.1 --retry 2 --retry-delay 1 --retry-all-errors \
                    --connect-timeout 8 --max-time 300 "$u" -o /tmp/ccs.tar.gz; then ok=1; break; fi; \
        done; \
        [ "$ok" = "1" ] || { echo "❌ cc-switch 下载失败（可 stage-cc-switch.sh 预下载到 downloads/ 或 --build-arg GH_PROXY=<镜像前缀> 重试）"; exit 1; }; \
        echo "${CC_SWITCH_ASSET_SHA256}  /tmp/ccs.tar.gz" | sha256sum -c - || { echo "❌ cc-switch sha256 mismatch"; exit 1; }; \
    else \
        echo "⚠️  手动构建回退：无 resolver 校验（aisc build 才有 sha256 pin）"; \
        base="https://github.com/SaladDay/cc-switch-cli/releases/download/${CC_SWITCH_VERSION}/cc-switch-cli-${CC_SWITCH_VERSION}-linux-${cs_arch}-musl.tar.gz"; \
        if [ -f /opt/aisc/gh-mirrors.proxy ] && [ "$(cat /opt/aisc/gh-mirrors.proxy)" = "1" ]; then mirrors="$(tr '\n' ' ' < /opt/aisc/gh-mirrors.healthy 2>/dev/null || true)"; allow_direct=0; \
        elif [ -n "${GH_PROXY:-}" ]; then mirrors="${GH_PROXY}"; allow_direct=0; \
        elif [ "$USE_CN_MIRROR" = "1" ]; then mirrors="${GH_MIRRORS}"; allow_direct=0; \
        else mirrors=""; allow_direct=1; fi; \
        if [ "$allow_direct" = "1" ]; then set -- ""; else set -- $mirrors; fi; \
        ok=0; \
        for m in "$@"; do \
            u="${m}${base}"; echo "⬇️  cc-switch try: $u"; \
            if curl -fSL --http1.1 --retry 2 --retry-delay 1 --retry-all-errors \
                    --connect-timeout 8 --max-time 300 "$u" -o /tmp/ccs.tar.gz; then ok=1; break; fi; \
        done; \
        [ "$ok" = "1" ] || { echo "❌ cc-switch 下载失败（可 stage-cc-switch.sh 预下载到 downloads/ 或 --build-arg GH_PROXY=<镜像前缀> 重试）"; exit 1; }; \
    fi; \
    tar -xzf /tmp/ccs.tar.gz -C /tmp; \
    mv /tmp/cc-switch /usr/local/bin/cc-switch-real; \
    chmod +x /usr/local/bin/cc-switch-real; \
    rm -f /tmp/ccs.tar.gz; \
    /usr/local/bin/cc-switch-real --version

# ==========================================
# b17: zsh 官方源码编译（官方只发布源码 tarball，无预编译 release）
#   ZSH_VERSION 对应 zsh.org/sourceforge 的 zsh-<ver>.tar.xz；校验 size+sha256
#   后 ./configure && make && make install 到 /usr/local，`zsh --version` 即 pin
#   版本。源码 tarball 与架构无关，单一 checksum/size 覆盖 amd64/arm64。
#   编译期临时装 build deps，装完 purge；仅保留运行时 libncursesw6/libtinfo6。
#   支持 container/downloads/ 预置（COPY 到 /tmp/dl/ 后离线构建）。
# ==========================================
ARG ZSH_VERSION=5.9.2
ARG ZSH_SRC_SHA256=36fa734374b44783582cec09bcd67822e2f992c779ec1624ab5596df078d2f81
ARG ZSH_SRC_BYTES=3439480
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends build-essential libncurses-dev xz-utils \
        libncursesw6 libtinfo6; \
    zsh_src="zsh-${ZSH_VERSION}.tar.xz"; \
    zsh_preset="/tmp/dl/${zsh_src}"; \
    if [ -f "$zsh_preset" ]; then \
        echo "📦 使用本地预置 zsh 源码: ${zsh_src}"; \
        cp "$zsh_preset" /tmp/zsh.tar.xz; \
        rm -f "$zsh_preset"; \
    else \
        zsh_urls="https://www.zsh.org/pub/${zsh_src} https://downloads.sourceforge.net/project/zsh/zsh/${ZSH_VERSION}/${zsh_src}"; \
        ok=0; \
        for u in $zsh_urls; do \
            echo "⬇️  zsh try: $u"; \
            if curl -fSL --http1.1 --retry 2 --retry-delay 1 --retry-all-errors \
                    --connect-timeout 8 --max-time 300 "$u" -o /tmp/zsh.tar.xz; then ok=1; break; fi; \
        done; \
        [ "$ok" = "1" ] || { echo "❌ zsh 源码下载失败（可预置 ${zsh_src} 到 container/downloads/ 后重建）"; exit 1; }; \
    fi; \
    actual_bytes="$(stat -c%s /tmp/zsh.tar.xz)"; \
    [ "$actual_bytes" = "$ZSH_SRC_BYTES" ] || { echo "❌ zsh source size mismatch: expected ${ZSH_SRC_BYTES}, got ${actual_bytes}"; exit 1; }; \
    echo "${ZSH_SRC_SHA256}  /tmp/zsh.tar.xz" | sha256sum -c -; \
    rm -rf /tmp/zsh-build; mkdir -p /tmp/zsh-build; \
    tar -xJf /tmp/zsh.tar.xz -C /tmp/zsh-build --strip-components=1; \
    cd /tmp/zsh-build; \
    ./configure --prefix=/usr/local; \
    make -j"$(nproc)"; \
    make install; \
    cd /; rm -rf /tmp/zsh.tar.xz /tmp/zsh-build; \
    apt-get purge -y --auto-remove build-essential libncurses-dev; \
    rm -rf /var/lib/apt/lists/*; \
    /usr/local/bin/zsh --version | grep -F "${ZSH_VERSION}"

# ==========================================
# v2.1.8 T2: yazi 文件管理器（静态二进制，GitHub release，CN mirror fallback）
# T8e (2.1.9 D-9): 对齐 mihomo 的 downloads/ 预置模式；本段是 /tmp/dl 的最后
#   消费者，负责最终清场（geodata 段不再整删，见 T8c 注）。
# ==========================================
ARG YAZI_VERSION=26.9.1
RUN set -eux; \
    arch="$(dpkg --print-architecture)"; \
    case "$arch" in amd64) yazi_arch=x86_64-unknown-linux-musl;; arm64|aarch64) yazi_arch=aarch64-unknown-linux-musl;; *) echo "unsupported arch $arch for yazi"; exit 1 ;; esac; \
    yazi_preset="/tmp/dl/yazi-${yazi_arch}-v${YAZI_VERSION}.zip"; \
    if [ -f "$yazi_preset" ]; then \
        echo "📦 使用本地预置 yazi: $(basename "$yazi_preset")（期望 arch: ${yazi_arch}）"; \
        cp "$yazi_preset" /tmp/yazi.zip; \
        rm -f "$yazi_preset"; \
    else \
        yazi_base="https://github.com/sxyazi/yazi/releases/download/v${YAZI_VERSION}/yazi-${yazi_arch}.zip"; \
        if [ -f /opt/aisc/gh-mirrors.proxy ] && [ "$(cat /opt/aisc/gh-mirrors.proxy)" = "1" ]; then yazi_mirrors="$(tr '\n' ' ' < /opt/aisc/gh-mirrors.healthy 2>/dev/null || true)"; allow_direct=0; \
        elif [ -n "${GH_PROXY:-}" ]; then yazi_mirrors="${GH_PROXY}"; allow_direct=0; \
        elif [ "$USE_CN_MIRROR" = "1" ]; then yazi_mirrors="${GH_MIRRORS}"; allow_direct=0; \
        else yazi_mirrors=""; allow_direct=1; fi; \
        if [ "$allow_direct" = "1" ]; then set -- ""; else set -- $yazi_mirrors; fi; \
        ok=0; \
        for m in "$@"; do \
            u="${m}${yazi_base}"; echo "⬇️  yazi try: $u"; \
            if curl -fSL --http1.1 --retry 2 --retry-delay 1 --retry-all-errors \
                    --connect-timeout 8 --max-time 300 "$u" -o /tmp/yazi.zip; then ok=1; break; fi; \
        done; \
        [ "$ok" = "1" ] || { echo "❌ yazi 下载失败（可 bash scripts/stage-npm.sh 预下载 yazi 到 downloads/ 后重建，或 --build-arg GH_PROXY=<镜像前缀>）"; exit 1; }; \
    fi; \
    unzip -o /tmp/yazi.zip -d /tmp/yazi-extract; \
    mv "/tmp/yazi-extract/yazi-${yazi_arch}/yazi" /usr/local/bin/yazi; \
    chmod +x /usr/local/bin/yazi; \
    rm -rf /tmp/yazi.zip /tmp/yazi-extract /tmp/dl; \
    /usr/local/bin/yazi --version

# （v2.1.8 曾内置 ble.sh；2.1.9 D-1 修订移除——attach 冻结 Workbench PTY 链，
#  幽灵文本由 zsh 套件交付。诊断存档 docs/archive/2.1.8-dev-plans/decisions.md）

COPY container/cc-switch-wrapper /usr/local/bin/cc-switch
RUN sed -i 's/\r$//' /usr/local/bin/cc-switch \
    && chmod +x /usr/local/bin/cc-switch

COPY container/lib/cc_switch_preset_providers.py /usr/local/bin/lib/cc_switch_preset_providers.py
COPY container/lib/default_mcp.py /usr/local/bin/lib/default_mcp.py
# Stage 8c (D8-06): the DeepSeek preset consumes this official-docs fixture
# at runtime — models/endpoints/[1m] rules never live in code.
COPY container/lib/deepseek-official-facts.json /usr/local/bin/lib/deepseek-official-facts.json
# 复测第 2 轮（2026-08-21）：claude 的 provider switch 整文件替换 settings.json，
# 每条 claude settings_config 都要带非 env 基模板（statusLine/enabledPlugins），
# 否则切换即抹掉用户插件/状态栏。preset 模块在运行时读取本文件。
COPY container/claude-settings.json /usr/local/bin/lib/aisc-claude-settings-base.json

# v2.1.8 T1: optional agent instructions template (AGENTS.md). Entrypoint
# copies to /root/AGENTS.md ONLY if the user doesn't have one; disable with
# AISC_AGENT_INSTRUCTIONS=off.
COPY container/agent-instructions.md /usr/local/share/aisc/agent-instructions.md

# v2.1.8 T2: AISC-managed bashrc (recursion-guarded, HISTFILE, ble.sh behind
# experiment gate, SQLite hook via Python helper) + the /root/.bashrc shim
# that sources it (tmux sub-shell closure). The helper lives in lib/.
COPY container/aisc-bashrc /usr/local/share/aisc/bashrc
COPY container/aisc-zshrc /usr/local/share/aisc/zsh/.zshrc
COPY container/lib/aisc_bash_history.py /usr/local/bin/lib/aisc_bash_history.py
RUN echo '# >>> aisc managed >>>' >> /root/.bashrc \
    && echo 'if [ -f /usr/local/share/aisc/bashrc ] && [[ $- == *i* ]]; then' >> /root/.bashrc \
    && echo '    source /usr/local/share/aisc/bashrc' >> /root/.bashrc \
    && echo 'fi' >> /root/.bashrc \
    && echo '# <<< aisc managed <<<' >> /root/.bashrc

# Stage 8b (CS-02): provenance labels — the resolver receipt baked into the
# image. Empty on manual builds (only the legacy version ARG is set).
LABEL org.aisc.cc-switch.version="${CC_SWITCH_RESOLVED_VERSION}" \
      org.aisc.cc-switch.commit="${CC_SWITCH_RELEASE_COMMIT}" \
      org.aisc.cc-switch.asset-sha256="${CC_SWITCH_ASSET_SHA256}" \
      org.aisc.build-manifest="${CC_SWITCH_BUILD_MANIFEST}"

# 设置入口点
ENTRYPOINT ["entrypoint.sh"]

# 默认执行指令
CMD ["claude"]
