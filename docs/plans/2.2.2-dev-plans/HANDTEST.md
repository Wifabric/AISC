# Workbench 2.2.2 手测清单

> 状态：`可执行`（阶段 4 预览验证；主开发定稿）。
> 判据只来自 SPEC / D-N / 工单；真机项因本容器无 Docker 标 `NOT RUN`，由主开发在 Windows/Docker 环境执行。

## 前置准备（全局）

| 版本与测试范围 | 2.2.2（Workbench 2.2.2 PATCH；preview.1 产物） |

- 环境状态：真机 Windows 两台（D-2）+ Docker（D-22）+ cc-switch + 官方账号（D-4）+ 第三方供应商（D-20）+ 安装器（D-16）。
- 产物来源：Workbench 2.2.2 preview.N 安装包（版本号、哈希阶段 4 定）。
- 测试对象：真实安装或升级后的产物，不是开发构建。

## T1 工作区身份区分 host（D-2）

- **操作**：①两台 Windows 机器配置相同路径（如 `E:\projects`）为工作区；②分别在两机启动 Workbench、打开该工作区运行会话；③查看工作区列表与容器状态。
- **理想结果**：工作区列表出现 2 个条目（同路径、不同 machine_id）；两机互不碰撞、不误停另一台机器的远端容器；日志显示两个不同 workspace key。
- **异常判定**：同路径两机被识别为同一工作区、或一台机器会话导致另一台机器容器被停 → FAIL。
- **结果**：windows电脑1的aisc workbench连接windows电脑2中的aisc，电脑1中最近工作区（之前使用出现的）有两个E:\Projects,一个标签本机，一个标签工位电脑，但是选择彻底遗忘工位电脑的工作区报错：quarantine rename failed: 拒绝访问。 (os error 5) (WB_ERR_WORKSPACE_IO)，无法删除工位电脑那个工作区。此外，在最近工作区点击之前的记录，想快捷进入工作区，这两个记录都是打开本地的e:projects；选中远程电脑之后选择文件夹，按下一步进入工作区，会进入远程电脑的e:\projects，但是报错无法识别的参数: --machine 工位电脑
- **证据**：

## T2 官方凭据托管派发（D-4）

- **操作**：①cc-switch 托管官方账号凭据；②直连模式选择官方供应商并发起一条请求；③尝试在路由/聚合启用官方供应商。
- **理想结果**：直连请求派发到官方端点（provider 字段 = 官方供应商名）；官方供应商在路由/聚合候选层不可启用。
- **异常判定**：直连请求未到官方端点 → FAIL；官方可在路由/聚合启用 → FAIL。
- **结果**：cc-switch报错cc-switch provider routing failed: usage: aisc-cc-provider [-h] [--agent {claude,codex}] [--id ID] [--since SINCE] [--reveal-id REVEAL_ID] [--live] {list,add,edit,switch,delete,usage,fetc
- **证据**：
- **草案项**：Codex OAuth token 托管取决于 cc-switch 上游——上游不支持则此子项记 `NOT RUN` + 原因，不转通过。

## T3 路由/聚合排序派发（D-20 子项 8）

- **操作**：①路由/聚合模式将排序为 1 的供应商启用；②发起请求；③执行 `/model` 查看。
- **理想结果**：CLI 实际使用排序 1 的供应商；`/model` 显示与该供应商一致；不受直连选定影响。
- **异常判定**：实际派发到非排序 1 供应商、或 `/model` 显示不一致 → FAIL。
- **结果**：实际派发到非排序 1 供应商、或 `/model` 显示不一致 → FAIL；路由/聚合模式是否可以使用直连的配置方式，需要调查清楚，正确配置好
- **证据**：

## T4 工作区容器 docker CLI + sock 透传（D-22）

- **操作**：①确认开关默认开；②启动工作区容器；③在工作区 bash 执行 `docker --version`、`docker ps`；④关闭开关后重启容器验证不挂 sock。
- **理想结果**：`docker --version` 可用；`docker ps` 列出宿主容器（非空）；`config.json` `defaults.mount_docker_sock` = true；关闭时 `docker` 不可用（不挂 sock）。
- **异常判定**：开关开时 docker 不可用 → FAIL；关闭时仍挂 sock → FAIL。
- **结果**：AISC安装好之后，重新生成镜像，运行docker --version和docker ps都报错：zsh: command not found: docker
- **证据**：

## T5 安装包内嵌软件联动（D-16）

- **操作**：①安装 Workbench 2.2.2；②检查内嵌工具版本（Claude Code / Codex / cc-switch / mihomo / yazi / zsh）。
- **理想结果**：内嵌工具全部 bump 到构建时最新稳定版并联动刷新；`versions.env` 含 `ZSH_VERSION` + checksum；`zsh --version` = 构建时最新稳定版。
- **异常判定**：内嵌软件未联动、或 zsh 未进版本联动 → FAIL。
- **结果**：zsh是5.9，但是我codex仍然是0.166（明确一点，就是每次安装包重新安装workbench，内嵌工具都必须升级到要求）
- **证据**：

## T6 内置模块/成员卸载重装（D-17）

- **操作**：①卸载「科研基础/开发基础」模块；②单独移除某内置成员；③从扩展市场重装。
- **理想结果**：模块真删（扩展市场模块列表不含已删模块）、可重装恢复；内置成员单独移除后模块仍在（不连坐）。
- **异常判定**：模块无法删除、或成员移除连带整个模块 → FAIL。
- **结果**：PASS
- **证据**：

---

> 抽象描述（”可用””正常”）不合格。

## 复测回填约定

- 回填逐项标 `PASS / FAIL / NOT RUN`，不许自由文本代替。
- `FAIL` 必附失败现象：哪一步断 + 报错/日志要点。
- `NOT RUN` 写清没测的原因（如「本环境无 Docker」）。
