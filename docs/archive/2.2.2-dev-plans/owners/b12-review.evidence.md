# 第 12 批 · 评审修复复核

2026-12-13 · D-19、D-20 · `2.2.2-b12-review`。开工在独立工作树运行 `bash scripts/setup-subagent-worktree.sh --check-only 2.2.2-implementation-integration`，两端均为 6ab71cb1，差异 0/0。

## 启动与派发

- `test_personal_auth_survives_managed_sync_and_deletion` 在临时 SQLite 和 TOML 中复现六项失败。相同官方 URL 的个人请求头与个人环境变量名，在托管行启用、停用、删除后分别运行启动修复与同步，修复后文件逐字不变。仅存历史标记时不再据此删除实时配置。已有托管投影仍通过 `test_repeated_sync_restores_codex_auth_after_cc_switch_projects_claude_headers` 及 Linux 双启动入口测试。个人配置若与托管投影完全相同则无法单凭值区分。
- `test_failover_before_output_only` 经两种模式的 HTTP 代理复现 choices 含 null 时抛 AttributeError。异常结构、数字增量等无有效输出即断流时只有 A→B，B 成功。旧代理往返夹具用数字模拟文本，改为合法字符串并独立覆盖数字无效场景。首个有效文本后断流，原请求收到 SSE error 和 interrupted，原会话重试被拒，只有 A 一次。`test_idle_timeout_reports_without_replay` 覆盖空闲超时的当前请求及重试。
- `test_truncated_retry_does_not_complete_or_notify` 两种模式下 A 返回 503、B 声明 12 字节仅发 1 字节，曾以成功结束并提示。现在客户端报告 IncompleteRead，不调用 C、无成功提示、同会话重试被拒。`test_client_disconnect_after_retry_output_does_not_notify` 在 B 返回第一个字节后主动关闭客户端，覆盖监控线程取消路径。正常完成的判断在发送结束块前执行，避免接收完毕即关闭的客户端丢失成功提示。
- `test_aggregate_offers_native_defaults_only_after_user_choice` 用 Claude 的 A 独有模型失败、B 高级配置留空、C 禁用复现无备选。修复后提供原生模型，不列已失败或禁用项。取消仅 A 一次，确认 claude-opus-5 后 B 收到该 ID 一次。聚合和路由共用派发快照校验，原有在途重排、输出及取消用例通过。

## 回退通知联测

在 workbench 设置 `AISC_FAILOVER_DOCKER=1` 后执行 `node node_modules/vitest/vitest.mjs run src/features/ccswitch/__tests__/failoverDocker.test.ts`。路由、聚合 2 项通过。各使用一个禁网的 aisc-dev-test:local 容器，挂载只读源码和测试，临时数据根和独立运行 ID。容器内 `test_workbench_notice_source` 使用隔离目录、模拟供应商目录与 worker 端点，真实 HTTP 代理依次访问 A、B、C，实收 m 各一次，503、401 后 C 成功。组件发起两次跨引擎 pending，经生产 ipc.ts、CLI、docker exec 和 aisc-cc-provider 读取同容器通知。真实 ModelRoutingQuestions 与 ToastHost 显示一次，无确认按钮，模拟时钟 3 秒后消失，4 秒轮询未重复。

jsdom 缺少原生桥，mockIPC 将实际请求转发到与 Rust 命令相同的 CLI 参数，返回 CLI data。未合成成功字段。原生 WebView、Rust 命令及 CI 安装包 T3-I **NOT RUN**，边界已补入 [b35 工单](implementation/tickets/b35.md)。其他安装包场景亦未执行。未读取真实用户配置或凭据。

## 验证

断网 Docker 运行 test_default_github_mcp、test_github_mcp_auth、test_cc_switch_runtime、test_model_routes、test_model_route_worker、test_model_shim 六模块。修正数字增量夹具后 176 passed、2 skipped、13 subtests passed。跳过原生选择器与需要独立作用域的通知来源，后者在上述联测中单独执行。

Windows 在 Python CREATE_NO_WINDOW 下运行 `pwsh -NoProfile -File scripts/local-gates.ps1 -Scoped`，标准输出与错误写入临时日志。首轮仅旧数字增量夹具失败，修正后以 AISC_DOCKER_SCOPE 指向相对 6ab71cb1 的全部代码和测试差异，含未跟踪的联测文件，共 8 项，文档后补。Python 2105 passed、82 skipped、46 warnings、258 subtests passed，Vitest 1079 passed、2 skipped，vue-tsc 通过，Rust 范围外。另启用 Docker 联测并运行供应商界面、tokens 与 layerContract，4 文件 78 项通过。

vendor 615 项全部通过，check-plan-consistency OK，LOCAL GATES PASS，退出码 0。提交前合并检查确认集成基点仍为 6ab71cb1。
