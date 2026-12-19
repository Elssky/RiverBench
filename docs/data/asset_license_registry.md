# Phase 2a 资产许可台账

实测批次为 **2026-12-19 UTC**。机器可读台账逐资产记录精确请求 URL、UTC 抓取时刻、HTTP 状态、抓取错误、落盘路径、SHA-256、出站扫描及生效的再分发决定。发布许可仅适用于表内列出的变换后切片。 [逐资产台账](asset_license_registry.json) · [文件清单](manifest_phase2a.json)

| 资产 ID | 官方依据与义务 | GitHub 范围 |
| --- | --- | --- |
| `DE_ELWIS` | WSV 的 ELWIS 下载模块适用 GeoNutzV。§2 允许复制、改编、合并和向第三方传送。§3 要求适当保留来源信息并标记改动，第三方权利仍需逐图核实。 [下载模块](https://www.elwis.de/DE/dynamisch/IENC/Download?file=WW31_2026-07-30_310_866) · [§2](https://www.gesetze-im-internet.de/geonutzv/__2.html) · [§3](https://www.gesetze-im-internet.de/geonutzv/__3.html) | 保留目标图幅标识、版次和覆盖证据。图幅原件和图幅内容留服务器，待逐图权利审核。 |
| `DE_PEGEL` | WSV 原始水文数据适用 DL-DE->Zero-2.0，按官方缓存说明访问。 [API 指南](https://www.wasserstaende.de/webservice/guideRestapi) · [零许可](https://www.govdata.de/dl-de/zero-2-0) | 可分发 Bonn W 小切片。保留来源、站号和 NHN 基面，去除联系人及几何。 |
| `DE_OSM` | 保留 © OpenStreetMap contributors 署名。数据库提取按 ODbL 1.0 单独提供，保留同许可再分发条款。 [OSM 版权页](https://www.openstreetmap.org/copyright) · [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) | 可分发独立的 `de_osm_odbl.json`。条目仅含去重后的名称、分类和来源，省略几何、编辑者和 OSM 实体 ID。 |
| `US_LPMS` | 联邦官方制作材料按 17 U.S.C. §105 与具体来源判断。公开 API 说明记载队列 24 小时、吨位和流量 30 天。 [DoD API 介绍](https://data.defense.gov/Featured-API/) · [§105](https://www.govinfo.gov/link/uscode/17/105) | 船舶明细接口仅探测 HEAD。聚合端点未取得有效数据，无可发布负载。 |
| `US_USGS` | USGS 自产数据在美国属公有领域，第三方贡献须逐项判断。Markland 03277200 站点列 USACE Louisville District 和 Duke Energy 等合作方，本次响应的站点和参数元数据未确认该序列的单独再分发权。 [USGS 权利说明](https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits) · [数据许可](https://www.usgs.gov/data-management/data-licensing) · [站点页](https://waterdata.usgs.gov/nwis/uv/?referred_module=sw&site_no=03277200) | 保留下载证据和计数。原数值与英尺到米转换留服务器。 |
| `US_CWMS` | CDA 公共接口仅提供 public 数据。时序名有 USGS 和 NAVI 来源标记，须按记录来源核查权利。 [USACE 数据说明](https://water.usace.army.mil/data) · [CDA 项目文档](https://github.com/USACE/cwms-data-api/wiki) | 目录及空响应留服务器，公开记录请求范围与缺测结果。 |
| `US_SINGLE_RUN` | 数据 CC BY 4.0，署名 Open-Meteo 和 ECMWF，标记抽样和规范化。免费 API 访问条款限定非商业使用。 [Single Runs](https://open-meteo.com/en/docs/single-runs-api) · [服务条款](https://open-meteo.com/en/terms) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | 可分发四个整点的归档摘录。保留初始化、目标和实采可检索时间，官方发行时间未知。 |
| `CN_INLAND_RULE` / `CN_JIANGSU_RULE` / `CN_2019_RULE` / `CN_2025_RULE` | 《著作权法》第五条第一项下的官方法规、公文，台账列明法源和条款。 [著作权法](https://wb.flk.npc.gov.cn/flfg/PDF/3d00c03d87cf4863878081a3e1b54638.pdf) · [内河避碰规则](https://xxgk.mot.gov.cn/2020/gz/202112/t20211227_3633536.html) · [江苏段](https://xxgk.mot.gov.cn/jigou/haishi/202104/t20210413_3565858.html) · [2019 年三峡库区海事局存档](https://www.msa.gov.cn/public/documents/document/mdqw/ntez/~edisp/20191118040513494.pdf) · [2025 年第 7 号](https://cj.msa.gov.cn/xxgk/zc/zcfg/202506/t20250605_3418563.shtml) | 可分发结构化规则和文字水域界线。图件及原文件留服务器。 |
| `CN_PUBLIC_NOTICES` | 官方通告事实字段和规范摘要。依公开来源核对文号、机关及有效日期，整页及附件的再分发未放行。 [江苏 1667 号](https://www.js.msa.gov.cn/art/2026/12/7/art_75_1622946.html) · [长江海事局目录修订](https://cj.msa.gov.cn/xxgk/xxgkml/hxtg/202610/t20261022_3614040_slhxq.shtml) | 江苏示范切片仅发布抽象施工范围、时钟及谨慎通过提示。长江海事局目录修订留作来源证据。 |
| `RB_SYNTHETIC` | RiverBench 自建参数和轨迹，无私有输入。 | 可分发。随机别名按场景生成，坐标为与航道地理无关的模拟坐标。 |

Phase 2a-4 新增 Bonn 12 月 16 日 16 条站测、Markland 11 月 24 日 16 条水位和同窗 Single Runs 4 个整点。Bonn 补抓样本因接收时间晚于目标窗留服务器，德国回放沿用 Wave-1 的 12 月 19 日记录。Markland 水位值留服务器，四个气象目标单列在 `us_single_run_archive.json`，`issued_at_utc` 为空。江苏与三峡窗口由已归档的公文日期和通告施工期支持。 [时窗及接收证据](phase2a_slice_verification.md)

5 个 Git 切片共 **155,669 字节**。清单记录 47 个服务器文件和发布切片的 SHA-256 及字节数。美国船闸的合成排队、船队、水文和预报在场景中有独立来源标记。德国实测水位与合成梁底高程的组合只用于工具工程验证。 [服务器与仓库清单](manifest_phase2a.json)
