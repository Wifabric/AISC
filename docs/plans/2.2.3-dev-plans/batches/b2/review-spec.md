# Spec 独立审查 · Batch 2

仓库 Wifabric/AISC，分支 2.2.3-wangyuncepu-integration，审查 d9baf1ce 至 336f9f96。已核对合并基点、113 个变更文件的清单与提交序列，未跟踪文件为空。规格引文均指 docs/plans/2.2.3-dev-plans/batches/b2/SPEC.md，工单指其 owners/wangyuncepu/tickets/T01–T16，对照 #176、#177–192 和 D-189–203。

**14 项，含已知 U-115 一项。** 交付或验收不完整 4 项，实现偏差 10 项，无独立越界发现。优先级为审查建议。采用静态审查、内存合成样本和仓内既有实测证据。没有重跑全量门禁、Docker 或安装版。Preview 的安装矩阵、主开发手测及发布前完整自动矩阵尚未到期，不计缺项。D-202 主题桥接和 D-203 认证副本校正已有独立授权。

## 一、交付或验收不完整

### S01 · 阻断 · T05/T16 #181/#192 · U-115 原标签恢复后显示旧进程末屏，已知待裁

> SPEC 94「用户确认后在原标签重连，能沿用原会话 ID 时保持原 ID。」97「成功标签继续，失败标签原位重试，显示原因和实际供应商，不自动重发用户消息」

workbench/src/stores/workspaceRuntime.ts:1425–1433、2301，workbench/src/features/terminal/PaneTree.vue:155、Terminal.vue:636–657、2175。重连时窗格流游标归零，复用的 Terminal 仍从旧消费位置开始。evidence/T16/README.md:28、59 记录旧 PTY 输出两段、新 PTY 输出一段时看不到 NEW-A，实测亦保留旧退出 143 或缺 FIXTURE EXIT。evidence/T07/README.md:54 记录 continuity-timeout。临时对照不能替代产品复测。按 DECISION.md:765–767 留待主开发裁定，获准后仅重置换 SID 的终端视图，复跑 resumeView.mjs 和 nativeContinuity.mjs，核对另一分屏不重建。

### S02 · 中 · T02/T07/T16 #178/#183/#192 · 跨工作区联验不能识别同名供应商串用密钥

> SPEC 40「我希望一个工作区切换认证时其他工作区不受影响，以免串用密钥。」141「检查历史可用性、密钥归属及未选摘录没有外发。」T02:16「两个隔离工作区、多标签、独立测试凭据、可计数本地上游和官方服务对照。」

scripts/provider-regression.py:311–318 将 w1 固定给直连、w2 给路由，各在一次性容器单独执行。真正同时运行两个工作区的 workbench/src/features/terminal/__tests__/nativeContinuity.mjs:10–21、66–69 两次使用相同命令。tests/integration/docker/native_continuity.py:31–34、82–94 两端均使用 fixture-a/fixture-b，验收值也只按节点生成。主工作区 A 的凭据误用于第二工作区同名 A 时对照仍通过。建议为每个工作区和引擎独立配置合成凭据，切换前后核对每个上游身份，加入交换两工作区密钥必须失败的负对照。这是检出能力缺口，未证明实际串用。

### S03 · 中 · T11 #187 · 300 ms 只测到取消信号，串行读取仍可能拖住新记录

> SPEC 62「我希望过时请求能及时取消，以免旧内容出现在新记录中。」160「切换取消旧请求 ≤300 ms。」

workbench/src/stores/workspaceExplorer.ts:898–906 发出取消，workbench/src-tauri/src/conversation.rs:485–489、serve.rs:535–559 仅在写完请求后移除本地 pending。src/aisc/cli/commands/serve.py:617–618、663–665 串行执行旧读取，期间不能处理新请求。evidence/T11/README.md:29–33 明示 1.12 ms 只计前端到模拟 IPC。快速切换正在读取超长单行的 A 至 B 时，旧结果可被丢弃，但旧读取仍占用对应 serve。建议让旧读取可中止，或隔离历史读取使新请求能立即执行，并在实际传输上测取消响应与下一条读取开始时间。尚无实测证明已超时。

### S04 · 中 · T15 #191 · 真实来宾剪贴板判据接受错误的故障类别

> SPEC 170「版本、实际渲染器和错误枚举匹配，合成敏感标记不泄露，只记录核验结果。」

scripts/acceptance/desktop/auto-recovery.mjs:16–22、164–175 在 repeat 连续写异常后只核对 error 属于四个可选值，填入 refresh-error 仍会通过。开发侧 workbench/src/features/terminal/__tests__/recovery.html:37–42 正确要求 write-error。建议让安装验收函数接收本次实际预期枚举并精确比较，补一条合法但错误类别的负对照。此处审查的是现有判定逻辑，实际来宾运行仍归 Preview。

## 二、越界行为

无独立发现。T04 的 Claude 重试调整有实际重复派发证据，与未获准的 #62 账号超时修复无关。T13–T15 仅调整观测和验证，未以历史滚动超时为由改产品。版本事实源、协议主版本及 Batch 1 签收状态均保持。

## 三、实现偏差

### S05 · 高 · T02/T03 #178/#179 · 第三方已选但实时配置缺失时 Codex 可走原生身份

> SPEC 85「第三方代理配置与引擎启动都使用隔离认证环境，同工作区共享历史」96「未知时暂停派发」

container/codex-wrapper:15–29、container/lib/provider_credentials.py:85–111、container/lib/codex_home.py:78–91。内存模拟当前数据库为第三方 A，行内 TOML 密钥与 auth 副本一致，实时文件却只有 model_provider="openai"。verify_launch 放行，engine 返回原生目录。实时文件缺失时 wrapper 直接跳过校验。此时第三方 UI 与实际启动身份不符，原生凭据和环境覆盖仍可用。建议配置缺失时也查当前选择，核对实时端点、凭据视图和预期第三方代理一致，无法核实时阻止启动并提示修复。需补两种模式的原生端零实收测试。内存验证到目录选择，未实际发出请求。

### S06 · 高 · T03 #179 · 删除当前供应商触发隐式切换，绕过凭据归属校验

> SPEC 87「旧配置首次使用时仅采纳能核实属于该供应商的密钥」「不得借用官方或其他行凭据。」D-203「失败阻止使用。」

container/aisc-cc-provider:1565–1589、3243–3246、3369–3382。内存模拟删除当前 A，另一行 B 有地址、缺 TOML key、auth 仅为复制值。provider_view 的密钥判定为空，_switch_away_target 仍按地址选 B，观测调用依次为 _cli_switch('codex','b')、_db_delete('codex','a')。该旧入口未接入本批选择校验。建议所有自动选择复用显式选择的归属和事务校正，不能确认时在改动前阻止，补删除 A 时 B 原件不变且零派发的回归。

### S07 · 高 · T01/T03 #177/#179 · Codex 不可解析的 default 被当作官方

> SPEC 83「先核实引擎、当前记录与官方归属」「名称相同或带有第三方配置的默认项不能单凭名称认定为官方。」87「保留原始持久数据」

container/aisc-cc-provider:190–205、1699–1726、1732–1739、3234–3235、3292–3293、2152–2192、3357–3358。损坏的 settings_config 会变成空 settings 和 invalid_settings=True。将该形状传给 _is_official_codex_row，内存实测返回 True。列表可将其折叠成官方卡片，刷新时还会走空配置补种和清登录路径。Claude 已在 1685 行拒绝此状态。建议统一在归属判断时拒绝无效原件，保留原行并显示待修复，验证首次刷新无数据库改写及登录删除。

### S08 · 中 · T01 #177 · Codex 官方行残留 tokens 会遮蔽重登提示

> SPEC 83「仅第一种意图经确认后清除目标登录标记并进入重登引导。」138「核对实际标记及后续登录提示。」

container/aisc-cc-provider:2134–2142、container/aisc-provider-inspect:189–196。模拟 auth.json 已清除、无 OPENAI_API_KEY、codex-official 行遗留 auth.tokens，实测检查器仍返回 configured。tests/provider_refresh_fixture.py:19–26 只覆盖空 auth。建议按引擎实际可用登录来源判定，并在清除失败时报告原因。补保留数据库副本但文件已删时出现 login_required 的对照。

### S09 · 高 · T08–T10/T12 #184–186/#188 · 预览的附件与非用户正文未按同一规则脱敏

> SPEC 158「标题、预览、复制、导出遵循既有脱敏规则，特殊字符安全呈现」

src/aisc/application/conversation.py:79–107、749–769、851–868、1283–1295、1680–1689，workbench/src/features/history/RecordContent.vue:145–148、ConversationViewer.vue:274。以合成文件名 Bearer fixture 试读，附件 name 原样返回并由预览显示。助手正文与工具结果也未经过用户输入采用的 _input_text。导出路径 conversation_markdown.py:54、83 已脱敏，出现渠道差异。建议对所有预览可见文本、附件名称和详情在截断或切段前统一应用既有规则，保持原始文件不变，增加跨段合成标记及 DOM 显示测试。

### S10 · 高 · T09/T11/T12 #185/#187/#188 · Codex 在第二个读取窗口重复相邻的同回合消息

> SPEC 106「按同条结构、可靠消息或父子或回合标识、经确认的旧版连续结构依次关联。」156「跨页无丢字重复」157「多轮无参数或技能累积」

src/aisc/application/conversation.py:1084、1095–1097、1156–1163、1377、1438、1795。取 tests/fixtures/conversation/codex_image.jsonl，在 session_meta 后插入 600 条各带 1000 字符 padding 的 metadata，保留用户响应和完成事件相邻。内存实测整文件读取仅 1 条，latest 和 Markdown 导出均为 2 条，图片也出现两次。每窗重建 _CodexHistory 丢失 session_meta 后，response_item 的会话为空，item_completed 的 thread_id 仍为真实 ID。建议把当前位置有效的会话标识带入续查、分页和导出，保留跨会话隔离并用扩展夹具回归。

### S11 · 中 · T08–T12 #184–188 · 跨窗口关联只检查开头 16 行，丢失明确父子关系

> SPEC 106「按同条结构、可靠消息或父子或回合标识、经确认的旧版连续结构依次关联。」153「嵌套归属正确」156「跨页无丢字重复」

src/aisc/application/conversation.py:1433、1716–1750、1793。与 S10 不同，此处两条记录分处窗口两侧。Claude 用户 uuid=u1 后放 18 条各 30000 字符的 metadata，最后放 parentUuid=u1 的技能。内存实测前页用户 skills 为空，后页技能孤立。换成 Codex 同 turn_id 的 user_message 与 response_item，完整 1 条，分页重复成 2 条。将中间行数增至 36，Markdown 也产生 2 条，Claude 导出不含 _owner_id。建议以可复核的稳定标识维护跨窗口关联，加入第 17 行以外、双向翻页与两轮往返测试。

### S12 · 高 · T11/T12 #187/#188 · 导出时原地改写后增长会静默拼接两个版本

> SPEC 110「追加、截断或替换须使相关缓存失效并复核定位」157「可表达内容、类型、关联、附件和顺序一致。」

src/aisc/application/conversation.py:1457–1465、1469–1475，workbench/src-tauri/src/conversation.rs:619–627。仅当当前文件大小等于旧 EOF 才比较 revision。内存模拟同一文件第一轮为 30 万个 a，取得第一页后原地改为等长的 b 并追加一行。第二页未判失效，合并内容还能正常导入，得到 255833 个 a 与 44167 个 b，两个原始版本都没有该正文。建议文件版本有变时停止导出并重试，或在允许纯追加时复核旧前缀未变。补原地截断重写后增长和纯追加两组对照。

### S13 · 中 · T08/T10/T12 #184/#186/#188 · 明确原文优先时丢失 Claude 图文顺序

> SPEC 53「我希望内容顺序不变，以免遗漏说明。」152「多文本块及附件顺序准确」

src/aisc/application/conversation.py:972–988，workbench/src/features/history/conversationReading.ts:66–72。内存样本 originalText='alpha omega'，块依次为 'alpha '、图片、'omega'。文字拼接与明确原文完全一致，仍因来源不是 claude.content 清空 parts。界面回退为完整文字后显示全部图片，导出亦缺位置元数据。建议文字与明确原文一致时保留结构，脱敏改变长度时重算安全边界，覆盖同源原文与需脱敏两种输入。

### S14 · 中 · T09/T12 #185/#188 · Codex 较短的补充事件覆盖完整附件列表

> SPEC 105「以 response_item 补充文本与附件」155「损坏或缺字段记录显示可读部分及缺失程度」

src/aisc/application/conversation.py:1029–1037、1122–1126。内存样本同一 turn_id 的 user_message 带 A、B 两图，response_item 只有 A 和相同文字。合并结果仅剩 A，仍标 original。当前实现发现数量不同只删除 parts，随后整体替换附件。建议按明确位置补全，无法确认对应关系时保留已有附件与缺失提示，正反顺序都测试并比对往返。

## 建议复验顺序

1. 先裁定 U-115，复验目标 SID 更换和旁侧窗格连续性。并行核对 S05–S08 的异常配置能否在启动或变更前阻止。
2. 将 S09–S14 的内存样本固化为 CLI、Workbench 和双向 Markdown 往返测试，验证不重复、不丢失且既有脱敏规则一致。
3. 按 S02–S04 补齐灵敏度和取消测量，保留 T07 的已知失败。完整自动矩阵、Preview 和发布验收沿用原分层。
