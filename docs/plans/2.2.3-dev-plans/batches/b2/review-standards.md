# Batch 2 Standards 独立审查 · 336f9f96

核对分支 `2.2.3-wangyuncepu-integration@336f9f96ca125a9eee483a8e0a9fffe2806c94bf`，相对 `d9baf1ce` 共 54 个提交、113 个文件，新增 9294 行、删除 985 行，未跟踪文件为零。运行了 `git diff --merge-base d9baf1ce`、`git ls-files --others --exclude-standard`、`git log d9baf1ce..HEAD --oneline`。只读审查和内存样本验证，未改源码或重跑全量门禁。以下工单、SPEC 和证据路径均相对 `docs/plans/2.2.3-dev-plans/batches/b2/`，D 编号见 `docs/plans/2.2.3-dev-plans/DECISION.md`。

**共 9 项硬性问题、4 项判断项。** 其中 2–4 为本次内存样本复现，6 引用当前批次已有实跑失败。其余基于代码和证据核对。

## Standards

### 明确违规或未满足的硬性验收项（9 项）

1. **第三方 Codex 配置丢失时可走回官方认证。** `container/codex-wrapper:16–29` 只在 `config.toml` 存在时执行 `--engine`，否则跳过 `verify_launch`。`container/lib/codex_home.py:78–91` 在实时配置没有端点时也直接 `return native`。即使 `cc-switch.db` 仍选第三方，`container/lib/provider_credentials.py:85–106` 也只检查行内密钥与副本，没有核对实时配置。违反 `docs/adr/003-provider-auth-isolation.md:3` 和 D-36、D-39 的启动隔离、无法确认时暂停派发要求。应核对数据库选择与实际生效配置，第三方配置缺失或不一致时阻止启动。补测已登录官方、当前第三方、删除或清空实时配置后再次开标签。

2. **导入的 Markdown 分片会绕过脱敏。** `src/aisc/application/conversation_markdown.py:119–132,213–228` 先拆原文 `parts`，随后仅在 `originalText` 非空时移除脱敏前的分片。`workbench/src/features/history/conversationReading.ts:66–71` 和 `workbench/src/features/history/ConversationViewer.vue:234–235` 优先显示分片。只读实测相同合成输入 `Bearer synthetic-demo`，`original=true` 时正文为 `[REDACTED]`，无分片。`original=false` 时正文同样脱敏，分片仍含原文。违反 `CODING_STANDARDS.md:18` 跨工单不可回归及 SPEC B H18。对所有输入按脱敏前后内容处理分片，拒绝无法验证的组合，并覆盖预览、再次导出。

3. **跨窗口后丢失有明确父 ID 的技能归属。** `src/aisc/application/conversation.py:1377,1433–1444,1727–1750,1793–1800` 每窗重建关联状态，边界只向后看 16 条及向前约 1 MiB。内存构造首问 `uuid=origin`，60 条各 28000 字符的助手消息，最后是 `parentUuid=origin` 的技能。顺序读取得到 `skills=[{name:example,ordinal:61}]`，逆向翻完首问得到 `[]`，分页导出没有 `_owner_id`。违反 `CODING_STANDARDS.md:18` 和 D-83、D-86、D-88、D-89。应按可靠 ID 建立跨窗关联索引，验证翻页、导出和再导入。

4. **脱敏改变正文时，两个引擎都丢失附件位置。** `src/aisc/application/conversation.py:984–988,1151–1153` 遇到脱敏差异就丢弃整组 `parts`。`workbench/src/features/history/conversationReading.ts:66–71` 随后把附件放在全部文字之后。内存实测 Claude 和 Codex 的“前文、文件、后文含合成 Bearer”均返回合并文字和单独附件，已无顺序信息。违反 `CODING_STANDARDS.md:18` 和 SPEC B H06、H18。应对合并文本建立脱敏范围映射，再按原分块位置重建已脱敏文字与附件，补跨文本块脱敏样本。

5. **旧端历史降级仍能执行删除和改名。** `workbench/src-tauri/src/serve.rs:127–144` 仅对导入及 Markdown 导出要求两项历史能力，`conversation delete/rename` 落入默认放行。`workbench/src/stores/workspaceExplorer.ts:962–975` 也没检查降级状态。`workbench/src/features/workspace-explorer/WorkRecordsView.vue:277–287` 在 `conversationPagingDegraded` 时虽然排除了同名项，仍把所选项加入删除队列。违反 `CODING_STANDARDS.md:6,18`、T11:22 的旧端只读要求及 D-200。应在实际对端按写操作拦截，同时禁用对应入口并提示升级。对无能力、单能力及重连降级分别验证没有写请求。

6. **供应商原位续接已有实测失败 U-115。** `workbench/src/stores/workspaceRuntime.ts:2301` 重开原窗格，`:1431` 将 `streamCursor` 清零，复用的 `workbench/src/features/terminal/Terminal.vue:657,2175` 仍沿用旧 `consumed`。`evidence/T16/README.md:28,58–59` 和 `evidence/T07/README.md:54` 已证明新输出不可见，原产品回放 FAIL。违反 `CODING_STANDARDS.md:6` 逐字兑现验收形态及 T16 的原位恢复要求。证据标记准确，修复范围仍待主开发裁定。应在 SID 变化时仅重置对应终端的显示状态，保留另一分屏，再跑 `resumeView.mjs` 和 `nativeContinuity.mjs`。

7. **只读副本仍有可点击的恢复入口。** `workbench/src/features/workspace-explorer/WorkRecordsView.vue:1022` 无条件显示“恢复”，`:215` 静默返回。同行的恢复图标已禁用，`:1025` 也已隐藏派生。`workbench/src/features/workspace-explorer/ConversationsPane.vue:168–190` 的恢复和 Claude 派生仍可用，`workbench/src/stores/workspaceExplorer.ts:916` 最终拒绝。违反 `CODING_STANDARDS.md:29` 的按钮、提示与结果一致要求。按 `resumable` 一致隐藏或禁用，并提示导入副本只读。`workbench/src/features/history/__tests__/conversationCli.test.ts:203` 只查行内按钮，应加右键菜单验证。

8. **阅读器的“重试”可能请求错误的页面。** `workbench/src/features/history/ConversationViewer.vue:95–115,123–144,221` 共用一个 `error`，按钮仅用 `start > 0` 决定重试。加载技能或长文分段失败后会改去取上一页或重载首屏。新分页即使有 `earlier`，当前窗口 `start` 也可为零。违反 `CODING_STANDARDS.md:29`。记录失败操作及原游标，重试相同请求，保留已展开内容和阅读位置。

9. **跨层验收中的关键行为由替身完成，工单缺少对应声明及真实路径证据。** `CODING_STANDARDS.md:23` 要求真实生产路径，或工单明确替代边界并另测真实路径。`workbench/src/features/history/__tests__/conversationCli.test.ts:247–288` 的 `mockIPC` 收到取消后自行解除等待，`evidence/T11/README.md:29,33` 的 1.12 ms 只量到前端发出取消。`workbench/src/features/ccswitch/__tests__/ccSwitchUiTab.test.ts:36,725–760` 把 `pauseSessionInputs` 替换为空函数，未知状态只核对提示和开页。`scripts/provider-regression.py:163–169,190–207` 将其计入完整专项。`workbench/src/features/ccswitch/__tests__/providerIpc.ts:5–17` 也绕过真实暂停。T05、T07、T11 工单没有相应 mock 约定。应补真实 Rust 取消完成观测，及热切失败、旧 PTY 尚活时按键和粘贴均无派发、重新核实后恢复的回归。现有文档披露了部分替代边界，不能由此推断真实链路已验证。

### Fowler 异味，均为判断项（4 项）

1. **可能的 Duplicated Code。** `src/aisc/application/conversation.py:1074,1207,1243` 三处重复 `while len(...pending) > 2 * _READ_MAX_MESSAGES` 和 `popitem(last=False)`。封装统一的有限关联表，避免三处淘汰规则分叉。
2. **可能的 Primitive Obsession。** `src/aisc/application/conversation.py:428,432,1807–1814,1847,1855–1857` 多处手拼 `f"page:{revision}:{pos}:{len(entries) - left}:0"`，再以 `kind, stamp, pos, index, offset = cursor.split(":")` 解码。把历史游标的构造和合法组合校验收进一个类型，保持协议格式。
3. **可能的 Mysterious Name。** `workbench/src/features/ccswitch/CcSwitchUiTab.vue:284–285,308–309,324–339` 的 `const direct = isOfficialRow(p)` 实际表示目标是否官方，外层此时已经在直连模式，`crossing && !direct` 容易读成切换连接模式。建议改为 `targetIsOfficial`、`crossesAuthBoundary`。
4. **可能的 Duplicated Code。** `container/aisc-session-wrapper:269–272,438–441` 两处独立写入 `http://127.0.0.1:15702/v1` 和 `request_max_retries=0,stream_max_retries=0`。统一受管代理端点和重试选项的生成，以免普通启动与旧会话兼容路径不同步。

## 原始内存复现

在审查基点的 AISC 根目录用 `python -I -B -` 执行下列 Python，所有输入均为合成数据，直接调用当前树模块，无需容器或创建会话文件。

```python
import io
import json
import sys
sys.path.insert(0, "src")
from aisc.application import conversation as c
from aisc.application.conversation_markdown import decode_entries
print(c.__file__)

# 第 2 项
text = "Bearer synthetic-demo"
for original in [True, False]:
    meta = dict(version=2, _id=0, role="user", kind="message", length=len(text),
                input=dict(source="claude.command", original=original,
                           reconstruction="reconstructed", parts=[len(text)]))
    row, = decode_entries("<!--aisc:entry " + json.dumps(meta) + "-->\n" + text + "\n\n",
                          "/demo", c._input_text)
    print(original, row["text"], row["input"].get("parts"))

# 第 3 项
class Data:
    suffix = ".jsonl"
    def open(self, mode):
        f = io.BytesIO(data)
        f.name = "demo.jsonl"
        return f

rows = [dict(type="user", uuid="origin", message={"content":"question"})]
rows.extend(dict(type="assistant", message={"content":"x"*28000}) for _ in range(60))
rows.append(dict(type="user", uuid="second", parentUuid="origin", isMeta=True,
                 message={"content":"<skill>\n<name>example</name>\n<body>test</body>\n</skill>"}))
data = b"".join(json.dumps(row).encode()+b"\n" for row in rows)
p = Data()
direct = c._pair_entries(list(c._conversation_entries(p, "claude")))
print("normal", direct[0]["input"]["skills"])
start = len(data)
while start:
    start, part, _ = c._window(p, "claude", start)
    if start == 0:
        print("paged", part[0]["input"]["skills"])
seq = offset = 0
out = ""
while offset < len(data):
    page, offset, seq = c._export_window(p, "claude", "/demo", offset, len(data), seq)
    out += page
print("export attached", "_owner_id" in out)

# 第 4 项
claude = {"type":"user","message":{"content":[{"type":"text","text":"before "},
          {"type":"file","path":"test.pdf"},{"type":"text","text":"after Bearer synthetic-demo"}]}}
codex = {"type":"response_item","payload":{"role":"user","type":"message","content":[
         {"type":"input_text","text":"before "},{"type":"input_file","path":"test.pdf"},
         {"type":"input_text","text":"after Bearer synthetic-demo"}]}}
for history, obj in [(c._ClaudeHistory(), claude), (c._CodexHistory(), codex)]:
    print(history.read(obj)[0])
```

## 复验顺序

1. 优先验证第三方认证隔离与 Markdown 分片脱敏。
2. 补跨窗口关联、附件位置、降级写入与真实 IPC 回归。
3. U-115 保持阻断，按裁定复测终端局部恢复及完整连续性。
