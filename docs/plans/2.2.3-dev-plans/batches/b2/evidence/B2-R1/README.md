# B2-R1 · 重连首屏接入 Chromium 回归

依据 [D-206](../../../../DECISION.md#d-206--b2-r1-终端重连首屏回归纳入收尾整改) 和 [D-208](../../../../DECISION.md#d-208--b2-r3-步骤记录与复验移交)，在集成基点 `678b0300` 上实施。提交 `275a865bcc0d96b99772206c9dd58fc100286534` 仅改 [npm 脚本](../../../../../../../workbench/package.json#L13)和[现有工作流契约测试](../../../../../../../tests/test_workflow_contract.py#L187)。原生产协议、恢复、重连首屏三项依次用 `&&` 执行，共用 [Workbench CI](../../../../../../../.github/workflows/workbench-ci.yml#L117) 及[发布前检查](../../../../../../../scripts/local-gates.sh#L233)入口。没有修改运行时代码、依赖或测试时限。

## 对照与实测

2027-01-02，Windows x64，Node 22.24.0，npm 11.6.2，无头 Chromium。工作树加载 `. ./scripts/agent-env.ps1`。在原有 `test_real_terminal_checks_are_wired` 核对三条命令及串联顺序。旧接线缺少第三项，定向断言失败。接入后 `python -m pytest -q tests/test_workflow_contract.py` 共 17 项通过。

从 Git 分别导出两个版本的 workbench 和 scripts，在各自临时目录使用同一份新 package.json（Git blob `57e4523b86c6e9612e4e9236f22987b600bb789e`）。两棵源码在该范围内只相差 [U-115 的一行修复](../../../../../../../workbench/src/features/terminal/PaneTree.vue#L155)。两侧均使用主树已安装依赖的独立副本，依赖锁相同。在各自 workbench 目录使用 Node 调用系统 npm CLI，依次执行 `npm run build` 和 `npm run test:protocol`。

| 产品源码 | 构建退出码 | 整条协议检查退出码 | 判据与结果 |
|---|---|---|---|
| `2f61a7cf` 修复前 | 0 | 1 | 前两项通过，第三项在 resumeView.mjs 第 55 行等待 NEW-A 超过 1,500 ms。整条命令按预期失败 |
| `678b0300` 含 `6c11e5dc` | 0 | 0 | 生产协议、DOM/WebGL 恢复及重连首屏均通过。新 SID 的首段可见，无旧输出。邻接分屏仍接收输出，SID 和原 DOM 节点保留 |

环境准备期间，默认 npm 的离线安装因本机模块不完整失败，改用系统 npm CLI 及既有依赖副本。第一次只导出 workbench，遗漏恢复测试引用的 scripts/acceptance/desktop/screen.mjs。该次退出 1 属于材料缺失，未计入对照。补齐同一历史提交的 scripts 后从头执行整条协议检查。

原始日志留在本机 `.tools/b2-r1-678b0300/`，临时源码及依赖副本已清理。两份有效日志的 SHA-256 如下。

- `before-complete.log` 为 `4d54c422d34517c055200a0f3de02f89c3ed140329e61f4efe578acc38a25b8f`。
- `after-complete.log` 为 `27cbedb83963d16e964a7d1d77c2c6681e59b30deff92389eb33e5f22c162c3d`。

## 增量审查与验收

- Standards 独立审查发现 0 项硬性违规、0 项判断问题。保留退出码传播和原分屏断言。契约测试用独立预期值检查命令遗漏。
- Spec 独立审查发现 0 项缺漏、0 项越界、0 项行为错误。原 CI 与发布入口复用同一 npm 命令，1,500 ms 判据未动。
- 工单在 `678b0300` 上执行 Windows `scripts/agent-gates.ps1 -Scoped -Base 678b0300`，门禁 `a98208488309` 退出 0。已核对归档并退役工单工作树。
- 集成分支在 `275a865b` 执行 `pwsh -NoProfile -File scripts/agent-gates.ps1`，`VITEST_MAX_WORKERS=3`，全量门禁 `daf51a32932d` 耗时 576.06 秒，退出 0。Python 2,752 项及 310 子测试通过，76 跳过、2 预期失败。Rust 448 通过、6 忽略。Vitest 1,154 通过、4 跳过。类型、616 项依赖及计划校验通过。保留已有警告和 i18n 提示。日志 SHA-256 为 `a0e0a392654dc4266345570a1ae2d13c13f23f07dab8ebaf4dc5cbf4d3bad51e`。

本次只核验源码自动化接线及失败传播。真实引擎证据见 [T16](../T16/README.md)，完整安装版与主开发手测留给 Preview，T07 完整矩阵留给发布前。
