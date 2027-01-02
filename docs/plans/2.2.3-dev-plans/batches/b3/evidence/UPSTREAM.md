# U-118 · T01/T02 上游来源与待核项

本次只核对公开原文、历史工作流、发布摘要和 AISC 本地三件 Geo 文件。未执行上游程序，未作法律判断或分发放行。

## 固定产物和历史构建

AISC 的 config/versions.env:31 与 container/Dockerfile:61 固定 [MetaCubeX 发布提交 10f120b9](https://github.com/MetaCubeX/meta-rules-dat/commit/10f120b9f0cd1bcae8b8ff88b3f999237b919702)，提交说明为 2026-10-30 10:03。它是无父提交的产物快照，28 个文件中未列 LICENSE、构建日志或输入锁。以下本地实测 SHA256 与 vendor/checksums.txt:593,595–596 及上游各摘要逐项相同。

| 产物及上游摘要 | 本地 SHA256 |
|---|---|
| [country.mmdb](https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/10f120b9f0cd1bcae8b8ff88b3f999237b919702/country.mmdb.sha256sum) | 9a485c40b6fda868f3d3b981f928b8ab3d1e400fac1bf9cc8d27ebc08ae9bb0b |
| [geoip.metadb](https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/10f120b9f0cd1bcae8b8ff88b3f999237b919702/geoip.metadb.sha256sum) | d49315d3fce861e014d6fda9aaca6d83a5b20e6f682f0bcee71a41afad047673 |
| [geosite.dat](https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/10f120b9f0cd1bcae8b8ff88b3f999237b919702/geosite.dat.sha256sum) | b4d3807aa45b4f5532ae236672f244a562452622483c0b489c63dd2aadaa821f |

据 [master 历史](https://github.com/MetaCubeX/meta-rules-dat/commits/master/?until=2026-10-30)，当时最近的源码为 4178770b。[构建仓 LICENSE](https://github.com/MetaCubeX/meta-rules-dat/blob/4178770badecb1b349fbcd62c737e0d7a2079729/LICENSE) 为 GPL v3。以下据历史工作流推断，尚缺本次 Actions 记录将源码、每个动态输入和产物逐项绑定。2026 年 12 月构建流程发生变化，当前 README 不能代替当时输入清单。

## 两件 IP 数据

- [工作流第 293 行](https://github.com/MetaCubeX/meta-rules-dat/blob/4178770badecb1b349fbcd62c737e0d7a2079729/.github/workflows/run.yml#L292-L294) 直接取 Loyalsoldier 的 Country.mmdb。其 [202610290022 发布版](https://github.com/Loyalsoldier/geoip/releases/tag/202610290022) 的 [Country.mmdb 摘要](https://github.com/Loyalsoldier/geoip/releases/download/202610290022/Country.mmdb.sha256sum) 与上表第一行相符。
- [工作流第 207–222 行](https://github.com/MetaCubeX/meta-rules-dat/blob/4178770badecb1b349fbcd62c737e0d7a2079729/.github/workflows/run.yml#L207-L222) 取完整 geoip.dat，经 MetaCubeX/geo 的 master 版转换为 geoip.metadb。[Loyalsoldier 原始摘要](https://github.com/Loyalsoldier/geoip/releases/download/202610290022/geoip.dat.sha256sum) 与 [MetaCubeX 发布的 geoip.dat 摘要](https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/10f120b9f0cd1bcae8b8ff88b3f999237b919702/geoip.dat.sha256sum) 都是 fbf747a085be25eb61ecac8c27140b4ab0bf8181af6fdb104caa325bd93cf117。转换器确切提交和复现记录未获。
- 该上游发布指向 [084eb113 的 config.json](https://github.com/Loyalsoldier/geoip/blob/084eb113e458b82374919dabefbc49cd2c2dd079/config.json)。Country.mmdb 以 GeoLite2-Country.mmdb 为底，覆盖特定分类。geoip.dat 来自 Country CSV。构建还读入 MaxMind GeoLite2 ASN CSV、[gaoyifan 的中国网段](https://github.com/gaoyifan/china-operator-ip/blob/master/LICENSE) 和 Tor、Cloudflare、Telegram、Google、Fastly、AWS 等列表。见[下载与构建流程](https://github.com/Loyalsoldier/geoip/blob/084eb113e458b82374919dabefbc49cd2c2dd079/.github/workflows/build.yml)。
- [上游 README](https://github.com/Loyalsoldier/geoip/blob/084eb113e458b82374919dabefbc49cd2c2dd079/README.md#license) 并列 CC BY-SA 4.0 和 GPL v3，注明包含 MaxMind GeoLite2 数据。需核对各许可覆盖范围、修改说明和署名。[GeoLite EULA](https://www.maxmind.com/en/geolite/eula) 第 3、6 节涉及授权、对第三方披露与新版发布后 30 天内处理旧版本。另见 [MaxMind 再分发说明](https://support.maxmind.com/knowledge-base/articles/commercial-license-for-geolite)。固定离线副本、旧安装器、镜像和用户端更新如何适用，尚缺相应授权及处理凭据。

## 完整版 geosite.dat

[历史工作流第 17–166 行](https://github.com/MetaCubeX/meta-rules-dat/blob/4178770badecb1b349fbcd62c737e0d7a2079729/.github/workflows/run.yml#L17-L166) 拉取多个活动分支并使用本仓 resouces 补丁，未锁定各输入。下列许可均是可见的仓库声明或文件头，具体输入当日版本及数据再分发范围待核。

- 基底 [v2fly/domain-list-community](https://github.com/v2fly/domain-list-community/blob/master/LICENSE) 与生成器和补充列表 [Loyalsoldier/domain-list-custom](https://github.com/Loyalsoldier/domain-list-custom/blob/master/LICENSE) 均列 MIT。Google 和 Apple 列表来自 [dnsmasq-china-list](https://github.com/felixonmars/dnsmasq-china-list/blob/master/LICENSE)，列 WTFPL v2。Windows 系列列表来自 [WindowsSpyBlocker](https://github.com/crazy-max/WindowsSpyBlocker/blob/master/LICENSE)，列 MIT。
- [GFWList 当期文件](https://github.com/gfwlist/gfwlist/blob/a1932f2aec3597e257ef974854f2b19f023e2cd0/gfwlist.txt) 解码后的许可头指向 LGPL 2.1。[转换工具](https://github.com/cokebar/gfwlist2dnsmasq/blob/master/LICENSE) 列 GPL v3。工作流另从 Gitea 取 XIU2 跟踪器列表，[同名 GitHub 仓](https://github.com/XIU2/TrackersListCollection/blob/master/LICENSE) 列 GPL v3，镜像一致性及汇编数据授权待核。
- ChinaMax、SteamCN、OneDrive、PrivateTracker 和 BlockHttpDNS 来自 blackmatrix7/ios_rule_script。[仓库许可](https://github.com/blackmatrix7/ios_rule_script/blob/master/LICENSE) 列 GPL v2，[当期特别声明](https://github.com/blackmatrix7/ios_rule_script/blob/e047e385cd4bd785bd1f926e6fed6119cbcdf95a/README.md#特别声明) 第 5、7 项还提及学习研究用途和 24 小时内完成研究并删除内容。适用范围待核。[xishang0128/rules 当期目录](https://github.com/xishang0128/rules/tree/8b05b32709735c98c6b2f0d3a00e8ed1fcbc7800) 包含 biliintl.list、sharepoint.list，未在根目录或 README 找到明确许可。

## mihomo v1.19.36

[官方发布](https://github.com/MetaCubeX/mihomo/releases/tag/v1.19.36) 对应 [d3dadabf36a8bc9b957f3b023e2b41d47cc17cd0](https://github.com/MetaCubeX/mihomo/commit/d3dadabf36a8bc9b957f3b023e2b41d47cc17cd0)，[标签 LICENSE](https://raw.githubusercontent.com/MetaCubeX/mihomo/v1.19.36/LICENSE) 为 GNU GPL v3。第 1、4–6 节是对应源码、声明和目标码交付的核对入口。仍须逐一关联 Windows amd64-v1 与 Linux amd64、arm64 实际资产、摘要、构建参数和第三方材料，并核对随包许可、源码取得方式及可复验记录。此处未验证可执行文件或审查实际交付包。
