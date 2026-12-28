# T07 · 重装数据恢复

2026-12-25，Windows x64，Python 3.12.7，Rust 1.100.1，Node 22.24.0，Docker Server 29.10.1。分支 2.2.3-b1-t07，开工基点 fca7ccd2039ef8c1540ea821c0d1f5b817a8bd10，实施与记录同一提交。独立工作树、工具链和 Python 源码位置已核对。所有样例均为临时合成数据。

## 入口和边界

- Workbench 在 Tauri、日志、旧配置接纳和后台任务启动前选根。显式 AISC_DATA_ROOT 优先，开发和测试目录不写入个人偏好。没有覆盖时读取 %LOCALAPPDATA%\AISC\data-root.json 中的 root，默认根为同级 data。两个目录并存且没有手选记录时先询问。手选后以 selected=true 记录决定，独立 CLI 使用同一选择。没有指针或环境变量的任意历史自定义目录需通过 Workbench.exe --recover-data 指定一次，不遍历磁盘。
- 对话框依次提供另选已有目录、恢复原目录中的 config/history-v1-*.json、在指定父目录全新开始及取消。选择已有目录不会合并另一目录。已指定环境变量且数据异常时，退出并提示先取消变量再手动恢复。
- 实际升级范围为 history.json v1 → v2。锁内备份该文件、同步并逐字节验证，再原子替换、复查、提交选择。原目录其他文件不参与迁移。还原时原历史另存 history-original-*.json。无版本标记的旧根仍支持，未知高版本不降级。
- 代理后续工单仅从启动状态接收 hostProxy.enabled，不读取全局 TUN 或作用范围。保留源文件，无启动代理或更改宿主网络的操作。Docker 沿用现有预检、复用和按需构建入口。

## 首测与复测

| 操作 | 预期和首测 | 复测 |
|---|---|---|
| Python 数据根解析 | 首测忽略自定义指针，非法指针及损坏数据未统一拒绝。增加选根校验，原存储往返测试将普通 JSON 样例移到 probe.json | tests/test_root_recovery.py 8 passed，含多候选未决时拒绝清理 |
| Windows 原生启动恢复 | 首测缺少发现和恢复入口，损坏历史可被选中，旧历史未升级 | cargo test --offline --lib recovery:: 5 passed，覆盖唯一、多选、全新、损坏、高版本和代理偏好 |
| 临时目录用同名目录阻塞指针提交，再解除阻塞 | 提交失败应还原历史，重试应有可读备份 | 失败后历史逐字节不变，重试 v2，备份与 v1 相同。恢复损坏文件后仍有原件 |
| 独立 python -m aisc data-root doctor --workspace … --format json | 首测要求整棵目录不变，发现正常新增 logs/aisc.log。改为逐项核对原文件摘要并清点新增项 | origin=saved，工作区历史、设置、模拟登录、供应商、会话、技能、MCP、记录和订阅 9 项 SHA256 不变，仅新增运行日志。高版本重试退出 1，10 项均未变化 |
| pytest 数据根、存储、CLI、运行时生命周期及 Vitest runtimeBuild、imageRebuild | 复用未变镜像、报告缺失并允许构建 | Python 104 passed、26 subtests，Vitest 21 passed，使用测试替身 |

安装版 P07 仍为 NOT RUN。未使用真实安装包、个人数据、真实卸载或实机故障注入，无 Actions 运行号和安装包 SHA256。待统一候选在隔离 Windows 验证安装、原生对话框、真实账号与会话、Docker 资源及后续宿主代理启动。

## 范围门禁

基于本地集成分支 0127c3df，首测 cfa24d6052d4 的 Python 2224、Rust 442 通过，Vitest 1104 通过、1 失败。workspaces.test.ts:269 收到早先 C:/a 的定时保存。独立重跑该文件 15 通过，代码未变时复测 e7a0d8d0da26 PASS（335.88 秒），Python 2224 通过、76 跳过，Rust 442 通过、2 忽略，Vitest 1105 通过，vue-tsc 和计划一致性通过。测试计时器隔离另行验证。

## 工作区历史测试隔离

首测失败涉及早先启动用例留下的 300 毫秒定时器。原先仅两个保存测试使用假时钟，清理 mock 调用不会取消真时钟回调。本文件统一每例安装假时钟，结束时清空任务并恢复，不改变产品逻辑或历史保存断言。按原顺序、随机种子 42、169、2026 分别运行 workspaces.test.ts，四轮各 15 通过。再次运行集成分支范围门禁 395e93ea8ce4 PASS（346.59 秒），Python 2224 通过、76 跳过，Rust 442 通过、2 忽略，Vitest 1105 通过，vue-tsc 和计划一致性通过。

## T05 合入后复验

合入 6ef6deab 后，临时目录的损坏历史在解析阶段提前拒绝。首测拒绝了删除，但抛出 CliError，与卸载边界的 ValueError 约定不符。统一清理入口的异常类型，未放宽校验或测试。test_uninstall_data.py 与 test_root_recovery.py 联测 24 通过。范围门禁 6c00fe689d0a PASS（396.99 秒），Python 2286 通过、76 跳过，Rust 437 通过、3 忽略，Vitest 1107 通过，vue-tsc 和计划一致性通过。

### D-174 · 证据边界

2026-12-28 · [P07 已裁](../../acceptance-scope.md#p07-重装与数据恢复)。保留上述源码实测、首测和复测。[.542 CI](../../acceptance.md#L132)仅证明实际核对的样本。两条完整安装版重装及首次启动前独立分支仍待验。单次迁移失败回滚未授权，P09 仅在条件相符时引用。
