# AISC 架构与修改边界

[项目地图](../PROJECT_MAP.md) · [隐藏依赖](agents/hidden-dependencies.md) · [验证入口](agents/dev-test.md)

## 一次操作经过哪些层

| 入口 | 调用与责任 | 修改后怎么查 |
|---|---|---|
| 桌面 | [Vue](../workbench/src/) 的视图和 store 经 IPC 进入 [Tauri](../workbench/src-tauri/src/)。终端由 [workspaceRuntime](../workbench/src/stores/workspaceRuntime.ts) 管理流，Terminal 负责呈现。 | 分别核对事件、字节流与渲染。在安装版复验持续输出、回底、分屏和恢复。 |
| 宿主 CLI | [命令](../src/aisc/cli/commands/) 解析参数和输出，[应用层](../src/aisc/application/) 编排，[领域层](../src/aisc/domain/) 描述规则，[适配器](../src/aisc/adapters/) 访问 Docker 和文件。 | 同查 CLI 帮助、退出码、[机器输出](../src/aisc/schemas/)与桌面消费端。保持既有字段语义。 |
| 工作区 | [runtime](../src/aisc/application/runtime.py) 组织容器运行，镜像由 [Dockerfile](../container/Dockerfile) 生成，[entrypoint](../container/entrypoint.sh) 初始化环境后进入引擎。 | 分别确认实际工作区、容器、镜像 ID 与引擎版本。镜像内容变化需重建，前端热更无法替代。 |

## 状态与兼容

- [资源发现](../src/aisc/application/resources.py)依次检查显式参数、环境变量、冻结程序随包资源、源码仓、数据根 bundle、安装包祖先目录。先查实际命中的资源，再判断源码改动是否生效。
- 区分用户配置、工作区覆盖、容器索引和会话数据。查 [registry](../src/aisc/adapters/container_registry.py) 的默认容器及工作区映射，兼容读取参照 [state 文件](../src/aisc/adapters/state_file.py)。迁移前核对旧数据、锁和失败恢复，禁止凭当前目录猜测唯一容器。
- transcript 位于数据根。[Python](../src/aisc/application/data_root.py) 与 [Rust](../workbench/src-tauri/src/data_root.rs) 必须一致。会话标识来自各引擎，工作记录索引不能代替原始会话。升级时同时验证旧记录读取和新记录写入。

## 供应商和扩展

[供应商适配器](../container/aisc-cc-provider) 对接 cc-switch。Claude、Codex 分别维护模式。直连选定供应商，官方账号可刷新登录。路由由 cc-switch 原生代理派发，按启用顺序同步队列并故障回退。模式切换前关闭全部标签。原聚合配置迁移到路由，新工作区默认直连。核验时区分面板状态、原生模型菜单与下一条请求的实际接收方。

[扩展适配器](../container/aisc-extensions-adapter) 处理来源、整组预检与安装。[随包技能](../container/cc_switch_skills.py) 通过摘要和登记状态判断是否同步，保留各引擎的启用选择。AISC_SKILLS_SYNC 可取 auto、always、off。锁降级时保留已有目录与确认保护，成功后才更新标记。

## 信任边界

容器可访问挂载目录和获准的网络。按不可信输入处理工作区配置、归档成员和外部扩展，校验路径越界、链接与重名，避免把参数拼入 shell。凭据、用户配置、诊断原文和运行数据不得随提交或安装包分发。故障注入仅在隔离环境执行。改动依赖后运行 `bash tools/vendor-verify.sh`，升级链另看[打包与渠道](agents/release-close.md#打包与渠道)。
