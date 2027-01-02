# T07 · 受管扩展和技能下载

2027-01-02 · [工单 #201](../../owners/wangyuncepu/tickets/T07.md) · [D-220 内部调用契约](../../../../DECISION.md#d-220--受管下载的内部调用契约) · [代理 P03](../../SPEC.md#testing-decisions--测试入口与成功标准) · [同场复验要求](../../TICKETS.md)。从 f507ec05 开工，合入 ca775f7f 后实施提交 543226d6。仅记录开发验证，P03、T16、Preview V07 仍待验。

## 接线范围

- 本地 extensions_call 在派发前按工作区绑定选择目标。每次操作核对当前宿主出口，技能搜索、详情、单项及整组安装和更新、MCP 搜索及公共 HTTPS 市场部署元数据由 Rust 获取。固定源，禁重试、镜像、重定向和 HTTP 失败回退。市场正文上限 4 MiB，技能 ZIP 每次合计 32 MiB、最多 16 个仓库。同一仓库组共用一份归档。
- D-220 的内部标志 `--managed-download` 只在上述受管下载中使用。正文走原 Serve 协议 4 的逐帧 stdin 或长任务独立管道，再经 Docker exec 标准输入交付。CLI 处理后释放请求上下文。代理地址、认证不传给子进程、工作区或 Docker 引擎。旧 CLI、旧适配器拒绝时明确失败。扩展操作遇到对端拒绝不会自动另开进程重发。
- 适配器在临时目录限制归档展开大小、目录穿越、链接和条目数。保留整组逐项结果与更新启用状态，分组错误不转发安装器 stderr。安装使用本次适配器及其后代的 Linux seccomp 限制，不能建立禁网保护时停止。未更改容器或宿主的全局网络配置。
- 仅 AISC 生效时，无法保证出口的第三方命令（包括 Claude 插件下载和市场查询、模块执行、深链接、仓库添加、GitHub 账户连通性检查）明确拒绝。必要本地列表、启停、删除及组任务控制保留。关闭宿主代理恢复原分发。独立 CLI 默认行为和帮助未变，远端不继承本机受管出口。
- Workbench 更新及订阅见 [T05](../T05/README.md)。独立 bundle fetch、update 及工具版本检查保留原逻辑。构建或重建中的 cc-switch 版本解析归 Batch 4。

## 入口与接收方

Windows x64，Rust 1.100.1，Python 3.12.7。检查独立工作树、分支和 Python 导入路径。复用 [T01 离线摘要](../T01/README.md#来源与许可)、[T03 宿主核心](../T03/README.md)和 [T05 受控接收方](../T05/README.md)。Windows amd64-v1 版 mihomo v1.19.36，exe SHA256 为 `2f36ba5c4168001334f949a3017a6baed7a31dafe106a0d5ac3f492eb1cebcad`。启动时复核暂存目录，不写候选包，仅使用回环和合成输入。

T03 真核心、Rust 的实际下载与 CLI 派发、Python Serve 和单独 CLI、容器适配器脚本均实际运行。启动代理前先建立常驻连接，完成后核实同一连接。测试只替换 Docker 的容器查询和 exec，转为本机独立 Python 运行同一适配器。测试平台没有 Linux 安装保护，因此安装走到适配器拒绝即止。Windows 拒绝不能证明真实容器安装或网络隔离成功。

| 请求 | 指定上游实收 | 源站直达实收 | 结果 |
|---|---:|---:|---|
| 独立可达性对照 | 0 | 1 | HTTP 200 |
| 常驻 CLI 的 MCP 和技能搜索 | 2 | 0 | 两项均返回对应合成条目 |
| 独立进程的技能安装和同仓双项更新 | 2 | 0 | 每次操作只取一份 ZIP，Windows 拒绝离线安装 |
| MCP 安装元数据 | 1 | 0 | Windows 拒绝离线安装 |
| 独立进程技能详情 | 1 | 0 | 交付合成 ZIP，正确解析 SKILL.md 描述 |
| MCP 搜索 HTTP 403 | 1 | 0 | 无重试，错误不含合成私有标记 |

按顺序核对全部请求路径，确认没有透传认证和 Referer。含凭据的非法仓库地址在请求前拒绝。关闭后恢复原派发许可。最后一次运行三项通过，18.44 秒。测试结束复查 mihomo 与本次 Serve 测试进程均为 0。

## 单独核验实际容器与本地控制

使用 [T02](../T02/README.md) 的本机 Linux amd64 镜像 `sha256:ef2baa4dbfbf528bf9a3a47d5e4c24b8d780db709287e871685ef1fbaa3ac03e`，Docker Desktop 29.10.1，Python 3.11.2。两次临时容器均用 `--pull=never --network none --cap-drop ALL --security-opt no-new-privileges --read-only --user 65534:65534 --rm`，无宿主目录或 Docker socket 挂载，仅写容器内存临时目录。未在容器内启动代理核心、执行实际安装或发起外网请求。

1. `aisc-b3-t07-offline-9a014975` 通过标准输入在 /tmp 载入当前 adapter，解析合成归档描述和 MCP 条目成功。仅创建未连接套接字做前置对照。启用本进程离线限制后，适配器及新起的 Python 子进程各尝试创建套接字，均得到 EPERM。
2. `aisc-b3-t07-cli-30b4e301` 另用 /usr/local/bin 临时文件系统运行当前 adapter，PID 1 使用 /bin/sleep 和合成配置目录。仅将工作区注册表解析替换为本次容器的完整 ID。真实 CLI 调用 docker exec -i 和 scope wrapper，常驻 Serve 依次执行 version、受管 MCP 搜索和 version，三个 ID 全部匹配，返回预期合成服务器。独立 CLI 调用 skill-describe，标准输入交付合成 ZIP，返回预期描述。两次均复查 docker ps -a 中同名容器为零。

两组容器证据只覆盖受管文档交付、解析和阻止新套接字，未与 Windows 核心试验合并计数。真实安装器、工作区注册表和三工作区同场隔离另验。

## 首测、修正与范围门禁

1. 缺入口时报 Rust 编译错误。补齐后首轮阻断只显示「参数无效」，改为明确宿主代理原因。首次实物联验因共享测试程序占用，链接 LNK1104，错峰后通过。合成 Serve 拒绝帧首测实收 2 次，修正后为 1 次。
2. 归档、搜索和描述在未接线时分别被拒绝或缺实现。补入解析、暂存与安装保护。首次范围门禁 10e2ab5479b1 为 FAIL，适配器对应清单未同步，其他 616 项一致。只重算该行，快进至 1cf9084d 后 50857bb4392f PASS。此轮不覆盖后来批准的 D-220。
3. D-220 初测旧 CLI 返回 AISC_ERR_USAGE，修正临时测试目录重叠后旧适配器返回 AISC_ERR_EXTENSIONS_UNSUPPORTED_OP。单独导出 f507ec05 的 CLI 和适配器，在临时数据根输入合成文档，两者均拒绝未知标志、退出 2、错误无正文。自动化覆盖请求 ID、下一帧无残留、帮助隐藏、旧适配器拒绝且无重放。自动审批策略拒绝递归清理，旧端对照源码快照保留在工作树内已忽略的 `.tools/t07-old` 和 `.tools/t07-d220`，无运行进程。
4. MCP 安装初测未接线，断言中断后测试常驻进程未退出，确认归属后仅清理该测试子进程，补上断言失败也关闭连接的处理。组安装合成错误初测泄露私有标记，改为只给状态后通过。两次 Python 定向合跑中断（KeyboardInterrupt），分开重跑 132 项和 50 项通过，新增脱敏用例后安装专项 7 项通过。
5. D-220 最终范围门禁 5596f4a4f958 PASS，861.98 秒。Python 2787 通过、76 跳过、2 预期失败，Rust 463 通过、16 忽略，Vitest 1167 通过、4 跳过。类型检查、vendor 核验、计划一致性均通过。适配器对应清单仅改一行，SHA256 为 `76fdb4034ad20531dcc69dc16253dcdb566bb8cbf821e51327224209bd17aa7b`。

## 复验

在授权环境将 AISC_TEST_HOST_BUNDLE 设为 T01 的独立 staging/aisc-bundle 路径。仅运行指名的忽略测试。

```powershell
. ./scripts/agent-env.ps1
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib extension_downloads -- --include-ignored
python -m pytest -q tests/test_managed_extensions.py tests/test_extensions_adapter.py tests/test_extensions_bridge.py tests/test_extensions_dispatch.py
python -m pytest -q tests/test_extension_modules.py tests/test_serve_cli.py tests/test_build_network_contracts.py
$env:VITEST_MAX_WORKERS = '3'
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base f507ec05
```

NOT RUN。真实 Linux 容器的第三方安装器和全链路工作区联验，独立应用与全局代理同场对照，真实远程、网络故障注入、安装版及 WebView 联验均未执行。上述实物测试不替代 P03 同场隔离或完整安装证据。
