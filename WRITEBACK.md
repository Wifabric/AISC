# 2.2.1 结项 WRITEBACK

本轮（Workbench 2.2.1，preview.4 → preview.7 四轮真机验证）的归因与最小变更提案，供下一版开题参考。

## W-1 离线依赖刷新是五步手工流程，宜收敛成一条脚本

- **归因**：final 门禁 `check-release-deps.sh` 拦下 codex/claude DRIFT（preview 周期内 npm 上游发新版）。刷新需五步：bump `versions.env` + `Dockerfile` ARG → `stage_npm.py --no-companions` → 改 `vendor/manifest.json` → `vendor-refresh.sh` 重算 checksum → 复跑 `check-release-deps.sh`，任一步漏掉都会红。本轮按 2.2.0 W-1 的教训做对了，但仍是手工多步、易漏。
- **提案**：把「刷新离线依赖」收敛成一条脚本——读 `check-release-deps` 的 DRIFT 输出，自动 bump + stage + manifest + refresh，或在 DRIFT 输出里附一键恢复命令。
- **Owner**：主开发
- **落点**：`scripts/check-release-deps.sh` 或新增 `scripts/refresh-offline-deps.sh`

## W-2 路由/聚合 adapter 派发是容器盲区，真机 HANDTEST 是硬门槛

- **归因**：D-20 #3（活动供应商按 `provider_order` 重指）容器内只能覆盖 `model_routes` 单元层（`test_model_routes.py` 19 passed），真机 adapter 派发（`model_route_worker.endpoint`）依赖 Docker/cc-switch，本容器无 Docker，只能靠 Windows HANDTEST P24 覆盖。
- **提案**：路由/聚合「活动供应商选择 / 派发」类改动，验收必须含真机 HANDTEST 字段级项（P 项写清「终端下一条请求由哪家处理」），容器回归只作必要非充分条件；固化「容器无 Docker → adapter 派发 NOT RUN → 真机 HANDTEST 兜底」的判据。
- **Owner**：主开发
- **落点**：`AGENTS.md`「环境前置」节，或 `GLOSSARY.md`「真机派发」

## W-3 发布后验证（全新安装 + 升级）容器不可做，须主开发 Windows 执行或裁定跳过

- **归因**：2.2.1 final 的「全新安装 + 覆盖升级」两条发布后验证路径在容器内无法执行（无 Windows），每版都悬置到主开发补测或裁定跳过。
- **提案**：把「发布后验证由主开发在 Windows 执行、或明确裁定跳过」写入 `AGENTS.md`「发布」节，避免每版重复悬置。
- **Owner**：主开发
- **落点**：`AGENTS.md`「发布」节

## W-4 git/gh 凭据配置会被清空，需一条恢复入口

- **归因**：本会话两次 `git push` 报 `could not read Username`（`~/.gitconfig` 被清），`gh auth` 亦失效；凭据走 `secrets/git/credential-helper.sh` + `gh-owner`，但全局配置不稳定，曾中断发布推送。
- **提案**：`scripts/check-git-auth.sh`（家目录仓）增 `--fix`，一键重配全局 `credential.helper` + `useHttpPath`；AISC 发布前把它纳入 checklist。
- **Owner**：主开发
- **落点**：家目录仓 `contracts/skills/home-repo/scripts/check-git-auth.sh`
