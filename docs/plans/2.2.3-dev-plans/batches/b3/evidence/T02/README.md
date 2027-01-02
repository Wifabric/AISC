# T02 · 代理 P01 · Linux 离线核心与旧容器

2027-01-02。基点 `e89ef061`，已快进到 `68dc6b46`。实测使用本记录同次提交的代码。[工单 #196](https://github.com/Wifabric/AISC/issues/196) · [验收边界](../../TICKETS.md) · [隔离开发授权 D-216](../../../../DECISION.md#d-216--隔离开发用核心来源)。

## 来源与范围

- 先查 [v1.19.36 官方 Release](https://github.com/MetaCubeX/mihomo/releases/tag/v1.19.36)。匿名 API 首次返回限流，改从同一 [Release 的资产页](https://github.com/MetaCubeX/mihomo/releases/expanded_assets/v1.19.36) 逐名核对 SHA256。仅从官方发布地址取下表两个目标压缩包，验过摘要才解压运行。[旧版官方资产页](https://github.com/MetaCubeX/mihomo/releases/expanded_assets/v1.19.33) 的两架构摘要也登记在 [Linux 清单](../../../../../../../container/mihomo-linux.sha256)。旧 arm64 没有取包或运行。
- 目标 [LICENSE](https://github.com/MetaCubeX/mihomo/blob/v1.19.36/LICENSE) 为 GPLv3。[对应源代码](https://github.com/MetaCubeX/mihomo/tree/v1.19.36) 已定位。分发前还需核实许可文本、版权声明和对应源码供给安排。现有 vendor 许可表仍指向更早版本。
- Geo 快照 `20261030` 与 Windows 共用。[country.mmdb](https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/10f120b9f0cd1bcae8b8ff88b3f999237b919702/country.mmdb.sha256sum)、[geoip.metadb](https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/10f120b9f0cd1bcae8b8ff88b3f999237b919702/geoip.metadb.sha256sum)、[geosite.dat](https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/10f120b9f0cd1bcae8b8ff88b3f999237b919702/geosite.dat.sha256sum) 对应上游摘要、[仓内快照](../../../../../../../container/downloads/geodata-20261030.sha256) 和三组容器读回全部一致。该固定提交的 LICENSE、README.md 均返回 404。[项目说明](https://github.com/MetaCubeX/meta-rules-dat) 指向多份数据源。快照再分发许可 UNKNOWN，未放行交付。
- 仅开发验证。未改共享版本或现有下载目录，未提交二进制、生成候选或分发。当前 v1.19.33 构建保留缺件回退并校验压缩包。目标版本只取精确本地文件，核心或 Geo 缺失即停止该安装步骤。Dockerfile 其他依赖仍有独立的探活和联网步骤。

## 实测

Windows、Docker Desktop Linux Server 29.10.1，现有 amd64 镜像 `sha256:ef2baa4dbfbf528bf9a3a47d5e4c24b8d780db709287e871685ef1fbaa3ac03e`。三个独立容器仅有回环接口。旧版使用镜像自带核心，新版在容器临时层执行当前 Dockerfile 的两段核心与 Geo 安装命令。对 arm64 仅模拟 dpkg 的架构选择，实际执行 AArch64 ELF，CPU 由 Docker 跨架构运行。未构建完整候选镜像。

| 版本与执行环境 | 压缩包 SHA256 | 镜像内 ELF SHA256 | 配置校验及启动 | 合成请求 |
|---|---|---|---|---|
| v1.19.33 amd64 旧镜像 | `132f6f3edf9a65e62f04853aed3358472e0b2b7666daa8419edfa2ddf5bb6323` | `09c2cb429cf45fb56884ceb91a0e5b17cc8b2c866c07811bcf75dfb59fef7662` | PASS | 204，实收 1 |
| v1.19.36 amd64 | `05b3d60ccfd828ce62f5b70e1e24f15b8e4cda312e4795d82775ed3ce0c0ffcf` | `63e07c9ba9de49c6f5433bfeb4690a4b79e7542f1c8f50f14d708b3399fbeff9` | PASS | 204，实收 1 |
| v1.19.36 arm64 跨架构 | `8ded8c0519e8c10cecdc0e41f1317e798c47947f7337c91a562600ab3ce60925` | `12cbf5bb870769a50ca876c75220569ccb415e2aac1c2a0c23c289a1a5c778f5` | PASS | 204，实收 1 |

[复验脚本](probe.py) 通过镜像核验入口的 inspect_mihomo 比较包内与运行文件，逐一读回版本和架构。沿用容器配置生成器，原始 TUN 配置通过 `-t`，三组均报告载入 110177 条 GeoSite 规则。运行时关闭 TUN 和 DNS，仅验证既有 mixed-port 回环路径。三组实际配置 SHA256 均为 `ba951c716478349ea402f1fa30f58dc48dca18130f11b0de6ac647abb9ed4f3e`。每组预期 HTTP 204 且受控接收方实收一次，实测见表。进程正常结束，标签核对无残留容器。开发目录按协调要求保留目标压缩包与独立暂存副本。

- **FAIL** 首次用完整 verify_image.py 对照旧镜像和本工作树，首项 codex-wrapper 不一致（镜像 `8db7e208`，源码 `0be47cbd`）。上表只证明核心及局部网络路径。未更换或覆盖旧镜像。
- **NOT RUN** 原生 arm64 整镜、特权 TUN 和真实外网、故障注入、安装版及 Preview V07。跨架构执行与回环结果不能覆盖这些验收。未验证 D-216 之外的分发或切换条件。

## 复验步骤

在已授权开发环境的仓库根目录运行。变量 CORE 指向存有两个经核验压缩包的独立目录，STAGED 指向尚不存在的独立子目录。

```bash
MIHOMO_VERSION=v1.19.36 bash tools/stage-mihomo.sh --all-arches --offline-from "$CORE" --output "$STAGED"
```

在 PowerShell 中设置 $staged 为上述暂存目录的绝对路径。

```powershell
. ./scripts/agent-env.ps1
$b = 'docs/plans/2.2.3-dev-plans/batches/b3/evidence/T02'
foreach ($arch in 'old','amd64','arm64') {
    $dl = if ($arch -eq 'old') { "$PWD/container/downloads" } else { $staged }
    docker run --rm --pull never --network none --label aisc.qa=b3-t02 --entrypoint python3 `
        -v "${PWD}/container:/qa/container:ro" -v "${dl}:/qa/container/downloads:ro" `
        -v "${PWD}/config:/qa/config:ro" -v "${PWD}/scripts/acceptance:/qa/accept:ro" `
        -v "${PWD}/${b}:/qa/test:ro" ef2baa4dbfbf -B /qa/test/probe.py $arch
    if ($LASTEXITCODE) { throw "probe failed $arch" }
}
docker ps -a --filter label=aisc.qa=b3-t02 --format '{{.ID}}'
python -m pytest -q tests/test_verify_image.py tests/test_b7_docker_staging.py tests/test_build_network_contracts.py tests/test_build_release_pins.py
pwsh -File scripts/agent-gates.ps1 -Scoped -Base e89ef061
```

红灯先复现缺核心和 Geo 时尝试下载、两架构各三种错误输入通过、无独立暂存选项、镜像摘要和架构未核对四例失败。修复后上述定向测试首轮 88 项通过，另补旧版 arm64 与独立暂存损坏回归。首轮范围检查期间新增本证据及回归，输入变化，须以冻结后重跑为准。

## 首包时序复验

- 上表为三组首跑结果。冻结前后复跑初版脚本，仅探测端口连通时，目标 amd64 首次复跑的业务断言失败，未保留具体状态码。后续按原条件记录响应，arm64 两次出现 HTTP 502、接收方实收 0。保留为 FAIL。
- 上游 [启动顺序](https://github.com/MetaCubeX/mihomo/blob/v1.19.36/hub/executor/executor.go#L89-L119) 先启监听再切入运行态。[流量处理条件](https://github.com/MetaCubeX/mihomo/blob/v1.19.36/tunnel/tunnel.go#L277-L280) 限制非运行态的普通流量，[HTTP 处理](https://github.com/MetaCubeX/mihomo/blob/v1.19.36/listener/http/proxy.go#L120-L125) 在转发出错时可返回 502。结合以下实测，判断首包失败与就绪时序相符。仅监听成功不能证明业务可用。
- 当前脚本先对已绑定的合成接收方发直连 HEAD，再经 mixed-port 发送独立的 HEAD 健康探测。只有代理返回 204 且接收方确认收到探测后，才发送唯一的业务 GET。探测与业务独立计数，不重发业务。六个新建容器（旧 amd64 一次，目标 amd64 两次、跨架构 arm64 三次）中，直连自检均通过。一次目标 amd64 代理健康检查初始为 502，后续就绪。六次业务请求分别返回 204，实收均为一次。探测逻辑仅用于隔离验证，未改产品启动流程。

## 门禁结果

实现提交 `7a92b935`。定向 pytest 最终 89 项通过。首轮 `bd67ecc50131` 底层通过，期间增加回归与证据，状态 UNKNOWN。冻结后重新执行相同范围命令，`339b4556270c` PASS。Python 2768 项通过、76 项跳过、2 项预期失败，另有 310 项子测试通过。容器 617 个摘要全部一致，计划检查通过。本节与探测时序修订只涉及本证据目录。
