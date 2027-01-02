# T16 · 供应商重连和终端连续性

[Windows 复验通过](#2027-01-02-windows-复验) · [D-205 验收范围](../../acceptance.md)。下文按时间保留原始失败与定位对照。

2026-12-28 · [#192](../../owners/wangyuncepu/tickets/T16.md) · [SPEC A、C](../../SPEC.md) · D-38、39、93、166、195。分支 `2.2.3-b2-t16`，基点 `33c907defe56e525ed5909be6b233d68f86fcc29`，版本文件 Workbench 2.2.2、CLI 0.3.2。仅测试和本记录。

Windows x64，Node 22.24.0、Python 3.12.7、Docker Desktop Linux 29.10.1。两个独立的 `super-claude:latest`（ef2baa4dbfbf）断网一次性容器，各有独立工作区、运行时、历史、cc-switch 5.13.0、Claude Code 2.1.346、Codex 0.177.4。只读挂载 Linux 工具、适配器和测试材料。身份、消息和上游均为合成数据。未使用虚拟机、日常容器或真实凭据。

```powershell
. ./scripts/agent-env.ps1
$env:AISC_RESUME_BUNDLE = $bundle
Set-Location workbench
node src/features/terminal/__tests__/resumeView.mjs
node src/features/terminal/__tests__/nativeContinuity.mjs
node src/features/terminal/__tests__/recovery.mjs --pty
```

`$bundle` 指向随包 Linux x64 下载目录。独立运行上述入口，范围门禁本身不运行此项。

## 开发侧接线

[测试页](../../../../../../../workbench/src/features/terminal/__tests__/nativeContinuity.html)在无头 Chromium 挂载 Vue、Pinia、TabBar、PaneTree、Terminal 和 CcSwitchUiTab。[场景](../../../../../../../workbench/src/features/terminal/__tests__/nativeContinuity.mjs)点击标签和供应商卡片、向 xterm 输入。沿用 [T05](../T05/README.md) 真实包装器、供应商适配器和本地 HTTP/TLS 上游。独立 [PTY 桥](../../../../../../../tests/integration/docker/native_continuity.py)在启动、调整窗口、读写、终止和重开时操作真实进程。接收方按带工具的用户轮标记单独计数，核对身份、次序、原生对话及实际进程。

替代层为 Tauri 传输、对话框、历史预检和登录状态。部分恢复时仅在测试页对指定两次 open_session 分别模拟拒绝和退出 7，后者构造已退出未关标签。显示异常使用 [T15](../T15/README.md) 的 CDP 单次写故障。常规正常退出由 PTY 等待实际子进程，按既有约定自行关页。

## 首测

- 原 [T15 标签夹具](../../../../../../../workbench/src/features/terminal/__tests__/recoveryTabs.html)初始只有 Bash，Claude 标签数为 0。接入 PTY 后单轮成功，末行断言先因仅有短回复失败，改为长回复后通过。初始双引擎数据库在启用统一历史后才准备 Codex 默认项，临时配置遭密钥检查拒绝。对齐 T05，先准备 Codex 默认项再启用统一历史，未放宽认证判据。
- 首轮诊断遇到并发端口占用、分屏抢在异步开页前、选择器名称含空格、切换工作区后旧启动提示移出视口。允许回环端口自动选择，等候初始会话，上屏就绪仅针对每个 PTY 的首次输入。保留后续逐轮回复与进程断言。
- 实际产品基线下，Claude 空闲三会话确认切至官方，选择器已显示部分失败和新供应商，成功标签仍停在旧进程退出 143。等候 30 秒未见新首屏。独立[快速复现](../../../../../../../workbench/src/features/terminal/__tests__/resumeView.mjs)在分屏左侧旧 PTY 写两段，新 PTY 写一段，SID 已变化却仍显示旧输出和 user_close。右侧不变且继续显示新输出。重连时 workspaceRuntime 在原 pane 下把 streamCursor 归零，而既有 Terminal 实例继续按旧 consumed 计算新输出起点。仅在 Vite 进程内让终端视图随 PTY ID 更新，左侧立即可见 NEW-A，右侧 DOM 节点保留。

## U-115 对照与复测

临时对照仅在浏览器测试进程内替换 PaneTree 的 Terminal 视图标识，未替换接收方或引擎。Codex 首次复测在输入及切换面板时先后出现等待接收和等待切换超时，保留失败。待标签聚焦及供应商卡片过渡完成后再操作。整轮对照中，两工作区每个编号的工具请求均实收一次，未见身份串用。临时对照共通过两轮，第二轮额外核对部分失败重试前后打开尝试次数从 10 增至 11，Bash 计数 2 → 584。仅作定位对照。

| 位置 | 实收顺序与终端结果 |
|---|---|
| 主工作区 Claude 分屏左侧 | a 11、19、12，官方 13，b 14，热切 a 15，显示恢复 a 16 |
| 主工作区 Claude 其他标签 | a 31，官方重开失败后只重试本标签，官方 32，b 33。另一标签 a 41，模拟重连后退出 7，保留末屏和状态 |
| 主工作区 Codex | a 21、29、22，官方 23，b 24，热切 a 25，显示恢复 a 26 |
| 第二工作区 | Claude a 51、52，Codex a 61、62，切回后仍为各自原进程和对话 |
| 主工作区 Bash | 分屏右侧运行 Bash 递增计数器，保持原 PTY 和 PID |

每个首轮回复 200 行中文，检查可见中文末行、唯一回复标记及原生空闲。19、29 两次由测试上游发送首个 SSE 事件后保持等待，分别在忙碌时点选官方。须提示并保持 a，核对无写入，xterm Ctrl+C 后上游观测连接取消，12、22 由原进程完成。空闲互切分别确认 3、2、1、1 条对话。确认重连换 SID 和 PID，保留原生 ID。第三方热切和单次写故障后仍为原 SID、PID 和原生 ID。显示恢复重新创建 xterm，实收仍各一次。总打开尝试 15 次，供应商写入 6 次。最后向 Codex、Claude 发 /exit，包装器记录与子进程均为 0，两个对应窗格自行关闭。

## Linux 对照和缺项

原基线重跑 T15 的 recovery.mjs --pty，通过 DOM 和 WebGL 两组 Linux PTY 对照。两组中文 1 至 40000 逐行匹配，固定末标 END=42，实际正常退出 0、指定退出 7、中断退出 130。对照与本次双引擎的交互中断、正常退出分列。真实引擎测试只覆盖 DOM。未执行引擎异常断开、安装版、物理按键、真实 Tauri IPC 或主开发手测。Preview V06、V11、V12 负责双语、渲染器完整轮次与安装版，P01 交互体验另见 V14。保留 [Batch 1 T01](../../../b1/owners/wangyuncepu/tickets/T01.md) 和 U-112 的未签收状态。

## 修复前交付状态

U-115 待裁，产品未改。原分支重连后新输出不可见，验收仍为 FAIL。临时测试入口均已清除。

## 范围门禁与集成复验

测试提交 `df5237f2c45f302d5b07a75762b988e4328f4e00`。在本树设置 `$env:VITEST_MAX_WORKERS='3'`，执行 `pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base 33c907defe56e525ed5909be6b233d68f86fcc29`。

- `10feedeb01b4` 首轮 FAIL。Python、Vitest、类型检查通过。四个新测试文件未暂存，计划检查不能从 Git 索引解析对应链接。暂存后单跑计划检查通过。按 T07 调度入口要求增加末行成功标志，只有所有断言通过且两个容器正常结束才打印。
- `1aa70739464f` 重跑 PASS，382.39 秒。Python 2691 通过、76 跳过、2 项预期失败、298 个子测试通过。Vitest 118 文件 1147 项通过，另 1 文件 2 项跳过。vue-tsc 和计划检查通过。保留既有 jsdom Canvas 提示和孤立翻译键。范围未选 Cargo。
- 合入 `4b0906698d0e5bee57f8bce10367a486f57616ac` 得 `f4ea7bb6b86496f122ad73539f9b6ae48781dd1a`。快速复现仍为 FAIL，NEW-A 等待 1500 ms 未见，临时视图标识对照 PASS。完整脚本第一次复跑在页面初始化时超时，未开始会话。重跑两引擎均通过忙碌阻止和中断，再次切至 Claude 官方时已显示实际供应商与部分失败提示，脚本先检查模拟退出标签，可见 code 7，但未见新 PTY 首段 FIXTURE EXIT，30 秒超时，仍为 FAIL。临时对照下 18 + 4 个带标记请求按表实收，双引擎中断、退出和显示恢复通过，Bash 计数 1 → 595，脚本最后输出 `native continuity PASS`。诊断过程中未改产品文件，结束后删除临时测试入口。
- 范围门禁通过只证明所选自动检查通过。独立运行的两个 T16 场景因 [U-115](../../../../DECISION.md) 失败。门禁后只补录本段证据，单独执行差异检查与计划一致性检查。

## 2026-12-31 Linux 复验（U-115 局部修复后，未正式签收）

### 基点与改动

- 独立 worktree `u115`，分支 `2.2.3-b2-u115`，基点/HEAD 为 `2f61a7cf1044ab8325dd90f591a23ac548ec4aa9`。`bash scripts/setup-subagent-worktree.sh --check-only origin/2.2.3-wangyuncepu-integration` 核对 HEAD 与远端集成分支 tip 左右计数为 `0 0`；随后用不带 `--check-only` 的同分支脚本软链主树 `workbench/node_modules` 准备依赖。
- 产品改动（本记录追加时未提交，工作区仅此一个受控文件，`+1/-1`）：`workbench/src/features/terminal/PaneTree.vue` 第 155 行 `<Terminal>` 增加 `:key="paneRuntime?.sessionId ?? undefined"`。同一 PTY 会话期间 `sessionId` 不变，组件继续复用；重连换 SID 时只重挂载对应窗格的 `Terminal`，使其视图内 `consumed` 从新会话流状态重新建立，避免复用旧消费位置漏掉新首屏。
- `resumeView.mjs`、`nativeContinuity.mjs`、`nativeContinuity.html` 等原始测试入口均未修改。上文历史 Windows 首测 FAIL、T07 `continuity-timeout`、临时对照与旧范围门禁记录全部保留，本节不改写历史 FAIL，也不替代主开发的正式裁定、U-115 核销或 Preview/安装版签收。

### 前后结果

- 本次修前只复跑了快速入口，未重跑修前完整连续性脚本。在 `workbench/` 下以 Node `v22.23.2` 运行 `node src/features/terminal/__tests__/resumeView.mjs`：FAIL，退出码 1，左侧 `NEW-A` 等待 1500 ms 超时（`Timeout 1500ms exceeded`），与 U-115 漏新首屏现象一致。修前 `nativeContinuity.mjs` 结论沿用本节上方历史 FAIL。
- 修后在 `workbench/` 下运行原始两个入口（`nativeContinuity.mjs` 未加 `--isolation` 或 `--exchange-keys` 参数，这两个专项变体本次未执行、不计结论）：
  - `node src/features/terminal/__tests__/resumeView.mjs`：PASS，退出码 0，输出 `New PTY first output visible, split peer intact`。左侧可见 `NEW-A`、无 `OLD-` 与 `Session exited` 残留；右侧 bash 原 SID 收到并显示 `PEER-B`，重连前取得的右侧 DOM 节点引用在重连后仍 `isConnected`；页面 `pageerror` 数组为空。
  - `node src/features/terminal/__tests__/nativeContinuity.mjs`（`AISC_RESUME_BUNDLE` 指向下方临时 bundle）：PASS，退出码 0，输出 `native continuity PASS`。脚本断言全部通过：主工作区 `arrivals` 18 条（轮次 11、21、31、41、29、22、19、12、13、32、14、33、15、23、24、25、26、16），另一工作区 4 条（轮次 51、61、52、62），两个工作区的实收序列均与预期逐项一致。重连确认换 SID 与 PID 且保留原生 `conversation_id`；第三方热切和单次 CDP 写故障恢复后保持原 SID/PID；模拟重开失败的标签点击重开后单独恢复；`codex` 与 `claude` 发 `/exit` 后子进程退出码均为 0 且对应窗格自行关闭；主工作区 Bash 计数日志为 `Bash 1 to 493`（满足脚本末值大于初值加 100 的断言），首尾 `native("bash", false)` 三元组一致，打开尝试总数断言为 15、供应商写入序列断言通过。

### 环境、隔离与替代差异

- 宿主环境：Linux x86_64，Docker Server `29.10.2` 可达。系统默认 `node` 为 `v26.15.1`，运行测试时前置 `PATH=$HOME/.nvm/versions/node/v22.23.2/bin:$PATH` 使用 Node 22（`.nvmrc` 要求 22）。未使用 Windows、WebView2、安装版、真实 Tauri IPC 或真实物理键盘；测试页内 Tauri IPC 为 mock，上游与身份消息均为合成数据。
- 浏览器替代：本机 `playwright` 为 `1.66.0`，其 `browsers.json` 要求 `chromium_headless_shell` 修订版 `1259`，而本机 `~/.cache/ms-playwright` 仅有 `1243`、`1255`、`1260`。未下载浏览器、未改共享 `node_modules`，在 `/tmp/opencode/pw-browsers` 建立隔离目录，将 `chromium_headless_shell-1259` 软链到现有 `chromium_headless_shell-1255`（同时软链 `chromium-1259` 到 `chromium-1255`），以 `PLAYWRIGHT_BROWSERS_PATH=/tmp/opencode/pw-browsers` 运行。实际内核修订版为 `1255` 而非脚本默认期望的 `1259`，属于环境替代差异。
- Bundle 替代与版本核对：`container/downloads` 内有 `cc-switch-cli-v5.13.0-linux-x64-musl.tar.gz` 及 npm 包 `claude-code-2.1.346.tgz`、`codex-0.177.4.tgz`，但缺 `replay_native_switch.py` 安装步骤要求的 `claude-code-linux-x64-2.1.346.tgz` 和 `codex-linux-x64-0.177.4-linux-x64.tgz`。本机 `super-claude:latest` 镜像 ID 为 `213453be3021`（与首测证据所记 `ef2baa4dbfbf` 不同）。使用 `docker create`（`--network none`，不启动容器）加 `docker cp` 从镜像只读提取 `@anthropic-ai/claude-code/bin/claude.exe`（实测 `2.1.346 (Claude Code)`）和 `@openai/codex/node_modules/@openai/codex-linux-x64/vendor/x86_64-unknown-linux-musl/bin/codex`（实测 `codex-cli 0.177.4`），打包为 tar 内成员 `package/claude` 和 `package/bin/codex`（分别匹配安装脚本要求的 `/claude`、`/bin/codex` 后缀），外加从 `container/downloads` 复制的 cc-switch 包，组装到临时目录 `/tmp/opencode/u115-bundle`。三个组件版本与 `config/versions.env` 的 `CLAUDE_CODE_VERSION=2.1.346`、`CODEX_VERSION=0.177.4`、`CC_SWITCH_VERSION=v5.13.0` 一致。打包后曾在 `--network none --pull never` 一次性容器内解包复核两个二进制 `--version` 输出正确。该临时 bundle 在测试完成后已删除。
- 容器与凭据隔离核验：`nativeContinuity.mjs` 固定使用 `docker run -i --rm --pull never --network none --platform linux/amd64`，并通过 `--add-host` 将 `api.anthropic.com`、`chatgpt.com`、`api.openai.com` 映射到容器内 `127.0.0.1` 本地合成上游，不访问外网或真实供应商。挂载（bundle、`container/`、`container/aisc-cc-provider`、`container/lib`、`tests/integration/docker`、`config/versions.env`）全部为 `:ro` 只读；HOME、`.claude`、`.codex`、`.cc-switch` 在一次性容器内临时路径新建，不挂载宿主真实凭据目录。运行前后 `docker ps` 名称与镜像列表 diff 为空（原有 4 个无关容器未受影响），结束后无残留测试容器。全程未修改主 checkout 源文件、未向主树提交、未联网下载依赖。

### 可复用命令与前提

前提：Docker daemon 可达且本地已有 `super-claude:latest`（拉取策略禁用，不自动拉镜像）；`workbench/node_modules` 可解析 `playwright` 和 `vite`；使用 Node 22；Playwright 浏览器路径下有可执行的 `chromium_headless_shell-1259/chrome-headless-shell-linux64/chrome-headless-shell`（标准安装版或用现有缓存建立的隔离 `PLAYWRIGHT_BROWSERS_PATH` 软链目录）；`AISC_RESUME_BUNDLE` 目录含与 `config/versions.env` 版本一致的三个归档：`cc-switch-cli-${CC_SWITCH_VERSION}-linux-x64-musl.tar.gz`、`claude-code-linux-x64-${CLAUDE_CODE_VERSION}.tgz`（内有路径以 `/claude` 结尾的原生可执行文件成员）和 `codex-linux-x64-${CODEX_VERSION}-linux-x64.tgz`（内有路径以 `/bin/codex` 结尾的原生可执行文件成员）。

```bash
cd workbench
export PATH=$HOME/.nvm/versions/node/v22.23.2/bin:$PATH
export PLAYWRIGHT_BROWSERS_PATH=/tmp/opencode/pw-browsers   # 或标准浏览器缓存目录
export AISC_RESUME_BUNDLE=/tmp/opencode/u115-bundle         # 或符合上述三归档要求的目录
node src/features/terminal/__tests__/resumeView.mjs
node src/features/terminal/__tests__/nativeContinuity.mjs
```

### 焦点与门禁边界

- 卸载不关闭 PTY（只读源码核查）：`Terminal.vue` 的 `onBeforeUnmount`（2613–2647 行）仅清理定时器、`ResizeObserver`、window/document 事件监听、滚轮与鼠标选择监听并 `term?.dispose()`，不调用 `closeSession`；因此 Terminal 视图因 `:key` 变化被卸载本身不发起关闭 PTY 的 IPC。
- `termRefs` 与焦点实测（一次性内联 Playwright 脚本驱动 `nativeContinuity.html`，未写入仓库测试文件）：重连换 SID 后，左叶子 `PaneTree` 组件实例 uid 不变（重挂载的是其内部 `Terminal`），左侧新 `Terminal` DOM 元素替换旧元素；左叶子 `setupState.termRefs`（Vue 已解包为 Map）包含左 `paneId` 键，且取到的实例 `$`/`$props` 对应新挂载的左 `Terminal`；调用 `store.setActivePane(tabId, leftPaneId)` 并等待渲染后，调用该左叶子 `focusActivePane()`，`document.activeElement` 为左窗格内的新 `.xterm-helper-textarea`；右侧 bash `Terminal` 根 DOM 节点引用前后相同、组件 vnode key 不变。
- 既有焦点结构边界（非本次改动引入，按 U-115 范围未改）：每个递归 `PaneTree` 实例各自持有一份 `termRefs`，而 `<Terminal>` 只在叶子实例模板中注册 ref。多分屏时根 split `PaneTree` 实例自身的 `termRefs` 为空 Map（实测根 map 键列表为 `[]`），因此 `WorkspaceView.vue` 的 `focusTabTerminal` 若只调用根 `PaneTree` 的 `focusActivePane()`，在多叶分屏树上查不到叶子 `Terminal`；此外 `focusActivePane()` 读取的是当前 `activePaneId`，若重连期间 `activePaneId` 仍指向另一分屏 pane，单叶 `focusActivePane()` 也不会聚焦被重连叶。上述行为修改前后一致。
- 自动检查与门禁（本节文档追加前运行）：
  - 定向契约与组件测试 `npx vitest run src/lib/__tests__/tokens.test.ts src/domain/__tests__/layerContract.test.ts src/features/terminal/__tests__/paneCloseHit.test.ts src/stores/__tests__/paneTree.test.ts`：32 通过、0 失败，退出码 0。
  - Linux 范围门禁：因当前分支相对 `develop` 的 `scripts/gate-scope.sh` 包含 b2 全分支差异而非仅 U-115 改动，使用脚本自带的 `AISC_DOCKER_SCOPE` 文件清单接口将范围限定为 `workbench/src/features/terminal/PaneTree.vue`，执行 `AISC_DOCKER_SCOPE=<scope 清单文件> VITEST_MAX_WORKERS=3 bash scripts/local-gates.sh --scoped`：结果 `LOCAL GATES: PASS`，退出码 0。其中 vitest 118 个文件通过、2 个跳过（1154 项通过、4 项跳过），`vue-tsc --noEmit` 通过，`check-plan-consistency` 输出 `OK`；i18n 孤儿 key 为预存非阻断黄字提示；Python 全测和 Cargo 因 scope 仅含前端文件被脚本按 `--scoped` 规则标 N/A 跳过。
- 本节记录的是文档追加前的那一轮门禁结果；本次证据追加后由主实施者再跑最终门禁并执行提交。安装版（Windows x64 + WebView2 + 真实 Tauri IPC）、物理按键、可见/隐藏窗口下首屏与键盘响应均未在本次 Linux 无头测试中覆盖，仍按 `docs/agents/hidden-dependencies.md` 的安装版验收链路留给 Preview 核验。

## 2026-12-31 本地集成 6c11e5dc 复核

- 集成态验证对象为集成分支 `2.2.3-wangyuncepu-integration` 提交 `6c11e5dc52c47fad97dd8d0c19d382ca42ecb89c`，产品修复已随提交合入，验证期间未引入临时源码变换，起止 Git 工作树干净。先核实 Docker Server `29.10.2` 可达。沿用上一节的隔离环境与替代方式（Node `v22.23.2`、`PLAYWRIGHT_BROWSERS_PATH` 指向缓存 `1255` 替代 `1259` 的软链目录、从本地镜像 `213453be3021` 离线提取匹配版本原生二进制配 `container/downloads` 的 cc-switch 包组装临时 bundle，用后已删除），不重复展开。
- 两个原始入口均未改动，在 `workbench/` 下运行（`nativeContinuity.mjs` 未加 `--isolation` / `--exchange-keys`）：
  - `node src/features/terminal/__tests__/resumeView.mjs`：PASS，退出码 0，输出 `New PTY first output visible, split peer intact`。日志 `/tmp/opencode/u115-integrated-resume.log`，SHA-256 `911a570bc150cc85d73b2f3784d8561c85c9727e04f0dc93b30c6a606d501053`。
  - `node src/features/terminal/__tests__/nativeContinuity.mjs`：PASS，退出码 0，输出 `native continuity PASS`。程序解析日志确认 `arrivals` 为 **18 + 4**：主工作区 18 条（第 6 位为 `codex a 22`，完整序列与节点归属以日志 `arrivals` 数组为准）及另一工作区 4 条（`peerClaude` 51/52、`peerCodex` 61/62），脚本 `assert.deepEqual` 与结束前两组全量比对均通过。Bash 计数 `Bash 1 to 494` 且首尾同 SID/PID；`codex exit 0` 与 `claude exit 0` 自动关页。日志 `/tmp/opencode/u115-integrated-native.log`，SHA-256 `edb5e21050f4ccfabf448f540d35bae9da82bb52dd80176b0940883417d18f33`。
- 隔离与容器核验：仅使用脚本固定的 `--pull never --network none --rm` 断网一次性容器与合成上游/身份，只读挂载，未碰真实凭据；运行前后 `docker ps` 对比既有容器无变化，`super-claude:latest` 无残留测试容器。临时 bundle 用后已清理，两份日志保留在上述 `/tmp/opencode/` 路径。
- 同一集成提交的非 scoped 全量门禁（`bash scripts/local-gates.sh`，日志 `/tmp/opencode/u115-integration-gates.log`，SHA-256 `3e639feee47ebd7fcf75cfbcfffd73f78fd1a913c9c8fb2a8d6c3083fa026d24`）以 `LOCAL GATES: PASS` 结束：Python 2,679 通过/147 跳过/316 子测试通过，Cargo 426 通过/5 忽略，Vitest 118 文件通过 2 跳过（1,154 项通过、4 项跳过），`vue-tsc`、616 项 vendor 校验与 `check-plan-consistency` 均通过；保留既有 Canvas/i18n 非阻断提示。门禁日志生成早于本次文档追加。
- 边界：以上为 Linux 无头 Chromium + mock Tauri IPC 加断网合成容器结果，不代表 Windows、WebView2、安装版或真实 Tauri IPC 链路通过；未执行 `--isolation`、`--exchange-keys` 及发布前完整矩阵，未运行也未声称远端 CI 通过。历史首测 FAIL、`4d883afa` 退出 1 记录和 T07 `continuity.json` FAIL 原样保留，本节不构成正式签收。

## 2027-01-02 Windows 复验

集成提交 `e2eafc46fa6678f56ad10977f80c39747aa744b5` 含 `6c11e5dc` 的 [PaneTree 叶子修复](../../../../../../../workbench/src/features/terminal/PaneTree.vue#L155)。工作树干净，无 Vite 替换。沿用页首命令的环境和原始两个入口，后两组分别给 `nativeContinuity.mjs` 加一个参数。Windows x64、Node 22.24.0、Playwright 1.66.0 默认 Chromium 1259、Docker 29.10.1，随包 Linux x64 Claude 2.1.346、Codex 0.177.4、cc-switch 5.13.0。

| 入口与脱敏结果 | 退出码 | 耗时 | 判据与实测 |
|---|---|---|---|
| [resumeView](windows/resumeView.json) | 0 | 6.375 s | 原 1,500 ms 内换 SID 后出现 NEW-A，无旧输出。另一侧 DOM 节点及 SID 保持，继续显示 PEER-B。 |
| [nativeContinuity](windows/continuity.json) | 0 | 101.406 s | 主工作区 18 次、另一工作区 4 次逐条匹配，接收方和顺序正确，无重发。两引擎均完成中断、重连、热切、原进程显示恢复及退出 0。Bash 计数 2 → 579，SID 和 PID 未变。 |
| [--exchange-keys](windows/exchange-keys.json) | 0 | 32.844 s | 两个工作区的两种引擎共 4 个合成身份错配全部检出。 |
| [--isolation](windows/isolation.json) | 0 | 55.187 s | 暂停期间键入与粘贴均无新增 PTY 字节或上游请求，复核恢复后两工作区全程实收 8 + 4。 |

原始连续性输出 SHA-256 为 `98604f211caa8c766b9e43eef9f30c87aa7e88304b4a0c985f5de6623005e1cd`。将同一输出交给 `scripts/provider-regression.py` 的 `continuity` 与 `write_report` 复算，[T07 单项报告](windows/t07-continuity.json) 为 targeted PASS，22 个回合。此复算不重复计入派发次数。[原失败](../T07/continuity.json)另存，未覆盖。

报告复核时注意行尾。`continuity.json` 中的 `targeted_report_sha256` 对应 Windows 原件（CRLF），为 `975ad7e6d504c1454cf2af38d0e0728584a6bfceb128234e31948d9893bb5641`。Git 按仓库规则以 LF 保存 `t07-continuity.json`，SHA-256 为 `33d0de65e938872caab8b12590378af27b4de4868b986e914afcb3655d8cbcbb`，按 CRLF 还原后摘要与原件一致。

[联验](windows/continuity-containers.json)、[身份对照](windows/exchange-keys-containers.json)、[隔离对照](windows/isolation-containers.json)各使用两个断网一次性容器。逐个核对镜像、当前源码、6 个只读挂载和 3 个回环域名，结束后均已清理。使用真实引擎进程和 PTY、无头 Chromium 的 DOM 终端、模拟 Tauri IPC 与合成上游。未用真实凭据或验收虚拟机。T07 发布前完整矩阵、WebView2 安装版和主开发手测未执行。
