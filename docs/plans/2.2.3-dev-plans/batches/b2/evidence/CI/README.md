# Batch 2 · T03 与 T15 集成 CI 复验

分支 `2.2.3-b2-ci`，初始 HEAD 与集成分支均为 `10cbae049ce98adbb552604016ec565f8c95b20d`。Workbench 2.2.2、CLI 0.3.2。对应 [CI 52294202699](https://github.com/Wifabric/AISC/actions/runs/52294202699)。仅改开发验证夹具与本记录。

## T03 · #179 · 两个启动入口修复历史 MCP 配置

[Linux 作业](https://github.com/Wifabric/AISC/actions/runs/52294202699/job/161724891785) 中 codex 与 manual 两个子测试均在启动前返回 1。Docker Server 29.10.1，断网一次性 Linux 容器 `super-claude:latest`（ef2baa4dbfbf），只读挂载源码和单个用例，在仓库根目录执行。

```powershell
docker run --rm --pull never --network none -v "${PWD}/container:/repo/container:ro" -v "${PWD}/tests/test_default_github_mcp.py:/repo/tests/test_default_github_mcp.py:ro" -w /repo/tests --entrypoint python3 super-claude:latest -B -m unittest -v test_default_github_mcp
```

首测仅运行上述模块的 `DefaultGithubMcpTests.test_both_launchers_repair_historical_cc_switch_output_before_exec`，两次均得到 `Could not verify codex provider credentials`。该临时库只有 MCP 表，启动时无法核对当前供应商和回退队列。为本用例补齐 providers、proxy_config 和当前官方供应商行，无需真实登录。保留启动校验、执行前修复与输出脱敏断言，复测完整模块 18 项通过。

## T15 · #191 · 切回已退出标签

[Chromium 作业](https://github.com/Wifabric/AISC/actions/runs/52294202699/job/161724891504) 的 DOM F10 在工作区往返后读屏失败。Windows、Node 22.24.0、Chromium 160.0.8195.19、SwiftShader。原始 recoveryTabs 常速 DOM 六轮通过。为重现过渡期间的点击，只在临时页用 Playwright 的 addInitScript 注入以下动作，沿用 5000 ms 默认时限。

```js
document.addEventListener("focusin", e => {
  if (e.target.closest("[data-name]")?.dataset.name === "other")
    document.documentElement.style.setProperty("--duration-slow", "2500ms");
});
```

首测复现 recoveryTabs.mjs 第 176 行 `focused xterm unavailable`。记录 pointerdown 时发现，另一个工作区的 Bash 按钮仍在退场，按序号点击的两次目标均为 Bash。读屏时焦点在按钮，已退出面板隐藏。测试页沿用 WorkspaceView 的 data-tab，以 TabBar 的 data-tab-id 选择对应标签，逐次确认目标面板可见。未改产品焦点逻辑、读屏、原有断言及超时。相同延长动画条件下，DOM 三轮通过，均核对末屏、退出码 130、打开次数及卸载后监听器清零。

## 定向复验和缺项

- Linux Python 3.11.2。容器未内置 pytest，额外只读挂载本机 pytest 及其纯 Python 依赖和 tests/conftest.py 后运行 `python3 -B -m pytest -p no:cacheprovider tests/test_default_github_mcp.py -q`，18 项、28 个子测试全部通过。再于容器内仅将夹具的官方行替换为缺密钥的第三方行，两个入口均在执行前拒绝并提示核对该行密钥。
- `node --test scripts/acceptance/desktop/screen.test.mjs` 17 项通过。首次直接运行 test:protocol 时本树尚无 dist，等待生产模块超时。按 CI 顺序在 workbench 运行 `npm run build`、`npm run test:protocol`、`node src/features/terminal/__tests__/recovery.mjs --pty` 均通过。构建有动态导入和大分块提示。另按上述延长动画条件复验 WebGL 三轮，全部通过。
- DOM 和 WebGL 均通过断网 Linux PTY 对照，逐行核对中文输出 40000 行，退出码 0、7、Ctrl+C 后 130，切回保留末屏与退出状态。两侧原任务和按键计数符合预期，卸载后 window 监听器 9→0、document 监听器 3→0。
- 本地复验不覆盖远端重新运行、真实 Tauri IPC、硬件 GPU 或系统剪贴板。安装版与主开发手测归 Preview V06、V11、V12。

## 范围门禁

`. ./scripts/agent-env.ps1`，`$env:VITEST_MAX_WORKERS='3'`，`pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base 10cbae049ce98adbb552604016ec565f8c95b20d`。门禁 `3782f46c315d` 首轮 PASS，439.77 秒。Python 2678 通过、298 个子测试通过、76 跳过、2 项预期失败。Vitest 118 文件 1138 项通过，vue-tsc 与计划一致性通过。未改 Rust，Cargo 未入范围。已有 i18n 孤立键和 jsdom Canvas 提示未阻断。门禁后仅补录本次复验及门禁结果，另核暂存差异和计划一致性。
