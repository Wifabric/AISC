# T09 · Codex 原文与附件

2026-12-28 · Windows · 分支 `2.2.3-b2-t09`，基点 `313bb8022788af778550e626d66990da468e8f87`。实现与本记录同批提交。Workbench 2.2.2，CLI 0.3.2，Python 3.12，Node 22，Rust 1.100。按 [T09](../../owners/wangyuncepu/tickets/T09.md)、[SPEC B](../../SPEC.md) 和 [D-200](../../../../DECISION.md#d-200--batch-2-协议-4-增量扩展) 验证。工作树初始化、基点及源码路径复核通过。

## 开发验证

- 已有脱敏样本 codex_normal.jsonl 来自 Codex 0.150.1，v2.2.2 和本树 Git blob 均为 `f73880f2`。独立会话的列表、读取来自同一临时数据根，读取前后逐字节比对原文件。
- 隔离复核使用一次性 `super-claude:latest`（镜像 `ef2baa4dbfbf`），禁用拉取和外部网络。Codex 0.177.4 在容器内临时 HOME 执行 exec，模拟上游仅监听容器回环地址。普通引用、合成技能和 1×1 PNG 三次均收到 POST /v1/responses，进程退出 0。两版均记录 response_item 与 event_msg.item_completed.UserMessage，消息 ID 不同，回合 ID 一致。新版技能带 skills.selected_skill_instructions，图片位置在 local_image，原图在 input_image。已将图片场景去掉时间及非必要字段、改写 ID，保留为 [codex_image.jsonl](../../../../../../../tests/fixtures/conversation/codex_image.jsonl)。旧式 event_msg.user_message、分离命令、独立文本、同文重复和缺损输入另用合成样本。

| 入口 | 首测 | 复测 |
|---|---|---|
| Python 列表、读取，H01–06、H09–12、H14–15 | 用户事件无法列出，真实记录无 input，附件丢失位置，旧命令残缺，同回合冲突 ID 吞掉另一条发送 | 87 项通过。保留 Markdown、路径、多行、参数、重复输入与附件顺序。识别显式上下文，技能按来源归属，保留用户标签。分支、原生 ID、压缩和损坏记录对照通过 |
| Workbench 读取 | 图文顺序为正文在前，旧端未提示 | 使用源码 CLI 列表与读取、Pinia 和 Vue 预览验证真实格式，图片恢复到正文之前。列表和预览保留旧端标题及正文，并标明可能缺失及升级提示 |
| 协议 4 | 版本能力快照缺少 conversationInput，旧端无兼容判断 | Rust 会话 7 项，Python CLI 快照和 serve 37 项、23 个子项通过。按响应所属实际会话核对 v1，未知值或缺失按旧格式只读展示，旧字段可读 |

测试入口为 `python -m pytest tests/test_conversation_codex_inputs.py tests/test_conversation_inputs.py tests/test_conversation.py tests/test_cli_fixtures.py tests/test_serve_cli.py`、`cargo test --lib conversation::tests`、Vitest 的 conversationCli、conversationViewer、workRecordsView。门禁使用 `pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base 313bb8022788af778550e626d66990da468e8f87`。

### 交叉复验

- 使用同一份 codex_normal.jsonl，对 v2.2.2 与本树源码分别启动真实 `serve --stdio`。两端均为协议 4，列表和读取请求 ID 对应，标题与首问均为 test，旧端无能力及 input，新端均有，原件字节不变。
- 另在上述断网容器挂载只读源码，以合成技能与图片同次发送。完整原始会话读出一条原文、一条归属明确的技能和一条回复，首图为历史嵌入字节，文本无图像包装标签。原始文件读取前后 SHA-256 均为 `a9a4452d6d573553b1a466352b93960d3ebf05149cc0e155a9696d715960c199`。补验移去完成事件的单一来源时，首测发现图片包装标签进入标题，按原生三块结构及类型识别后复测通过。
- 前端定向 6 文件 107 项通过，含 tokens、layerContract 与 workspaceExplorer，vue-tsc 无报错。额外运行仓内供应商布局对照，默认 5173 已占用，仅在运行时改用 31509，24 组通过。
- 首次门禁 `12dd225a353b` 期间独立文档检查发现新 JSONL 尚未加入索引，另补了上述单来源测试及修正。因输入发生变化，该次不作为通过证据。其 Python 全测还检出 P02 对 ready 能力集合的严格对照缺少 conversationInput，首测 1 项失败。后续已启动的 acfd7158babe 也未含修正，均保留原日志。按 D-200 同步 P02 检查器与独立对照值，维持严格相等，tests/test_p02_probe.py 定向 30 项通过。最终门禁将 Vitest 并发限制为 3。

## 门禁结论

实现提交 `b04437a7a769868e30d8e4f929473d275f27fd3c`。前两次运行均因输入变更记为 UNKNOWN。第二次 Python 失败的 7 项均为加载了不同时点能力集合的 P02 对照。固定输入的 `10bf9e1fa807` 最终 PASS，耗时 495.47 秒，日志摘要 `e62b4165057972b80c1f5e3e4598b751635569f660a725dfaad7fcb6ad720bd3`。Python 2,651 项通过、76 项跳过、2 项预期失败，另有 298 个子项通过。Rust 444 项通过、5 项忽略，Vitest 118 文件 1,131 项通过，类型和计划一致性检查通过。i18n 保留既有孤立键提示。此后仅补本节，单独按实现提交检查文档增量。

## 缺项

Workbench 端仅在 Tauri 调用边界转接到源码 CLI。Rust 单独核验新旧端字段，不使用真实 SSH 或用户凭据。历史旧版仅验证可取得的冻结样本及合成缺损记录。折叠、全文分页、性能、Markdown 往返由 T10–12 继续。安装版 WebView、完整中英文矩阵和主开发手测待 Preview V10、V12、V13。
