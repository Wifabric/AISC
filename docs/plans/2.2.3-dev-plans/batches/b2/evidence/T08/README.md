# T08 · Claude 工作记录原始输入

2026-12-28 · Windows · 基点 `d9baf1ce0bda97077c44a52dca992301db2f7d29` · 工单分支 `2.2.3-b2-t08`。本记录随实现提交，版本事实源仍为 Workbench 2.2.2、CLI 0.3.2。使用 Python 3.12、Node 22、MSVC Rust 1.100。已核对源码来自工单工作树。第一次仅检查缺少依赖，按仓内脚本初始化后再次检查通过。

## 开发侧结果

按 [T08](../../owners/wangyuncepu/tickets/T08.md) 和 [SPEC B](../../SPEC.md) 用临时工作区及独立 AISC_DATA_ROOT。测试读取前后逐字节对比原始 JSONL。仓内早期脱敏样本 claude_normal.jsonl 源自 `5755b392`，与 v2.2.2 的 Git blob 同为 `a4214d13`，含 Claude 2.1.251 SDK 初始化。命令、参数、分支、重复、技能、损坏与附件对照为合成数据。

| 入口 | 首测 | 复测 |
|---|---|---|
| Python 列表与读取，H01–04、H06、H09–12、H14–15 | 标题泄出命令标签，SDK init 抢占首问，分离参数未关联，纯技能无标题，超长原文字段绕过预览上限，侧分支抢占父会话 ID | 76 项通过。首问命令与参数同屏，保留缩进、重复发送与附件顺序。可靠标识才关联，侧分支不影响主线父会话，损坏保留可读部分，预览元数据遵循既有上限 |
| Rust ConversationReadResult | input 往返变为 null | 6 项通过。扩展保留，旧消息不添加字段 |
| Workbench 真实列表和读取命令到 Pinia、预览组件 | 三次发送混成一个问题 | 18 项通过，含 token 和分层契约。分为三次输入，附件夹在前后文本之间，分别显示还原、原文、缺失。vue-tsc 通过 |

Python 首次扩跑遇 Windows 路径过长，改用独占短临时目录后通过。全局 npx.cmd 缺 npm 模块，改用工作树本地 Vitest，另在 Git Bash 用 npx 复测契约 7 项通过。复验入口为 `python -m pytest tests/test_conversation_inputs.py tests/test_conversation.py`，Rust 侧 `cargo test --lib conversation::tests`，前端 `vitest run src/features/history/__tests__/conversationCli.test.ts src/features/history/__tests__/conversationViewer.test.ts src/lib/__tests__/tokens.test.ts src/domain/__tests__/layerContract.test.ts` 和 `vue-tsc --noEmit`。

## 范围和未验

Workbench 测试只在 Tauri 原生调用边界转接至源码 CLI，Rust 序列化另测。未运行已安装 WebView、真实个人记录、线上供应商、实际引擎恢复或完整双语矩阵。旧格式只覆盖可取得的冻结样本。T09 补 Codex 及双端能力声明，T10–12 补折叠、全文分页、性能及 Markdown 往返。Preview V10、V12、V13 与主开发签收仍待独立验收。

范围门禁以最终文件运行 `pwsh -File scripts/agent-gates.ps1 -Scoped -Base d9baf1ce0bda97077c44a52dca992301db2f7d29`。首次运行 694b2b24b248 期间自审发现侧分支问题并修正，该次输入已变化，不作为通过证据。
