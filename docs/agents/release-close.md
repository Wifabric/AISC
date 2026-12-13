# 发布与结项

- **发布后验证**：全新安装 + 覆盖升级由主开发在 Windows 执行、或明确裁定跳过（容器无 Windows，不可做）。
- 发布前门禁：`bash scripts/local-gates.sh --release`（全量门禁 + `scripts/check-release-deps.sh`：3 件离线依赖当前版 vs 最新版 + 备用镜像探活；红即停）
- 监听 CI 构建：轮询 `gh run view <id> --json conclusion` 判 `success/failure`；别用 `gh run watch --exit-status | tail`（管道退出码被 tail 吞掉，误判成败）
- **任何判断成败的命令都别接 `| tail`**：`bash scripts/local-gates.sh 2>&1 | tail` 同理，门禁 `exit 1` 被 `tail` 的 `exit 0` 吞掉；要判成败就 `set -o pipefail` 或直接看 `PASS`/`PARTIAL`/`FAIL` 标记。

### 结项归档

- 计划集归档：`docs/plans/<version>-dev-plans/` → `docs/archive/<version>-dev-plans/`
- 合入 main：结项时先确认 develop CI 绿（`gh run list --branch develop --workflow=workbench-ci.yml --json conclusion` 判 `success`），红则先修再合；绿后 `git checkout main && git merge --no-ff develop && git push origin main`，使 main 反映本轮已发布版本
- 清理 superseded 的 prerelease：`gh release delete <tag> --yes`（删 GitHub Release 条目，git tag 保留不删）
- 清理开发分支：删当次产生的 `<version>-*` 分支（本地 `git branch -D` + 远端 `git push origin --delete`），保留 develop/main 与 tag
- 回写反馈站状态：`Wifabric/aisc-issues-feedback`，改 `status`/`updated_at` + 追加「开发者回复」，索引不手改（自动同步）

## 主开发预览入口

用 `pwsh -File scripts/release-preview.ps1 -Version <X.Y.Z-preview.N> -Commit <40位SHA>` 执行只读预检。确认产品版本、干净 HEAD、远端 develop 和预览编号。每次发布都要用 -Decision 传入 docs/plans/版本-dev-plans/decisions.md#D-N。已有三次预览时只读预检也要求该引用。校验发布类型、完整版本、develop 和主开发原话，另按对话确认有效性。API 配额不足可通过进程环境 GH_TOKEN 提供访问权限，禁止把令牌放进命令行或证据。

仅在主开发授权后追加 `-Publish -Evidence <gate-result.json>`，要求同一提交干净的发布门禁及 develop 的 Workbench、CLI、Linux/macOS 三条 push 构建均为 success。任一缺失、跳过或未完成均停止。推送目标仅为新标签，NSIS workflow 构建并发布预览。等候中断时用同样的版本和提交加 `-VerifyOnly` 校验既有标签、CI、预发布状态与安装包 SHA256，不重复推送。成功后安装包与校验文件在 .tools/previews 下。禁止用本地打包代替。

安装后运行 `pwsh -File scripts/acceptance/preview.ps1 -InstallDir 'E:/AISC Workbench' -Installer '<完整安装包路径>' -Full > .tools/acceptance.json`。同目录保留配套 .sha256。省略 -Full 只做快速验收。保留失败、跳过、未测项，另核对 Windows WebView、实际账号和多主机场景。

## 裁定、断点与验收

裁定格式与 version-cycle 0.11 的 decision-check 一致。开批前使用 python scripts/acceptance/decision.py 计划目录 D-N batch 版本 "批号 来源 批准项"。安装前用 upgrade、完整候选版本与安装目标正斜杠路径。签收用 accept、完整版本及安装器 SHA-256。收尾用 close、目标版本及已签收的完整候选版本。每个裁定单独记录并核对原话，不从其他类型继承。只读预检不可替代主开发授权。

发布等待遇到网络错误时仅重试读取。检查 .tools/previews/完整版本/release-state.json，再用同版本、同提交和 -VerifyOnly 验证。已存在的同提交标签只核验，目标不符停止。成功产生 candidate.json、安装器和摘要文件，三者同目录保存。升级、故障注入和复测入口见 [验收说明](../../scripts/acceptance/README.md)。
