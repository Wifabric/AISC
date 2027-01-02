# T04 · 退出与重启偏好开发核验

2027-01-02 · [工单 #198](../../owners/wangyuncepu/tickets/T04.md) · [D-212 入口一](../../SPEC.md#testing-decisions--测试入口与成功标准) · [分层](../../TICKETS.md)。开发基点 `e5bca7bb`，代码提交可用 `git log --diff-filter=A -- workbench/src-tauri/src/tray/close.rs` 定位。独立 Windows x64 工作树，Rust 1.100.1。开工检查已通过。

## 操作与观测

1. 使用临时数据根走 B1 恢复选择，只把 `hostProxy.enabled` 交给应用管理器。首窗建立前尝试启动。未提供确认出站的用户路径保持阻断，具体选点归 B4。显式启停在设置锁内只改启用字段和修订号，退出不改偏好。临时数据根验证缺出站时阻断、退出恢复启用、显式关闭后重启保持关闭。旧设置快照不能覆盖较新的偏好。
2. 窗口关闭由 Rust 读取实际托盘状态和窗口数。托盘隐藏、子窗口关闭、代理启用时多个窗口只关其中一个，都不调用共享清理。托盘退出只发给一个窗口。跨窗退出明确询问所有窗口，单窗继续检查现有会话。前端测试通过真实工作区 store 与模拟对话框、IPC 核验取消后保留会话且未发退出命令，确认才提交托盘退出原因和工作区清单。
3. 正常退出、更新启动成功后的退出和最终退出共用清理。先撤销本应用出口并使旧代次失效，再等自有子进程结束。重复清理不改偏好，退出后的迟到启用不能重新开核。清理失败时正常退出保留窗口及托盘并提示，更新退出上报错误。未重置系统代理、路由、DNS、TUN 或其他应用设置。
4. 复用 [T01 暂存资源及 Geo 摘要](../T01/README.md#来源与许可)和 [T03 受控装配与健康检查](../T03/README.md)。本次实核为 Windows amd64-v1 v1.19.36，SHA256 `2f36ba5c4168001334f949a3017a6baed7a31dafe106a0d5ac3f492eb1cebcad`。临时恢复样本含启用及历史全局 TUN 字段，可信测试装配只使用独立回环出站。控制、认证和本机探测成功后进入 Ready。模拟安装器取消时旧出口有效，模拟接受后退出回调内旧出口已失效，应用恢复原传输，原设置样本逐字节不变。重新创建管理器后再次就绪，主动关闭再启动保持关闭。测试未调用 Explorer、UAC 或安装器。
5. 独立 PowerShell 观察上述更新退出用例，通过暂存 exe 路径及测试父进程筛选，采集子进程及其 TCP 监听。观测到 3 个进程样本（含版本查询）、2 个回环监听端口，地址均为 127.0.0.1。用例结束后这些 PID 和监听端口均无残留。采样未覆盖每个短生命周期进程，不能作为所有入口完整清理的证明。

## 复验

仅在获准环境把 `AISC_TEST_HOST_BUNDLE` 指向 T01 暂存目录。显式启用忽略用例时限定更新出口过滤条件。

```powershell
. ./scripts/agent-env.ps1
$env:VITEST_MAX_WORKERS='3'
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib host_proxy_preference
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib explicit_install -- --include-ignored --test-threads=1
Push-Location workbench
& 'C:/Program Files/Git/bin/bash.exe' -c 'npx vitest run src/stores/__tests__/workspaces.test.ts src/lib/__tests__/tokens.test.ts src/domain/__tests__/layerContract.test.ts'
Pop-Location
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base e5bca7bb
```

## 首测与复测

- 启动恢复、更新退出、窗口关闭分流首测分别缺少启动接口、安装器接收后的代理清理参数、窗口动作类型，编译失败。修复后偏好测试 2 项、更新测试 7 项（含实核）、关闭分流 1 项通过。
- 托盘取消首测缺少工作区退出入口。跨窗退出首测中主窗无活动会话，确认调用次数实际 0、预期 1。接线后工作区、token 及分层契约共 24 项通过。
- 并发设置首测 1 项失败，旧快照覆盖刚保存的开启偏好。增加锁内复查后旧写入返回冲突，重启读取开启，复测通过。

## 范围检查与合入复验

实现提交 `58f389df`，提交前对 `e5bca7bb` 运行范围检查，报告 `3a6962aede02` 为 PASS。Rust 454 项通过、10 项忽略，Vitest 1158 项通过、4 项跳过。vue-tsc 与计划一致性通过，已有 i18n 孤立键提示仍在。合入 [T05](../T05/README.md) 的 `f507ec05` 后，在合并提交 `7f2c45b8` 复验以下 11 项，全部通过。范围限于偏好、关闭分流、更新退出及受控更新与订阅，含两个获准的实核用例。

```powershell
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib -- --include-ignored --test-threads=1 host_proxy_preference explicit_install managed_update_and_subscription tray::close::
```

## 未覆盖

NOT RUN。未实际运行桌面多窗口及托盘菜单、安装更新、无 Docker 来宾、真实工作区、真实网络基线与外部应用对照、故障注入或 Preview V07。界面分流和受控核心两组证据分别记录。系统 TUN 状态及全部资源残留的独立观测为 UNKNOWN。关联工作区确认与重新授权归 T13。不得据此签收代理 P02、安装 P07 或分发。
