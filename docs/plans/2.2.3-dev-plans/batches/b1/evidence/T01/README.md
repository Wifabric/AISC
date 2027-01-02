# T01 · serve 输入隔离

2026-12-25，Windows 原生，Python 3.12.7，CLI 源码 0.3.2，协议 4，Docker Server 29.10.1，SDK 7.2.0。基线 `3f0e598102a22be9b620b399d403d7370a0bc5e4`，验证代码树（不含本记录）`db6df6b0e47e64ecbfef854831ba0aecc45abd66`。未用候选安装包，运行标识和安装包摘要不适用。

## 首测与干预

[回归测试](../../../../../../../tests/test_serve_stdin.py) 启动真实协议管道。测试进程在分派后通知写端，再连续写入后续请求，不依赖延时。子进程尝试读到 EOF。期望它仅接收自身内容，三个 ID 各有一次匹配响应。

| 首测 | 干预 | 复测 |
|---|---|---|
| Docker 捕获执行不带输入时仅收到 [1]，缺 2、3。流式捕获与通用命令各自也只收到 [1] | 非交互子进程接 DEVNULL，保留独立交互流 | 三种路径均收到 [1, 2, 3]，历史和版本结果匹配 |
| Windows 字节对照发现显式 LF 被改写为 CRLF | Docker 显式输入用独立 UTF-8 字节管道，保留原有输出解码及换行语义 | 空串和多行中文输入逐字节一致 |
| `network subscription import-file` 报 StringIO 缺 buffer | 单帧独立 BytesIO + UTF-8 文本视图 | 混合换行和中文内容摘要匹配。测试对齐响应自带 sha256 前缀，空历史使用与数据根并列的临时工作区 |

定向 pytest 覆盖 serve、serve_cli、serve_fs、serve_stdin、usage_overview、docker_gateway 系列、update、cli_cc_switch、extensions_bridge 和 network_subscription。227 passed，11 subtests passed，31 条已有 locale 弃用警告。

## P01 源码实测

临时容器 `super-claude:latest`（镜像 ID `sha256:ef2baa4dbfbf528bf9a3a47d5e4c24b8d780db709287e871685ef1fbaa3ac03e`），network none，无宿主挂载，自动移除。容器内启用仅监听 Unix socket 的 mihomo，模式 direct，写入隔离 runtime-context。临时 AISC_DATA_ROOT 和空工作区分别建目录，仅登记该容器。

启动 `python -m aisc serve --stdio`，读 ready 后发送 ID 1。Docker 事件报告该容器 aisc-cc-provider exec_start 时立即连续写入 2、3、4，期间不等响应。然后测试显式内容与 session.open。首轮及补齐 CLI 二进制读取后的复测均 PASS。退出读到 EOF，无重复响应。两轮脱敏结果一致。

| ID | 操作 | 预期与实测 |
|---|---|---|
| 1 | usage overview | live，退出码 0 |
| 2 | network nodes mode | direct，退出码 0 |
| 3 | conversation list | 空历史，退出码 0 |
| 4 | version | CLI 0.3.2，退出码 0 |
| 5、6 | conversation import 再 read | 两行中文测试内容原样回读，均退出码 0 |
| 7 | session.open bash | 打开成功，PTY 输入计算 2+3 输出 typed=5，括号粘贴计算 7+4 输出 pasted=11 |

另用 RealDockerExecutor 对临时容器执行 docker exec -i 读取标准输入，输出字节的十六进制与同一多行样本匹配。独立 CLI session open 也能从管道键入命令并输出 standalone=42。退出时出现 `ReadFile(109)`，返回 1，单列 FAIL。将基线 src 解包到临时目录并切换 PYTHONPATH，重复独立 CLI 实验同样输出 42 后报 109，属于已有退出问题。本票按 01a 仅处理输入争读。安装版与主开发手测 NOT RUN。

## 范围门禁

`pwsh -File scripts/agent-gates.ps1 -Scoped -Base 2.2.3-wangyuncepu-integration` 在上述代码树运行，记录 b608539f053b，194.86 秒，PASS。Python 全量（排除 integration）2204 passed，76 skipped，50 warnings，281 subtests passed。计划一致性 PASS。证据补录后另核链接和差异。

## D-158 · internal.542 安装版 P01 正常路径

[主开发裁定](../../../../DECISION.md) · 2026-12-27（UTC+8），复用 [fresh-005](../T12/lab.md) 和 D-153 至 D-157 的原安装及镜像。运行 `52095072310-1`，候选提交 `66e02ff0a243dd76bd2087adae189ffb73f33bac`，安装包 SHA256 `3a748638976766b60dd56c7d71167b02f2c49e8de947e5a7ee3c176b7c8a5a94`，镜像 `sha256:e79902e02dfe9a748afcfce23b82ed3c612c0d10343c563b55da68512b131a5f`。不重建、不重装。引擎断开另裁。

### 验收入口及判据

- 21:13 核对基本控制台 T1。21:19 更换第二张只读光盘为 `AISC_D158`，保留 D 盘和原工作区。21:20 复核克隆 UUID、心跳、受限联网、55 条 ACL 和双光盘摘要。主机记录在 `F:\AISC-QA\Evidence\fresh005-d158-host.log`。介质 `F:\AISC-QA\Media\fresh005-d158.iso` SHA256 `D23CB18A2DBFE5B185B934B63C489BC52072E653703023D3E4FD154FB1E36FD6`，同名 Setup 目录下的 `p01.py` SHA256 `C29480282CF0AD6712A957912B6AD57A482ABAC4E59458B2D9EBFAA38AB5C603`。
- 来宾 `E:\p01.cmd` 校验原 Fresh 报告、候选清单、安装资源、CLI 和镜像。检查程序用同版本源码准备独立工作区及运行登记，子进程清除 PYTHONPATH，用 `C:\AISC Workbench\aisc.exe`。仅新建一个断网、无挂载的临时容器，用唯一 ID 清理并比较容器集合。记录路径为 `C:\AISC-QA\d158-542\audit.txt`。
- 等本容器用量查询的 `exec_start` 事件后连续发节点模式、历史和版本。记录首个响应相对发送完成的时间，不接受先收到响应才发后续请求。期望 live、direct、空历史、0.3.2。再导入并回读 39 字节双行中文，验证 LF，打开三个独立会话。核对 ID 1–9 的命令、状态、数据和次数直到 EOF。
- 独立 CLI 和 serve PTY 分开验证。普通输入得 5，括号粘贴得 11。两轮分别核对中文、1 到 40000 逐行连续和末行 END=42，再核对退出 0、7。第三轮在 sleep 运行中发送 Ctrl+C，读取上一命令状态并按该值退出，期望 130。Workbench 界面键入和来宾剪贴板另验。自退出会关闭标签，`E:\exits.cmd` 仅摘录本轮之后的来宾 Bash 退出事件，核对时间、脱敏会话、原因和真实退出码。

### 方法预检

宿主集成分支 `9f59fc4e`，与候选提交的非文档部分一致，本地仅修改裁定记录。加载 `scripts/agent-env.ps1`，确认 `aisc` 源自 `E:\projects\projects\AISC\src`。运行 `python -B -m pytest -p no:cacheprovider -q tests/test_serve_stdin.py tests/test_interactive_exit.py tests/test_session_commands.py tests/test_resize_poll.py`，退出 0，63 passed，3 条既有弃用警告。源码 `python -B -m aisc serve --stdio` 临时数据根核对 ID 3–6，通过并退出 0。合成输出 3 组正确、12 组异常均按预期判定。模拟队列通过正常样本，拒绝重复 ID、命令错配、模式错配、尾部重复。以上只验方法，安装版结果单列。

### 首轮 A · 验收准备失败，保留原件

21:20 来宾启动 `p01.cmd`。原安装包、CLI 0.3.2、镜像、断网及零挂载核对通过。ID 1–4 按序收到 usage、network、conversation、version 各一帧，退出码均为 0。检查程序从读到 exec_start 到写完后续请求为 131 µs，至读到首个响应再过 75088 µs。最后可见此行，未看到实时来源通过或到达 EOF，不能判定本轮响应内容和唯一性通过。

临时容器使用 sleep 作为 PID 1，漏设 CLAUDE_CONFIG_DIR 和 CC_SWITCH_CONFIG_DIR。[用量查询](../../../../../../../src/aisc/application/usage.py)从 PID 1 取这两个变量，缺失时包装命令返回 101，外层可仍返回 0。用临时 NUL 分隔样本执行同一包装代码，缺失时实测 101，补齐时为 0。`tests/test_usage_overview.py` 10 passed。首轮检查程序遇到异常会先结束进程再等输出管道关闭，可能遮挡异常。属本轮临时检查入口问题，保留首轮现场，未据此认定产品缺陷。

### 复验 B · 保持原判据

`AISC_D158B` 在同一原镜像的独立临时容器提供空白配置目录及 PID 1 变量。先写出脱敏异常和逐项匹配状态，再关输入、限时等待进程。另存至 `C:\AISC-QA\d158b-542`。介质 SHA256 `D98197482311724A9FE970D0C809FA1F832D6286E65ECEFEE0C6F17D3A4FAC93`，`p01.py` SHA256 `304F3C6ABFB4B44FB7DD3B0E66D4F00A9ADB503D843B6F8099C818CAA08D8E3C`。本地重复方法预检，额外用等待输入结束的临时子进程验证异常记录和收尾，通过。

### D-159 · 自动核验结果

[本次自动核验授权](../../../../DECISION.md)后用 PowerShell Direct 校验 fresh-005 的 VM ID、BIOS UUID、AiscQA 控制台 1 和桌面进程。未启用增强会话或共享。仅通过 PowerShell 加载已保存的凭据对象，不输出密码。下列时间均为来宾 UTC+8。

- [首轮 A 原始脱敏日志](p01-542-a.txt) SHA256 `36C7AAEB96F3BB3731B73D46EB31A0292DB2A92C5165F9C98572959FBBBB4B68`。21:26 实查临时容器为断网、无挂载、两个要求的环境变量均缺失，无实时缓存。检查程序的 serve 父进程已结束，子进程仍在。经 PID、父进程、路径、参数、时间和首轮日志摘要核对，21:27 仅终止该孤立子进程。原脚本立即记录 `fanout ValueError usage`。未结束 Workbench 或 T1。随后独立 CLI 三组通过，容器已清理。
- 首次自动启动在会话 1 因 SESSIONNAME 为空被前置检查阻止，退出 91，未进入 B 轮。来宾临时启动脚本改用 Windows 会话列表核对 AiscQA 的 console ID，核实当前进程、桌面外壳、原 Workbench 的进程和安装路径，仍拒绝非控制台及重定向。未伪造环境变量。该副本 `C:\AISC-QA\p01-launch-b\console.ps1` SHA256 `76470B36AB1B40D2F9631D2A1B20AAD896A556913136E7113639D7AC97BF341B`。使用登录用户普通权限的一次性任务，未改光盘程序、仓库预检、产品或门槛。
- [复验 B 原始脱敏日志](p01-542-b.txt) SHA256 `CF533EE3AE703E05079A3EC0C3E2D07CC8D9F2FA525EA32C1310D77792ADFDB2`。21:28:40–21:29:16。安装版 CLI 0.3.2，协议 4，CLI SHA256 `d844a95f775d7a00c3e59fee8f9c4fd96f88c35959ca39d34fe25934be64ea00`。上述两份 SHA256 对应来宾 audit.txt 与宿主 `F:\AISC-QA\Evidence` 中逐字节一致的 CRLF 原件。Git 归档时将 CRLF 规范为 LF，A、B 的仓库对象内容 SHA256 分别为 `170F6A7DC4B1AC2534CB185397C2E08D0CBCC84E18764859105D12E2E070C8BE`、`4A9F89F7B2B60C40657194A0C8B2D94D70DE630A40A9FCE3DC9EC664FA6D80F5`。复核换行还原后，17 行和 30 行均与各自原件逐字节相符。

| 项目 | 复验实测 | 判定 |
|---|---|---|
| 并发 | 收到用量查询 exec_start 后 259 µs 发完 ID 2–4，再过 164774 µs 读到首个响应。用量来自该容器且为 live，节点模式 direct，历史为空，版本 0.3.2 | PASS |
| 显式内容 | ID 5–6 双行中文含 LF 的 39 个 UTF-8 字节完整回读 | PASS |
| serve PTY | ID 7–9 三次独立会话，普通键入和括号粘贴各返回一次预期值。两次双行中文、连续 40000 行和 END=42 完整，分别退出 0、7。中断 sleep 后取实际状态并退出 130 | PASS |
| 全部响应 | 直到 EOF，ID 1–9 各有一条符合命令和数据的成功响应，无迟到重复，三条会话退出，serve 退出 0 | PASS |
| 独立 CLI | 与上述 PTY 同判据。三次输出分别为 230840、230756、1904 字节，实际进程退出 0、7、130，三次均各命中一次输入、粘贴及完整内容 | PASS |
| 收尾 | 两轮各四份标准错误文件均为空。B 检查和临时任务退出 0，原 Fresh 摘要及容器集合未变。已移除本次任务，剩余检查容器 0，原工作台进程在场 | PASS |

两组 PTY 使用输入管道、括号粘贴序列和 Ctrl+C 字节。实际 Workbench 剪贴板及物理按键需独立证据，至 21:29:16 本轮未出现 Bash 标签退出事件。未执行引擎断开或账号相关操作。

### D-160 · Workbench 首次手测与保留项

- 主开发在 `b1-542` 进行手动键入、复制粘贴及 `exit 7` 检查，确认两次输出均为 `542`。在来宾应用日志按来源 app、事件 session_exit、代理 bash 和本次时间范围筛选，得到唯一记录 `2026-12-27T13:31:47.342Z B683F6BEC7 process_exit 7`（UTC，标识为会话 ID 摘要前十位）。对应本地 21:31:47，控制台可见原 T1 保留。退出码 7 核对通过。
- U-103 · 主开发曾观察 Ctrl+V 输入字母 v，判断可能与宿主到虚拟机的传递有关。成功输出两次不能确定该快捷键正常。未读取剪贴板正文。[终端处理逻辑](../../../../../../../workbench/src/features/terminal/Terminal.vue)在收到 Ctrl+V 时调用粘贴。宿主 workbench 目录运行 `vitest run src/features/terminal/__tests__/terminalPasteKey.test.ts` 退出 0，6/6，jsdom 有 canvas 未实现提示。[组件用例](../../../../../../../workbench/src/features/terminal/__tests__/terminalPasteKey.test.ts)使用模拟按键，不能验证 VMConnect 转发。
- 按[主开发决定](../../../../DECISION.md)暂停剩余手测。来宾内快捷键与菜单对照、Workbench 中文长尾及正常退出、物理中断退出、Claude/Codex 与 Linux 对照未齐。引擎断开未执行。本次 PowerShell Direct 连接均已释放，未配置常驻任务。

### D-162 · 自动工具单次实测

[实测范围和摘要](../T12/u104.md) · [报告](p01-542-d162.json) · [脱敏事件](p01-542-d162.txt)。复用原 .542，自动项通过。D-160 暂停项未动，本次授权已结束。

### D-166 · 证据采纳范围

2026-12-28 · [正常路径](../../acceptance-scope.md#p01-协议与终端退出)按 D-162 原件采纳。双引擎与 Linux 转第 2 批，D-160 剩余主开发操作及 U-103 转 [Preview](../../../../HANDTEST.md#p01-交互体验)。[U-107](../../acceptance-scope.md#引擎异常断开的归属) 仍未执行，原始报告不变。
