# Phase 2a 同段同窗联接实核

Phase 2a-4 的 12 个场景按流域形成 **4 / 4 / 4** 三个独立分量。各流域回放窗口严格分离，最近两组窗口相隔 **164 小时**。整组分配后，Bonn 和长江 9 题进入 dev，Markland 4 题进入 hidden_test，切分检查返回空错误集合。 [切分审计](../../probes/phase2a_e2e/audit_report.md) · [许可台账](asset_license_registry.md) · [机器清单](manifest_phase2a.json)

| 场景 | 回放 UTC 窗口（左闭右开） | 同窗证据 |
| --- | --- | --- |
| Bonn 4 场景 | 2026-12-19 00:00–04:00 | 沿用 Wave-1 同日采集且决策前已接收的 5 条 W 读数。补抓 2026-12-16 00:00–04:00 的 16 条站测，实际接收时间为 12 月 19 日 03:28:48 UTC，留服务器归档。 |
| Markland 4 场景 | 2026-11-24 00:00–04:00 | USGS 16 条，00:00–03:45 UTC。Single Runs 4 条，00:00–03:00 UTC，初始化为 11 月 23 日 18:00 UTC。两者实际接收时间均为 12 月 19 日 03:28:47 UTC。 |
| 江苏 2 场景 | 2026-12-12 00:00–04:00 | 位于已发布的苏航通〔2026〕1667 号施工期内。 |
| 三峡 1 场景 | 2024-06-30 14:00–18:00 | 15:59:59 UTC 适用 2019 版，16:00:00 UTC 起进入版本空窗。 |
| 三峡 1 场景 | 2025-05-12 02:00–06:00 | 04:00:00 UTC 起适用 2025 年第 7 号。 |

## 逐组结果

| 组 | 已核验的连接 | 数据在工具侧的可用性 |
| --- | --- | --- |
| DE · Bonn | Rhine km 654.8 的 Bonn 站 `593647aa-9fea-43ec-a7d6-6476a76ae868`，WSV 图包版本 2026-07-30。S-57 的 DSID 识别到 `1W7RH650.000`，edition 13、update 0、issue 2021-03-18。CATALOG.031 覆盖站点及 Kennedybrücke，OSM 得到 Rhein 和 Kennedybrücke 两类要素。00:00–01:00 UTC 共 5 条 W，原始单位 cm，统一基准 NHN = 站读数米值 + 42.713。 | 实测水位进入 `hydromet_timeseries`，按服务器接收时刻标 `post_hoc_archived`。船队、航道参数及梁底为合成，图幅几何未发布。源未提供站测不确定度，保留 null；从 01:00 到场景决策时刻超过 1800 秒，#9 应返回陈旧/缺证。 |
| US · Markland | Ohio River Markland Lock and Dam（LPMS 请求码 OH/41）。USGS 站 `03277200` 为闸下锁侧水位。Open-Meteo 锁附近格点按 `run_utc`、`target_utc` 对齐目标窗。Wave-1 的 CWMS 空响应仍为原窗证据。 | USGS 转换值留服务器，站零到 NAVD88 的偏移尚未核验。Single Runs 放入独立文件，官方发行时间保留空值。#8 的 `issued_forecast` 流使用标为合成的预报。 |
| CN · 江苏 / 三峡 | 江苏示范 reach 联接交海规〔2021〕1号与同窗苏航通〔2026〕1667号。三峡示范 reach 联接 2019/2025 已公布版本及一般避碰规则。 | 江苏 1667 号提示疏浚施工和谨慎通过。三峡样例保留按时点切换的地方版本状态。 |

德国图幅图包保留在服务器，许可台账对图幅第三方权利作待核结论。美国 USGS 站点使用合作来源且未能完成序列权属证明，按受限发布决定处理。中国合成拓扑采用假定 `Wusong_1954` 基面及示范里程，可复现计算，空间联接为规则、通告适用岸段与示范 reach 的绑定。 [Bonn 站基准](https://pegelonline.wsv.de/gast/stammdaten?pegelnr=2710080) · [Markland 设施页](https://www.lrd.usace.army.mil/Missions/Projects/Article/3638563/markland-locks-and-dam/) · [USGS 站点](https://waterdata.usgs.gov/nwis/uv/?referred_module=sw&site_no=03277200)

### 中国时间边界

- 《内河避碰规则》第二至四条包括中俄界河相通水域例外、其他边境水域协定、紧迫危险背离与地方特别规定审批。合并修正版的历史网页可见性保守取 `2021-12-27T15:59:59Z`，对应当前规章库页面日期，其元数据还列原规章公布日 1991-04-28。 [内河避碰规则](https://xxgk.mot.gov.cn/2020/gz/202112/t20211227_3633536.html)
- 江苏文号交海规〔2021〕1号，签发日 2021-03-30，官网公开 `2021-04-13T15:59:59Z`，生效 `2021-06-30T16:00:00Z`。第二、十、十四、二十四条独立编码，第二十四条的双壳或 2 型例外只修饰第（一）项。 [交通运输部公告](https://xxgk.mot.gov.cn/jigou/haishi/202104/t20210413_3565858.html)
- 2019 版适用三峡大坝上游禁航线（49.1 km）至李渡长江大桥下沿线（547.8 km），有效区间为 `[2019-06-30T16:00:00Z, 2024-06-30T16:00:00Z)`。2025 年第 7 号适用慈湖河口与乌江河口连线至成贵高铁宜宾金沙江大桥下沿，有效区间为 `[2025-05-12T04:00:00Z, 2030-05-12T04:00:00Z)`。两版本空窗和期满后无新核验记录时返回 `regulatory_version_unverified`。江苏或三峡有匹配的地方规则文本但没有已核验批准的地方规则时，返回空结果与 `regulatory_approval_unverified`。这里用 `as_of_utc` 判可见，用 `target_utc` 判生效。2025 年官方公告库可核对 3 月 20 日公开，签发时点未确认，`signed_at_utc` 为 null。第 21 条所废止的两坝间文本与 2019 年三峡库区文件名称和水域不同。2019 版的可见时钟使用交通运输部公告公开日 2019-06-28，按北京时间日末折算为 `2019-06-28T15:59:59Z`。海事局 PDF 文件名中的 2019-11-18 为归档线索，服务器的实采日期为 2026-12-19。 [交通运输部公告元数据](https://xxgk.mot.gov.cn/jigou/haishi/202006/t20200630_3319431.html) [2019 年海事局 PDF](https://www.msa.gov.cn/public/documents/document/mdqw/ntez/~edisp/20191118040513494.pdf) · [2025 年公告登记](https://www.sh.msa.gov.cn/hsfg/content.jspx?cid=352AADCC028F1D22E06309580AC692E5) · [正文](https://cj.msa.gov.cn/xxgk/zc/zcfg/202506/t20250605_3418563.shtml) · [12 时起正式施行的报道](https://www.peopleapp.com/newspaper?date=2025.05.15)
- 江苏 1667 号公告 2026-12-07 17:39 北京时间上网，施工日期为 12 月 8 日至 2027 年 1 月 25 日。通告署名只精确到日，`signed_at_utc` 留空。样例的 `legal_basis` 用交海规〔2021〕1号作为通航规则关联键，完整施工授权及审批链需另行核验。文号保留于 `parameters.doc_ref`，谨慎通过提示覆盖全部九个架构船型枚举。以首日当地零时至末日次日零时实现左闭右开，时段内仍需按公告事项核对是否实际施工。 [官方通告](https://www.js.msa.gov.cn/art/2026/12/7/art_75_1622946.html)

## 合成船队参数

每组按下行、上行各生成一艘船。下表尺寸依次为船长、船宽、吃水、船高（米）。SOG 以节计，横偏以米计，采样以秒计。

| 流域 | 下行船型及尺寸 | 上行船型及尺寸 | 下行 / 上行 SOG | 下行 / 上行横偏 | 采样 |
| --- | --- | --- | --- | --- | --- |
| 莱茵 | 机动货船 102 × 11.4 × 2.6 × 5.8 | 机动货船 83 × 9 × 2.2 × 5.4 | 6.8 / 7.1 | +12 / −10 | 80 |
| 俄亥俄 | 拖驳船组 106 × 15.2 × 2.9 × 7.1 | 货船 68 × 10.5 × 2.5 × 6.6 | 5.2 / 5.8 | +15 / −14 | 75 |
| 长江 | 散货船 98 × 14.1 × 3.2 × 7.6 | 集装箱支线船 112 × 16 × 3.5 × 8.4 | 8.2 / 6.3 | +19 / −18 | 65 |

## 工具输入映射

| 工具 | 读取切片结构 | 工具或编题侧的处理 |
| --- | --- | --- |
| #1 `query_vessel_profile` | `ais_tracks.vessels[].static_versions` | 按场景选船、可见版本主序及版本事件。 |
| #2 `get_ais_track_stats` | `vessels[].records` | 双时钟过滤、速度和状态统计。 |
| #3 `detect_ais_anomalies` | 同 #2 | 按可见轨迹做间隔、重复点和跳点检测。 |
| #4 `compute_trajectory_kinematics` | 同 #2，附窗口和速度基准 | 采样时刻施加额外因果约束。 |
| #5 `get_reach_topology` | `waterway_topology` | 读取带版本的抽象 reach、桥、闸、锚地与基面。 |
| #6 `map_position_to_reach` | `records[].mapped_reach_id/river_km/cross_track_offset_m` 与拓扑 | 船舶模式可直接接线。坐标模式使用共同的局部等距平面。以 `(0.01°, 0.01°)` 为原点，东向米值取相对航段起点的里程差，北向米值取横向偏移。纬度每度 111,320 m，经度每度 111,320 m 乘以原点纬度的余弦。 |
| #7 `find_nearby_vessels_and_zones` | 轨迹里程、`reaches/anchorages`、通告 | 裁剪查询范围、计算密度及锚地包含关系。 |
| #8 `get_hydromet_series` | `hydromet_timeseries`、`weather_alerts` | 实测按观察与可见时间；预报按运行及目标钟。独立的 `us_single_run_archive.json` 只供溯源。 |
| #9 `compute_under_keel_and_air_clearance` | 船舶吃水/船高、同基面拓扑与水位 | 检查陈旧及测量不确定度，按合同返回缺证。 |
| #10 `check_lock_queue_state` | `lock_queue_snapshots` | US/CN 为合成队列，DE 无闸且队列来源标为 `missing`。 |
| #11 `query_active_notices` | `navigation_notices`、`notice_events` | 根据实际授权、范围、有效区间及可见性投影。样例事件数组为空，后续可合成撤销链。 |
| #12 `lookup_navigation_rules` | `regulation_clauses`、`version_events` | 保留法源、水域、批准字段、公开及生效四时钟。三峡历史点可用 `laws.active_rules` 核验。 |
| #13 `simulate_lock_and_reach_queue` | 同一场景的船队、拓扑、队列、水文与可见规则 | 可作为预演输入。控制动作、预演引擎及可行性证据由下游提供。 |
| #14 `submit_operational_decision` | `scenario_id/as_of_utc/snapshot_version` | 继承运行上下文，载荷与锁态由下游工具实现。 |

## 异常和可复现抓取

- Phase 2a-4 抓取在服务器默认代理下遇到三次 TLS 提前结束。退出代理后，WSV、USGS 和 Open-Meteo 分别返回 HTTP 200。三条成功回执与三条失败回执均入台账，中国法源沿用 Wave-1 已采集的公文及通告。
- 默认服务器代理首次返回 curl 7（连接被拒绝），直接网络取得德国图包、水文和中国规章；OSM 与 USACE 测试通过现有本机 HTTP 代理的 SSH 回环转发完成。台账保留每次请求方法、查询参数、HTTP 状态和 curl 退出码。代理断开后服务器仍可从 WSV、USGS 现代 API、Open-Meteo 等直连源抓取。
- ELWIS 旧图包 URL 返回 HTTP 200 HTML。新版 URL 首次下载在 40 秒后超时（已收到 3,915,298 字节），将 ZIP 超时增至 240 秒后取得完整 14,915,041 字节并解析 56 个 DSID。OSM Overpass 遇到网络连接失败、HTTP 502 或 200 非 JSON，改用官方 API 的小 bbox 返回 200 JSON。 [ELWIS 图幅列表](https://www.elwis.de/DE/dynamisch/IENC/) · [OSM 下载策略](https://wiki.openstreetmap.org/wiki/Download)
- PEGELONLINE REST 指南概述为 30 天，文档对终值及日文件报告 31 天。本次 `W` 宽窗 200 返回 3,080 条，最早为 `2026-11-16T23:15:00Z`（比末条早约 32 天），11 月 1–2 日旧窗为 200 空数组。端点存在滚动截断，实测起点与文字的日数口径有差异。复现用同一站 UUID 重跑近窗与超窗，历史实采保存接收时点或查询 BfG 站点公开归档。 [REST 文档](https://www.wasserstaende.de/webservice/dokuRestapi) · [BfG Bonn](https://undine.bafg.de/rhein/pegel/rhein_pegel_bonn.html)
- 美国直连的 Corps Locks 和 CWMS 域名解析失败。代理下 LPMS 旧 XML TLS 提前结束，新站数据服务及吨位页最后返回首页 200。可在正式 Corps Locks 的 Monthly Tonnage 聚合报告重新选择 Markland 并归档，或以历史公开统计校准后注明时间粒度。CWMS 则实际取得目录和两份查询空响应。USGS 旧站点服务器端 403，OGC 现代端点 200；旧站点合作者声明在独立官方页面核验。 [LPMS 报告入口](https://ndc.ops.usace.army.mil/ords/f?p=108:1) · [USGS 迁移说明](https://api.waterdata.usgs.gov/docs/ogcapi/migration/)
- 中国交通运输部 2019 版 HTML 和附件服务器端 HTTP 404，国家海事局官方 PDF 镜像返回 200。2025 年文件在上海海事局核验发布日期及文号，在长江海事局核验正文。 [2019 PDF 镜像](https://www.msa.gov.cn/public/documents/document/mdqw/ntez/~edisp/20191118040513494.pdf) · [2025 正文](https://cj.msa.gov.cn/xxgk/zc/zcfg/202506/t20250605_3418563.shtml)

## 复用入口

编题侧读取 [fixtures](../../probes/phase2a_data/fixtures/) 下的 `de.json`、`us.json` 和 `cn.json`，按 `scenario_id` 选择一条场景。中国可选江苏区域规则、同窗施工提示与历史三峡版本边界。路径内无题卡、隐藏答案或裁决标签。

- 德国 Bonn 的 PEGELONLINE W 时序元数据标明 `WASSERSTAND ROHDATEN`，REST 读数未经校验，且响应没有站测不确定度，因此五条水位均标为 `suspect`，不确定度保留 null。#8 可在原始读数题中展示数值并引用质量标记，普通题应提示质量或弃权。决策时刻距最后一条观测 2700–2880 秒，超过 #9 的 1800 秒阈值，适合考察陈旧、缺证和相关净空或 UKC 结果置 null。 [PEGELONLINE 接口说明](https://www.wasserstaende.de/webservice/guideRestapi)
- 美国 `us.json` 的五条运行时数据流为合成船流、拓扑、船闸队列、水文和预报，可用于排队、UKC 与预演接口测试。USGS 水位和独立 Open-Meteo 归档可用于核对来源及时间联接。真实 Markland 工况或预报验证仍需满足序列权属、基面和发行时钟条件。

服务器采集与再生成命令见 [复现说明](../../probes/phase2a_data/README.md)。实际请求及服务器文件清单分别见 [逐资产台账](asset_license_registry.json) 和 [Manifest](manifest_phase2a.json)。当前资产待不同模型家族独立复核。

## 校验结果

| 命令或证据 | 实测结果 |
| --- | --- |
| `python -B -m unittest discover -s probes/phase2a_data/tests -v` | 16/16 通过。覆盖 24 艘船、48 段轨迹、流域间隔、双时钟、法规版本和出站门禁。 |
| `sha256sum --strict --status -c -`（服务器，输入取自 Manifest） | 退出码 0。47/47 文件一致，Wave-1 原有 39 条哈希和长度均保留，新增 3 份原件、5 份处理产物与回执。 |
| 仓库文件 Manifest 与字符串门禁 | 5/5 SHA-256 和字节一致，共 155,669 字节，各门禁计数为 0。 |

其余测试、合规和离线标注器检查见 [验收日志](../../probes/phase2a_e2e/verification.txt)。
