# Workbench 2.2.2 阶段计划

**状态：阶段 4（预览验证中，preview.3 修复批次 b21–b23 已合入，待构建 preview.3）**

## 目标

Workbench 2.2.2（PATCH），共 20 项 D-1…D-22：8 悬账/WRITEBACK + 11 反馈站新反馈 + 1 新增功能（工作区容器 docker CLI + docker.sock 透传）。CLI 0.3.2 独立定版。

## 人工门位置

- 默认：预览验证阶段的**交付确认**（只有主开发）。

## 切片

| 切片 | Owner | 分支 | 范围 |
|---|---|---|---|
| implementation | 主开发指派 | `2.2.2-bN-<topic>`（逐工单，阶段 3 起） | AISC 仓内 D-2…D-8、D-11…D-22（19 项），见 `owners/implementation/SPEC.md` |

> 不在切片：D-1（版本事实源，主开发阶段 5 独占）、D-9（家目录仓 `--fix`，跨仓）、D-10（已落地 PROJECT_MAP §3）、真机 HANDTEST 执行（主开发阶段 4）。

## 批次

| 批次 | 切片 | 标题 | blocking edges | 流程 | 状态 |
|---|---|---|---|---|---|
| 1 | implementation | b1–b5 独立修复（D-19、D-13/14/15/21、D-12、D-18、D-3） | 无 | Matt | 已完成 |
| 2 | implementation | b6–b8 后端契约（D-2、D-11、D-22） | b8 等 b6 | Matt | 已完成 |
| 3 | implementation | b9–b11 供应商域（D-4、D-20、D-5） | b10 等 b9，b11 等 b10 | Matt | 已完成 |
| 4 | implementation | b12–b15 扩展/内嵌/脚本/文档（D-17、D-16、D-6、D-7/8） | b13 等 b8 | Matt | 已完成 |
| 5 | implementation | b16–b17 阶段4 入口追加裁定（b12 删除级联 + zsh 5.9.2） | b16 等 b12，b17 等 b13 | Matt | 已完成 |
| 6 | implementation | b18–b20 preview.2 修复批次（HANDTEST T1–T5 FAIL） | 无 | Matt | 已完成 |
| 7 | implementation | b21–b23 preview.3 修复批次（HANDTEST 复测 T3/T5 FAIL） | 无 | Matt | 已完成 |

## 共享写冲突检查

| 共享文件 / 契约 | 涉及工单 | 处理（串行 / 归主开发） |
|---|---|---|
| `runtime.py`（工作区 key `:652-659` vs 挂载 `:46-74`/`:1183-1215`） | b6 / b8 | 串行（b8 等 b6） |
| `container/Dockerfile`（docker CLI vs zsh pin） | b8 / b13 | 串行（b13 等 b8） |
| 供应商 UI `.vue`（语义 vs 视觉） | b10 / b11 | 串行（b11 等 b10） |
| `model_routes.py`（官方仅直连契约） | b9 / b10 | 串行（b10 等 b9） |

## 链接

- INTAKE：`INTAKE.md`
- SPEC：`SPEC.md`（阶段 2 产出）
- decisions：`decisions.md`
- HANDTEST：`HANDTEST.md`（阶段 2 起草，标「草案」）
- DELIVERY：（阶段 6 产出）
