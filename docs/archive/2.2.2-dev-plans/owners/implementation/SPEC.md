# Workbench 2.2.2 · 实施切片

共同范围见[阶段规格](../../SPEC.md)，验收见[手测清单](../../HANDTEST.md)（阶段 4 已定稿）。

## 切片范围

本切片（`implementation/`）承接 AISC 仓内全部代码/脚本/文档改动：D-2、D-3、D-4、D-5、D-6、D-7、D-8、D-11、D-12、D-13、D-14、D-15、D-16、D-17、D-18、D-19、D-20、D-21、D-22。

## 不在本切片

- **D-1** 版本事实源 → 主开发阶段 5 独占。
- **D-9** `check-git-auth.sh --fix` → 家目录仓，跨仓单独处理。
- **D-10** PROJECT_MAP §3 拆两张表 → 已落地，无需工单。
- **真机 HANDTEST 执行** → 主开发阶段 4（D-2 两机 / D-4 派发 / D-16 安装器 / D-17 卸载 / D-20 路由聚合 / D-22 sock）。

## 批次 / 工单草案（S3 `/to-tickets` 落成 `tickets/b*.md`）

| 批次 | 工单 | D-N | 可交付行为 | 前置 | 验收形态 |
|---|---|---|---|---|---|
| 1 | b1 | D-19 | codex github MCP 补 `type="http"`（blocker） | 无 | 测试型（codex 启动不报错） |
| 1 | b2 | D-13/14/15/21 | 工作记录预览：斜杠保真 + 归类 + 后台刷新 + 折叠持久化 + 超链接 | 无 | 测试型（vitest+pytest） |
| 1 | b3 | D-12 | 标签 running 与后端 `runtimeState` 对账 + 运行诊断日志 | 无 | 测试型 + 人工 |
| 1 | b4 | D-18 | 自迭代注入来源标注「本地/<技能名>」 | 无 | 测试型 + 人工 |
| 1 | b5 | D-3 | 远端文件/文件夹选择页重做（本机不变） | 无 | 人工（真机远端） |
| 2 | b6 | D-2 | 工作区身份 machine 维度（Python + Rust 镜像 + 本地默认机） | 无 | 测试型（pytest+cargo）+ 真机两机 |
| 2 | b7 | D-11 | 「打开文件夹」+ cc-switch 管理文件夹同步（全量兜底 + 增量监听） | 无 | 测试型 + 人工 |
| 2 | b8 | D-22 | 容器内置 docker CLI + `mount_docker_sock` 开关（默认开） | 无 | 命令型（真机 `docker ps`） |
| 3 | b9 | D-4 | 官方凭据托管：官方仅直连 + 分 provider 托管（Codex OAuth 草案） | 无 | 真机派发（含 OAuth 草案项） |
| 3 | b10 | D-20 | 供应商侧边栏 8 子项（官方不可路由/聚合等） | b9「官方仅直连」契约 | 测试型 + 真机路由/聚合 |
| 3 | b11 | D-5 | 供应商 UI shadcn 视觉（不改语义） | 无（可与 b10 并行） | 截图对比 + vitest |
| 4 | b12 | D-17 | 内置模块真删 + 内置成员单独移除 | 无 | 真机卸载/重装 |
| 4 | b13 | D-16 | zsh pin 进 `versions.env` + 内嵌软件版本联动 | 无 | 命令型（`check-release-deps.sh` 绿） |
| 4 | b14 | D-6 | 离线依赖刷新一条脚本 | 无 | 命令型（复跑 `check-release-deps.sh` 绿） |
| 4 | b15 | D-7/8 | adapter 派发判据 + 发布后验证（`AGENTS.md`/`GLOSSARY.md` 文档） | 无 | 文档落地 |
| 5 | [b16](tickets/b16.md) | D-17 | 内置成员删除级联及共享保护 | b12 | [证据](../b16.evidence.md) |
| 5 | [b17](tickets/b17.md) | D-16 | zsh 5.9.2 编译 | b13 | [证据](../b17.evidence.md) |
| 6 | [b18](tickets/b18.md) | D-2 | 远程遗忘与带空格机器名 | 无 | [证据](../b18.evidence.md) |
| 6 | [b19](tickets/b19.md) | D-20 | 路由入口与排序派发 | 无 | [证据](../b19.evidence.md) |
| 6 | [b20](tickets/b20.md) | D-16 | 内嵌件与镜像联动 | 无 | [证据](../b20.evidence.md) |
| 7 | [b21](tickets/b21.md) | D-16 | Codex GitHub MCP 移除 stdio 键 | 无 | [证据](../b21.evidence.md) |
| 7 | [b22](tickets/b22.md) | D-20 | Claude 留空清除角色键 | 无 | [证据](../b22.evidence.md) |
| 7 | [b23](tickets/b23.md) | D-20 | 聚合 /models 去重并集 | 无 | [证据](../b23.evidence.md) |

**批次顺序**：批次 1/2 无前置、可并行；批次 3 的 b10 依赖 b9 契约；批次 4 独立收尾。

第 7 批按 [b21](tickets/b21.md)、[b22](tickets/b22.md)、[b23](tickets/b23.md) 原验收形态复核。

## 第 8 批工单图（模板生成，主开发已确认）

[阶段规格](../../SPEC.md)已确认。按 version-cycle S3 工单模板整理，未执行独立的 `/to-tickets`。

| 工单 | 承接的已集成工单 | 用户故事 | 验收入口 |
|---|---|---|---|
| [b24](tickets/b24.md) | b22、b23 | 1–13 | 原生选模 → 下一条请求的供应商与模型，T3-A 至 T3-E |
| [b25](tickets/b25.md) | b21 | 14–23 | Codex 标签页与 Bash → 版本、调用次数及退出码，T5-A 至 T5-C |

两张工单互不依赖。前置代码均已进入集成分支。主开发已确认，两项均已合入本地集成分支。共享契约归主开发，容器校验清单串行刷新。以最新集成点为基线，各自独立验证；合入后运行全量门禁。

## 第 9 批

[b26 开发验证与诊断](tickets/b26.md) 承接 b24、b25，按门禁、运行环境、故障诊断串行验证。工具链缺项记 PARTIAL。安装验收见 T5-D。

## 第 12 批工单图

2026-12-13 主开发已确认 8 张工单，取代技术澄清前的 5 张草案。[父规格 #123](https://github.com/Wifabric/AISC/issues/123) 与[本地规格](../../SPEC.md)一致。已回读 GitHub 原生父子关系、阻塞关系、正文和 ready-for-agent 标签。

| 工单 | GitHub | 交付行为 | 前置 | 手测 |
|---|---|---|---|---|
| [b29](tickets/b29.md) | [#124](https://github.com/Wifabric/AISC/issues/124) | Codex 双入口启动修复 | 无 | T5-A |
| [b30](tickets/b30.md) | [#125](https://github.com/Wifabric/AISC/issues/125) | 工作区标签切换限制 | 无 | T3-F |
| [b31](tickets/b31.md) | [#126](https://github.com/Wifabric/AISC/issues/126) | 供应商优先级与即时刷新 | 无 | T3-A、T3-D、T3-G |
| [b32](tickets/b32.md) | [#127](https://github.com/Wifabric/AISC/issues/127) | 多供应商自动故障回退 | 无 | T3-G |
| [b33](tickets/b33.md) | [#128](https://github.com/Wifabric/AISC/issues/128) | 聚合原生选模与去重 | 无 | T3-B、T3-C、T3-E |
| [b34](tickets/b34.md) | [#129](https://github.com/Wifabric/AISC/issues/129) | 分段超时与故障回退 | b32 | T3-H |
| [b35](tickets/b35.md) | [#130](https://github.com/Wifabric/AISC/issues/130) | 故障回退提示与诊断 | b32 | T3-I |
| [b36](tickets/b36.md) | [#131](https://github.com/Wifabric/AISC/issues/131) | 在途请求与供应商重排 | b31, b32 | T3-J |

首轮可启动 b29–b33。b32 完成后解锁 b34、b35，b31 和 b32 都完成后解锁 b36。共享代理、界面及容器校验清单的修改在合入时逐项复验。交付仍按 D-23 核验 develop CI 和标签构建。

## 第 14 批 · preview.5 反馈

本切片承接 [第 14 批规格](../../SPEC.md) 的 U-23、U-24。详见[工单图草案](../../batch-14-tickets.md)。安装版验收工具与证据准备归本切片，发布和真机签收由主开发独立裁定。
