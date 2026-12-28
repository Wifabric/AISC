# T10 · 完整标题与历史技能

2026-12-28 · [#186](../../owners/wangyuncepu/tickets/T10.md) · [SPEC B](../../SPEC.md) · D-81 至 D-88、D-195、D-200。分支 2.2.3-b2-t10，基点 4588c59d84f1f4f47911ac7cb1ae23b09b2abf09。记录随实现提交。Windows，Intel Core i9-9900K，Node 22.24、Python 3.12、Vitest 4.1.10。工作树基点、依赖和解释器来源已核对。

## 首测与复测

使用隔离工作区和临时数据根。以合成 JSONL 和仓内 codex_image.jsonl 运行源码 CLI，模拟 Tauri 原生调用边界，在真实 Pinia、WorkRecordsView 和 ConversationViewer 中操作。剪贴板仅捕获 Tauri 写入参数，不改系统剪贴板。

| 场景 | 首测 | 复测 |
|---|---|---|
| H13、H18 长标题与改名 | 列表进预览缺少查看和复制完整标题的入口 | Claude、Codex 各用 66000 组表情、中文和换行加特殊字符，标题首屏仅有摘要。按需拼齐 5 段，与预期脱敏全文逐字一致。列表内改名后显示和复制脱敏自定义标题，翻回首问及续段后仍为完整原文，原 JSONL 不变 |
| H07、H08 连续和嵌套 | 两端均漏掉父级为技能的子调用。已关联的两次调用在所属问题下没有独立入口。分页技能首段为空 | 同一会话按明确父 ID 链归属，跨会话同 ID 不关联。另一问题插入后仍归原问题。重复、嵌套按记录顺序默认收起，分别展开，首次展开读历史，70000 字符正文分段可达结尾 |
| H09、H12、H18 对照 | 旧端技能展开后 Markdown 产生可点击链接 | 两端纯注入用技能名，未关联技能单独展示。系统上下文不进入技能列表，手写 XML 和 AGENTS.md 保持可见。技能正文按纯文本显示，图片、路径和链接不解析，不调用当前技能。模拟 Bearer 字段在标题、复制、原文和技能正文均为 [REDACTED] |
| 变更与复制 | 未变更刷新会折叠已打开的标题 | 同内容刷新保留展开，续段版本变化即丢弃已读片段、禁用复制并重新取列表和预览 |

## 定向验证

- Python 的 test_conversation、test_conversation_inputs、test_conversation_codex_inputs、test_conversation_paging、test_work_collection 共 133 项通过。按开发指引用独占短临时目录。
- Workbench 的 history 组件和 workRecordsView 共 68 项通过，tokens 与 layerContract 7 项通过，vue-tsc --noEmit 通过。
- 在 workbench 运行 `npx vitest run conversationCli --reporter=verbose --disableConsoleIntercept`。每端将首个技能正文读入，嵌套技能保持展开，首个技能再收起、展开 20 次。从展开点击到 Vue nextTick 后读到历史内容，升序第 19 项为 P95。Claude 3.44 ms，Codex 2.59 ms，均低于 100 ms。该值仅计已加载的 jsdom 交互，不含原生 IPC、磁盘读取和 WebView 绘制。

## 边界

未访问私人记录、线上服务、真实凭据和日常容器。按 D-195，双语安装版、系统剪贴板和主开发手测留 Preview V10、V12、V13。导出和往返的 H18 由 T12 核对。

## 浏览器与范围门禁

- 在工作树内通过 Vite 加载实际列表、预览和样式，Playwright 使用独立 Chromium 160.0.8195.19。模拟 IPC 返回长标题和两个已加载技能，分别在 Claude、Codex 下检查中文、英文以及 414×720、800×600、1440×900 三档窗口。12 组均无横向溢出，标题可纵向滚动，复制参数与原值一致，首个技能展开后第二个保持收起，Escape 正常关闭。每组展开 20 次，从点击到等待两帧并核对正文，各组 P95 为 33.8–34.9 ms。浏览器对照未调用安装版。
- 实现提交 `2e237f02d1a81facb494b322173d7d2959191f13`。以初始基点运行 Windows agent-gates.ps1 -Scoped，VITEST_MAX_WORKERS=3。门禁 `0fad370c8821` 首次 PASS，461.19 秒，日志摘要 `864ab10f134af5beac5d0daf53588e8f58fac3342835effbedf671fbef4635f1`。
- Python 2670 项及 298 个子项通过，76 项跳过、2 项预期失败。Vitest 118 个文件 1136 项通过。vue-tsc 与计划一致性通过。i18n 提示既有孤立键。无 Rust 修改，按范围跳过 Cargo。实现提交后仅补本节，按实现提交复核文档增量。
