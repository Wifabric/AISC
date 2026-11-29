# Workbench 2.2.0 阶段计划

- **状态**：阶段 4（预览验证）· b19–b25 全部合入 develop、版本 bump `2.2.0-preview.4`；CI 构建完成（Release `v2.2.0-preview.4` 已挂安装包 + sha256）；待真机复测

## 目标

把 10 项已裁定反馈（7 新 + 3 悬账）转变成 Workbench 2.2.0 的可验收交付：修 4 个阻断 bug、重组 4 处 UX、给终端加基础富文本渲染、给标签卡住加可观测性、清 Windows 升级脚本竞态。

## 人工门位置

- 默认：预览验证阶段的交付确认（只有主开发）。

## 切片

| 切片 | Owner | 范围 |
|---|---|---|
| A 扩展市场+安装/镜像 | wangyuncepu | D-1 / D-3 / D-10 |
| B Provider | wangyuncepu | D-2 |
| C 侧边栏+工作记录+网络 | wangyuncepu | D-4 / D-5 / D-6 / D-7 |
| D 终端渲染+可观测性 | wangyuncepu | D-8 / D-9 |

## 批次

| 批次 | 切片 | 标题 | blocking edges | 状态 |
|---|---|---|---|---|
| b1 | A | 扩展市场整组安装修复 | — | 已完成 |
| b2 | A | 镜像默认产物清空 | — | 已完成 |
| b3 | A | Windows 升级脚本清理竞态 | — | 已完成 |
| b4 | B | Provider 官方直连切换/刷新 | — | 已完成 |
| b5 | C | 侧边栏刷新 + 实时 push | — | 已完成 |
| b6 | C | 网络节点 UI 重组 | — | 已完成 |
| b7 | C | 工作记录超链接报错 | — | 已完成 |
| b8 | C | 工作记录预览 UI 拆解 | — | 已完成 |
| b9 | D | 标签卡住可观测性 | — | 已完成 |
| b10 | D | 终端富文本渲染基础 | — | 已完成 |
| b11 | D | 命令折叠 | b10 | 已完成 |
| b12 | D | 路径点击 | b10 | 已完成 |
| b13 | C | T1 实时 push 接线（CLI 新建会话） | — | 已完成 |
| b14 | C | T2 前半：节点可点 + 面板分块 | — | 已完成 |
| b15 | A | T3 整组安装 sibling preflight 报错 | — | 已完成 |
| b16 | A | T3 子技能树形 UI | — | 已完成 |
| b17 | C | T5 markdown 导入 | — | 已完成 |
| b18 | D | T6 终端 MD 视图补齐 | — | 已完成 |
| b19 | C | T1 实时 push 接线（会话创建事件源） | — | 已完成 |
| b20 | C | T1 工作记录删除保护 | — | 已完成 |
| b21 | C | T2 代理组面板 clash-verge 简化（选组即切 + 两列） | — | 已完成 |
| b22 | C | T2 出站模式 + 系统代理 + TUN + 测全部延迟 | b21 | 已完成 |
| b23 | A | T3 整组安装 root-cause（de-block 兄弟阻断） | — | 已完成 |
| b24 | C | T5 markdown round-trip fidelity（剥内部记录） | — | 已完成 |
| b25 | D | T6 MD 视图对齐预览（重做 b18） | — | 已完成 |

## 共享写冲突检查

| 共享文件 / 契约 | 涉及工单 | 处理 |
|---|---|---|
| `workbench/src/stores/workRecords.ts` | b5 / b7 / b8 | 串行（b7 → b8 → b5，归主开发） |
| `workbench/src/features/workspace-explorer/WorkRecordsView.vue` | b7 / b8（b5 可能） | 串行，归主开发 |
| 终端渲染管线 | b10 / b11 / b12 | 串行（b11/b12 blocked by b10） |
| `workbench/src/features/terminal/`（b9 探针 vs b10 渲染） | b9 / b10 | 建议串行或主开发协调，切片落定时复查 |
| `workbench/src/features/usage/ProxyNodes.vue` + `stores/usage.ts` | b21 / b22 | 串行（b22 blocked by b21） |
| `proxy_nodes` IPC（network.py / aisc-proxy-nodes / runtime.rs / ipc.ts） | b21（读） / b22（写） | 串行（b22 扩展 IPC，b21 只读现有） |
| 版本事实源（`tauri.conf.json` / `VERSION`） | 无（阶段 5 才 bump） | 主开发独占 |

## 链接

- INTAKE：`docs/plans/2.2.0-dev-plans/INTAKE.md`
- SPEC：`docs/plans/2.2.0-dev-plans/SPEC.md`
- decisions：`docs/plans/2.2.0-dev-plans/decisions.md`
- HANDTEST：`docs/plans/2.2.0-dev-plans/HANDTEST.md`
- DELIVERY：（阶段 5/6 产出）
