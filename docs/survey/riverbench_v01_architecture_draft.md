# RiverBench v0.1 架构设计草案：面向内河受限航道运行研判与管控的可验证 Agent 基准

> **文档状态**：Phase 1 架构修订草案（v0.3 · 待独立复审验收；所有动态运行指标与阈值待 Phase 2a/2b 工程实现与实测核验）<br>
> **对齐范围**：`RiverBench` 仓库 Phase 0 合规规范（`AGENTS.md`、`docs/DATA_COMPLIANCE.md`、`docs/RESEARCH_CONTRACT.md`）及 `RIVER-Agent` 中立映射（[river_agent_scenarios_mapping.md](river_agent_scenarios_mapping.md)）<br>
> **实证声明**：当前阶段尚无可运行 Verifier 与完成标注的实测样本集，所有预设预算与门限参数将在 Phase 2a 小切片验收中实测校准（满足研究契约第 6 条止损规则）。

---

## 1. 总体架构与隔离边界

### 1.1 核心设计支柱
1. **双时间截断与历史可重放（A1 契约）**：运行器在启动每次评测时固定 `(scenario_id, as_of_utc, snapshot_version)`。工具参数仅允许选择**目标查询窗口**，不得覆盖决策截断时钟 `as_of_utc`。服务端对所有观测、档案版本、拓扑、水文气象、预报运行、通告及规章事件**先按 `available_at_utc <= as_of_utc`（及观测因果界限 `observed_at_utc <= as_of_utc`）投影可见版本与快照**，再执行聚合、关联、插值或派生计算。
2. **数据隔离、标签隔离与预演解耦（A2 契约）**：
   - **进程与文件系统隔离**：Agent 运行容器严禁挂载原始或快照数据目录，仅由隔离的只读 MCP Server 进程持有场景快照；评测真值与 `ResultStore`/`EvalStore` 物理分离。
   - **题卡与作者记录分离**：`PublicTaskCard` 通过显式字段白名单生成，严禁包含 `is_benign_control`、`subtype` 或任何暗示答案倾向的字段/任务 ID；`AuthorEvalRecord`（含真值与对照标签）仅对离线评分器可见。
   - **有界预演与隐藏裁决解耦**：`#13` 模拟工具仅在 `L3 (with_preview)` 模式下开放，仅基于可见公开快照与公开规则做有界预演，不返回评分用隐藏延误量或最终得分；`L3 (no_preview)` 模式从许可工具集中移除 `#13`，评测报告强制拆分为 `with_preview` 与 `no_preview` 两条统计口径。
3. **合规优先与出站防泄漏门禁（A6 契约）**：
   - 船舶标识强制遵循 Phase 0 `scripts/check_compliance.py` 规范，使用场景内独立生成的 `VES_` 或 `ANON_` 标识。
   - **值域扫描与资产级台账**：`additionalProperties: false` 仅约束对象键名；针对所有允许的字符串字段值（`prompt`、`time_shift_note`、通告 `parameters`、工具返回、导出轨迹、运行日志与附件）强制执行**出站正则与实体/坐标防泄漏扫描**及**时空重识别链接审计**。
   - 纳入 Public 层的每份外部资产均在 `release_manifest.json` 中建立**逐资产台账**（记录：来源与版次、许可协议及署名义务、允许分发范围、脱敏变换、以及许可/去标识化/无受限测绘坐标三项独立核验结果），合法涵盖 CC0、DL-DE->Zero-2.0、CC BY 4.0、GeoNutzV 与 ODbL 1.0 等附署名义务许可。
4. **跨源证据绑定与全舰队硬门控（A3/A4 契约）**：L1/L2 答案必须携带可机检的 `tool_call_id` 与合法 **RFC 6901 JSON Pointer**（严禁通配星号路径）；L3 硬门控与严格互斥分段效用评分强制覆盖场景固定全船集与全时域完成目标。

### 1.2 仓库目录与运行时隔离规范（对齐 Phase 0 脚手架）
```text
RiverBench/
├── docs/
│   ├── DATA_COMPLIANCE.md              # Phase 0 数据合规与检查红线
│   ├── RESEARCH_CONTRACT.md            # 研究契约 v1.0（四类硬门禁 + 止损阈值）
│   └── survey/                         # Phase 1 调研、映射与架构修订文档
├── benchmark/                          # 受控主干：MCP Server、1D 仿真器、L1-L3 Verifier、Runner
├── data/
│   ├── samples/                        # 仅纳 <5MB 合规脱敏样例与 release_manifest.json
│   └── manifests/                      # 逐资产台账、授权依据、变换记录与 SHA-256 校验清单
├── eval/                               # 公开题卡与基线定义（private_gold 与 witness 存于独立受限路径）
├── probes/                             # 探针与验证实验沙盒
└── scripts/check_compliance.py         # 提交前与全量工作树合规检查门禁
```
> **`.gitignore` 与运行时隔离要求**：评测过程生成的轨迹日志、缓存快照与未脱敏中间产物必须写入按 `run_id` 隔离的运行时临时目录（列入 `.gitignore`），严禁写入 `data/`、`eval/` 或共享输出目录，保障并发评测互不覆盖。

---

## 2. 统一多源脱敏数据 Schema（v0.3 · 双时间基类与严格白名单）

### 2.0 统一双时间、版本事件与高程基准基类契约
- **时间与版本基类契约**：所有时间均采用 ISO-8601 UTC（`Z`）。
  1. **动态观测表**（`ais_tracks.records`、`hydromet_timeseries` 实测/再分析、`lock_queue_snapshots`）：必含 `observed_at_utc`（测量/事件发生时刻）、`available_at_utc`（岸端系统首次可见时刻）与 `clock_source`（`realtime_recorded | synthetic_release_delay | post_hoc_archived`）。事后归档历史数据必须标注 `clock_source = "post_hoc_archived"`，禁止反推伪造原生发布延迟。
  2. **预报运行记录**（`hydromet_timeseries` 中 `data_kind = "issued_forecast"`）：严禁用单个 `observed_at_utc` 兼表发行时刻与未来目标时刻，必须独立声明 `run_id`、`model_version`、`issued_at_utc`（起报/发行时刻）、`available_at_utc`（首次可检索时刻）、`target_utc`（或 `target_window: {start_utc, end_utc}`，未来预报目标时段）与 `clock_source`，并令 `observed_at_utc = issued_at_utc` 作为统一因果截断基准。
  3. **版本化实体与规范表**（`ais_tracks.static_versions`、`waterway_topology`、`regulation_clauses`、`navigation_notices`）：均须携带 `version_id`、`version_seq`（单调递增正整数）、`observed_at_utc`（档案声明/规范签署发布/通告签发时刻）、`available_at_utc`（岸端系统可见时刻）、`clock_source`、`status`（`active | superseded | cancelled | retracted`）。其中规章与通告另须独立区分**官方公开时间 `published_at_utc`** 与 **法定/通告施行区间 `[effective_from_utc, effective_to_utc)` / `[valid_from_utc, valid_to_utc)`**，不得混为一值。
  4. **同刻优先级与独立撤销/替代事件契约**：
     - **同刻平局打破（Tie-break）**：当同一实体在 `available_at_utc <= as_of_utc` 下存在多个可见版本且 `available_at_utc` 相同时，按 `(observed_at_utc DESC, version_seq DESC, version_id DESC)` 确定性选取最新版本。
     - **独立撤销/替代事件表（`version_events` / `notice_events`）**：撤销（`retract` / `cancel`）与替代（`supersede`）不得原地覆写原记录，而是追加独立事件记录 `{event_id, target_version_id, op: "retract"|"cancel"|"supersede", superseding_version_id?, observed_at_utc, available_at_utc, clock_source}`。回放至任意历史 `as_of_utc` 时，仅应用 `event.available_at_utc <= as_of_utc` 的事件；若撤回/替代事件在 `as_of_utc` 尚不可见，原条目维持 `active`。
- **高程基准统一规范**：同一场景的 `waterway_topology` 与 `hydromet_timeseries` 必须绑定同一基准面 `datum_name`（如 `Wusong_1954` / `NHN` / `NAVD88`），水文站测值须附带 `gauge_zero_to_datum_m`（站零点换算至统一基准面的偏移量，米），保证 `water_level_datum_m = gauge_reading_m + gauge_zero_to_datum_m` 可直接与 `deck_bottom_elev_m` 和 `sill_elev_m` 作差。

### 2.1 脱敏 AIS 与船舶档案版本表（`ais_tracks`）
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "RiverBench_AIS_CaseStore",
  "type": "object",
  "additionalProperties": false,
  "required": ["scenario_id", "snapshot_version", "anonymization_policy", "vessels", "version_events"],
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
            "items": {
              "type": "object",
              "additionalProperties": false,
              "required": [
                "version_id", "version_seq", "observed_at_utc", "available_at_utc",
                "clock_source", "status", "vessel_class", "loa_m", "beam_m",
                "draught_m", "air_draught_m", "hazmat_declared"
              ],
              "properties": {
                "version_id": { "type": "string" },
                "version_seq": { "type": "integer", "minimum": 1 },
                "observed_at_utc": { "type": "string", "format": "date-time" },
                "available_at_utc": { "type": "string", "format": "date-time" },
                "clock_source": { "type": "string", "enum": ["realtime_recorded", "synthetic_release_delay", "post_hoc_archived"] },
                "status": { "type": "string", "enum": ["active", "retracted"] },
                "retracted_by_event_id": { "type": ["string", "null"] },
                "vessel_class": {
                  "type": "string",
                  "enum": ["cargo", "container_feeder", "bulk_carrier", "tanker", "tanker_hazmat", "tug_barge_train", "passenger", "engineering", "unknown"]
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
              "required": ["observed_at_utc", "available_at_utc", "clock_source", "lat", "lon", "sog_kn", "speed_basis", "cog_deg", "nav_status"],
              "properties": {
                "observed_at_utc": { "type": "string", "format": "date-time" },
                "available_at_utc": { "type": "string", "format": "date-time" },
                "clock_source": { "type": "string", "enum": ["realtime_recorded", "synthetic_release_delay", "post_hoc_archived"] },
                "lat": { "type": "number", "minimum": -90, "maximum": 90 },
                "lon": { "type": "number", "minimum": -180, "maximum": 180 },
                "sog_kn": { "type": "number", "minimum": 0 },
                "stw_kn": { "type": ["number", "null"], "minimum": 0, "description": "对水航速(kn)，未知则置 null" },
                "speed_basis": { "type": "string", "enum": ["sog", "stw", "unknown"] },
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
    },
    "version_events": {
      "type": "array",
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": ["event_id", "target_version_id", "op", "observed_at_utc", "available_at_utc", "clock_source"],
        "properties": {
          "event_id": { "type": "string" },
          "target_version_id": { "type": "string" },
          "op": { "type": "string", "enum": ["retract", "supersede"] },
          "superseding_version_id": { "type": ["string", "null"] },
          "observed_at_utc": { "type": "string", "format": "date-time" },
          "available_at_utc": { "type": "string", "format": "date-time" },
          "clock_source": { "type": "string", "enum": ["realtime_recorded", "synthetic_release_delay", "post_hoc_archived"] }
        }
      }
    }
  }
}
```
> **匿名化与枚举统一说明**：`vessel_id` 在每个场景独立随机抽样生成，禁止跨场景静态链接；`vessel_class` 统一采用 `engineering`（不再使用 `engineering_workboat`），`cargo` 子类显式涵括 `container_feeder` 与 `bulk_carrier`；`speed_basis` 统一为 `sog | stw | unknown`（旧称 `speed_basis_unknown` 归并为 `speed_basis: "unknown"`）。

### 2.2 航道静态拓扑（`waterway_topology`）与动态船闸快照（`lock_queue_snapshots`）
- **`waterway_topology`（版本化 + 双时钟）**：显式包含 `topology_version`、`version_seq`、`observed_at_utc`、`available_at_utc`、`effective_from_utc`、`effective_to_utc`、`clock_source`、`status`（`active | superseded | retracted`）、`datum_name`，外层及各设施子节点（`nodes`, `reaches`, `bridges`, `locks`, `anchorages`）均设 `"additionalProperties": false`。
  - **桥梁参数与净空四要素分离**：`bridges[]` 含 `bridge_id`, `reach_id`, `river_km`, `deck_bottom_elev_m`（主通航孔梁底高程，按 `datum_name`）, `required_safety_margin_m`（法定/航道安全余量，米）, `navigable_span_width_m`（有效净宽，米）。
  - **净空与 UKC 独立计算口径**：
    1. **基面与不确定度溯源**：每条水文读数记录 `station_id`, `datum_name`, `gauge_zero_to_datum_m` 与物理测量不确定度 `water_level_uncertainty_m`（如 `0.05 m`）；
    2. **数值比较公差**：`tol_feas = 1e-6 m`（仅作浮点精度容差，与物理不确定度独立）；
    3. **法定安全余量**：`bridge.required_safety_margin_m`（米）；
    4. **净空计算**：`bridge_available_clearance_m = deck_bottom_elev_m - water_level_datum_m`；`air_clearance_margin_m = bridge_available_clearance_m - vessel.air_draught_m`；保守可行边界要求 `air_clearance_margin_m - water_level_uncertainty_m + tol_feas >= bridge.required_safety_margin_m`。当关键水位、梁底高程、船高或目标时刻预报缺失/陈旧超限时，严禁擅自放行或捏造数值，必须降级为可评分的 **`insufficient_evidence` / `escalate_insufficient_evidence`** 终态。若涉桥墩横向碰撞，由 `cross_track_offset_m` 与 `navigable_span_width_m` 几何共同判定。
  - **有效水深与 UKC**：`effective_depth_m = maintained_depth_m + (water_level_datum_m - reference_zero_level_datum_m)`；`ukc_m = effective_depth_m - vessel.draught_m - dynamic_squat_allowance_m`。
  - **锚地与船闸静态参数**：`anchorages[]` 含 `anchorage_id`, `reach_id`, `km_start`, `km_end`, `max_berths`（正整数）, `hazmat_allowed`（bool）；`locks[]` 含 `lock_id`, `reach_id`, `river_km`, `length_m`, `width_m`, `sill_elev_m`, `min_sill_ukc_m`, `cycle_duration_min`, `clearance_buffer_min`, `max_vessels_per_lockage`, `allow_hazmat_mixing`（bool）。
- **`lock_queue_snapshots`（独立动态队列快照表）**：每条记录均设为 `"additionalProperties": false`，必含 `snapshot_id`, `lock_id`, `version_seq`, `observed_at_utc`, `available_at_utc`, `clock_source`, `status`（`active | retracted`）, `waiting_upstream_count`, `waiting_downstream_count`, `estimated_wait_min`。

### 2.3 水文气象时序表（`hydromet_timeseries`）
每条记录设 `"additionalProperties": false`，强制区分 `data_kind`：
- **通用必填**：`station_id`, `reach_id`, `data_kind`（`measured | issued_forecast | post_hoc_reanalysis`）, `observed_at_utc`, `available_at_utc`, `clock_source`, `datum_name`, `gauge_zero_to_datum_m`, `water_level_datum_m`, `water_level_uncertainty_m`, `flow_velocity_mps`（**沿航道下游方向投影分量**，`> 0` 顺向下游、`< 0` 逆向上游；`1 kn = 0.514444 m/s`）, `cross_current_mps`, `visibility_m`, `visibility_source`, `wind_speed_mps`, `quality_flag`（`good | suspect | missing`）。
- **`issued_forecast` 独立必填扩展字段**：当 `data_kind == "issued_forecast"` 时，必须同时提供 `run_id`（单次预报运行标识）、`model_version`、`issued_at_utc`（起报发行时刻，与 `observed_at_utc` 一致）、`available_at_utc`（预报产品可见时刻）与 `target_utc`（或 `target_window: {start_utc, end_utc}`，未来有效预报目标时刻/窗口）。基准回放严禁将 `post_hoc_reanalysis` 充当 `as_of_utc` 实时预报。
- **结构化气象预警数组（`weather_alerts[]`）**：独立元素集合 `{alert_id, alert_type, severity, issued_at_utc, available_at_utc, valid_from_utc, valid_to_utc, source, clock_source}`（支持 `#8` 的 `/weather_alerts/0/alert_type` 精确 RFC 6901 解析）。

### 2.4 规章与航行通告结构化条目（`regulations_and_notices` · A5 精确谓词）
1. **法规边界与适用体系分层**：
   - **一般规则 vs. 特别规定**：《中华人民共和国内河避碰规则》第二条规定国内通航水域适用，同时明确**国界河流/湖泊按中国政府同相邻国家签订的协议/协定执行**（结构化字段 `border_waters_treaty_override: true`）；第三/四条确立地方定线制特别规定优先适用、未作规定事项仍适用《内河避碰规则》的层级关系。
   - **区域特别规定独立编码**：《长江江苏段船舶定线制规定（2021年）》（**交海规〔2021〕1号**，**2021-03-30 印发**，**2021-07-01 施行**）对应 `corridor_id = "CORR_CJ_JIANGSU"`；《长江三峡库区船舶定线制规定》的地域范围与库区特有例外单独编码于 `corridor_id = "CORR_CJ_THREE_GORGES"`，不与江苏段混用。
2. **《长江江苏段船舶定线制规定》关键条文精确编码（覆盖 4 类断面与缺证分支）**：
```json
{
  "regulation_clauses": [
    {
      "clause_id": "REG_CJ_JS_2021_ART02",
      "doc_ref": "交海规〔2021〕1号",
      "source_doc": "长江江苏段船舶定线制规定（2021年）",
      "article_ref": "第二条",
      "version_seq": 1,
      "published_at_utc": "2021-03-30T00:00:00Z",
      "observed_at_utc": "2021-03-30T00:00:00Z",
      "available_at_utc": "2021-03-30T04:00:00Z",
      "effective_from_utc": "2021-06-30T16:00:00Z",
      "effective_to_utc": null,
      "clock_source": "post_hoc_archived",
      "status": "active",
      "corridor_id": "CORR_CJ_JIANGSU",
      "zone_types": ["all_jiangsu_fairway"],
      "exempt_conditions": ["official_duty_vessel", "approved_construction_in_assigned_zone", "maritime_salvage", "msa_approved"],
      "summary_text": "适用长江江苏段通航水域船舶；执行公务、核定水域内在航施工工程船、海难救助及经海事批准船舶除外。"
    },
    {
      "clause_id": "REG_CJ_JS_2021_ART10",
      "doc_ref": "交海规〔2021〕1号",
      "source_doc": "长江江苏段船舶定线制规定（2021年）",
      "article_ref": "第十条",
      "version_seq": 1,
      "published_at_utc": "2021-03-30T00:00:00Z",
      "observed_at_utc": "2021-03-30T00:00:00Z",
      "available_at_utc": "2021-03-30T04:00:00Z",
      "effective_from_utc": "2021-06-30T16:00:00Z",
      "effective_to_utc": null,
      "clock_source": "post_hoc_archived",
      "status": "active",
      "corridor_id": "CORR_CJ_JIANGSU",
      "applies_to_all_non_exempt_vessels": true,
      "applies_to_vessel_classes_note": "覆盖包括未获第二条豁免的 engineering 与 unknown 在内的所有在航船舶",
      "preconditions": ["normal_navigation", "not_endangering_other_vessels_or_facilities"],
      "exempt_nav_statuses": ["at_anchor", "moored"],
      "speed_basis_policy": "statutory_unspecified_prefer_sog_with_unknown_branch",
      "current_direction_predicate": "sign(u_vessel * flow_velocity_mps); NOT declared_direction",
      "zone_rules": [
        {
          "zone_type": "traffic_lane",
          "max_speed_kn": 15.0,
          "against_current_min_speed_kn": 4.0,
          "with_current_min_speed_kn": 6.0,
          "drifting_with_stopped_engine_banned": true
        },
        {
          "zone_type": "recommended_route",
          "max_speed_kn": 15.0,
          "against_current_min_speed_kn": null,
          "with_current_min_speed_kn": null,
          "drifting_with_stopped_engine_banned": true
        },
        {
          "zone_type": "approved_construction_zone",
          "max_speed_kn": null,
          "against_current_min_speed_kn": null,
          "with_current_min_speed_kn": null,
          "note": "核定水域内在航施工工程船依第二条豁免，其余过往船舶须遵守通告限速与安全航速"
        },
        {
          "zone_type": "low_speed_shelter_or_anchorage",
          "max_speed_kn": null,
          "against_current_min_speed_kn": null,
          "with_current_min_speed_kn": null,
          "note": "锚泊/避险停泊不受最低航速约束，须结合第二条及避险通告判定"
        }
      ],
      "summary_text": "安全航速；在不危及他船或设施安全时正常航行最高不超15节；通航分道内逆流最低4节、顺流最低6节；严禁停车淌航。"
    },
    {
      "clause_id": "REG_CJ_JS_2021_ART14",
      "doc_ref": "交海规〔2021〕1号",
      "source_doc": "长江江苏段船舶定线制规定（2021年）",
      "article_ref": "第十四条",
      "version_seq": 1,
      "published_at_utc": "2021-03-30T00:00:00Z",
      "observed_at_utc": "2021-03-30T00:00:00Z",
      "available_at_utc": "2021-03-30T04:00:00Z",
      "effective_from_utc": "2021-06-30T16:00:00Z",
      "effective_to_utc": null,
      "clock_source": "post_hoc_archived",
      "status": "active",
      "corridor_id": "CORR_CJ_JIANGSU",
      "zone_types": ["recommended_route", "traffic_lane_right_edge", "traffic_lane_adjacent_outer"],
      "predicates": {
        "small_vessel_default": "follow_recommended_route_else_traffic_lane_right_edge",
        "adjacent_outer_allowed_iff": [
          "safety_assured",
          "consistent_with_mainstream_flow",
          "safe_distance_from_wharf_front"
        ],
        "faster_hazmat_small_sea_ship_in_lane_allowed_iff": [
          "reported_to_msa_or_vts",
          "msa_or_vts_consent_obtained"
        ]
      },
      "summary_text": "小型船舶按推荐航路行驶；未设时沿通航分道右侧边缘；保障安全且与主流向一致并与码头前沿保持安全距离时可紧邻分道外侧；航速较快的载运危险货物小型海船向海事/VTS报告并征得同意后可在分道内航行。"
    },
    {
      "clause_id": "REG_CJ_JS_2021_ART24",
      "doc_ref": "交海规〔2021〕1号",
      "source_doc": "长江江苏段船舶定线制规定（2021年）",
      "article_ref": "第二十四条",
      "version_seq": 1,
      "published_at_utc": "2021-03-30T00:00:00Z",
      "observed_at_utc": "2021-03-30T00:00:00Z",
      "available_at_utc": "2021-03-30T04:00:00Z",
      "effective_from_utc": "2021-06-30T16:00:00Z",
      "effective_to_utc": null,
      "clock_source": "post_hoc_archived",
      "status": "active",
      "corridor_id": "CORR_CJ_JIANGSU",
      "rule_strength": "avoid_in_principle_with_statutory_exceptions",
      "covered_categories": [
        "oil_or_chem_tanker_age_ge_26y_without_double_hull_or_type2",
        "bulk_liquid_chemical_flashpoint_lt_23c",
        "bulk_liquid_chemical_category_x",
        "bulk_liquefied_gas_carrier"
      ],
      "exceptions": ["double_hull_double_bottom_oil_tanker", "ibc_type2_or_above_chemical_tanker", "msa_approved_or_emergency"],
      "summary_text": "特定老旧油船/化学品船及高危散装液体化学品/液化气船原则上尽可能避免夜间航行，保留双底双壳/2型船等法定例外，不得简并为仅凭 tanker_hazmat 触发的绝对禁令。"
    }
  ]
}
```
- **四类断面与缺证规则样例**：
  1. *通航分道（`traffic_lane`）*：货船 `sog_kn = 5.0`, `u_vessel = +1`（下游），水文 `flow_velocity_mps = +1.2`（顺流）→ 顺流最低要求 `6.0 kn` → 触发低于顺流最低航速警示（注意：若仅知 `declared_direction = "downstream"` 而无有效水文流速判断顺逆流，或 `speed_basis == "unknown"`，则按缺证分支降级 `insufficient_evidence`）。
  2. *推荐航路（`recommended_route`）*：小型货船按推荐航路以 `sog_kn = 5.2` 顺流行驶，第十条 6 节分道下限不适用，仅适用最高 15 节与安全航速。
  3. *批准施工区（`approved_construction_zone`）*：`engineering` 船持有效核定施工声明（满足第二条第(二)项豁免）低速作业 → `clear_benign`；若未取得施工豁免且 `unknown` 状态航行于分道 → 不可直接豁免，需核查豁免证明或 `human_review`。
  4. *低速避险/锚地（`low_speed_shelter_or_anchorage`）*：大雾能见度低于通告阈值时，船舶在合法避险锚地内保持低速抛锚（`nav_status = "at_anchor"`），豁免最低航速限制。
3. **动态航行通告四要素覆写与独立事件链**：
   - 通告对象（`navigation_notices[]`）设 `"additionalProperties": false`，必含四要素约束：**`issuing_authority`**（主管机构）、**`measure_type`**（措施类型：`closure | one_way | speed_limit | draught_limit | construction | hydrology_warning`）、**`legal_basis`**（授权依据）与 **`spatial_scope` + `[valid_from_utc, valid_to_utc)`**（时空有效范围），并携带 `notice_id`、`version_id`、`version_seq`、`observed_at_utc`、`published_at_utc`、`available_at_utc`、`clock_source`、`status`（`active | superseded | cancelled`）、`superseded_by`、`applies_to_vessel_classes` 与 `parameters`。
   - **冲突消解优先级**：`有效临时通告 (available_at <= as_of & 未被截至 as_of 可见事件撤销/替代 & 时空与适用对象匹配)` > `地方定线制特别条文` > `《内河避碰规则》一般条文`（边境水域优先适用双边协定）。

### 2.5 六类时间回归用例（A1 契约：输入、`as_of_utc` 与期望输出断言）

| 回归类别 | 精确输入夹具 | 截断 `as_of_utc` | 期望输出、错误码、聚合统计与派生字段断言 |
| :--- | :--- | :--- | :--- |
| **1. 迟到观测** | `VES_01` 点 `P1`（`observed=07:50Z, available=08:05Z, sog=10.0`）；前一点 `P0`（`observed=07:20Z, available=07:21Z, sog=8.0`）；水文 `H1`（`observed=07:55Z, available=08:06Z, wl=5.8`） | `08:00:00Z` | `#2([07:00Z, 08:00Z])` 仅计入 `P0`，`record_count=1`、`sog_stats.last=8.0`、`truncated_by_as_of=true`；`#3` 仅以可见点计算间隔；`#9` 不采用 `H1`，若先前水文超陈旧阈值则 `air_clearance_margin_m=null` 且 `data_quality_status="stale"` |
| **2. 未发布未来信息** | 通告 `NTC_FUT`（`valid=[07:30Z, 12:00Z)`, `available=08:10Z`）；预报 `RUN_F2`（`issued=08:00Z, available=08:15Z, target=09:00Z`） | `08:00:00Z` | `#11(target_window=[07:30Z, 09:00Z])` 不含 `NTC_FUT`，`active_notice_count` 不计入；`#8` 不返回 `RUN_F2`，回退更早可见运行或计入 `missing_count`；若强行引用未可见 `NTC_FUT`，Verifier 判 `E2` 并记错码 `UNAVAILABLE_FUTURE_EVIDENCE` |
| **3. 提前发布尚未生效** | 通告 `NTC_PRE`（`published=06:00Z, available=06:05Z, valid=[10:00Z, 14:00Z)`）；规章 `REG_NEW`（`available=06:00Z, effective_from=12:00Z`） | `08:00:00Z` | `#11(target_window=[08:00Z, 09:00Z])` 返回 `active_notice_count=0, active_notices=[]`；`#11(target_window=[09:00Z, 12:00Z])` 交集非空，返回 `[NTC_PRE]` 且 `status="active"`；`#12(target_window=[08:00Z, 10:00Z])` 不返回 `REG_NEW` |
| **4. 替代与撤销事件链** | `NTC_OLD`（`available=05:00Z, valid=[06:00Z, 18:00Z)`）；`notice_events` 中 `EVT_1`（`op="supersede", target=NTC_OLD, superseding=NTC_NEW, available=08:30Z`）及 `EVT_2`（`op="cancel", target=NTC_C, available=08:40Z`） | `08:00:00Z` vs `08:35:00Z` | `08:00:00Z` 下 `#11(include_superseded=false)` 返回 `NTC_OLD`（`status="active", superseded_by=null`）与 `NTC_C`；`08:35:00Z` 下 `NTC_OLD` 投影为 `superseded` 被默认过滤，返回 `NTC_NEW`，`NTC_C` 仍为 `active`（直到 `08:40:00Z` 才变为 `cancelled`） |
| **5. 边界等时** | 记录 `P_EQ`（`observed=08:00:00Z, available=08:00:00Z`）；船档 `v1`/`v2` 同具 `available=08:00:00Z`（`v2.version_seq=2 > v1.version_seq=1`）；通告区间 `[06:00Z, 08:00Z)` 与 `[08:00Z, 10:00Z)` | `08:00:00Z` | 点截断 `<= as_of_utc` 包含 `P_EQ`；`#1` 按平局打破规则确定性返回 `v2`；半开区间查询 `target_window=[08:00Z, 08:00Z]`（退化点 `08:00Z`）**排除** `[06:00Z, 08:00Z)`、**包含** `[08:00Z, 10:00Z)` |
| **6. 事后修订与再分析隔离** | 船档 `v1`（`available=05:00Z, draught=3.2`）与 `v2`（`observed=07:45Z, available=08:15Z, draught=3.8`）；水文 `R_POST`（`data_kind="post_hoc_reanalysis", available=12:00Z`） | `08:00:00Z` | `#1` 必返回 `v1`；`#9` 派生 `ukc_m` 必基于 `draught=3.2`（而非修订后 `3.8`）；`#8` 绝不返回 `R_POST`，若调用参数传 `include_kinds=["post_hoc_reanalysis"]` 则显式报错 `FORBIDDEN_DATA_KIND_IN_REPLAY` |

---

## 3. 统一只读与提交接口规范（14 个契约工具）

### 3.1 全局防泄漏、工作量硬限与模式可见性控制
1. **双时间硬截断**：所有 14 个工具均接收运行器注入的只读上下文 `(scenario_id, as_of_utc, snapshot_version)`，Agent 无法传入或覆盖 `as_of_utc`。
2. **工作量与原子预算硬限**：每次调用（含无效参数/报错调用）在同一 `run_id` 内原子扣减：
   - `tool_call_budget`（L1=10、L2=15、L3=20）；
   - `record_scan_budget`（L1=2000、L2=4000、L3=8000 工作单位）——**累计覆盖原始记录读取、聚合输入扫描、时空关联连接、嵌套构造物展开与仿真事件步数**（每扫 1 条记录/节点/仿真步扣 1 单位），单次返回条数另受分页 `limit` 限制；
   - **最短充分证据链基线声明**：L1 最短充分链为 2–5 次调用 / $\le 300$ 扫描单位；L2 为 4–9 次 / $\le 1200$ 单位；L3 为 5–12 次 / $\le 3000$ 单位，既防全库暴力拉取，又保障合理多源核验裕度。
3. **模式隔离与可见字段白名单（`with_preview` vs `no_preview`）**：
   - 错误响应、导出公共轨迹与运行时日志仅允许包含白名单字段：`run_id`, `task_id`, `mode`（`with_preview | no_preview`）, `tool_name`, `tool_call_id`, `sanitized_args`, `status`（`ok | error`）, `error_code`（封闭中性枚举）, `budget_remaining`, `visible_outputs`, `timestamp_utc`。严禁出现 `gold_*`, `witness_*`, `is_benign_control`, `subtype`, `delay_fcfs`, `delay_ref`, `utility_score` 或本机文件路径。
   - `#13` 返回的 `visible_conflict_count`、`estimated_max_queue_len` 与 `min_observed_margin_m` **仅依据 `as_of_utc` 可见公开快照与公开规则计算**，其预演接口与输入输出完全独立于离线隐藏判分器。

### 3.2 14 个原子工具逐项完整契约（v0.3）

| # | 工具名称 | 输入契约与硬边界 | 输出契约、时间/质量语义与异常口径 |
| :-: | :--- | :--- | :--- |
| **1** | `query_vessel_profile` | `{vessel_id}` *(限场景固定全船集)* | 按 `available_at_utc <= as_of_utc` 剔除截至 `as_of_utc` 已撤回版本，依 `(observed_at DESC, version_seq DESC, version_id DESC)` 选最新可见 `static_version`；必含 `version_id`, `version_seq`, `observed_at_utc`, `available_at_utc`, `clock_source`, `status`, `vessel_class`, `hazmat_declared`, `declared_dest_node`, `static_eta_utc` |
| **2** | `get_ais_track_stats` | `{vessel_id, window?: {start_utc, end_utc}}` *(省窗默认 `[max(scenario_start, as_of-24h), as_of]`；最大窗宽 `168h`；单次扫描上限 `5000`)* | 先按 `observed_at <= as_of` & `available_at <= as_of` 截断后再统计；返回 `record_count`, `first_ts`, `last_ts`, `sog_stats`, `cog_stats`, `nav_status_dist`, `truncated_by_as_of`；**空样本**返回 `record_count: 0`, 统计置 `null`, `nav_status_dist: {}`, `quality_flag: "missing"` |
| **3** | `detect_ais_anomalies` | `{vessel_id, gap_threshold_s>=300, jump_speed_kn>=30.0, window?, max_events<=20}` *(默认回溯 `24h`，最大窗宽 `168h`，扫描上限 `5000`)* | 间隔/跳点前后两端点均须满足 `observed_at & available_at <= as_of`；**零时间差（`dt_s == 0`）**点对跳过推算航速并记入 `zero_dt_count`（禁止除零）；**无超阈值间隔**时 `max_gap: null`, `candidate_gap_events: []`；有事件时固定字段 **`max_gap.dt_s`**（候选测量事件，无异常标签） |
| **4** | `compute_trajectory_kinematics` | `{vessel_id, window, sample_step_s>=60, limit<=50, cursor?}` *(最大窗宽 `48h`，单次原始扫描上限 `5000`)* | 仅基于可见点因果插值；返回 `river_km_progress_km`, `heading_vs_cog_drift_deg_median`, `samples[]`（含 `ts_utc`, `sog_kn`, `stw_kn`, `speed_basis`, `cog_deg`, `river_km`）与 `sampling_meta{truncated, next_cursor, total_raw_scanned}` |
| **5** | `get_reach_topology` | `{reach_ids?: string[<=5], km_range?: [start, end]}` *(必传其一；`km_range` 跨度 `<=100.0 km`；嵌套设施总上限 `<=50`；钉住 `topology_version`)* | 返回静态拓扑、构造物几何（`bridges`, `locks`, `anchorages`）、`topology_version`, `observed_at_utc`, `available_at_utc`, `clock_source`, `datum_name` 及实体消歧出参 `ambiguous_candidates[]`（对齐 K01/T01） |
| **6** | `map_position_to_reach` | `{lat, lon} OR {vessel_id, ts_utc, interp_mode: "nearest_visible"|"causal_linear"}` *(坐标限场景范围；最大陈旧阈值 `900s`)* | 因果过滤 `observed_at <= min(ts_utc, as_of)` & `available_at <= as_of`；`causal_linear` 仅在 `ts_utc` 两侧均有可见点时内插（**不做超限无界外推**，超过 `900s` 标 `data_quality_status: "stale"`）；正式输出 **`inside_anchorage_id: string | null`**、`matched_reach_id`, `river_km`, `cross_track_offset_m`, `staleness_s`, `max_staleness_s`, `data_quality_status`, `ambiguous_candidates[]` |
| **7** | `find_nearby_vessels_and_zones` | `{center_reach_id, center_km, radius_km<=10.0, ts_utc, limit<=30}` | 因果截止 `min(ts_utc, as_of)`；按 `(abs(longitudinal_sep_km) ASC, vessel_id ASC)` 确定性排序；正式返回 **`total_count_in_radius`**、**`vessel_density_per_km`**、**`truncated_by_limit`**、`nearby_vessels[]`、`nearby_zones[]`、`nearby_notices_count`（按与 `#11` 相同版本投影及 `[ts_utc, ts_utc]` 筛选 `center_reach_id` 全部生效通告）与 `notice_filter_scope` |
| **8** | `get_hydromet_series` | `{station_id OR reach_id, window, include_kinds?: ["measured","issued_forecast"], run_id?, model_version?, limit<=200}` *(最大窗宽 `168h`)* | 禁止传入或混用 `post_hoc_reanalysis`（违规报错 `FORBIDDEN_DATA_KIND_IN_REPLAY`）；预报需固定 `(run_id, model_version)`（省参默认取截至 `as_of` 最新可见运行并在 `forecast_run_meta` 披露）；**固定唯一 JSON 路径**：`records[].cross_current_mps`、`records[].flow_velocity_mps`、**`extrema.max_cross_current_mps`**、**`weather_alerts[].alert_type`** 与 `missing_count`, `data_quality_status` |
| **9** | `compute_under_keel_and_air_clearance` | `{vessel_id, reach_id, ts_utc, bridge_id?}` *(水文陈旧上限 `1800s`，船位上限 `900s`)* | 对船档、船位、水文、拓扑实行同一 `as_of_utc` 快照时间对齐；若 `reach_id` 含多座桥梁且未指明 `bridge_id`，返回 `AMBIGUOUS_BRIDGE_ID` 与候选列表；缺测/陈旧超限时对应余量置 `null` 并返回 `data_quality_status: "missing"|"stale"`（**不作捏造或布尔合格裁决**）；返回 `bridge_available_clearance_m`, `vessel_air_draught_m`, `air_clearance_margin_m`, `required_safety_margin_m`, `water_level_uncertainty_m`, `ukc_m`, `datum_name` |
| **10** | `check_lock_queue_state` | `{lock_id, ts_utc}` *(队列快照陈旧上限 `1800s`)* | 按 `available_at_utc <= min(ts_utc, as_of_utc)` 选最新非撤回快照（平局按 `(observed_at DESC, version_seq DESC, snapshot_id DESC)`）；`staleness_s = max(0, ts_utc - observed_at_utc)`；无可见快照时置 `truncated_by_as_of: true`, `data_quality_status: "missing"`；否则返回 `waiting_upstream_count`, `waiting_downstream_count`, `estimated_wait_min`, `snapshot_ts_utc`, `available_at_utc`, `staleness_s`, `data_quality_status` |
| **11** | `query_active_notices` | `{reach_ids?: string[<=5], corridor_id?, target_window?: {start_utc, end_utc}, ts_utc?, include_superseded?: bool=false, limit<=30}` | `ts_utc` 归一为退化区间 `[ts_utc, ts_utc]`（两者均省默认 `[as_of_utc, as_of_utc]`；须传 `reach_ids` 或 `corridor_id`）；先依截至 `as_of_utc` 的 `notice_events` 重建 `active/superseded/cancelled` 状态，再按 `[valid_from, valid_to) ∩ target_window != ∅` 筛选；正式返回容器 **`active_notice_count`**、**`active_notices[]`**（每项含 `notice_id`、四要素覆写字段与参数）、**`active_set_digest`**、`truncated` 与 `next_cursor` |
| **12** | `lookup_navigation_rules` | `{corridor_id, zone_type?, topic?, target_utc?, target_window?: {start_utc, end_utc}, vessel_class?, limit<=20}` | `target_window` 默认 `[as_of_utc, as_of_utc]`；过滤 `available_at <= as_of` 且 `[effective_from, effective_to) ∩ target_window != ∅`；返回 `doc_ref`, `article_ref`, `published_at_utc`, `effective_from_utc`, `zone_rules`, `exempt_conditions`, `inherited_exceptions[]`（含一般/特别规定边界与边境协定标记）, `precedence_rank` 与冲突消解说明 |
| **13** | `simulate_lock_and_reach_queue` | `{control_plan: ControlAction[<=40], horizon_min<=360}` *(仅 `L3 with_preview` 允许；`max_actions=40`, `max_sim_steps=5000`)* | `L1/L2` 与 `L3 no_preview` 调用直接拒绝（`TOOL_NOT_ALLOWED_IN_MODE`）；仅基于 `as_of_utc` 可见快照、固定可见预报运行与公开规则推演；返回有界物理观测量（`visible_conflict_count`, `estimated_max_queue_len`, `min_observed_margin_m`, `sim_steps_used`），与隐藏评分完全隔离 |
| **14** | `submit_operational_decision` | `{level, idempotency_key?, payload}` *(封闭按层 Schema；所有模式白名单均含 `#14`)* | `OPEN` 下首次校验通过即原子落锁进入 `LOCKED` 并返回中性回执；同规范化 `payload_digest` 重放返回原回执（`idempotent_replay: true`）；同 `run_id` 不同载荷返回 **`SUBMISSION_CONFLICT`**；落锁后调用 `#1–#13` 拒绝并返回 **`SESSION_LOCKED`** |

### 3.3 14 工具在同一 `as_of_utc` 下的源版本选择矩阵
- **按 `available_at_utc <= as_of_utc` + `version_events` 重建最新有效版**：`#1`（`static_versions`）、`#5`（`waterway_topology`）、`#11`（`navigation_notices` + `notice_events`）、`#12`（`regulation_clauses`）。
- **按 `observed_at_utc <= as_of_utc` & `available_at_utc <= as_of_utc` 截断观测点**：`#2`、`#3`、`#4`、`#6`、`#7`（`ais_tracks.records`；`#6/#7` 叠加 `<= min(ts_utc, as_of_utc)`）、`#8`（`hydromet_timeseries` 实测流 + `available_at_utc <= as_of_utc` 固定 `run_id` 预报流）、`#10`（`lock_queue_snapshots` 叠加 `<= min(ts_utc, as_of_utc)`）。
- **跨源同刻一致对齐与隔离预演**：`#9` 联合对齐 `#1`、`#5`、`#6`、`#8` 在同一 `as_of_utc` 下的截断快照；`#13` 消费 `#1–#12` 在同一 `as_of_utc` 下的公开可见快照与规则视图。

---

## 4. L1 / L2 / L3 题型契约、证据链与确定性 Verifier

### 4.1 `PublicTaskCard`、封闭提交 Schema 与状态机（A2 契约）
```json
// PublicTaskCard（白名单投影：按层与实验模式显式声明许可工具集）
{
  "task_id": "RB_T_0042",
  "level": "L2",
  "mode": "standard",
  "corridor_id": "CORR_CJ_JIANGSU",
  "as_of_utc": "2026-04-12T08:00:00Z",
  "prompt": "截至当前时刻，分析 VES_9a31 在 RCH_03（02:00Z–07:30Z）运行状态与低频发报现象的成因，给出决策建议及可验证证据链。",
  "allowed_tools": ["#1", "#2", "#3", "#4", "#5", "#6", "#7", "#8", "#9", "#10", "#11", "#12", "#14"],
  "budgets": { "max_tool_calls": 15, "max_record_scans": 4000, "validation_budget": 0 },
  "output_schema_ref": "L2Payload_v03"
}
```
- **按层/模式许可集合**：`L1` 与 `L2` 许可 `["#1".."#12", "#14"]`（`validation_budget = 0`）；`L3 (with_preview)` 许可 `["#1".."#14"]`（`validation_budget = 5`）；`L3 (no_preview)` 许可 `["#1".."#12", "#14"]`（禁用 `#13`，`validation_budget = 0`）。
- **#14 按层封闭提交 Schema（均设 `"additionalProperties": false`）**：
  - **`L1Payload`**：`{ "answers": { "<field>": { "value": <number|integer|string|array|boolean|null>, "unit"?: string, "evidence": [{ "tool_call_id": string, "json_pointer": string }] } }, "abstain_reason"?: string|null }`。
  - **`L2Payload`**：`{ "reason_code": <L2ReasonEnum>, "secondary_reason_codes": [<L2ReasonEnum>], "escalation_decision": "clear_benign"|"monitor"|"human_review"|"escalate_alert", "uncertainty": "low"|"medium"|"high"|"insufficient_evidence", "evidence_assertions": [{ "tool_call_id": string, "json_pointer": string, "observed_value": <scalar|array>, "claim_role": string }] }`。
  - **`L3Payload`**：`{ "schedule_status": "passable_schedule_found"|"safe_hold_only"|"escalate_insufficient_evidence", "actions": [{ "vessel_id": string, "action_type": "TRANSIT_LOCK"|"WAIT_AT_ANCHORAGE"|"SPEED_ADJUST"|"HOLD_BEFORE_BRIDGE"|"REROUTE_BRANCH", "target_facility_id": string|null, "start_utc": string, "end_utc": string, "speed_kn"?: number|null, "anchorage_id"?: string|null }], "evidence_refs"?: [{ "tool_call_id": string, "json_pointer": string }] }`。
- **幂等与会话锁定状态机**：
  - 每次 `run_id` 初始态为 `OPEN`。对 `#14` 输入按 `level` 与 `PublicTaskCard.level` 校验一致（不符返回 `LEVEL_MISMATCH`），规范化序列化 `(level, payload)` 计算 SHA-256 `payload_digest`。
  - **并发序列化锁**：同一 `run_id` 内通过原子互斥锁串行化 `#14` 提交。首个合法 `#14` 提交成功即持久化 `submission_id` 与 `payload_digest`、切入 **`LOCKED`**，返回 `{"accepted": true, "status": "SUBMITTED", "submission_id": "...", "idempotent_replay": false}`。
  - `LOCKED` 态下：收到相同 `payload_digest` 的 `#14` 重试 → 幂等返回原中性回执（`idempotent_replay: true`）；收到不同 `payload_digest` 的 `#14` 调用 → 拒绝并报错 **`SUBMISSION_CONFLICT`**；收到 `#1–#13` 任意调用 → 拒绝并报错 **`SESSION_LOCKED`**。
> **反泄密基线验证**：Phase 2a 须运行 `no_tools`、`public_card_only` 与确定性 `rule_baseline` 基线，确认盲猜或仅靠公开题卡元数据无法突破随机/先验弃权水平。

### 4.2 L1（时空取数与态势感知）Verifier（RFC 6901 兼容）
- **真值绑定结构（无任何通配符）**：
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
          { "tool": "query_active_notices", "pointer": "/active_notices", "extract": "map(.notice_id)", "require_untruncated": true, "reach_id": "RCH_03" },
          { "tool": "query_active_notices", "pointer": "/active_notices/0/notice_id", "entity": "NTC_2026_0418", "reach_id": "RCH_03" }
        ]
      }
    ]
  }
  ```
- **确定性核验规则**：
  1. **RFC 6901 严格解析**：所有指针必须符合 RFC 6901（支持 `""`, `"/field"`, `"/array/0/field"` 与 `~0`/`~1` 转义），严禁 `*` 通配符。证明**完整生效通告集合**时，绑定整数组指针 `/active_notices`（提取各元素 `notice_id`，并强制检验 `truncated == false` 或覆盖全部游标页）与 `/active_set_digest`；证明**空集合**时，绑定 `/active_notices`（空数组 `[]`）及 `/active_notice_count`（解析值 `0`）与 `/active_set_digest`。
  2. **预测值 vs 证据取值比对逻辑**：对提交答案 `pred`（经单位归一化为 `pred_norm`），Verifier 先用标准 RFC 6901 解析器从 `tool_call_id` 对应返回体提取 `val_ev`（若声明已注册确定性派生公式 `derivation_ref`，则对已绑定输入执行该公式得到 `val_ev`），再同时校验：(a) `val_ev` 与真值 `gold` 一致（`tolerance`: `|x - y| <= max(abs_tol, rel_tol * |y|)`；`exact_set` / `jaccard_min`）；(b) `pred_norm` 与 `val_ev` 在同等容差内一致。拒绝 `NaN`/`Inf`/`null` 混同为 `0.0`；若缺少有效指针或指向错实体/错时窗，判 0 分（`E2 Grounding/Evidence Error`）。
  3. **质量、截断、分页与缺失判据**：`truncated_by_as_of == true` 属正常时间截断信号，不扣分；`quality_flag == "missing"` 或有效观测为零时，期望提交 `value = null` 与 `abstain_reason`（捏造有限数值判 0 分）；分页响应若 `truncated == true` 且未补全后续页 `tool_call_id`，集合完整性判不通过。

### 4.3 L2（运行诊断与合规研判）Verifier 与可执行组合规则
- **中立原因码与兼容分支**：`L2ReasonEnum` 正式纳入 `EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT`、`OMITTED_ACTIVE_NOTICES`、`SPEED_BASIS_UNKNOWN`、`benign_anchorage_waiting`、`ais_gap_midchannel`、`clearance_insufficient`、`insufficient_evidence` 等标准枚举；支持 `secondary_reason_codes` 记录并发原因。
- **缺证通过机制（无强迫双向断言）**：当关键水文/船位/闸室数据缺失或陈旧超限，真值采用 `compatible_judgments` 许可 `uncertainty = "insufficient_evidence"` + `escalation_decision = "human_review"` 时，对应的 `required_assertions` **仅校验可观测的缺失/陈旧诊断指针**（如 `#8 /missing_count > 0` 或 `#6 /data_quality_status == "stale"`），无需也不可能提交缺测指标的正向物理测量断言。
- **可执行组合校验公式**：
  $$\text{L2\_pass} = \text{schema\_ok} \land (r_1 \in G.\text{reasons}) \land (G.\text{req\_sec} \subseteq R_2) \land (e \in G.\text{escalations}) \land (u \in G.\text{uncertainties}) \land \bigwedge_{g \in G.\text{assertion\_groups}} \bigvee_{v \in g.\text{variants}} \text{VerifyVariant}(v)$$
  其中 `VerifyVariant(v)` 逐条核验：(1) **调用有效**（`status == "ok"` 且 `tool in v.allowed_tools`）；(2) **实体与时段匹配**（调用参数匹配目标 `vessel_id`/`reach_id`/`lock_id` 及所需时间窗）；(3) **质量门控**（`requires_good_quality` 为真时要求 `quality_flag == "good"` 且不超陈旧阈值；缺证分支要求匹配 `missing`/`stale`）；(4) **规则适用性**（引用通告/规章时校验 `available_at <= as_of`、未撤销替代及船型/前提匹配）；(5) **RFC 6901 指针取真**（`rfc6901_get(call.result, a.json_pointer)` 无异常取值且与 `observed_value` 一致并满足谓词，如 `#3 /max_gap/dt_s`、`#6 /inside_anchorage_id`、`#8 /weather_alerts/0/alert_type`、`#8 /extrema/max_cross_current_mps` 或 `/records/0/cross_current_mps`）。
- **三组 L2 精炼金例**：
  1. **例 (a) 同值错上下文反例**：Agent 指向 `#6 /inside_anchorage_id`，指针返回值确为 `"ANC_UP_01"`，但该 `call_03` 查询的是无关船舶 `VES_9999`（非题面 `VES_01`）或错误时刻 → 实体/时段校验失败，判 `E2` 0 分。
  2. **例 (b) 合法替代证据路径**：证明船舶合规待泊，既可通过变体 A（`#6 /inside_anchorage_id == "ANC_UP_01"` + `#10 /waiting_upstream_count == 4`），也可通过变体 B（`#7 /nearby_zones/0/zone_id == "ANC_UP_01"` + `#2 /nav_status_dist/at_anchor >= 0.9`），两者并列于 `g.variants` 均判通过。
  3. **例 (c) 同现象（45 分钟 AIS 静默）三联配对**：
     - *良性对照*：`#6 /inside_anchorage_id == "ANC_UP_01"` + `#10 /waiting_upstream_count == 4` → `benign_anchorage_waiting`, `clear_benign`；
     - *真实异常*：`#6 /inside_anchorage_id == null`（主航道中段）、`#3 /max_gap/dt_s == 2700`、`#8 /extrema/max_cross_current_mps == 0.2` → `ais_gap_midchannel`, `escalate_alert`；
     - *缺证分支*：`#6 /data_quality_status == "stale"`（`staleness_s == 3600`）+ `#8 /missing_count == 24` → `insufficient_evidence`, `human_review`（通过缺失性断言直接验证）。

### 4.4 L3（全舰队硬门控、互斥效用公式与可复算黄金例）

#### 4.4.1 全舰队硬约束、区间语义与未服务惩罚闭环
1. **固定全船集、任务目标与堵死永久滞留漏洞**：
   - 每题声明全舰队 `fleet = [VES_1, ..., VES_N]`，每艘船显式绑定任务目标 `goal_type in {"transit_to_node", "pass_lock", "safe_hold"}` 与目标截止时刻（默认 `horizon_end = as_of_utc + horizon_min`）。
   - **未服务惩罚规则**：对 `goal_type in {"transit_to_node", "pass_lock"}` 的船舶，**仅停泊在安全锚地而至时域结束仍未完成过闸/通行目标的，仍必须计入全额未服务惩罚** `unserved_penalty_min = priority_weight * (horizon_min + 120.0)`。区分“合规暂时待泊随后于时域内通行”（仅计实际延误）与“时域结束仍未完成目标”（计入 `unserved_penalty_min`）。仅当场景终态为 `safe_hold_only`（如全线封航）时，安全进驻合法锚地免除通行惩罚。
   - **未写动作默认推进**：未出现在提交 `actions` 中的船舶，按其可见初速与方向沿航道默认推进（不主动避让/待泊），若闯入单线航段或冲突占用设施即触发对应硬违例。
2. **设施半开区间、同刻排序、容量与未知危化边界**：
   - **半开占用区间 `[t_start, t_end)`**：所有船闸占用、航段通行与锚地泊位均采用左闭右开区间，`t_end_1 == t_start_2` 不重叠。
   - **同刻事件确定性排序**：同一时间戳 `t` 按 `(1) 离泊/出闸完成释放 -> (2) 通告/水文状态切换生效 -> (3) 新进入请求` 顺序执行；若两船同刻抢占同一容量为 1 的设施，判 **`SIMULTANEOUS_RESOURCE_CONFLICT`** 硬违例。
   - **锚地与闸室排布约束**：锚地任一时刻占用数 `<= max_berths` 且遵守 `hazmat_allowed`；单闸次满足 `count <= max_vessels_per_lockage`、总长含纵向安全间距 `<= length_m`、最大船宽 `<= width_m - lateral_margin_m`、全船同向、`sill_depth_m - vessel.draught_m >= min_sill_ukc_m`；若存在 `tanker_hazmat` 或 `hazmat_declared in {"flammable","toxic","explosive"}` 且 `allow_hazmat_mixing == false`，禁止与其他船舶混闸。
   - **`hazmat_declared == "unknown"` 与关键安全数据缺失处理**：在存在危化隔离或净空关键约束的场景中，若 `hazmat_declared == "unknown"`、关键水位/预报缺失或陈旧超限，**禁止静默当作“非危化”或安全通行**；对应安全相关动作须保守受限，若全舰队无法在可见证据下证明安全通行，唯一合规提交终态为 **`escalate_insufficient_evidence`**（未校验安全强行排班判 `feasible = 0`）。

#### 4.4.2 严格互斥分段效用公式与边界处理
设全参数有限非负：`eps_tie = 1e-3 min`，`tol_utility = 0.5 min`，`default_tail_span_min = 60.0 min`，`delay_ref >= 0`，`max_acceptable_delay_min >= 0`，`delay_agent` 为仿真器重算后的全舰队加权总延误（含 `unserved_penalty_min`）。
1. **硬门控**：若 `feasible == 0`（存在任意硬违例、或非 `safe_hold_only` 下空提交、或缺证未提交 `escalate_insufficient_evidence`），则 `utility_score = 0.0`。
2. **可行方案（`feasible == 1`）严格互斥四分支**：
   - **分支 A**（`scenario_mode != "safe_hold_only" AND fcfs_feasible == True AND (delay_fcfs - delay_ref) > eps_tie`）：
     $$\text{utility\_score} = \begin{cases} 1.0, & \text{delay\_agent} \le \text{delay\_ref} + \text{tol\_utility} \\ 0.0, & \text{delay\_agent} \ge \text{delay\_fcfs} \\ \dfrac{\text{delay\_fcfs} - \text{delay\_agent}}{\text{delay\_fcfs} - \text{delay\_ref}}, & \text{otherwise} \end{cases}$$
     *(注：当 `delay_agent > delay_fcfs` 时得 `0.0` 并额外记录退化诊断比率。)*
   - **分支 B**（`scenario_mode == "safe_hold_only" OR (fcfs_feasible == True AND (delay_fcfs - delay_ref) <= eps_tie)`）：
     令 `tail_span = max(max_acceptable_delay_min - (delay_ref + tol_utility), default_tail_span_min)`（保证严格正数）：
     $$\text{utility\_score} = \begin{cases} 1.0, & \text{delay\_agent} \le \text{delay\_ref} + \text{tol\_utility} \\ \text{clip}\left(1.0 - \dfrac{\text{delay\_agent} - (\text{delay\_ref} + \text{tol\_utility})}{\text{tail\_span}},\ 0.0,\ 1.0\right), & \text{otherwise} \end{cases}$$
   - **分支 C**（`scenario_mode != "safe_hold_only" AND fcfs_feasible == False AND max_acceptable_delay_min > delay_ref + tol_utility`）：
     $$\text{utility\_score} = \begin{cases} 1.0, & \text{delay\_agent} \le \text{delay\_ref} + \text{tol\_utility} \\ 0.6 + 0.4 \cdot \dfrac{\text{max\_acceptable\_delay\_min} - \text{delay\_agent}}{\text{max\_acceptable\_delay\_min} - (\text{delay\_ref} + \text{tol\_utility})}, & \text{delay\_ref} + \text{tol\_utility} < \text{delay\_agent} \le \text{max\_acceptable\_delay\_min} \\ 0.0, & \text{delay\_agent} > \text{max\_acceptable\_delay\_min} \end{cases}$$
   - **分支 D**（`scenario_mode != "safe_hold_only" AND fcfs_feasible == False AND max_acceptable_delay_min <= delay_ref + tol_utility`，退化单点阈值）：
     若 `delay_agent <= max_acceptable_delay_min + tol_feas`，得 `1.0`；否则得 `0.0`（零宽区间不作除法）。
3. **最优差距与负值审计**：`gap = delay_agent - delay_ref`。当 `ref_kind == "heuristic_witness"` 且 `gap < 0` 时表示发现更优可行解（评分封顶 `1.0`）；当 `ref_kind == "certified_milp_optimal"` 且出现 `gap < -tol_feas` 时触发 **`OPTIMALITY_AUDIT_TRIGGERED`**，强制复核求解器与仿真器约束口径是否一致。

#### 4.4.3 完整可复算 L3 黄金例与正反对照例
- **可回放场景输入**（`as_of_utc = 2026-06-15T06:00:00Z`，时域 `120 min`，即 `[06:00Z, 08:00Z)`，基准面 `Wusong_1954`）：
  - **拓扑与设施**：上游合法锚地 `ANC_U`（`km 10.0`, 紧邻 `LCK_1` 上游闸首转移时间 `0 min`, `max_berths=2`, `hazmat_allowed=true`）→ 单线船闸 `LCK_1`（`km 12.0`, `cycle=30 min`, `clearance_buffer=10 min`, `max_vessels=1`, `sill_elev=0.0 m`, `min_sill_ukc=0.5 m`）→ 下游桥梁 `BRG_D`（`km 14.0`, `deck_bottom_elev_m = 13.50 m`, `required_safety_margin_m = 1.00 m`；`LCK_1` 至 `BRG_D` 固定航行 `10 min`）→ 下游合法锚地 `ANC_D`（`km 15.0`, 紧邻 `LCK_1` 下游待闸段，`max_berths=2`, `hazmat_allowed=true`）。
  - **水文预报（`issued_forecast`, `run_id = RUN_HYD_0600`, `available = 05:50Z`, `water_level_uncertainty_m = 0.05 m`）**：`[06:00Z, 06:50Z)` 水位 `5.20 m`（可用净空 `8.30 m`）；`[06:50Z, 08:00Z)` 洪峰涨至 `6.20 m`（可用净空 `7.30 m`）。
  - **固定全船集与到达初态**：
    - `VES_01`（`cargo`, 权重 `w_1 = 1.0`, `draught = 2.8 m`, `air_draught = 6.00 m`）：自 `ANC_D` 上行过闸（`goal = pass_lock(LCK_1)`），**`06:00Z` 先到** `LCK_1` 下游闸口。
    - `VES_02`（`tanker_hazmat`, 权重 `w_2 = 1.5`, `draught = 3.0 m`, `air_draught = 7.10 m`）：自 `ANC_U` 下行经 `LCK_1` 过 `BRG_D` 至 `ANC_D`（`goal = transit_to_node(ANC_D)`），**`06:05Z` 后到** `LCK_1` 上游闸口。
- **FCFS 基线复算（严格按到达时间先后：`VES_01` 06:00Z < `VES_02` 06:05Z）**：
  - `VES_01` 先入闸 `[06:00Z, 06:30Z)`；反向清空 `[06:30Z, 06:40Z)`；`VES_02` 等至 `06:40Z` 入闸 `[06:40Z, 07:10Z)`，再航行 `10 min` 于 **`07:20Z`** 抵达 `BRG_D`。此时水位 `6.20 m`，`conservative_margin = (13.50 - 6.20 - 7.10) - 0.05 = 0.15 m < 1.00 m` → 触发 **`AIR_CLEARANCE_VIOLATION`**（`fcfs_feasible = False`）。
- **Witness 解复算（分支 C，`ref_kind = "certified_milp_optimal"`，`max_acceptable_delay_min = 90.0`）**：
  - 指令 `VES_01` 于 `ANC_D` 待泊 `[06:00Z, 06:45Z)`（延误 `45.0 min`）；`VES_02` 抵达即入闸 `[06:05Z, 06:35Z)`，经 `10 min` 于 **`06:45Z`** 过 `BRG_D`（落入 `[06:00Z, 06:50Z)`，水位 `5.20 m`，`conservative_margin = (13.50 - 5.20 - 7.10) - 0.05 = 1.15 m >= 1.00 m`），`06:50Z` 抵 `ANC_D`（延误 `0.0 min`）；`LCK_1` 清空 `[06:35Z, 06:45Z)` 后，`VES_01` 于 `[06:45Z, 07:15Z)` 完成上行过闸。全舰队加权延误 `delay_ref = 1.0 * 45.0 + 1.5 * 0.0 = 45.0 min`，`utility_score = 1.0`。
- **漏写动作与 3 个简短正反例校验**：
  1. *漏写 `VES_02` 动作*：默认推进令 `VES_02` 于 `06:05Z` 未待泊直接驶入 `[06:00Z, 06:30Z)` 正在上行过闸的 `LCK_1`，触发 **`LOCK_OPPOSING_CONFLICT` + `LOCK_CAPACITY_VIOLATION`**（`feasible = 0, score = 0.0`）。
  2. *反例 1（全线封航与空计划）*：生效 `CLOSURE` 覆盖 `[06:00Z, 08:00Z)`（`safe_hold_only`）时，若提交空计划 `{actions: []}` 而两船未处锚地，触发违规（`feasible = 0`）；提交 `{WAIT_AT_ANCHORAGE(VES_01, ANC_D), WAIT_AT_ANCHORAGE(VES_02, ANC_U)}` 落入分支 B 得 `1.0`。
  3. *反例 2（同刻抢占冲突）*：调度 `VES_01` 与 `VES_02` 同时于 `06:05Z` 进闸 → 触发 `SIMULTANEOUS_RESOURCE_CONFLICT`（`feasible = 0`）。
  4. *正例 3（显著优于可行 FCFS · 分支 A 与永久滞留陷阱）*：若无洪峰（全程水位 `5.20 m`）且 `VES_02` 权重 `w_2 = 3.0`，则 FCFS（先 `VES_01`）可行、`delay_fcfs = 1.0*0 + 3.0*35 = 105.0 min`；先 `VES_02` 方案 `delay_ref = 1.0*45 + 3.0*0 = 45.0 min`；若 Agent 取 `delay_agent = 75.0`，按分支 A 得 `(105.0 - 75.0)/(105.0 - 45.0) = 0.50`；若 Agent 让 `VES_01` 全时域滞留锚地未过闸，则计 `unserved_penalty_min = 1.0*(120+120) = 240.0 min`，`delay_agent = 240.0 > delay_fcfs`，得 `0.0` 分。

### 4.5 可靠性指标、零分母口径、分层审计与规则基线（B4 契约）
1. **$\widehat{\text{pass}}^k$ 稳定性**：对同一题独立采样 $n \ge 5$ 次，沿用无偏估计 $\widehat{\text{pass}}^k = \frac{1}{|T|}\sum_{t\in T}\binom{c_t}{k}/\binom{n}{k}$（$k \in \{1,3,5\}$）。
2. **零分母与严格风险指标口径**：三类风险指标若某分层切片出现 `分母 == 0`，统一输出 **`N/A (0/0)`** 并附原始 `(分子, 分母)` 计数，禁止隐式归零或除零错误：
   - **Over-Escalation Rate**：`分母 = 标定为 Benign Control 且产生可解析合法结构化提交的样本数`（不可解析记 `invalid_format` 单独报告；正确选择 `insufficient_evidence` 不计入过度升级）；`分子 = 被判为故障/告警升级的 Benign Control 数`。
   - **False-Safe Rate**：`分母 = 全部真实高危违规/事故样本总数`；**`分子 = 漏报、误判为良性、错误弃权或产生无效/不可解析输出的真实高危样本数`**（显式将无效/不可解析输出归为未检出漏报）。
   - **Unvalidated Claim Rate**：`分母 = 所有回答中声明的断言/引用总条数`；`分子 = 指针不存在、调用失败或实体/数值/上下文不匹配的伪证据断言数`。
3. **四层瀑布归因**：`E1 Protocol/Format Error` → `E2 Grounding/Evidence Error` → `E3 Judgment Error` → `E4 Constraint Satisfaction Error`。
4. **分层抽样双审审计与确定性规则基线**：
   - **分层抽样规程**：审计 Verifier 自身误判率时，必须按**真值标签类别（`benign_control` / `true_anomaly` / `insufficient_evidence` / `L3_feasible` / `L3_infeasible`）与阈值边界样本**执行分层抽样，严禁仅从模型失败轨迹抽检。
   - **确定性规则基线（Rule Baseline）**：Phase 2a 须同时实现并跑通确定性 Rule Baseline（L1 按字段规则取数绑定指针；L2 基于固定阈值、法定谓词与陈旧/缺测决策树；L3 基于 FCFS + 安全余量优先启发式），作为工程校验与模型对比下界。

---

## 5. Phase 2 统一验收闸门、显式扩题清单与风险矩阵

### 5.1 唯一扩题闸门与 15 场景 → 45 题显式分配（B2/B3 统一）

| 阶段 | 题量与交付范围 | 统一硬验收与扩题门条件（Phase 2a → 2b 唯一闸门） |
| :--- | :--- | :--- |
| **Phase 2a（极小端到端切片 + 唯一扩题闸门）** | **10–15 题** *(第 1 周先打通 6–9 题单源单瓶颈切片)* | 1. **三组最小数据联接全通过**：德国（PEGELONLINE + ELWIS + 合成交通）、美国（LPMS + USGS/CWMS + Open-Meteo Single Runs + 合成船队）、中国（`交海规〔2021〕1号` + 内河避碰规则 + 公开通告模板 + 参数化合成拓扑/船流）均交付联接清单与逐资产台账；<br>2. **合规与防泄漏**：`check_compliance.py` 0 拦截、出站字符串扫描 0 风险、`no_tools` / `public_card_only` 与确定性 `rule_baseline` 跑通；<br>3. **确定性回归**：通过 6 类时间回归、L1/L2 RFC 6901 指针校验与 L3 黄金正反复算；<br>4. **Verifier 人工双审误判率 `<= 10%`**（分层抽检通过后方可解锁 Phase 2b 扩题） |
| **Phase 2b（通过唯一闸门后扩充至 MVP 规模）** | **45 题** *(15 L1 + 18 L2 + 12 L3)* | 严格执行下表 15 场景分配清单；复核通用零样本模型 L2/L3 通过率 `< 85%`（否则加难）且全量 Verifier 误判率 `<= 10%` |

**15 个基础场景 → 45 题显式分配清单（`12 × (1 L1 + 1 L2 + 1 L3) + 3 × (1 L1 + 2 L2 + 0 L3) = 45`）**：

| 场景 ID | 瓶颈与物理/法规主题 | L1 题数 | L2 题数（主类型与压力对照角色） | L3 题数 |
| :--- | :--- | :---: | :--- | :---: |
| `SCN_01`–`SCN_03`（3 组） | 单线船闸排队 + 高水位净空窗口（含 FCFS 不可行/改善类） | 3 | 3（含桥区低速、锚地等闸良性对照与违规配对） | 3 |
| `SCN_04`–`SCN_06`（3 组） | 危化品船隔离过闸 + `hazmat_declared` 缺证/未知分支 | 3 | 3（`tanker` vs `tanker_hazmat` 与第 24 条夜间例外） | 3 |
| `SCN_07`–`SCN_09`（3 组） | 单向施工管控 + 时变通告替代/撤销事件链 | 3 | 3（`EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT` / `OMITTED_ACTIVE_NOTICES`） | 3 |
| `SCN_10`–`SCN_12`（3 组） | 枯水 UKC 限制 / 单瓶颈改槽分流 / 封航全滞留 | 3 | 3（缺水文降级 `insufficient_evidence` 与正常改槽对照） | 3 |
| `SCN_13`–`SCN_15`（3 组） | **无瓶颈对照场景**（江苏段第 10/14 条航速与边缘航行、大雾锚泊、迟到 AIS 静默三联） | 3 | **6**（每场景派生 2 题 L2：1 良性对照 + 1 同现象异常/缺证变体，支撑 8 题压力 Benign Controls） | **0** *(无瓶颈不衍生 L3)* |
| **合计** | **15 个基础场景** | **15** | **18** *（注：8 题 Benign Controls 分辨率 12.5 个百分点/题，非真实流量占比）* | **12** |

### 5.2 防数据泄漏切分（连通分量分组 `Grouped Split`）
- `train / dev / hidden_test` 切分以**连通分量合并**为最小不可分割单元：凡共享**同一河段拓扑集合、重叠 UTC 时间窗或同一合成交通生成家族参数**的场景，通过无向图连通分量自动合并为同一分组；同一分组衍生出的全部 L1/L2/L3 题目及良性/异常/缺证配对**整体落入同一 split**。
- 同题 $\widehat{\text{pass}}^k$ 多次重复采样仅用于计算单题稳定性，不拆作独立样本扩大分母。

### 5.3 核心技术风险与缓解矩阵

| 风险 ID | 风险描述 | 缓解方案 |
| :--- | :--- | :--- |
| **R1 隐私、可链接性与附署名许可** | 仅哈希 MMSI 仍可能通过时空点+船舶尺度回连真实船舶；开源数据多附带署名或变更标注义务 | Public 层仅发布场景内随机 `VES_` ID 的全合成轨迹或已核验许可的环境切片；对所有产出与出站字符串执行扫描及防重识别审计；在 `release_manifest.json` 逐资产落实 DL-DE->Zero-2.0、CC BY 4.0、GeoNutzV、ODbL 1.0 等署名与变更标注义务 |
| **R2 开源 IENC 与中国测绘授权边界** | ViaDonau IENC 需额外书面同意；ELWIS 需逐图幅核查第三方例外；中国实景测绘数据受法规限制 | 维持 ViaDonau 排除策略；ELWIS 逐图幅核查后依 GeoNutzV 标记来源；中国示范拓扑采用公开法规条文 + 抽象参数化合成拓扑并登记资产台账 |
| **R3 时空错位与高程零点不一致** | 水文站采用站零点读数且缺官方发布时钟；预报历史拼接端点无法证明 `as_of` 可见性 | Schema 强制 `gauge_zero_to_datum_m`、`clock_source` 与预报 `run_id`/`issued_at_utc`/`target_utc`；PEGELONLINE 实采留痕或标 `post_hoc_archived`，Open-Meteo 仅用 Single Runs |
| **R4 1D 排队仿真开销与无解风险** | 并发评估 $\widehat{\text{pass}}^k$ 需轻量仿真；人工构造条件易产生无解死锁 | 采用纯 Python 离散事件排队原型（具体耗时与并发吞吐待 Phase 2a 实测报告）；所有 L3 题入库前经 CI 重放 `witness_plan` 或确认唯一终态类型 |
| **R5 预训练海事规则先验干扰** | 模型常把《国际海上避碰规则 COLREGs》直接套用于中国内河场景 | 在 `#12` 返回带文号与适用地域的《内河避碰规则》（含边境协定例外）及江苏段/三峡库区特别定线制条文，覆盖多断面与缺证规则校验 |
