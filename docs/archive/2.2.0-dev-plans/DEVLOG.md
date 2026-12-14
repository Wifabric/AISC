> 原日志 L15–22 · [时间线](../../DEVLOG.md)

## Workbench 2.2.0 正式发布（2026-11-30）

2.2.0 经 8 个 preview 迭代（v2.2.0-preview.1 … preview.8）真机验证后正式发布：tag `v2.2.0`（final，非 prerelease），setup.exe 434.65 MB + sha256 `e84ff6a9…7507`。preview.8 交付确认 3/3 PASS（T2 策略组可点 / T8 终端闪烁根修 / 设置导航）；发布后验证经主开发裁定跳过。离线依赖刷新 cc-switch v5.11.4 / codex 0.172.0 / claude 2.1.332。计划集已归档 `docs/archive/2.2.0-dev-plans/`，结项 WRITEBACK 见 `WRITEBACK.md`。见[发布说明](../../releases/v2.2.0.md)。

## Workbench 2.2.0 批次完成（2026-11-28）

10 项已裁定反馈（7 新 + 3 悬账，D-1…D-10）切为 12 张工单 b1…b12，经 implement-spec 全部合入基线 develop（integration `2.2.0-wangyuncepu-integration`）。code-review 两轴修复全回写：修复 2 个预存测试失败（skill_repo 拒路径穿越 + office-hours 测试隔离）、刷新 adapter vendor checksum、i18n 孤儿键检查接入（非阻断）。统一源码回归：Python 1,912 通过（15 跳过、231 子测试）、cargo 409 通过、vitest 968 通过、vue-tsc 0 错、vendor 1,355 项校验全绿。HANDTEST 已转「可执行」，待主开发宣布收尾进入 preview。见[开发计划](README.md)。
