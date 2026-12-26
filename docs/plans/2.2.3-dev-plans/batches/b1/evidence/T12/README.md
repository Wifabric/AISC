# T12 · 内部候选安装和报告

2026-12-25，Windows / Python 3.12，工作树 2.2.3-b1-t12，开工基线 87e9b16766ee67472273d291b45ed51190b24f03。实现与记录同提交。仅使用临时文件、模拟安装包和脱敏报告，不执行安装、Docker 故障注入、Actions 派发或发布。

## 首测和复测

初测缺少候选检查入口，原桌面采集拒绝内部产物名，原手动构建沿用发布基线且缺少安装验证。增加独立入口后，回放发现只查九项仍可能遗漏历史基线或 CLI 版本不一致。增加三条基线和实际 CLI 版本约束。开发机误调用被拒绝且未创建报告目录。

执行 python -m pytest -q tests/test_migration_acceptance.py tests/test_nsis_candidate.py tests/test_workflow_contract.py tests/test_preview_acceptance.py tests/packaging/test_release_notes.py，116 passed。覆盖旧报告、手动标签与分支、内部七份完整报告、缺项、异包、运行轮次不符、干预及首测失败。完整样本 evidence=PASS 仍保留 decision=PENDING。首轮范围检查 fd14c89b4f85 运行中加入基线检查，需按最终文件复验。

## 实测入口

1. 在目标提交手动运行 NSIS installer build。使用临时 Tauri 配置 2.2.3-internal.<run_number>，CLI 取源码和实测版本。仅标签推送进入发布任务。取同次运行同一 attempt 的 aisc-workbench-windows-nsis-<attempt> 与 windows-migration-<attempt>，分别解压到 candidate 和 evidence，保留原文件名。记录 Actions 提交、run_id、attempt、清单摘要和 installer_sha256。
2. 在隔离来宾机先按 T10 核验清单及安装包。运行 python scripts/acceptance/candidate.py candidate evidence/migration.json。CI 核对同版及 2.1.19、2.2.2，检查拒绝、取消、确认卸载、另行安装、数据保留与会话读取，另查文件冲突和锁定官方包导致的回滚。窗口无法确认即失败。仅托管 Windows runner 可执行 migration.py。
3. 对同一安装包按 scripts/acceptance/README.md 分别采集 full、可见 DOM 和 WebGL、双恢复及主开发手测。内部候选直接读取同目录 candidate.json。使用下列命令复核，保留每次运行的原件和摘要，首测失败不得覆盖。发布与签收仍需单独授权。

~~~powershell
python scripts/nsis-candidate.py verify candidate --commit $sha --run-id $run --run-attempt $attempt --manifest-sha256 $digest
python scripts/acceptance/candidate.py candidate evidence/migration.json --reports "$out/first.json" "$out/manual.json" "$out/dom/desktop.json" "$out/gl/desktop.json" "$out/recovery-dom/desktop.json" "$out/recovery-gl/desktop.json"
~~~

本工作树真实候选及 P12 实测 NOT RUN，无运行标识和安装包摘要。主开发合入后补验。前序预览、隔离桌面、Docker 复用及重建、完整资源与恢复矩阵、手测和签收均未执行。CI 的启动窗口和合成数据样本只覆盖相应检查。

## 范围门禁

首轮 fd14c89b4f85 在 pytest 已加载旧样本时更新了基线检查，旧样本被拒绝，1 failed，输入变化判 UNKNOWN。最终复测 pwsh -File scripts/agent-gates.ps1 -Scoped -Base 2.2.3-wangyuncepu-integration，b939afee246e PASS，2311 passed、76 skipped、49 warnings、281 subtests passed，计划和链接检查通过。
