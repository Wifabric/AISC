# T03 · 旧配置按凭据归属迁移

2026-12-28 · [#179 工单](../../owners/wangyuncepu/tickets/T03.md) · [阶段裁定 D-40 与 D-203](../../../../DECISION.md)。Windows 工作树 `2.2.3-b2-t03` 从 `f5358874e7a0257c9b9810aeeaf2798921800728` 起步。已核实初始 HEAD、工作树、依赖来源和 Docker Server 29.10.1。版本文件维持 Workbench 2.2.2、CLI 0.3.2。临时 SQLite、合成身份、断网一次性容器与回环上游，不挂载个人数据。

## 首测及复测

| 公开入口 | 首测 | 修正及复测 |
|---|---|---|
| 列表与编辑 | Codex 未写入 TOML 密钥时，列表把 auth 副本标为已配置，查看密钥会返回复制值。代理标记、供应商块冲突和单改名称均可误用旧值 | 只采纳选中块的有效密钥。缺少、冲突、占位行不可查看，改名不能提升或清除未核实副本。补填后新密钥写入所属行 |
| 模型查询 | 无法确认归属时仍委托原生 CLI，后台刷新从实时配置取了另一个地址和密钥 | 无归属直接返回该行补填提示，不转交 CLI。后台只读取所属行的端点与密钥，保留显式表单覆盖 |
| Codex 选择与启动 | 实测 cc-switch 5.13.0 两种模式各向 B 发 1 次请求，校正前读取了 A 的副本，校正后使用 B，恢复旧值后又读 A。注入 SQLite 写入失败仍会切换 | D-203 仅事务校正已证实归属的 auth.OPENAI_API_KEY，读回检查，重复操作不重写。未修改原 TOML、其他字段或官方登录，不建备份表。失败阻止使用 |
| Claude 旧行 | 两个环境字段分别填 A 和 B 的合成密钥，状态显示已配置，B 实收 1 次错误身份 | 列表、启动与路由排除缺项和冲突，手动补填后清除矛盾副本。仅处理旧凭据归属，不涉及 #62 账号超时逻辑 |
| Workbench 卡片 | 真实适配器列表经测试 IPC 桥接至组件，两个引擎都找不到补填提示 | 两个引擎分别验证仅问题卡片显示补填提示、禁止直接激活，可打开编辑且无旧密钥查看按钮。供应商组件、分层、token、双语字典共 98 项通过。全局 npx.cmd 缺失依赖，直接调用本树 node_modules/vitest/vitest.mjs |
| Codex 直连重启 | 原始会话文件保留，但上游未见前一轮回答。复核从 custom 变成 pb 后生成了新会话。仅在处理 Codex 时检查已晚，Claude 代理对账也会改写实时配置 | 冷启动前记录既有 custom 本地连接，按原选择重新应用已核实的供应商，再启用代理。相同 ID 续接并收到上轮回答 |

## 真实引擎与上游

[旧配置回放](../../../../../../../tests/integration/docker/replay_provider_migration.py) 复用 [真实终端夹具](../../../../../../../tests/integration/docker/replay_native_switch.py)。cc-switch 5.13.0 的原生 add 只在 auth 保存 Codex 密钥，无法单独证明归属。回放用产品 add 创建供应商，再注入旧版混存、复制、缺项与冲突。使用 Claude Code 2.1.346、Codex 0.177.4。原生包装器先阻止冲突身份启动，随后选择 B 或路由 B、A，保留停用行。停止守护进程并移走临时认证目录，再按实际启动顺序重新对账。重启前后逐项核对模型、顺序、策略、登录文件内容和标识、配置原件、会话 ID 与上游收到的前一轮回答。

从仓库根目录运行 PowerShell，每项独立容器。

```powershell
$bundle = 'E:\AISC Workbench\aisc-bundle\container\downloads'
$repo = (Get-Location).Path
foreach ($agent in 'codex','claude') {
    foreach ($mode in 'direct','routing') {
        docker run --rm --pull never --network none --platform linux/amd64 `
            --add-host api.anthropic.com:127.0.0.1 --add-host chatgpt.com:127.0.0.1 --add-host api.openai.com:127.0.0.1 `
            -v "$($bundle):/bundle:ro" -v "$repo/container:/product:ro" `
            -v "$repo/container/aisc-cc-provider:/usr/local/bin/aisc-cc-provider:ro" `
            -v "$repo/container/lib:/usr/local/bin/lib:ro" -v "$repo/tests/integration/docker:/tests:ro" `
            -v "$repo/config/versions.env:/versions.env:ro" `
            --entrypoint python3 super-claude:latest -u /tests/replay_provider_migration.py $agent $mode
        if ($LASTEXITCODE) { throw "$agent $mode failed" }
    }
}
```

开发侧验证限于源码、组件与容器。安装版和主开发手测由 Preview V06、V12 承接，未操作虚拟机、日常容器、版本文件和发布引用。
