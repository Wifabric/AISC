# 2.2.0 结项 WRITEBACK

本轮（Workbench 2.2.0，8 个 preview）的归因与最小变更提案，供下一版开题参考。

## W-1 依赖刷新要跑 staging，不只是改 pin

- **归因**：preview.8 刷新离线依赖（cc-switch / codex / claude）时，第一版只改了 `config/versions.env` + `Dockerfile` ARG，漏了 stage 下载件 + 重生成 `vendor/checksums.txt`，CI 构建失败（checksums 仍指向旧版 npm tarball）。
- **提案**：改 `config/versions.env` 任一 pin 后，必须连跑 `scripts/stage-npm.sh --no-companions` + `scripts/stage-cc-switch.sh` + `tools/vendor-refresh.sh`，再提交；可下沉为一条 pre-commit 检查（核对 pin ↔ `container/downloads/` ↔ `vendor/checksums.txt` 三者一致）。
- **Owner**：主开发
- **落点**：`AGENTS.md`「发布」节，或 `scripts/check-release-deps.sh` 增加一致性核对

## W-2 终端周期性闪烁：先找自指反馈，别急着加阈值

- **归因**：T8 终端 CLI 闪烁，b45 加 0.5px 死区是膏药（现场 >0.5px 抖动绕过），b47 才定位根因 = `actualCell()` 的「screen/cols 自指测量」追自己的取整残差。
- **提案**：这类「周期性重绘/闪烁」先查测量是否自指（measure→grid→measure 回路），优先换成网格无关的权威值（xterm `_renderService.dimensions.css.cell`），阈值只作 fallback 护栏。
- **Owner**：主开发
- **落点**：已固化于 `Terminal.vue` b47 注释 + 回归测试；可补进 PROJECT_MAP §8「改终端渲染/可观测」

## W-3 真机复测回填约定有效，沿用

- **归因**：preview.7 / preview.8 的 `PASS / FAIL / NOT RUN`（FAIL 附现象）约定让复测结果可判定、可归档，避免自由文本歧义。
- **提案**：沿用，不改变。
- **Owner**：主开发
- **落点**：`skills/templates/HANDTEST.md`（已固化）
