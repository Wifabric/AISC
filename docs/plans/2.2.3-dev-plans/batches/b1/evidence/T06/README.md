# T06 · Windows 卸载中的 Docker 清理

2026-12-25，Windows x64，分支 2.2.3-b1-t06，基点 6ef6deabea5a9f6eb1beadc4d325ce05affc28f0，证据与实现同提交。Python 3.12.7 从本工作树加载。Docker Desktop 29.10.1 只读查询本地引擎版本。清理测试仅用临时文件、内存 Docker 替身和替换的 Windows 对话框。

| 操作与预期 | 首测与干预 | 复测 |
|---|---|---|
| 个人数据和运行工作区都确认后才删除。关闭或拒绝保留所有内容 | T05 入口不接受 Docker。三项合并为一次随包 CLI 调用，先确认路径，再逐页确认停止。按容器挂载的 /root/app 显示来源，不依赖待删的 containers.json | PASS |
| 三开关八组合，保留未选资源、外部文件、独立 CLI 与项目标记 | 首测勾选 Docker 后容器仍在。新增按 ID 停止与非强制移除，纳入维护锁文件 | PASS |
| 同名旧资源、不完整归属标签、共享镜像、引擎离线或 stop、rm、rmi 失败时可继续卸载并提示残留 | 首测无残留提示，增加双语对话框和本地查询指引，不显示命令错误原文。引擎不可达时只能列出待核查的资源类别 | PASS |
| 确认期间新启动的容器与可能继承标签的派生镜像均保留 | 首测派生镜像被移除，改为要求完整来源标签、唯一默认标签、无其他容器引用。自定义标签、无标签镜像保留供人工核对 | PASS |
| Windows 入口需明确同意，保留 /KEEPDOCKER 与 /UPDATE 约束 | 首测两项 CLI、两项 NSIS 断言失败。改为 maintenance uninstall-data --docker，取消返回 2。移除旧强删建议 | PASS |
| 卸载不访问远程 Docker | 替身首次发现命令未指定本地引擎。全部命令显式指定本机命名管道。Docker 帮助验证 --host 须在子命令之前，已同步修正提示 | PASS |

范围测试采用 python -m pytest tests/test_uninstall_data.py tests/test_installer_static.py tests/test_docker_lifecycle.py -q，首次完整复测 79 项通过。加入本地引擎限定后 Docker 卸载子集 21 项通过。

P06 真实安装包、独立 Windows 虚拟机、真实运行中工作区与 Desktop、卷、网络和 WSL 前后快照均为 NOT RUN。无候选运行标识与安装包摘要。待验收者在同一内部候选上逐项核验。未在宿主卸载、清理或注入故障。

## 范围门禁

运行 pwsh -File scripts/agent-gates.ps1 -Scoped -Base 2.2.3-wangyuncepu-integration。首轮 0d6652c1bb16 运行中加入本机管道限定，旧替身未识别新参数，17 项失败，工作树变化使报告为 UNKNOWN。冻结改动后复测 23c4b6e9f898 PASS，369.5 秒。Python 2295 通过、76 跳过，Rust 432 通过、3 忽略，Vitest 1107 通过，vue-tsc 和计划一致性均通过。i18n 预存孤儿键提示非阻断。

### D-173 · 验收范围

2026-12-28 · [八种组合](../../acceptance-scope.md#p06-docker-资源清理与故障)按 P05 关闭清理四组和 P06 开启清理四组分别留证。中英文各验确认和取消。模拟结果仅覆盖对应分支。两项实机故障均待单独授权，不能以 Fresh 回收或活动会话断连结果代替。
