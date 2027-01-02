# 发布与结项

- **发布后验证**：全新安装和覆盖升级由主开发在 Windows 核验。缺测或采用 CI 证据需单独记录主开发裁定，保留实际结果。
- 发布前门禁：Windows 用 `pwsh -File scripts/agent-gates.ps1 -Release`，Linux 用 `bash scripts/local-gates.sh --release`（全量门禁 + `scripts/check-release-deps.sh`：3 件离线依赖当前版 vs 最新版 + 备用镜像探活；红即停）
- 监听 CI 构建：轮询 `gh run view <id> --json conclusion` 判 `success/failure`；别用 `gh run watch --exit-status | tail`（管道退出码被 tail 吞掉，误判成败）
- **任何判断成败的命令都别接 `| tail`**：`bash scripts/local-gates.sh 2>&1 | tail` 同理，门禁 `exit 1` 被 `tail` 的 `exit 0` 吞掉；要判成败就 `set -o pipefail` 或直接看 `PASS`/`PARTIAL`/`FAIL` 标记。

## 打包与渠道

| 工作流 | 触发和用途 |
|---|---|
| [Documentation](../../.github/workflows/documentation.yml) | develop、main 的 push 和 PR 及手动运行，检查文档归档、版本说明与计划证据。 |
| [Workbench CI](../../.github/workflows/workbench-ci.yml) | 手动或匹配路径的 push、PR。核对提交及具体作业，含浏览器布局矩阵。 |
| [Tests](../../.github/workflows/tests.yml) | 手动触发 Python 检查。 |
| [CLI sidecar](../../.github/workflows/cli-sidecar.yml) | 手动或 develop、main 指定路径变更，检查随包 CLI。 |
| [Bundle Linux/macOS](../../.github/workflows/bundle-linux-macos.yml) | 手动或匹配 push，构建跨平台包。 |
| [Artifact](../../.github/workflows/artifact.yml) | 手动构建独立产物。 |
| [NSIS](../../.github/workflows/nsis-installer.yml) | 手动或匹配标签，检查首装、升级矩阵和版本对应的资产。 |
| [PyPI](../../.github/workflows/pypi-publish.yml) | 手动选择 CLI 发布渠道。随包版本不能证明已上传。 |

本地从根目录运行 `python packaging/artifact.py --help`。stage 按清单收集 bundle，verify 核验清单、vendor 和禁入路径，build-onefile 构建 CLI，archive 打包独立产物。Windows 正式安装器使用 [Tauri NSIS 模板](../../workbench/src-tauri/nsis/)。构建网络与运行时代理分别检查，宿主代理不保证 BuildKit 可联网。

预览与正式版分别核对主开发授权、目标 develop 提交、CI 结果和版本事实源。按 [验收流程](../../scripts/acceptance/README.md) 使用 release-preview.py 或 release-final.py，禁止重打标签。发布后核对 Release 类型、安装器与 SHA256、实际下载及安装证据。保留首测结果、干预、缺测和单项豁免。覆盖安装必须逐版授权。

## 结项归档

按[文档归档检查](dev-test.md#文档归档检查)逐目录核对现行文件、归档与例外，记录每项去向和依据。按两条产品线分别核对版本事实源。保留当前 CLI 和 Workbench 的发布说明，以及尚在验证的候选文件。已被取代的说明移至 [历史发布说明](../archive/releases/)，更新相对链接。不要改动已发布标签。计划目录只留索引与活动版本，专题记录和旧环境手册随交付归档。


将正式版摘要与证据链接写入 [DEVLOG](../DEVLOG.md)，逐项核对 [TODO](../TODO.md)，保留转期原因和补验条件。归档后检查路径大小写、锚点及脚本引用。

计划首页按 `scripts/plan-phase.py` 区分编号。新版在唯一状态行正上方单列 `<!-- version-cycle:phases=1-5 -->`，阶段 1 至 5 依次为开题、批次开发、预览发布、正式发布、结项归档。未标记的历史计划沿用旧编号，阶段 3 至 6 分别对应新版 2 至 5。旧阶段 2 是独立计划阶段，迁移前须核对分批和依赖裁定。标记重复、冲突、错位或状态不唯一时停止。阶段号不代替发布授权。

归档后在 docs/plans/README.md 链接归档首页。尚无下一版活动计划时，check-plan-consistency.sh 核对当前 Workbench 版本的归档、结项归档授权、正式标签与提交引用。历史验收材料和未提交工作须保留。清理前逐一检查开发分支可达性，预发布只删除本版已被正式版取代的 Release 条目。

- 计划集归档：`docs/plans/<version>-dev-plans/` → `docs/archive/<version>-dev-plans/`
- 合入 main：结项时先确认 develop CI 绿（`gh run list --branch develop --workflow=workbench-ci.yml --json conclusion` 判 `success`），红则先修再合；绿后 `git checkout main && git merge --no-ff develop && git push origin main`，使 main 反映本轮已发布版本
- 清理 superseded 的 prerelease：`gh release delete <tag> --yes`（删 GitHub Release 条目，git tag 保留不删）
- 逐个核对本期分支与工作树，确认已合入、无未保存工作且获准清理后再删除。保留 develop、main 和标签。
- 另获对外回复授权后回写反馈站状态：`Wifabric/aisc-issues-feedback`，改 `status`/`updated_at` + 追加「开发者回复」，索引不手改（自动同步）

## 结项归档时的 Docker 资源清理

正式版验收完成且本期测试结束后，在执行过构建或验收的每台主机上核对 Docker 上下文。将结果记入本期归档的 `WRITEBACK.md`，先保存验收报告、构建日志和回滚所需信息。

1. **清点**。用 `docker context show`、`docker image ls --no-trunc`、`docker ps -a --no-trunc` 和 `docker system df` 记录上下文、镜像标签与 ID、容器和缓存占用。对照本期工单、构建和验收记录确认归属。用 `docker inspect --format '{{.Image}}' <容器ID>` 核对实际引用，包含已停止的容器。
2. **逐个处理**。检查 `aisc-dev-test:local`、`aisc-dev-test:rollback-*`、`aisc-qa:*`、临时检查镜像及工单专用的 `:base`、`:qa`。名称只用于筛选。确认属于本期、无容器引用、后续测试和回滚均不再需要后，复核标签仍指向清点时的 ID，再用 `docker image rm --no-prune <仓库:精确标签>` 逐个删除。共享、仍在用或归属不清的资源保留。
3. **保护运行环境**。保留正式版 `super-claude:latest`、在用的其他正式版镜像和可复用的 `aisc-node-base:*`。不得强制删除、全局清扫、停止或移除用户容器，也不得删除卷、挂载目录或工作区数据。
4. **单独核对构建缓存**。用 `docker buildx ls` 和 `docker buildx du --builder <构建器>` 核对范围。共享缓存默认保留。仅在明确授权覆盖目标构建器及清理范围、确认没有活跃构建后，才可用 `docker buildx prune --builder <构建器>` 按授权范围清理。不得将结项视为清空共享缓存的授权。
5. **复查**。重跑清点命令，对照正式版镜像 ID、容器状态及缓存占用。记录已删标签、保留原因、失败或未检查项及后续负责人。没有本期资源也要记录。正式版或工作区异常时停止清理并报告。

## 正式版发布与只读回放

从仓库根运行 [release-final.py](../../scripts/release-final.py)。先对照原话核实正式发布授权。完整版本、提交和授权号分别取自产品版本、目标提交及计划裁定。已发布的例子可直接只读回放。

~~~powershell
python -B scripts/release-final.py 2.2.2 579f3c63c85856f698f16b8fd03f7ea711965790 --decision D-60
~~~

新标签使用相同入口，加 `--evidence <gate-result.json> --reports <安装版全量> <DOM> <WebGL> <恢复DOM> <恢复WebGL>`。报告使用上一预览签收时的原文件。先不带 `--publish` 只读预检。脚本要求正式发布阶段、签收、收尾、正式 publish 裁定、干净 HEAD、对应本地发布门禁、发布说明和远端 develop 一致。三条工作流取同仓同提交 develop 的最新 push 或 workflow_dispatch。路径过滤未触发时在 develop 补跑指定工作流，等待通过。

核实明确授权后才追加 `--publish`。仅创建新正式标签。已有同提交标签时仅核验，无需重新跑旧门禁。网络中断时重用原参数去掉 `--publish`。核对 NSIS、正式 Release、资产摘要及下载文件。结果位于 `.tools/releases/v版本/`。接口配额不足可使用进程级 GH_TOKEN。不要在命令行或报告中写入令牌。

结项归档阶段的 final.md 使用本期格式，列出唯一正式发布裁定链接、标签指向的完整提交及 GitHub Release 和提交链接。离线一致性检查只比对登记，远端事实由上述命令复核。将每个 batch-N-tickets.md 链入计划首页对应的第 N 批表格行。

## 主开发预览入口

先按[隔离预检](../../scripts/acceptance/README.md#preview-readiness)记录环境与缺项。新标签发布时加 `-Readiness <本版预检记录.json>`。旧标签核验不补造记录。

用 `pwsh -File scripts/release-preview.ps1 -Version <X.Y.Z-preview.N> -Commit <40位SHA>` 执行只读预检。确认产品版本、干净 HEAD、远端 develop 和预览编号。每次发布都要用 -Decision 传入 docs/plans/版本-dev-plans/decisions.md#D-N。已有三次预览时只读预检也要求该引用。校验发布类型、完整版本、develop 和主开发原话，另按对话确认有效性。API 配额不足可通过进程环境 GH_TOKEN 提供访问权限，禁止把令牌放进命令行或证据。

仅在主开发授权后追加 `-Publish -Evidence <gate-result.json>`，要求同一提交干净的发布门禁及 develop 的 Workbench、CLI、Linux/macOS 三条 push 构建均为 success。任一缺失、跳过或未完成均停止。推送目标仅为新标签，NSIS workflow 构建并发布预览。等候中断时用同样的版本和提交加 `-VerifyOnly` 校验既有标签、CI、预发布状态与安装包 SHA256，不重复推送。成功后安装包与校验文件在 .tools/previews 下。禁止用本地打包代替。

安装后运行 `pwsh -File scripts/acceptance/preview.ps1 -InstallDir 'E:/AISC Workbench' -Installer '<完整安装包路径>' -Full > .tools/acceptance.json`。同目录保留配套 .sha256。省略 -Full 只做快速验收。保留失败、跳过、未测项，另核对 Windows WebView、实际账号和多主机场景。

## 裁定、断点与验收

裁定格式与 version-cycle 0.11 的 decision-check 一致。开批前使用 python scripts/acceptance/decision.py 计划目录 D-N batch 版本 "批号 来源 批准项"。安装前用 upgrade、完整候选版本与安装目标正斜杠路径。签收用 accept、完整版本及安装器 SHA-256。收尾用 close、目标版本及已签收的完整候选版本。每个裁定单独记录并核对原话，不从其他类型继承。只读预检不可替代主开发授权。

发布等待遇到网络错误时仅重试读取。检查 .tools/previews/完整版本/release-state.json，再用同版本、同提交和 -VerifyOnly 验证。已存在的同提交标签只核验，目标不符停止。成功产生 candidate.json、安装器和摘要文件，三者同目录保存。升级、故障注入和复测入口见 [验收说明](../../scripts/acceptance/README.md)。
