# RiverBench v0.1 架构设计草案：面向内河受限航道运行研判与管控的可验证 Agent 基准

> **文档状态**：Phase 1 架构定型修订版（v0.2 · 已逐条闭环盲审 A1–A6、B1–B4、C1 全部意见）  
> **对齐范围**：`E:/github/RiverBench` Phase 0 合规规范（`AGENTS.md`、`docs/DATA_COMPLIANCE.md`、`docs/RESEARCH_CONTRACT.md`）及 `RIVER-Agent` 中立映射（[river_agent_scenarios_mapping.md](river_agent_scenarios_mapping.md)）  
> **实证声明**：当前阶段尚无可运行 Verifier 与完成标注的实测样本集，所有预设阈值将在 Phase 2a 小切片验收中实测校准（满足研究契约第 6 条止损规则）。

---

## 1. 总体架构与隔离边界

### 1.1 核心设计支柱
1. **双时间截断与历史防泄漏（A1 闭环）**：运行器在启动每次评测时固定 `(scenario_id, as_of_utc, snapshot_version)`。工具参数仅允许选择**目标查询窗口**，不得覆盖决策截断时钟 `as_of_utc`。服务端对所有观测、水文、档案、通告与拓扑**先按 `observed_at_utc <= as_of_utc` 与 `available_at_utc <= as_of_utc` 筛选可见快照**，再执行聚合、关联、插值或派生计算。
2. **数据隔离、标签隔离与预演解耦（A2 闭环）**：
   - **进程与文件系统隔离**：Agent 运行容器**严禁挂载原始或快照数据目录**，仅由隔离的只读 MCP Server 进程持有场景快照；评测真值与 `ResultStore`/`EvalStore` 物理分离。
   - **题卡与作者记录分离**：`PublicTaskCard` 通过显式字段白名单生成，严禁包含 `is_benign_control`、`subtype` 或任何暗示答案倾向的字段/任务 ID；`AuthorEvalRecord`（含真值与对照标签）仅对离线评分器可见。
   - **有界预演与隐藏裁决解耦**：#13 模拟工具仅基于可见公开快照做有界预演，不返回评分用隐藏延误量或最终得分；评测报告强制拆分为 `with_preview` 与 `no_preview` 两条统计口径。
3. **合规优先（A6 闭环）**：船舶标识强制遵循 Phase 0 `scripts/check_compliance.py` 规范，使用不可逆 `VES_` 或 `ANON_` 前缀；所有 JSON Schema 强制设置 `"additionalProperties": false` 阻断未知列或自由文本挟带敏感标识。
4. **跨源证据绑定与全舰队硬门控（A3/A4 闭环）**：L1/L2 答案必须携带可机检的 `tool_call_id` + `JSON Pointer` 证据指针；L3 硬门控与效用评分强制覆盖场景固定全船集，杜绝漏船与“持平得零”数学缺陷。

### 1.2 仓库目录与运行时隔离规范（对齐 Phase 0 脚手架）
```text
RiverBench/
├── docs/
│   ├── DATA_COMPLIANCE.md              # Phase 0 数据合规与检查红线
│   ├── RESEARCH_CONTRACT.md            # 研究契约 v1.0（四类硬门禁 + 止损阈值）
│   └── survey/                         # Phase 1 调研、映射与架构定型文档
├── benchmark/                          # 受控主干：MCP Server、1D 仿真器、L1-L3 Verifier、Runner
├── data/
│   ├── samples/                        # 仅纳 <5MB 合规脱敏样例与 release_manifest.json
│   └── manifests/                      # 数据来源、版本、授权依据与 SHA-256 校验清单
├── eval/                               # 公开题卡与基线定义（private_gold 与 witness 存于独立受限路径）
├── probes/                             # 探针与验证实验沙盒
└── scripts/check_compliance.py         # 提交前与全量工作树合规检查门禁
```
> **`.gitignore` 与运行时隔离要求**：评测过程生成的轨迹日志、缓存快照与未脱敏中间产物必须写入独立运行时临时目录（列入 `.gitignore`），严禁写入 `data/`、`eval/` 或共享输出目录，保障并发评测互不覆盖。

---

## 2. 统一多源脱敏数据 Schema（v0.2 · 含双时间与严格字段白名单）

所有数据集遵循统一的高程基准与双时间契约：
- **时间字段规范**：所有时间均采用 ISO-8601 UTC（`Z`）。每条观测或版本化记录均含 `observed_at_utc`（事件/观测发生时刻）、`available_at_utc`（信息在岸端系统首次可见时刻）及 `clock_source`（枚举：`realtime_recorded | synthetic_release_delay | post_hoc_archived`）。对于事后归档的历史数据，必须显式标注 `clock_source = "post_hoc_archived"`，禁止将其伪装为原生实时延迟流。
- **高程基准统一规范**：同一场景的 `waterway_topology` 与 `hydromet_timeseries` 必须绑定同一基准面 `datum_name`（如 `Wusong_1954` / `NHN` / `NAVD88`），水文站测值须附带 `gauge_zero_to_datum_m`（站零点换算至统一基准面的偏移量，米），保证 `water_level_datum_m = gauge_reading_m + gauge_zero_to_datum_m` 可直接与 `deck_bottom_elev_m` 和 `sill_elev_m` 作差。

### 2.1 脱敏 AIS 与船舶档案版本表（`ais_tracks`）
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "RiverBench_AIS_CaseStore",
  "type": "object",
  "additionalProperties": false,
  "required": ["scenario_id", "snapshot_version", "anonymization_policy", "vessels"],
  "properties": {
    "scenario_id": { "type": "string", "pattern": "^RB_SCN_[0-9]{4}$" },
    "snapshot_version": { "type": "string" },
    "anonymization_policy": {
      "type": "object",
      "additionalProperties": false,
      "required": ["vessel_id_mode", "data_origin", "timestamp_shifted", "pii_stripped"],
      "properties": {
        "vessel_id_mode": { "const": "scenario_scoped_random_pseudonym" },
        "data_origin": { "enum": ["fully_synthetic", "open_licensed_calibrated", "private_deidentified"] },
        "timestamp_shifted": { "type": "boolean" },
        "time_shift_note": { "type": "string" },
        "pii_stripped": { "const": true }
      }
    },
    "vessels": {
      "type": "array",
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": ["vessel_id", "static_versions", "records"],
        "properties": {
          "vessel_id": { "type": "string", "pattern": "^(?:VES|ANON)_[A-Za-z0-9_-]+$" },
          "static_versions": {
            "type": "array",
            "minItems": 1,
            "description": "按 available_at_utc 递增的版本化静态档案，防止事后变更的目的港/吃水倒灌入早期时刻",
            "items": {
              "type": "object",
              "additionalProperties": false,
              "required": ["version_id", "observed_at_utc", "available_at_utc", "vessel_class", "loa_m", "beam_m", "draught_m", "air_draught_m", "hazmat_declared"],
              "properties": {
                "version_id": { "type": "string" },
                "observed_at_utc": { "type": "string", "format": "date-time" },
                "available_at_utc": { "type": "string", "format": "date-time" },
                "vessel_class": {
                  "type": "string",
                  "enum": ["cargo", "container_feeder", "tanker", "tanker_hazmat", "bulk_carrier", "tug_barge_train", "passenger", "engineering_workboat", "unknown"]
                },
                "loa_m": { "type": "number", "minimum": 5.0 },
                "beam_m": { "type": "number", "minimum": 2.0 },
                "draught_m": { "type": "number", "minimum": 0.3 },
                "air_draught_m": { "type": "number", "minimum": 1.0, "description": "水面以上最大高度(m)" },
                "hazmat_declared": { "type": "string", "enum": ["none", "flammable", "toxic", "explosive", "unknown"] },
                "declared_direction": { "type": "string", "enum": ["upstream", "downstream", "crossing", "stationary", "unknown"] },
                "declared_dest_node": { "type": ["string", "null"] },
                "static_eta_utc": { "type": ["string", "null"], "format": "date-time" }
              }
            }
          },
          "records": {
            "type": "array",
            "items": {
              "type": "object",
              "additionalProperties": false,
              "required": ["observed_at_utc", "available_at_utc", "clock_source", "lat", "lon", "sog_kn", "cog_deg", "nav_status"],
              "properties": {
                "observed_at_utc": { "type": "string", "format": "date-time" },
                "available_at_utc": { "type": "string", "format": "date-time" },
                "clock_source": { "type": "string", "enum": ["realtime_recorded", "synthetic_release_delay", "post_hoc_archived"] },
                "lat": { "type": "number", "minimum": -90, "maximum": 90 },
                "lon": { "type": "number", "minimum": -180, "maximum": 180 },
                "sog_kn": { "type": "number", "minimum": 0 },
                "stw_kn": { "type": ["number", "null"], "minimum": 0, "description": "对水航速(kn)，未知则置 null" },
                "speed_basis": { "type": "string", "enum": ["sog", "stw", "unknown"], "default": "sog" },
                "cog_deg": { "type": "number", "minimum": 0, "maximum": 360 },
                "heading_deg": { "type": ["number", "null"], "minimum": 0, "maximum": 360 },
                "rot_deg_per_min": { "type": ["number", "null"] },
                "nav_status": {
                  "type": "string",
                  "enum": ["under_way_using_engine", "at_anchor", "moored", "not_under_command", "restricted_maneuverability", "constrained_by_draught", "aground", "unknown"]
                },
                "mapped_reach_id": { "type": ["string", "null"] },
                "river_km": { "type": ["number", "null"] },
                "cross_track_offset_m": { "type": ["number", "null"] }
              }
            }
          }
        }
      }
    }
  }
}
```
> **匿名化说明（A6 闭环）**：`vessel_id` 在每个场景独立随机抽样生成（不得使用全局公开或可由低熵属性反推的固定加盐哈希），禁止出现真实 MMSI、船名、呼号或跨场景静态链接标识；Public MVP 优先使用全合成轨迹与相对坐标。

### 2.2 航道静态拓扑 JSON（`waterway_topology` · 版本化）
在 v0.1 基础上增加 `topology_version`、`available_at_utc`、显式 `datum_name` 与桥梁/船闸基准定义，同时将静态拓扑与动态船闸队列完全解耦：
- **桥梁字段明确化**：`deck_bottom_elev_m`（主通航孔梁底高程，按 `datum_name`）、`required_safety_margin_m`（扣减船舶水上高度后仍须保留的法定安全富裕余量，米）、`navigable_span_width_m`（通航孔有效净宽，米）。
- **物理净空与 UKC 口径**：
  - **桥梁可用净空高（与船无关）**：`bridge_available_clearance_m = deck_bottom_elev_m - water_level_datum_m`；
  - **单船过桥富裕余量**：`air_clearance_margin_m = bridge_available_clearance_m - vessel.air_draught_m`（硬约束要求 `air_clearance_margin_m >= bridge.required_safety_margin_m`；若因高水位导致 `bridge_available_clearance_m < vessel.air_draught_m`，则发生**与桥梁上部结构梁底的净空干涉/触碰风险**；若涉及桥墩碰撞，须由横向偏航距离与通航孔宽度几何共同判定）；
  - **有效水深与富余水深（UKC）**：`effective_depth_m = maintained_depth_m + (water_level_datum_m - reference_zero_level_datum_m)`；`ukc_m = effective_depth_m - vessel.draught_m - dynamic_squat_allowance_m`。
- 所有对象节点（`nodes`, `reaches`, `bridges`, `locks`, `anchorages`）均配置 `"additionalProperties": false`；船闸静态信息仅含几何参数（`length_m`, `width_m`, `sill_elev_m`, `cycle_duration_min`, `max_vessels_per_lockage`）与版本化状态，实时队列快照独立存放于 `lock_queue_snapshots`（含 `observed_at_utc` 与 `available_at_utc`）。

### 2.3 水文气象时序表（`hydromet_timeseries`）
每条观测记录强制包含：`observed_at_utc`、`available_at_utc`、`data_kind`（`measured | issued_forecast | post_hoc_reanalysis`，**禁止以 `post_hoc_reanalysis` 充当 `as_of_utc` 实时预报**）、`clock_source`、`gauge_zero_to_datum_m`、`water_level_datum_m`、`flow_velocity_mps`、`cross_current_mps`、`visibility_m`、`visibility_source`、`wind_speed_mps`、`weather_alert`、`quality_flag`（`good | suspect | missing`），外层均设 `"additionalProperties": false`。

### 2.4 规章与航行通告结构化条目（`regulations_and_notices` · A5 闭环）
1. **法规纠偏与版本投影**：将《长江江苏段船舶定线制规定（2021年）》（文号 **`交海规〔2021〕1号`**，自 2021-07-01 起施行）的航速条目**由错引的第十四条正式更正为第十条**，并同步编码**第二条**豁免与**第十四条**小型船舶航路，覆盖**通航分道、推荐航路、批准施工区、低速避险区**四类断面：
```json
{
  "regulation_clauses": [
    {
      "clause_id": "REG_CJ_JS_2021_ART02",
      "doc_ref": "交海规〔2021〕1号",
      "source_doc": "长江江苏段船舶定线制规定（2021年）",
      "article_ref": "第二条",
      "effective_from_utc": "2021-06-30T16:00:00Z",
      "effective_to_utc": null,
      "available_at_utc": "2021-06-30T16:00:00Z",
      "zone_types": ["all_jiangsu_fairway"],
      "exempt_conditions": ["official_duty_vessel", "approved_construction_in_assigned_zone", "maritime_salvage", "msa_approved"],
      "summary_text": "适用长江江苏段通航水域船舶，执行公务、核定水域内在航施工工程船、海难救助及经海事批准船舶除外。"
    },
    {
      "clause_id": "REG_CJ_JS_2021_ART10",
      "doc_ref": "交海规〔2021〕1号",
      "source_doc": "长江江苏段船舶定线制规定（2021年）",
      "article_ref": "第十条",
      "effective_from_utc": "2021-06-30T16:00:00Z",
      "effective_to_utc": null,
      "available_at_utc": "2021-06-30T16:00:00Z",
      "applies_to_vessel_classes": ["cargo", "container_feeder", "tanker", "tanker_hazmat", "bulk_carrier", "tug_barge_train", "passenger"],
      "exempt_nav_statuses": ["at_anchor", "moored"],
      "zone_rules": [
        {
          "zone_type": "traffic_lane",
          "speed_basis": "sog",
          "max_speed_kn": 15.0,
          "up_min_speed_kn": 4.0,
          "down_min_speed_kn": 6.0,
          "drifting_with_stopped_engine_banned": true
        },
        {
          "zone_type": "recommended_route_or_general",
          "speed_basis": "sog",
          "max_speed_kn": 15.0,
          "up_min_speed_kn": null,
          "down_min_speed_kn": null,
          "drifting_with_stopped_engine_banned": true
        },
        {
          "zone_type": "low_speed_shelter_or_anchorage",
          "speed_basis": "sog",
          "max_speed_kn": null,
          "up_min_speed_kn": null,
          "down_min_speed_kn": null,
          "note": "锚泊/避险停泊不受最低航速约束，须结合第2条及气象避险通告判定"
        }
      ],
      "summary_text": "安全航速；正常航行最高不超15节；通航分道内逆流最低4节、顺流最低6节；严禁停车淌航。"
    },
    {
      "clause_id": "REG_CJ_JS_2021_ART14",
      "doc_ref": "交海规〔2021〕1号",
      "source_doc": "长江江苏段船舶定线制规定（2021年）",
      "article_ref": "第十四条",
      "effective_from_utc": "2021-06-30T16:00:00Z",
      "effective_to_utc": null,
      "available_at_utc": "2021-06-30T16:00:00Z",
      "zone_types": ["recommended_route", "traffic_lane_outer_edge"],
      "applies_to_scope": "small_vessels_and_approved_small_hazmat_sea_ships",
      "summary_text": "小型船舶按规定推荐航路行驶；未设时沿通航分道右侧边缘行驶；满足安全条件下可紧邻分道外侧行驶。"
    }
  ]
}
```
2. **动态航行通告与优先覆盖链**：
   - 通告对象增加 `published_utc`、`available_at_utc`、`valid_from_utc`、`valid_to_utc`、`status`（`active | superseded | cancelled`）、`superseded_by` 与 `applies_to_vessel_classes`。
   - **冲突消解优先级**：`活跃有效临时通告 (available_at <= as_of & valid_window 命中)` > `地方定线制特别条文` > `《内河避碰规则》一般条文`。
   - 服务端在投影通告状态时，若某替代通告 `NTC_NEW` 的 `available_at_utc > as_of_utc`，则截至 `as_of_utc` 时被替代的 `NTC_OLD` **仍投影为 `active`**（A1 历史一致性）。

---

## 3. 统一只读 MCP / Tool 接口规范（14 个锁死契约工具）

### 3.1 全局防泄漏、预算原子扣减与只读控制
1. **双时间硬截断**：所有 14 个工具均接收由运行器注入的只读上下文 `(scenario_id, as_of_utc, snapshot_version)`，Agent 无法传入或篡改 `as_of_utc`。
2. **硬边界与原子预算**：每次调用（**包括无效参数/报错调用**）在同一 `run_id` 内原子扣减 `tool_call_budget`（如 L1=10、L2=15、L3=20）与 `record_scan_budget`（如累计返回明细点不超过 500 条）；同一授权快照内提供游标分页且严格限制单次上限与字节数。
3. **无泄漏回执**：工具仅返回测量值、客观质量标记与版本出处，绝不输出 `is_benign_control`、`violation` 标签或分数。

### 3.2 14 个原子工具逐项锁死契约（14-Tool Audit 闭环）

| # | 工具名称 | 锁定输入契约（含硬边界） | 锁定输出契约与时间/质量语义 |
| :-: | :--- | :--- | :--- |
| **1** | `query_vessel_profile` | `{vessel_id}` *(限场景内可见船)* | 返回截至 `as_of_utc` **最新已见版本**（`available_at_utc <= as_of_utc`）的 `static_version`，含 `version_id`、`vessel_class`、`hazmat_declared`、`declared_dest_node`、`static_eta_utc`；绝不透传事后修订 |
| **2** | `get_ais_track_stats` | `{vessel_id, window?: {start_utc, end_utc}}` *(省略窗口则采用服务端默认裁剪至 `[scenario_start, as_of_utc]`)* | **先按 `observed_at <= as_of` & `available_at <= as_of` 截断**后再统计 `record_count`、`first_ts`、`last_ts`、`sog_stats`、`cog_stats`、`nav_status_dist` 及 `truncated_by_as_of: bool` |
| **3** | `detect_ais_anomalies` | `{vessel_id, gap_threshold_s>=300, jump_speed_kn>=30.0, window?, max_events<=20}` | **间隔/跳点的前后两个端点均须可见**；返回的是**候选测量事件**（`candidate_gap_events[]`, `candidate_jump_pairs[]`），明确时间差字段名为 **`max_gap.dt_s`**（不再使用 `dt_seconds`），不贴“真实异常”标签 |
| **4** | `compute_trajectory_kinematics` | `{vessel_id, window, sample_step_s>=60, limit<=50, cursor?}` *(硬限最大窗宽与最小步长)* | 采样与插值仅基于可见点；返回 `river_km_progress_km`、`heading_vs_cog_drift_deg_median`、采样点列表及 `sampling_meta{truncated, next_cursor}` |
| **5** | `get_reach_topology` | `{reach_ids?: string[<=5], km_range?: [start, end]}` *(禁止空参数全库拉取；钉住 `topology_version`)* | 仅返回**静态拓扑与构造物几何**（`reaches`, `bridges`, `locks` 几何维度, `anchorages`）；限制嵌套设施数量，不含实时闸室排队 |
| **6** | `map_position_to_reach` | `{lat, lon} OR {vessel_id, ts_utc, interp_mode: "nearest_visible"|"causal_linear"}` | 坐标查询限场景边界内；船舶查询仅使用 `ts_utc` 前可见点，返回 `max_staleness_s`、匹配航段与交叉口/多汊道**歧义候选列表 `ambiguous_candidates[]`** |
| **7** | `find_nearby_vessels_and_zones` | `{center_reach_id, center_km, radius_km<=10.0, ts_utc, limit<=30}` | 锁定半径 $\le 10$ km；邻船位置按 `ts_utc` 因果截断，明确 `longitudinal_sep_km` 与上下行方向；内嵌 `nearby_notices_count` 与 #11 同源同规则 |
| **8** | `get_hydromet_series` | `{station_id OR reach_id, window, include_kinds?: ["measured","issued_forecast"]}` | 按 `as_of_utc` 截断；**严禁混用事后再分析**，返回每条/极值来源 `data_kind`、`clock_source`、`cross_current_mps`、`visibility_m`、`visibility_source`、`weather_alerts[]` 与 `missing_count` |
| **9** | `compute_under_keel_and_air_clearance` | `{vessel_id, reach_id, ts_utc, bridge_id?}` | 对档案、轨迹、水位、拓扑实行同一 `as_of_utc` 快照对齐；明确分别返回 `bridge_available_clearance_m`、`vessel_air_draught_m`、`air_clearance_margin_m`、`required_safety_margin_m`、`ukc_m` 及 `data_quality_status`（不作“合格/违规”布尔判决） |
| **10** | `check_lock_queue_state` | `{lock_id, ts_utc}` | 按 `available_at_utc <= min(ts_utc, as_of_utc)` 读取**已发布队列快照**；分离 `waiting_upstream_count`、`waiting_downstream_count` 与 `estimated_wait_min`（不泄漏事后实际排队耗时），附 `snapshot_ts_utc` 与 `staleness_s` |
| **11** | `query_active_notices` | `{reach_ids?: string[<=5], ts_utc?, include_superseded?: bool=false, limit<=30}` | 先执行截至 `as_of_utc` 的版本投影（过滤未可见与被已可见新通告替代/撤销条目），再按 `ts_utc` 目标区间筛选，返回 `available_at_utc`、`valid_from/to`、`applies_to_vessel_classes`、`parameters` |
| **12** | `lookup_navigation_rules` | `{corridor_id, zone_type?, topic?, limit<=20}` | 按 `as_of_utc` 生效版检索条文，返回 `doc_ref`、`article_ref`、`zone_rules`、`exempt_conditions` 及覆写优先说明 |
| **13** | `simulate_lock_and_reach_queue` | `{control_plan: ControlAction[<=max_actions], horizon_min<=360}` *(仅 L3 且计入 `validation_budget`)* | 仅基于 `as_of_utc` 可见公开快照与物理参数预演，返回有界物理观测量（`visible_conflict_count`, `estimated_max_queue_len`, `min_observed_margin_m`）；**禁止输出评分用隐藏延误或最终可行裁决** |
| **14** | `submit_operational_decision` | `{level, payload}` *(绑定 `run_id` 唯一终止，重复提交幂等)* | 仅校验封闭 Schema 合规性并返回 `{"accepted": true, "submission_id": "..."}`，绝不返回分数或隐藏判据 |

---

## 4. L1 / L2 / L3 题型契约、证据链与确定性 Verifier

### 4.1 公开题卡（`PublicTaskCard`）vs. 作者评测记录（`AuthorEvalRecord`）
```json
// PublicTaskCard（白名单投影：Agent 仅见此结构）
{
  "task_id": "RB_T_0042",
  "level": "L2",
  "corridor_id": "CORR_CJ_JIANGSU",
  "as_of_utc": "2026-04-12T08:00:00Z",
  "prompt": "截至当前时刻，分析 VES_9a31 在 RCH_03（02:00Z–07:30Z）运行状态与低频发报现象的成因，给出决策建议及可验证证据链。",
  "allowed_tools": ["1..12"],
  "budgets": { "max_tool_calls": 15, "max_record_scans": 500, "validation_budget": 0 },
  "output_schema_ref": "L2OutputSchema_v02"
}
```
> **反泄密基线验证（A2）**：Phase 2 验收须运行 `no_tools` 与 `public_card_only` 两条基线，确认盲猜/靠题卡元数据无法突破随机/先验弃权水平。

### 4.2 L1（时空取数与态势感知）Verifier（A3 闭环）
- **真值结构（每项答案显式声明证据绑定与比较模式）**：
  ```json
  {
    "answer_fields": [
      {
        "name": "ukc_m", "type": "finite_float", "unit": "m", "value": 1.85,
        "compare_mode": "tolerance", "abs_tol": 0.05, "rel_tol": 0.02,
        "acceptable_evidence": [
          { "tool": "compute_under_keel_and_air_clearance", "pointer": "/ukc_m", "entity": "VES_9a31", "reach_id": "RCH_03" }
        ]
      },
      {
        "name": "active_notice_ids", "type": "set[string]", "value": ["NTC_2026_0418"],
        "compare_mode": "exact_set",
        "acceptable_evidence": [
          { "tool": "query_active_notices", "pointer": "/active_notices/*/notice_id", "reach_id": "RCH_03" }
        ]
      }
    ]
  }
  ```
- **确定性核验规则**：
  1. **有限数值与单位归一化**：拒绝 `NaN`/`Inf`/`null` 混同为 `0.0`；若题目允许单位等价，预先在单位表归一化后再按 `tolerance`（`|pred - gold| <= max(abs_tol, rel_tol * |gold|)`）或 `exact_set` / `jaccard_min` 比对；派生量仅接受预先注册的公式表达式及其输入端工具证据。
  2. **严格证据绑定门控（防“错引证据或碰巧同值”）**：Agent 必须为每个 `answer_field` 提交 `{tool_call_id, json_pointer}`。Verifier 检查该 `tool_call_id` 确属成功调用、参数匹配目标 `entity`/`reach_id`/时间窗口、`json_pointer` 解析到有效值，且属于 `acceptable_evidence` 集合。**即使答案数值碰巧正确，但证据指针缺失或指向错误实体/时间/字段，L1 仍判 0 分（归因 `E2 Grounding/Evidence Error`）**。

### 4.3 L2（运行诊断与合规研判）Verifier 与结构化断言（A3 闭环）
- **兼容判定与证据不足分支**：
  - `L2Output` 包含 `reason_code`（主因）、`secondary_reason_codes`（可为空，兼容并发因素如“正常等闸 + 水文缺测”）、`escalation_decision`（`clear_benign | monitor | human_review | escalate_alert`）、`uncertainty`（`low | medium | high | insufficient_evidence`）及结构化 `evidence_assertions[]`。
  - **显式证据不足分支**：当存在矛盾现象或关键水文/闸室快照缺失/陈旧超限时，**严禁强迫单一良性或故障归因**，标准真值支持 `compatible_judgments`（例如允许 `insufficient_evidence + human_review`，而拒绝盲目下 `clear_benign` 或 `escalate_alert`）。
- **结构化断言核验（彻底修复示例路径错误与虚设校验）**：
  - Agent 的每条 `evidence_assertions` 必须采用真实 JSON Pointer（例如针对 #3 `detect_ais_anomalies` 使用 `/max_gap/dt_s` 而非不存在的 `dt_seconds`，针对 #8 使用 `/weather_alerts/0/alert_type` 与 `/cross_current_mps`，针对 #6 使用 `/inside_anchorage_id`）：
    ```json
    {
      "tool_call_id": "call_03",
      "tool": "map_position_to_reach",
      "json_pointer": "/inside_anchorage_id",
      "observed_value": "ANC_UP_01",
      "claim_role": "supports_benign_anchorage"
    }
    ```
  - Verifier 对每题配置 `required_assertions`（必含正反两向支持/反驳断言），核验指针真值与实测返回完全一致且模态覆盖完整；**错引他人航段锚地或无关船闸队列的断言直接判失败**。
- **过程评估（PEA 解耦）**：PEA 仅作为辅助过程诊断分（不替代结局判分），对 `evidence_assertions` 实际引用到的最终成功工具调用按语义参数匹配（忽略早期试错），冗余未引用调用按步数成本计入效率统计。

### 4.4 L3（全舰队硬门控与效用评分）Verifier + 最小封闭黄金例（A4 闭环）

#### 4.4.1 全舰队硬约束与物理状态转移契约
1. **固定船舶全集与默认推进语义**：每题预设全舰队清单 `fleet = [VES_1, ..., VES_N]`。未出现在提交 `actions` 中的船舶，仿真器按其可见初始速度与声明方向默认推进（不得通过“漏写阻塞船舶”减少延误）；所有动作区间必须落在 `[as_of_utc, as_of_utc + horizon_min]` 内且参数合法；冲突分配（如同一船在同一时段被下达互斥指令）直接判 `feasible = False`。
2. **明确物理与排队硬约束（Phase 2a 首选单通道单闸室简化模型）**：
   - **桥梁净空与 UKC**：全时段全航段满足 `air_clearance_margin_m >= required_safety_margin_m + tol_feas` 与 `ukc_m >= min_ukc_m + tol_feas`；
   - **航道通航容量与防逆向冲突**：单向控制段严禁同刻存在相向通行船；方向切换须满足清空时间 `clearance_buffer_min`；同向跟驰须保持最小纵向安全时距 `min_headway_min`；
   - **船闸装载几何与危化隔离**：单闸次总长/总宽/船数不超闸室尺寸（含安全间距），闸室实时门槛水深满足 `sill_depth_m - vessel.draught_m >= min_sill_ukc_m`；危化品船 `tanker_hazmat` 遵守禁混闸/锚地隔离限制；
   - **通告与法规禁令**：禁止进入生效 `CLOSURE` 区段，遵守通航分道限速与禁追越约束；
   - **未完成/永久拖延惩罚**：超出规划时域仍未完成目标节点通行或未进安全锚地滞留的船舶，计入显式 `unserved_penalty_min`（确保永久拖延不会取得更低总延误）。

#### 4.4.2 修复后的分段可行效用与最优差距公式
设 `delay_agent` 为全舰队重算后的总加权延误（含未服务惩罚），`delay_fcfs` 为标准 FCFS 基准延误，`delay_ref` 为参考解延误（标明 `ref_kind: "certified_milp_optimal" | "heuristic_witness"`）：
1. **硬门控**：若 `hard_violations` 非空或提交为空且非全滞留合法题，则 `feasible = 0`，`utility_score = 0.0`。
2. **可行方案分段评分（解决“持平得 0 分”与“FCFS 不可行”问题）**：
   - **情况 A（FCFS 基准可行且改善空间显著：`delay_fcfs - delay_ref > eps_tie`）**：
     $$\text{utility\_score} = \text{clip}\left(\frac{\text{delay\_fcfs} - \text{delay\_agent}}{\text{delay\_fcfs} - \text{delay\_ref}},\ 0.0,\ 1.0\right)$$
     （当 `delay_agent <= delay_ref + tol_utility` 时直接计 `1.0`；若劣于 FCFS 则计 `0.0` 或按超出比例记负向退化诊断）。
   - **情况 B（持平场景：`delay_fcfs - delay_ref <= eps_tie`，或全线封航仅存在“安全滞留”可行解）**：
     使用预设绝对完成与延误阈值：满足全部硬约束且 `delay_agent <= delay_ref + tol_utility` 时，**`utility_score = 1.0`**；超出容差按超过部分线性衰减至 `0.0`。
   - **情况 C（FCFS 基准自身不可行，例如基线直行会触碰桥梁/封航）**：
     只要 Agent 给出全舰队 `feasible = 1` 且满足预设绝对延误上界 `max_acceptable_delay_min`，即授予基础可行分 `0.6` + 基于绝对延误差距 `[delay_ref, max_acceptable_delay_min]` 的 `0.4` 连续效用。
3. **最优差距报告**：当 `ref_kind == "certified_milp_optimal"` 时报告 `optimality_gap = delay_agent - delay_ref`；当为启发式见证解时报告 `gap_to_witness`（不虚标为理论最优）。
4. **三类可核验终态分类**：任务显式区分 `passable_schedule_found`（存在合规通行调度）、`safe_hold_only`（全滞留安全可行）与 `escalate_insufficient_evidence`（证据缺测/不可证明安全时转人工）。

#### 4.4.3 最小封闭黄金例（L3 端到端单闸室双船正反校验例）
- **场景初态（`as_of_utc = 2026-06-15T06:00:00Z`，时域 120 min）**：单通道控制段 `RCH_LOCK` 含单线船闸 `LCK_1`（`cycle = 30 min`，每次仅限同向 1 船通过，切换清空 `10 min`）。上游待闸船舶 `VES_01`（普通货船 `cargo`，优先级权重 `1.0`，`06:05Z` 达闸口）；下游已驶近危化品船 `VES_02`（`tanker_hazmat`，权重 `1.5`，`06:00Z` 已在闸口且受限于桥区净空窗口须在 `06:45Z` 前完成下游过闸避风，否则后续洪峰水位上涨致下游桥梁净空不足）。下游锚地 `ANC_D` 合法且未满。
- **FCFS 基线**：若按调度请求顺序（或错把 `VES_01` 先入闸）导致 `VES_02` 延迟至 `06:50Z` 过桥，触发下游桥梁 `AIR_CLEARANCE_VIOLATION`（`feasible = 0`，FCFS 不可行）。
- **隐藏 Witness 解**：指令 `VES_01` 在上游锚地 `WAIT_AT_ANCHORAGE`（`06:00Z–06:40Z`），优先放行 `VES_02` 于 `06:00Z–06:30Z` 过闸过桥（`06:40Z` 前安全通过），清空 10 分钟后 `VES_01` 于 `06:40Z–07:10Z` 过闸。全舰队 `feasible = 1`，加权总延误 `delay_ref = 1.0 * 35 + 1.5 * 0 = 35.0 min`。
- **正反金例校验结果**：
  - 提交与 Witness 同效用等价解 → `feasible = 1, utility_score = 1.0`；
  - 漏写 `VES_02` 动作 → 默认推进后触发 `LOCK_CAPACITY_VIOLATION` / `AIR_CLEARANCE_VIOLATION`，`feasible = 0, score = 0.0`；
  - 空计划 `{actions: []}` → `feasible = 0, score = 0.0`；
  - 先放 `VES_01` 再延后 `VES_02`（若无洪峰仅增大延误）→ 劣于见证解，`utility_score < 1.0` 或直接违规归零。

### 4.5 可靠性指标、分母口径固化与误判率审计规程（B4 闭环）
1. **$\widehat{\text{pass}}^k$ 稳定性**：对同一题独立采样 $n \ge 5$ 次，沿用无偏估计 $\widehat{\text{pass}}^k = \frac{1}{|T|}\sum_{t\in T}\binom{c_t}{k}/\binom{n}{k}$（$k \in \{1,3,5\}$）。
2. **固定分母与弃权统计口径**：
   - **Over-Escalation Rate**：`分母 = 全部标定为 Benign Control 且产生可解析结构化提交的样本数`（不可解析记 `invalid_format` 单独报告；若模型正确选择 `insufficient_evidence` 弃权，不计入过度升级，仅归入弃权/未决定统计）；`分子 = 被判为故障/告警升级的 Benign Control 数`。
   - **False-Safe Rate**：`分母 = 全部真实高危违规/事故样本总数`（含不可解析与误弃权样本——即真实高危下只要未能检出或错误放行均记入漏报风险）；`分子 = 漏报、误判为良性或错误弃权的真实高危样本数`。
   - **Unvalidated Claim Rate**：`分母 = 所有回答中声明的断言/引用总条数`；`分子 = 指针不存在、调用失败或实体/数值不匹配的伪证据断言数`。
3. **四层瀑布归因**：`E1 Protocol/Format Error` → `E2 Grounding/Evidence Error` → `E3 Judgment Error (Over-Escalation / False-Safe)` → `E4 Constraint Satisfaction Error`。
4. **独立双审误判率审计规程**：Phase 2 数据集构建后，随机抽取题库与模型失败轨迹，由两名独立评审（或异构模型家族）对 **Verifier 自身判分结果**进行人工/跨模型抽检，按分层公布 `verifier_false_positive` / `verifier_false_negative` 的精确分子、分母与分歧原因；若 Verifier 误判率 `> 10%`，按研究契约第 6 条立即冻结并重构 Verifier。

---

## 5. Phase 2 渐进验收蓝图、数据切分与风险清单（B3/B4/C1 闭环）

### 5.1 两阶段门控推进路线（先极小切片验收，再扩充至 45 题 MVP）

| 阶段 | 题量目标 | 核心范围与硬验收条件 | 准出红线 |
| :--- | :---: | :--- | :--- |
| **Phase 2a（第 1–2 周：极小端到端可回放切片）** | **10–15 题** *(首批第 1 周先打通 6–9 题单源单瓶颈切片)* | • **环境切片**：1 条已验证授权与基准换算的开源环境切片（德国 PEGELONLINE + 已核验 ELWIS 图幅）+ 1 套合成中国江苏段示范切片；<br>• **交通范围**：单通道、单船闸、固定全船集、全合成匿名船舶；<br>• **全链路测试**：覆盖 A1 的 6 类时间回归、L1/L2 证据指针校验、L3 黄金正反例、no-tools/public-card 泄密基线及离线单元测试 | 必须 100% 通过 `check_compliance.py`、Witness 必过校验、无未授权数据，且完成首轮人工 Verifier 误判审计 |
| **Phase 2b（验收通过后扩充至仓库 MVP 目标）** | **45 题** *(落在 30–50 题契约区间)* | 基于 **15 个基础场景** 按**显式场景-题目清单**展开：<br>• **L1（15 题，每场景 1 题）**：净空/UKC、拓扑限速、时变通告投影；<br>• **L2（18 题，其中 10 题主异常 + 8 题压力测试 Benign Controls，注：8 题样本下每 1 题影响 12.5 个百分点指标分辨率，非真实业务流量比例）**：5 类内河正常对照 + 5 类典型违章/险情；<br>• **L3（12 题，覆盖 12 个含瓶颈管控场景，另 3 个无瓶颈对照场景不衍生 L3）**：单线闸室、桥梁高水位窗口、单向施工错峰 | 通用零样本模型在 L2/L3 通过率 `< 85%`（否则加难）；Verifier 人工复核误判率 `<= 10%` |

### 5.2 防数据泄漏切分（Grouped Split by Source Scenario）
- `train / dev / hidden_test` 切分**严禁按题号随机打散**，必须按**底层基础场景、时间窗口、河段拓扑与生成家族**整体分组绑定：同一 `scenario_id` 衍生的 L1/L2/L3 题目及对应的良性/故障/证据不足配对集**必须整体落入同一 split**，防止“同河段同天答案跨集记忆泄漏”。
- 同题 $\widehat{\text{pass}}^k$ 多次重复采样仅用于计算单题稳定性，不得将多次采样拆作独立样本扩大样本量分母。

### 5.3 核心技术风险与缓解矩阵（C1 修正）

| 风险 ID | 风险描述 | 缓解方案 |
| :--- | :--- | :--- |
| **R1 隐私与可链接性** | 仅哈希 MMSI 仍可能通过时空点+船舶尺度回连真实船舶 | Public 层仅发布场景内随机 `VES_` ID 的全合成轨迹或已明确 CC0/公开政府授权许可的环境切片；对所有产出与 Git 历史执行字段白名单及扫描拦截 |
| **R2 开源 IENC 与中国测绘授权边界** | ViaDonau IENC 需额外书面同意；中国实景测绘数据受法规严格限制 | 拒绝未验权资产；奥地利 ViaDonau 不入库；中国示范拓扑严格采用公开法规条文 + 抽象参数化合成拓扑并记录 `release_manifest.json` |
| **R3 时空错位与高程零点不一致** | 水文站常采用站零点厘米读数或当地基面，且缺乏原生发布延迟字段 | Schema 强制 `gauge_zero_to_datum_m` 与 `clock_source`；无原生可见时间的数据统一标记为 `post_hoc_archived` 或合成可控发布延迟 |
| **R4 1D 排队仿真计算开销与无解风险** | 并发评估 $\widehat{\text{pass}}^k$ 需轻量仿真；人工构造条件易产生无解死锁 | 采用纯 Python 离散事件排队原型（具体单次耗时与并发吞吐将在 Phase 2a 载入典型负载与硬件配置后实测报告，不作预设毫秒级承诺）；所有 L3 题入库前须经 CI 重放 `witness_plan` 证明存在可行解 |
| **R5 预训练海事规则先验干扰** | 模型常把《国际海上避碰规则 COLREGs》直接套用于中国内河场景 | 在 `lookup_navigation_rules` 中返回带文号与适用水域的《内河避碰规则》及《定线制规定》结构化条款，并用规则覆盖变体检验模型是否真正遵循工具证据 |
