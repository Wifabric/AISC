# T12 · Markdown 往返与只读副本

2026-12-28，Windows 开发机，分支 2.2.3-b2-t12，基点 0a15d10f3fc662d22682acfb6d51af79203efc22。Workbench 2.2.2、CLI 0.3.2 的活动开发源码，Python 3.12.7、Node 22、Rust 1.100.1。确认工作树、分支、解释器及源码来源，初始化及 check-only 通过。按 [T12](../../owners/wangyuncepu/tickets/T12.md)、[SPEC B](../../SPEC.md)、D-89、D-195 和 D-200，使用独立临时数据根与合成或已有脱敏格式。

## H17、H18 首测与复测

| 入口 | 首测 | 复测 |
|---|---|---|
| Python 列表、读取、改名、删除、preflight 与会话启动 | Claude 副本标为可恢复，Codex 外部文档导入后列表丢失。显式标题未持久化 | 两端副本落在数据根 imports 下，独立 UUID，仅可阅读与管理。preflight 和携带工作区的 session open 均在启动前拒绝 |
| Claude → Claude、Claude → Codex、Codex → Codex、Codex → Claude | Claude 命令与参数被拆分，Codex 用户事件丢失。均无折叠 | 各走源端至目标端再回源端两次导出导入。27 万字参数逐页读取，不重复。技能只出现一次，标记小于千字符。对照角色、类型、阶段、附件顺序、关联、还原程度与原文件字节。旧预览和 latest 分页各验 |
| 旧标记、普通文档和损坏输入 | 首版拒读旧标记，部分无效类型、重复字段及空值标记未被识别 | 旧标记兼容，外部文档单条，正文示例及围栏不误拆。新版按长度分帧，坏标记报错且无部分副本。正文 HTML、折叠区、附件和标记分别验证转义或脱敏 |
| Workbench 导入导出、关联与真实 CLI | 缺少目标选择，运行中标签把导入副本认作唯一新会话。首轮跨层夹具缺少 work_record_reconcile | Vue 和 Pinia 经 IPC 边界调用实际源码 CLI，四路径逐页导出，导入后点击副本重读并展开历史技能。副本禁止续接和派生，不参与新标签匹配。补接实际 reconcile 后 5 文件 83 项通过，含 token 和分层契约。vue-tsc 通过 |
| Rust 请求检查 | 缺能力仍允许旧对端执行导入导出 | 现有协议 4 请求检查实际对端 conversationInput 及 conversationPaging。普通旧端只读保留。cargo test --lib conversation::tests 9 项通过 |

定向入口为 tests/test_conversation.py，前端为 conversationCli、workRecordsView、runtimeTabs、tokens、layerContract。首次手工临时目录触发 Windows 路径过长，扩展路径又影响 SQLite URI，改用开发验证约定 C 盘 pt 下全新短路径。会话模块复测 80 项通过。全局 npx.cmd 的 npm 缺依赖，直接以 Node 执行仓内 Vitest 和 vue-tsc。

## 范围

Workbench 测试替代原生对话框及 IPC 壳，CLI 读取和写入实际执行。安装版、中英文界面、个人历史及主开发手测留给 Preview V10、V12、V13。未运行日常容器、虚拟机或发布流程。旧格式缺少明确长度，文件首部和围栏外空行处的合法旧标记按原格式解释。新版导出每页最多 256000 字符，以完整 JSONL 行为读取单位，单行可超过窗口。导入沿用现有整文件 stdin。
