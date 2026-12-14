# 第 15 批工单图（已确认）

[D-50](decisions.md#D-50) 确认拆分与依赖。GitHub 已核对 7 张子工单、8 条直接阻塞关系及 ready-for-agent 标签。

[规格 #153](https://github.com/Wifabric/AISC/issues/153) · [D-49](decisions.md#D-49) · preview.6 · U-26、U-27

| 工单 | 直接前置 | 用户故事 | 交付行为 |
|---|---|---|---|
| [b56 核验生效状态并原地同步正常代理](owners/implementation/tickets/b56.md) · [#154](https://github.com/Wifabric/AISC/issues/154) | 无 | 2、3、9、11 | 端口正确时原地同步，面板只在核验通过后显示设置已生效。 |
| [b57 无标签时迁移旧端口并在失败时回滚](owners/implementation/tickets/b57.md) · [#155](https://github.com/Wifabric/AISC/issues/155) | b56 | 1、2、10、11、13 | 启动或切入路由时自动修复旧端口，失败时恢复原有可用连接。 |
| [b58 关闭最后一个标签后自动完成迁移](owners/implementation/tickets/b58.md) · [#156](https://github.com/Wifabric/AISC/issues/156) | b57 | 4、5、13 | 迁移会中断会话时说明原因，等待当前工作区最后一个标签关闭后自动继续。 |
| [b59 有标签时安全启停和重排路由供应商](owners/implementation/tickets/b59.md) · [#157](https://github.com/Wifabric/AISC/issues/157) | b56 | 3、6、7、8、9 | 正常代理保持服务，下一请求按最新启用名单和顺序派发。 |
| [b60 限制自动重试并提供手动恢复和错误详情](owners/implementation/tickets/b60.md) · [#158](https://github.com/Wifabric/AISC/issues/158) | b57 | 11、12、13、14 | 用户可辨认哪一端同步失败，查看原因，排除故障后重新应用保留的设置。 |
| [b61 区分直连卡片刷新和列表刷新](owners/implementation/tickets/b61.md) · [#159](https://github.com/Wifabric/AISC/issues/159) | 无 | 15–19 | 当前行按钮改为「刷新」或「Refresh」，用户能区分刷新列表、重新登录和重新应用配置。 |
| [b62 联验安装版操作与双引擎实际派发](owners/implementation/tickets/b62.md) · [#160](https://github.com/Wifabric/AISC/issues/160) | b58、b59、b60、b61 | 1–19 | 以同一候选版从面板操作追踪到上游实收请求，验证各项改动组合后仍符合规格。 |

b56 提供可验证的原地同步，供 b57 迁移和 b59 启停复用。b58 负责关页触发，b60 负责失败重试，均依赖 b57 的安全迁移与回滚，彼此无先后要求。b61 独立。b62 只列各路径末端，验证组合行为。每张工单自行验证交付，最终联验不替代单项测试。
