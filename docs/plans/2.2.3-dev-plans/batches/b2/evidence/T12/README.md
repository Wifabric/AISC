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

## 独立开发验证

- 定向 Python 运行 test_conversation、test_conversation_inputs、test_conversation_codex_inputs、test_conversation_paging、test_session_commands、test_serve_cli 和 test_work_collection，共 202 项及 4 子项通过。该结果包含上述 80 项。
- 在临时目录用 git archive 提取 v2.2.2（579f3c63）的 src/aisc。用旧版真实 CLI 分别导出 Claude 的 4 条和 Codex 的 2 条，在新 CLI 对应应用入口各导入 Claude 和 Codex，再以 v2 返回来源引擎。旧命令和独立参数、相对图片、中文、阶段和文本一致。
- 使用实际 serve --stdio，协议 4，核对两项能力后以 cli 帧传递 argv 与 stdin。每端 4051 条输入，首条含表情、中文、换行和空格共 272000 字符。导出各 4 页，Claude 共 983862 字符，Codex 共 1000066 字符。逐条验证顺序，两端各导入两种目标，latest 页可读，preflight 拒绝，再次导出逐字相等，原文件未改写。截断末尾 4 字符后两端均返回 AISC_ERR_USAGE。
- 逐页压力对照使用 Python conversation_markdown，临时 JSONL 各 5000 行，每条含独立序号和 20800 个英文字母。Claude 原文件 104275000 字节，Codex 104420000 字节。各 410 页，按空行还原每条正文并与构造样本逐条核对，均无丢字重排。每 40 页采一次进程工作集，Claude 24.67–24.91 MiB，Codex 24.89–25.24 MiB。仅代表多行合成导出。

## 门禁与集成

- 代码提交 c6620eb5。Windows 范围门禁 d2cb3c8f2c65，使用初始完整 SHA 为 Base，VITEST_MAX_WORKERS 为 3，483.17 秒 PASS。Python 2682 项和 298 子项通过，76 跳过、2 预期失败。Rust 447 通过、5 忽略。Vitest 118 文件 1137 项通过。vue-tsc、计划一致性通过。安装手测前需重建 sidecar。
- 5e7bdd53 合入集成分支 10cbae04，交集为中英文语言文件，自动合并。对照集成分支，两份文件仅新增导入目标与错误提示。复测 ccSwitchUiTab、workRecordsView、runtimeTabs、tokens、layerContract，5 文件 166 项通过。独立 i18n 检查因既有孤儿键退出 1，与仓库门禁非阻断警告一致，未列出新增键。
- 门禁后的本工单增量仅为本页补充实测结果。再次执行计划一致性与 git diff --check。
