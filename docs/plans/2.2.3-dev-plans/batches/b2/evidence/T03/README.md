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

## 实测结果和补充回归

| 组合 | 首次 B 请求 | 重启后 B 请求 | 错误身份 | 同一会话 ID 和上轮回答 |
|---|---:|---:|---:|---|
| Claude 直连 | 3 | 1 | 0 | 通过 |
| Claude 路由 | 3 | 1 | 0 | 通过 |
| Codex 直连 | 2 | 1 | 0 | 通过 |
| Codex 路由 | 2 | 1 | 0 | 通过 |

四个独立容器、八次终端回合全部完成。HTTP 计数包括辅助请求。均验证缺失和冲突行原件保留、已启用顺序 B → A、停用项保留、模型未变。Codex 直连进入统一历史，路由使用原生供应商历史。测试登录原件的字节、文件标识和修改时间均未变化。

- 临时故障复验。在断网容器用 SQLite 触发器拒绝更新，真实选择命令失败、原件不变。解除故障后成功，重加同一触发器再次选择亦成功，确认没有重复写入。B 收到 1 次正确身份。在另一临时库将首位 Z 改成缺少自有密钥的旧行，队列为 B → A。经 edit 补填后恢复 Z → B → A。
- 共用夹具复验。[原生切换](../../../../../../../tests/integration/docker/replay_native_switch.py) 通过 Claude 3、Codex 10 次回合。原生旧会话跨供应商恢复按预期拒绝，选中摘录和不带摘录两条新建路径均通过。[隔离回放](../../../../../../../tests/integration/docker/replay_provider_isolation.py) 沿用 [T02 命令](../T02/README.md)，两种引擎、两种模式各验证正常、超时和恢复，12 场景 16 次回合均通过，第三方回合无官方账号查询。
- 定向验证。适配器、模板、状态检查、旧版路由升级和模型路由五模块共 296 项、17 子测试通过。此前定向首轮有依赖无密钥切换的旧夹具，改用所属行测试密钥后复测，保留原有代理恢复和校验断言。

## 门禁记录

运行 `. ./scripts/agent-env.ps1`、`$env:VITEST_MAX_WORKERS='3'` 和 `pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base f5358874e7a0257c9b9810aeeaf2798921800728`。

- 首轮 `957184265456` 在 vendor 校验阶段发现 5 项摘要变化和新增容器模块未登记，且运行期间补正直连重启与编辑，结果 UNKNOWN。中途启动的 `6adc0278083e` 在刷新清单前中止，不计为通过。重新按 Git 索引登记并独立重算 616 项校验值，无差异。
- 代码提交 `a189d080f01d85e75054f489e6467b9690585b5d`。范围门禁 `7b3a8d048ac9` PASS，551.38 秒。Python 2666 通过、76 跳过、2 项预期失败、298 子测试通过。Vitest 118 文件 1133 通过。vue-tsc、616 项容器校验和计划检查通过，保留已有 i18n 非阻断提示。本次范围不含 Rust、发布门禁或安装版。

## 合并后复验

合入集成 `3e64f3b9` 至 `e491d968`，唯一冲突为 Claude 包装器校验值。保留启动认证检查和 T04 的受管代理重试设置，以合并后的索引字节重算。后续合入 T10 的 `0a15d10f` 至 `39aa0765`，双语字典自动合并，容器文件没有变化。

- 重新执行上表四组旧配置回放，8 次真实回合及上游次数均与表中一致。按 [T04 命令](../T04/README.md) 补验双引擎双模式双标签热切。每个标签先由 a 实收，后由 b 实收。直连失败只发 b 一次，路由 b 失败后按序回退 a。两者均失败时各一次后停止。两引擎的官方直连正对照均在首次 503 后重试成功。无错用密钥、禁用节点或官方兜底。T04 所记跨第三方关闭再续接仍归 T05、T06 验证，与本工单保持同一供应商重启的场景不同。
- 追加会话包装器和运行时后，七个 Python 模块复验 375 通过、25 跳过、17 子测试通过。T04、T10 两次合并后分别复验卡片、双语字典、token 和分层约束，均为 98 通过。最终独立重算索引全部 616 个容器文件，通过。
