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
