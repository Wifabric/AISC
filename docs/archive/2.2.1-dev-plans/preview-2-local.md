# 2.2.1-preview.2 本地验证记录

2026-12-02，Windows x64。开发基线为 2.2.0，候选源码为 `c0799f96801cec5ec5aaa903fd627a023cd132c4`。此次只在本机打包、构建镜像与测试。版本号用于识别此次预览候选。

## 安装与升级

| 操作 | 实际结果 |
|---|---|
| 在断网的全新 Windows Sandbox 安装 preview.2 | 已核对安装器 SHA-256，使用沙箱登录用户从只读介质启动。Windows 应用控制在安装器启动时拦截，未进入安装。[沙箱日志]（历史路径 `../../../../preview-build-c0799f96/install-qa/results/install.log`） |
| 从 2.2.0 升级 | 在同一沙箱单独试装正式版，安装器摘要为 `e84ff6a96caebd1eaae1c3c5515e9e78960e5eff95130f7b8716e5b612bf7507`。原包也被拦截，错误码 `0x800711C7`。沙箱未生成应用注册项，升级和用户数据保留待验。[原包启动结果]（历史路径 `../../../../preview-build-c0799f96/install-qa/results/baseline-launch.log`） |
| 核对安装包 | 本地未签名 NSIS 安装器为 434627751 字节，SHA-256 为 `72e963cf13e9ef40bf23296e37c863329f96482178e0f35e39fc18d1e6716cae`。解出 642 个文件，核对 6 个关键模块及包内 614 项文件清单。[包内校验]（历史路径 `../../../../preview-build-c0799f96/install-qa/results/archive-verify.log`） |

当前需要一个按现行策略可运行两个安装器的本地 Windows 测试环境。先测新装，再从已验证的 2.2.0 测升级，核对工作区、设置与历史。用户在安装后的 preview.2 用自己的账号完成[手测清单](HANDTEST.md)，再确认是否可以进入 final 前会议。

## 本地功能与构建

| 验证 | 结果与证据 |
|---|---|
| 工单合并后的测试 | Linux Python 2022 项通过、15 项跳过，前端 1012 项通过，614 项校验通过。Windows Rust 427 项通过、2 项忽略。[全量门禁]（历史路径 `../../../build/setup-20261202/gate-c0799f96.log`） · [Windows Rust]（历史路径 `../../../build/setup-20261202/rust-c0799f96.log`） |
| 构建随包运行环境 | 默认国内 Debian 镜像在本机网络返回 HTTP 403。使用项目支持的 `USE_CN_MIRROR=0` 和同一固定 Node 基础镜像后构建成功。本地镜像为 `aisc-handtest:2.2.1-preview.2-c0799f96`，断网启动可运行 Codex 0.172.0、Claude Code 2.1.332 和带 `new-thread` 的适配器。镜像适配器与安装包内文件哈希一致。[镜像构建]（历史路径 `../../../../preview-build-c0799f96/runtime-build-debian.log`） · [镜像验证]（历史路径 `../../../../preview-build-c0799f96/runtime-smoke.log`） |
| 固定直连和旧对话 | 使用真实客户端及隔离端点。两种终端均可恢复受管对话，旧 Codex 官方对话可选择摘录或空白创建新 ID，原记录哈希保持一致。[本次镜像实测]（历史路径 `../../../../preview-build-c0799f96/runtime-native-replay.log`） · [工作台选择上下文](b3-new-codex-thread-20261202.md) |
| 官方账号设置 | 在本次镜像中运行工单 2 的当前隔离账号夹具。官方 → 第三方 → 官方实际发出三轮请求，切回后登录、模型和压缩阈值正确，清空覆盖后原生账号选单恢复。早期探针使用旧返回字段并失败，此处使用与集成版本相符的工单探针。[本次镜像实测]（历史路径 `../../../../preview-build-c0799f96/runtime-official-edit-integrated.log`） |
| 首选供应商与默认聚合 | 两种终端经回环服务记录请求。覆盖同模型接替、换模型等待与取消、用户选择及部分回复后中断。官方订阅账号按 D-11 手动直连。[双终端路由回放]（历史路径 `../../../build/setup-20261202/aggregate-c0799f96.log`） |

上一候选 preview.1（`5260e1de`）早于旧对话“一键另开”的集成。当时的安装器也在 Windows Sandbox 被应用控制拦截。[上一候选日志]（历史路径 `../../../../preview-build-5260e1de/install-qa/results/install.log`）
