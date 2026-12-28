# Batch 2 · 04b 与 05a 开批诊断

2026-12-28 · Windows · 集成基线 `903dc387`。使用 diagnosing-bugs，仅诊断，未改产品。04a 见[默认官方项对照](04a.md)。以下为临时数据，未读取个人会话或登录，未在虚拟机运行。复验命令在仓库根执行。

## 04b · 第三方访问仍触发官方账号检查

预期 Codex 使用第三方 B 时无需官方账号检查。使用本地 Docker 29.10.1，镜像 `super-claude:latest`（`ef2baa4dbfbf`），2.2.2 随包 Linux 工具和当前工作树适配器。断网一次性容器，每种模式独立运行，只读挂载，登录与上游均为夹具，官方接口仅正常响应。使用[原生回合](../../../../../tests/integration/docker/replay_native_switch.py#L203)的认证、节点、会话标记和结束断言。在启动回合前清空计数。初次最小直连，B 实收 2，官方查询 1，零查询断言失败。

对照检验三种解释。若取决于身份可见性，则只切换引擎读取的合成登录内容就能改变查询次数。若仅为直连写入问题，路由不应出现同样现象。若为第三方不可达，B 不会持续收到请求。

| 模式 | 原始登录 · B / 官方查询 | 仅第三方 · B / 官方查询 | 恢复原内容 · B / 官方查询 |
|---|---|---|---|
| Codex 直连 | 2 / 1 | 2 / 0 | 2 / 1 |
| Codex 路由 | 2 / 1 | 2 / 0 | 2 / 1 |

两次脚本均因原始及恢复组的查询非零退出 1。B 的实收数为该夹具的请求计数，不作重复派发判断。容器工具提示临时 CODEX_HOME 下无法创建 PATH 别名，以上回合均完成。

[会话启动](../../../../../container/aisc-session-wrapper#L155)将引擎的 CODEX_HOME 指向同一配置目录。[直连同步](../../../../../container/aisc-cc-provider#L2299)保留官方字段。两条路径都受引擎可见的官方身份影响，不能只改直连写入，更不能删除用户登录。原版超时症状引用[开题故障对照](../../INTAKE.md#供应商因果对照--2026-12-18)，本次未注入延迟，未复测超时、恢复或 Claude。Claude 继续按 D-23 对照，未证实 #62 前不改其生产行为。U-10 独立处理。

### 复验入口

PowerShell 执行下段，分别将末尾模式选为 `direct` 和 `route`。地址及身份均为断网容器内部模拟值。脚本只在内存为原夹具增设计数器，未打印认证内容。

```powershell
$ErrorActionPreference='Stop';$bundle='E:\AISC Workbench\aisc-bundle\container\downloads';$repo=(Get-Location).Path
$probe=@'
import sys, contextlib, io, traceback
sys.path.insert(0, '/tests')
g={'__name__':'qa', 'checks':[]}
s=open('/tests/replay_native_switch.py').read()
s=s.replace('if "/wham/accounts/check" in self.path:', 'if "/wham/accounts/check" in self.path:\n                checks.append(node)')
exec(compile(s,'fixture','exec'),g)
phase="install"
mode=sys.argv[1]
try:
    with contextlib.redirect_stdout(io.StringIO()):
        g['install']()
        models=g['run']("codex-real","debug","models","--bundled").encode()
        g['listen']("official",443,models,g['tls_context']())
        g['listen']("B",17702,models)
        phase='providers'
        g['providers']("codex")
        g['switch']("codex","official")
        g['fixture_login']("codex")
        phase='select'
        if mode=='direct':
            g['switch']("codex","pB")
        else:
            def op(cmd='routing',**kw):
                p=g['subprocess'].run(["python3","/product/aisc-cc-provider",cmd,"--agent","codex"],input=g["json"].dumps(kw),text=True,capture_output=True,timeout=30)
                assert not p.returncode
                return g["json"].loads(p.stdout)
            op('add',id='b',name='routeB',mode='custom',base_url='http://127.0.0.1:17702/v1',api_key='fixture-B',model='demo-model')
            for action,kw in [('eligibility',dict(mode='routing',provider='b',policy='enabled')),('reorder',dict(order=['b'])),('mode',dict(mode='routing'))]:
                phase=action
                r=op(action=action,has_open_tabs=False,**kw)['routing']
            assert r['mode']=='routing' and r['active'] and not r['sync_pending']
        phase='turn'
        auth=g['home']/'.codex/auth.json'
        orig=auth.read_bytes()
        results=[]
        for variant in ('original','third-party-only','restored'):
            phase=variant
            if variant=='third-party-only':
                auth.write_text(g['json'].dumps(dict(OPENAI_API_KEY='fixture-third-party' if mode=='direct' else 'fixture-B')))
            if variant=='restored':
                auth.write_bytes(orig)
            g['checks'].clear()
            g['hits'].clear()
            g['turn']('codex','B',managed=None if mode=='direct' else False)
            results.append((variant,len(g['hits']),len(g['checks'])))
            print(mode,results[-1],file=sys.__stdout__,flush=True)
    assert all(x[2]==0 for x in results)
except Exception as e:
    print(mode,phase,type(e).__name__,traceback.extract_tb(e.__traceback__)[-1].lineno,'B',len(g['hits']),'checks',len(g['checks']))
    sys.exit(1)
'@
$probe | docker run --rm -i --pull never --network none --platform linux/amd64 --add-host api.anthropic.com:127.0.0.1 --add-host chatgpt.com:127.0.0.1 --add-host api.openai.com:127.0.0.1 -v "$($bundle):/bundle:ro" -v "$repo/container:/product:ro" -v "$repo/container/aisc-cc-provider:/usr/local/bin/aisc-cc-provider:ro" -v "$repo/container/lib:/usr/local/bin/lib:ro" -v "$repo/tests/integration/docker:/tests:ro" -v "$repo/config/versions.env:/versions.env:ro" --entrypoint python3 super-claude:latest -u - direct
exit $LASTEXITCODE
```

## 05a · 标题、预览及往返

同一句 `/demo alpha` 分别写为独立临时记录。先验证单行异常，再固定文本改变外层类型，最后把命令条目按 Codex 格式重建。预期标题和预览能还原输入，明确的命令类型不丢失。

| 样本 | 实测 |
|---|---|
| Codex 用户事件 | 标题为空、预览空列表 |
| Claude 结构化命令和参数 | 标题仍含两组 XML 标签，预览拆成 command 和 prompt |
| Claude 普通文本、Codex response_item 文本 | 两个标题均为原文，预览均有 message |
| 仅将 command 条目经 Codex 行重建并读回 | 文本仍为 /demo，类型降为 message |

本机最小复现与扩展对照均退出 1。普通文本正常，入口可读取相同内容。Codex [标题提取](../../../../../src/aisc/application/conversation.py#L135)只接收 response_item 消息，[预览](../../../../../src/aisc/application/conversation.py#L758)也忽略用户事件。Claude [标题选择](../../../../../src/aisc/application/conversation.py#L273)读取原始块，[预览](../../../../../src/aisc/application/conversation.py#L855)另行解释命令。两者不共用还原结果。[重建](../../../../../src/aisc/application/conversation.py#L1174)将命令写成普通消息，导致语义降级。此处未模拟完整导入导出或真实新旧历史全集。按 H01–H18 分别验证，不能把仅有事件的合成样本当作任意日志都能可靠合并的依据。

```powershell
. ./scripts/agent-env.ps1
@'
import tempfile, json
from pathlib import Path
from aisc.application import conversation as c
def read(agent, record):
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/'sample.jsonl'
        p.write_text(json.dumps(record)+'\n',encoding='utf-8')
        scan=c._scan_file(p,agent,False)
        preview=getattr(c,'_read_entries_'+agent)(record)
        print(agent,repr(scan.title),[(m.get("kind"),m.get("text")) for m in preview])
        return scan.title,preview
text='/demo alpha'
event={'type':'event_msg','payload':{'type':'user_message','message':text}}
claude={'type':'user','message':{'role':'user','content':'<command-name>/demo</command-name>\n<command-args>alpha</command-args>'}}
co,cp=read('codex',event)
cl,lp=read('claude',claude)
plain={'type':'user','message':{'role':'user','content':text}}
item={'type':'response_item','payload':{'type':'message','role':'user','content':[{'type':'input_text','text':text}]}}
ca,_=read('claude',plain)
cb,_=read('codex',item)
rebuilt=c._codex_entry_line(lp[0])
_,imp=read('codex',rebuilt)
assert ca==cb==text
assert co==cl==text and cp and lp and imp[0]['kind']=='command'
'@ | python -B -
```
