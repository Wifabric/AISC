# T01 · 首次刷新官方登录

2026-12-28 · Windows x64 · Python 3.12.7 · Node 22 · Vitest 4.1.10 · 工单分支 `2.2.3-b2-t01` 起点 `d9baf1ce0bda97077c44a52dca992301db2f7d29`。沿用 Workbench 2.2.2、CLI 0.3.2 版本文件。[工单](../../owners/wangyuncepu/tickets/T01.md) · [先前诊断](../../04a.md)

## 开发回归

只用临时 SQLite 库、模拟 cc-switch 和合成标记。Workbench 组件通过模拟 IPC 将所选目标传给 `aisc-cc-provider` 命令入口，读取 `aisc-provider-inspect` 的实际状态，再渲染 GuidePane。列表和切换分别从相同的独立样本启动。取消和顶部刷新通过未派发切换确认，普通切回另验真实的临时标记文件。

| 条件和期望 | 首测和复测 |
|---|---|
| Claude 的 default 当前，显式行同时存在，首次确认清除目标并保持直连 | 起点上标记残留，断言失败。修复后目标文件消失，未启用代理，Codex 文件内容不变 |
| 带第三方地址、密钥、模型、非对象 env、其他供应商选择器或损坏 JSON 的 default 保留登录 | 仅按 ID 选行时 6 项失败。增加配置核对后全部通过 |
| 多个当前行或 Claude 显式官方行带第三方地址 | 初测未拦截。现于调用 cc-switch 前报错并保留标记 |
| 两引擎 × default 和显式官方项 × 中英文的 8 组组件回放 | 顶部刷新、取消不触发切换。第一次同意只发一次 official，目标标记消失，另一标记保留，状态从 configured 变为 login_required，并显示对应语言的官方登录按钮 |
| 双引擎从第三方普通切回，保留登录 | 原有切回用例通过，普通行 ID 与重登目标分开 |

- `python -m pytest -q tests/test_cc_switch_provider_adapter.py` 通过 151 项和 17 个子用例。
- 在 workbench 运行 `npx vitest run src/features/ccswitch/__tests__/ccSwitchUiTab.test.ts`。8 组单跑通过，整组初测 83/84，英文 Claude default 引导页出现 unknown。给两个挂载组件显式绑定同一测试实例的 Pinia 后复测 84/84。`npx vue-tsc --noEmit` 通过。
- Windows 工作树首次只读检查缺少依赖连接，按开发验证说明初始化后复查通过。PowerShell 直接调用全局 npx.cmd 遇到 npm 模块缺失，定向复测使用工作树内的 Vitest 和 vue-tsc。

## 补充对照与范围门禁

- 在同一隔离夹具上交叉核对两引擎的默认和显式官方行，分别执行 list、显式行 ID、official，共 12 组。只有 official 后目标标记消失且检查器返回 login_required。其余均保留双标记并返回 configured。
- 另用临时库让 Claude 第三方分别显示为 Claude Official 和 default，Codex 第三方显示为 OpenAI Official，另设 Codex 的 default 携带第三方选择器或密钥。5 组通过，向官方切换均保留原标记内容。
- 实施提交 `d95a8907bbf2432a083660a0b5d49e48eb67a5c8`。提交前运行 `pwsh -File scripts/agent-gates.ps1 -Scoped -Base d9baf1ce0bda97077c44a52dca992301db2f7d29`，记录 `fbe48fc2f786`，PASS，566.83 秒。Python 2,632 通过、76 跳过、2 预期失败、298 子用例通过，排除 integration。Vitest 117 个文件共 1,127 项通过，vue-tsc、614 项校验和与计划一致性通过。既有 i18n 孤立键为非阻断提示，Rust 不在范围内。

## 未验

没有运行安装版、真实凭据、Tauri 传输、真实容器内 cc-switch 切换或终端登录。双语安装版、同包主开发手测及实际引擎对照留给 Preview V06、V12。此处仅记录开发验证，不代签收。
