# T03 · CLI 来源与资源诊断

2026-12-25，Windows 原生，Python 3.12.7，Rust 1.100.1。基线 `0127c3df7b3c94bbf22f37650717a025e4d1228e`，代码树 `3c111d7b1703dd97d9632482b1374109c9630e21`（不含本记录）。CLI 事实源仍为 0.3.2，协议 4。无候选，运行标识及安装包 SHA256 不适用。

## 01c 首测与复测

| 入口、操作与预期 | 首测、处理与复测 |
|---|---|
| 独立更新检查及指定离线包不得改写 Workbench 文件 | 临时目录模拟冻结安装，原检查仍访问版本源。加入安装器归属判断，检查改为安装器指引，离线写入也提前拒绝。独立便携版仍可更新。python -m pytest tests/test_update.py，17 passed |
| 实际启动与探测共用显式、保存、随包顺序。无效路径不回退 | 原入口缺统一选择接口，首测编译失败。实现后缺失的显式路径仍优先，清除后用保存路径，无指定或旧版自动保存本机随包路径时用随包。去掉 PATH 探测及扩展更新、节点查询改写保存路径的逻辑 |
| 缺失与损坏须有修复说明，资源清单能识别同版本内容变化 | 首测缺 probe 接口。临时目录分别缺少程序、提供损坏的 manifest.json，复测返回修复提示和对应文件。另用固定 SHA256 样本验证原始内容通过、单字节修改被拒绝 |
| 真实本机 CLI 与诊断一致 | 在独立 HOME、APPDATA 和 AISC_DATA_ROOT 下，AISC_TEST_CLI 指向当前工作树源码的开发启动器，故意同时传入不存在的保存路径。cargo test --lib cli::tests:: -- --include-ignored，34 passed。握手和 version 均为 0.3.2，Serve 4，来源 explicit，规范化路径一致，runtime v1，资源 matched |
| 旧端切换与诊断展示 | 首测选择器没有 CLI 路径。接入来源、版本、协议、能力、资源结果及清除保存路径按钮。选择器、token 和分层契约共 27 passed。启动参数生效时提示移除参数后重启 |

目标文件名与发现报告保留 5 项回归。开发目录可识别带平台后缀的文件，安装目录仅接受正式名称。发现报告包含原始 CLI 错误码、来源、路径、版本和能力。原 PATH、平台默认目录、失效路径自动重选和旧端静默切换相关断言随相应行为退役。

随包安装使用 T10 构建步骤生成的 `.nsis-inputs.json`，构建时嵌入，首次成功检查后在本进程内复用摘要结果。未生成清单的开发构建跳过摘要，仍检查随包 manifest、VERSION 与必要结构。无相邻资源目录的外部 CLI 依据实际 version 报告核对资源版本。

## 范围门禁

`pwsh -File scripts/agent-gates.ps1 -Scoped -Base 2.2.3-wangyuncepu-integration`

- fa399e506e2d，首轮检查项通过，期间独立 vue-tsc 发现新增测试的类型收窄错误。改为对象匹配，独立复测通过。门禁输入改变，UNKNOWN。
- 86045bec7943，补回命名与发现报告测试时，Rust 编译缺目标平台变量和报告转换接口。检查失败且输入改变，UNKNOWN。补齐两处实现后 34 项通过。
- 5835b187161d，复测 PASS，336.23 秒。Python 2261 passed、76 skipped、281 subtests passed，Rust 432 passed、3 ignored，Vitest 117 文件、1107 passed。vue-tsc、计划一致性通过，已有 i18n 孤儿键提示。

## 待验

P03 主开发在隔离桌面用同一候选核对已安装路径冲突、真实窗口切换、文件缺失与资源损坏、卸载前后独立 CLI 和非自有 PATH，均 NOT RUN。未改动真实安装、个人配置或 PATH。

## Linux CI 回归

[运行 51793264930](https://github.com/Wifabric/AISC/actions/runs/51793264930) 首测失败。Rust 用例 `selected_cli_reports_broken_resources_before_spawn` 在 `cli.rs:1871` 期望 `mismatch`，实际为 `unchecked`。Windows 修复前单跑通过。

WSL Ubuntu 两次用 Python 在临时目录核对 Unix 权限条件，绝对路径及相邻清单都存在。新建文件权限为 0644，执行位检查失败，改为 0700 后通过。探测先检查可执行性，再读取清单。仅在 Unix 给测试文件设 0700，保留清单损坏断言与生产逻辑。

Windows 在 `workbench/src-tauri` 运行 `cargo test --lib cli::tests::`，33 passed，1 ignored。WSL 缺少 Rust 与 WebKit 开发工具，Linux Rust 整例待 CI 复验。

范围门禁 a7fddee48339 在 df764f79 上 PASS，103.91 秒。Rust 437 passed、3 ignored，Vitest 1107 passed，vue-tsc 与计划一致性通过。

### D-169 · 证据采纳范围

2026-12-28 · [已裁范围](../../acceptance-scope.md#p03-cli-来源与资源校验)含上述源码检查、[Rust 联合复测](../../acceptance.md#L127)、[.542 首装](../T12/lab.md#L482)、[再次启动](../T12/lab.md#L574)和 [D-164 资源核验](../T02/README.md)。保留原始结果。四组安装版实测仍待 P02 通过，故障注入另行授权。
