# T10 · 手动候选与发布隔离

2026-12-25，Windows / PowerShell，工单分支 2.2.3-b1-t10，基线 3f0e598102a22be9b620b399d403d7370a0bc5e4。实现和本记录同提交。启动核对通过，Python 从本工作树加载 aisc。Docker 29.10.1 可达，本票未使用容器。

## 首测和复测

使用临时 Git 仓、模拟安装包和工作流 YAML，不调用发布 API。首测发现原工作流只按标签引用路由、缺少只读权限及产物校验。补齐后再注入提交不一致、CLI 版本不符、构建未产出安装包、资源变化、安装包替换、清单缺项和空清单摘要。初版仍放过空摘要，改为显式传入空值也必须拒绝。

复测执行 `python -m pytest -q tests/test_nsis_candidate.py tests/test_workflow_contract.py tests/test_preview_acceptance.py tests/packaging/test_release_notes.py`，70 passed。条件模拟覆盖手动分支、手动标签、标签推送及分支推送。仅标签推送具备进入发布任务的条件。上述异常样本均按预期拦截。PowerShell 实测 2.2.3-preview.1 命中新版保护条件。

首次范围门禁 50a511683aae 在完整 Python 测试中 4 failed、2204 passed。Windows 环境恢复后测试子进程丢失 Git 的空配置值，导致 Git 无法解析配置。按已有工作流测试先例显式传递环境副本，重跑相同门禁。

## T12 接口

- 使用本次运行的 aisc-workbench-windows-nsis-<run_attempt>，下载目录 candidate/ 含唯一 *-setup.exe 和 candidate.json。相同 run_id 重试时按 run_attempt 区分，保留旧产物。
- 清单顶层字符串 commit、run_id、run_attempt、workbench_version、cli_version、installer、installer_sha256。resources 为安装相对路径到 SHA256 的映射，含 sidecar 和 tauri.conf.json 声明的资源。构建前后比对暂存资源，安装后的实际文件留给 T12 复核。
- 从本次构建日志取得清单摘要，核对 Actions 提交和运行标识后执行下列命令。T12 在 Verify downloaded candidate 后对同目录运行新版检查，替换临时 2.2.3+ 阻断及旧覆盖流程。先前版本保留原验收语义。

    python scripts/nsis-candidate.py verify candidate --commit <SHA> --run-id <id> --run-attempt <n> --manifest-sha256 <digest>

P10 真实 Actions 构建、下载、安装包摘要及发布状态核验为 NOT RUN。本次未派发 Actions、创建标签或 Release，没有真实候选、运行标识或安装包摘要。待主开发在隔离运行中补验。离线用例只覆盖条件、接线及文件校验，无法替代实际运行。

范围门禁复测 c3ae4ad39e79 为 PASS。执行 pwsh -File scripts/agent-gates.ps1 -Scoped -Base 2.2.3-wangyuncepu-integration，2208 passed、76 skipped、46 warnings、281 subtests passed，计划一致性及文档链接检查通过。
