# 第 14 批工单图（已确认）

来源 preview.5，依据 [规格 #143](https://github.com/Wifabric/AISC/issues/143)、[阶段规格](SPEC.md) 与 [D-38～D-42](decisions.md#D-38)。U-23、U-24 均为 P0。[D-43](decisions.md#D-43) 确认以下拆分及依赖，授权进入 implement-spec。评审范围见 [D-44](decisions.md#D-44)。

| 序号 | 工单 | 前置 | 交付行为 |
|---|---|---|---|
| 1 | [b48 升级前识别受保护文件并提示冲突](owners/implementation/tickets/b48.md) · [#144](https://github.com/Wifabric/AISC/issues/144) | 无 | 让安装器在写入前识别历史官方包和用户文件，遇到会覆盖用户文件或阻碍校验的冲突时说明原因、路径与处理办法。 |
| 2 | [b49 安装失败时恢复旧版本](owners/implementation/tickets/b49.md) · [#145](https://github.com/Wifabric/AISC/issues/145) | b48 | 先暂存并校验候选版，成功后才替换；若安装中断，原有 Workbench、注册状态和工作区仍可使用。 |
| 3 | [b50 清理跨版本遗留的官方离线包](owners/implementation/tickets/b50.md) · [#146](https://github.com/Wifabric/AISC/issues/146) | b49 | 让稳定版、上一预览版及已经积累旧包的 preview.5 用户直接覆盖升级，无需手工移包。 |
| 4 | [b51 镜像重建失败后保留新版并可重试](owners/implementation/tickets/b51.md) · [#147](https://github.com/Wifabric/AISC/issues/147) | b49 | 安装成功后分别报告 Workbench 与镜像状态。Docker 暂不可用或重建失败时保留已有可用镜像，下次启动可重试。 |
| 5 | [b52 恢复生产版 Codex 双入口首屏](owners/implementation/tickets/b52.md) · [#148](https://github.com/Wifabric/AISC/issues/148) | 无 | 修正生产构建的终端解析异常，让 Codex 标签及 Bash 中的 codex 都能显示并接受输入。 |
| 6 | [b53 显示故障后自动恢复原会话](owners/implementation/tickets/b53.md) · [#149](https://github.com/Wifabric/AISC/issues/149) | 无 | 终端显示故障时重建故障视图一次，接续缓存和实时输出，保留后台任务。 |
| 7 | [b54 自动恢复失败时提供手动处置](owners/implementation/tickets/b54.md) · [#150](https://github.com/Wifabric/AISC/issues/150) | b53 | 在故障终端内提供重新加载终端、复制诊断信息和关闭标签三个操作。 |
| 8 | [b55 完成安装升级与终端十组真机验收](owners/implementation/tickets/b55.md) · [#151](https://github.com/Wifabric/AISC/issues/151) | b50、b51、b52、b54 | 用同一候选版验证安装、镜像和终端交互，区分首次结果、人工干预和复测。 |

## 依赖说明

- 首轮无前置工单为 b48、b52、b53。开工检查通过后可实施。
- b49 复用 b48 的冲突判定。b50 在可回滚的替换流程内清理旧包。b51 以安装成功为重建起点，不依赖历史包清理。
- b52 校正生产构建，b53 用故障注入验证视图恢复，两者可单独验证。b54 使用 b53 的恢复失败状态。
- b55 在 b50、b51、b52、b54 完成后核验组合行为。脚本与清单随本批交付。主开发另行授权发布后才能实测 CI 安装包，不能让签收阻塞该安装包的构建。
- 共享契约由主开发裁定。安装器、CI 和终端组件有共同修改点，合入时重跑相关用例。
