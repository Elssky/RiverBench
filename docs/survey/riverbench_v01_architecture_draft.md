# RiverBench v0.1 架构设计草案：面向内河受限航道运行研判与管控的可验证 Agent 基准

> **文档状态**：Phase 1 架构修订草案（v0.3 · 待独立复审验收；所有动态运行指标与阈值待 Phase 2a/2b 工程实现与实测核验）<br>
> **对齐范围**：`RiverBench` 仓库 Phase 0 合规规范（`AGENTS.md`、`docs/DATA_COMPLIANCE.md`、`docs/RESEARCH_CONTRACT.md`）及 `RIVER-Agent` 中立映射（[river_agent_scenarios_mapping.md](river_agent_scenarios_mapping.md)）<br>
> **实证声明**：当前阶段尚无可运行 Verifier 与完成标注的实测样本集，所有预设预算与门限参数将在 Phase 2a 小切片验收中实测校准（满足研究契约第 6 条止损规则）。

---

## 1. 总体架构与隔离边界

### 1.1 核心设计支柱
1. **双时间截断与历史可重放（A1 契约）**：运行器在启动每次评测时固定 `(scenario_id, as_of_utc, snapshot_version)`。工具参数仅允许选择**目标查询时刻/窗口**，不得覆盖决策截断时钟 `as_of_utc`。服务端先按 **`available_at_utc <= as_of_utc`**（观测数据另叠加因果界限 `observed_at_utc <= as_of_utc`；预报运行依四时钟分离；规章依签发/来源公开/可见/施行四时钟分离）投影预先物化的可见快照 `S(scenario_id, as_of_utc, snapshot_version)`，再执行聚合、关联或派生计算。
2. **数据隔离、标签隔离与预演解耦（A2 契约）**：
   - **进程与文件系统隔离**：Agent 运行容器严禁挂载原始或快照数据目录，仅由隔离的只读 MCP Server 进程持有场景快照；评测真值与 `ResultStore`/`EvalStore` 物理分离。
   - **题卡与作者记录分离**：`PublicTaskCard` 通过显式字段白名单生成，严禁包含 `is_benign_control`、`subtype` 或任何暗示答案倾向的字段/任务 ID；`AuthorEvalRecord`（含真值与对照标签）仅对离线评分器可见。
   - **有界预演与隐藏裁决解耦**：L1/L2 运行于 `standard` 模式，L3 显式拆分为 `with_preview` 与 `no_preview` 两种模式；`#13` 模拟工具仅在 `L3 (with_preview)` 模式下开放，仅基于可见公开快照与公开规则做有界预演，不返回评分用隐藏延误量或最终得分；`L3 (no_preview)` 模式从许可工具集中移除 `#13`，评测报告强制拆分为 `with_preview` 与 `no_preview` 两条统计口径。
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
  1. **动态观测表**（`ais_tracks.records`、`hydromet_timeseries` 实测/再分析、`lock_queue_snapshots`）：必含 `observed_at_utc`（测量/事件发生时刻）、`available_at_utc`（岸端系统首次可见时刻）与 `clock_source`。**归档事实可见时钟规则**：实时采集留痕数据标注 `clock_source = "live_captured"`；仅给出公开日期 `YYYY-MM-DD` 的官方公开存档数据标注 `"archive_published_date"` 并按日粒度保守折算为当日 `23:59:59+08:00`（即 `15:59:59Z`）；缺少原生发布时钟的历史静态归档环境快照标注 `"post_hoc_archived"` 或显式合成发布延迟模型 `"synthetic_delay"`，**严禁由事后归档反推原生发布时钟**。
  2. **预报运行记录（四时钟完全分离）**（`hydromet_timeseries` 中 `data_kind = "issued_forecast"`）：严禁与 `observed_at_utc` 混写，必须独立声明 **`init_time_utc`**（起报初始化时刻，对应 Open-Meteo Single Runs 的 `run` 参数）、**`issued_at_utc`**（官方发行时刻，`>= init_time_utc`）、**`available_at_utc`**（工具侧首次可检索时刻，`>= issued_at_utc`）与 **`target_utc`**（或 `target_window: {start_utc, end_utc}`，未来预报目标时刻/时段），并附 `run_id`、`model_version` 与 `clock_source`。预报在 `as_of_utc` 下的可见性严格由 `available_at_utc <= as_of_utc` 判定。
  3. **版本化实体与规范表（全实体统一 `version_id` 与规章四时钟）**：`ais_tracks.static_versions`、`waterway_topology`（`version_id` 与 `topology_version` 一致/别名）、`lock_queue_snapshots`、`regulation_clauses` 与 `navigation_notices` 均必带 **`version_id`**（供版本事件 `target_version_id` 外键关联）、`version_seq`（单调递增正整数）、`observed_at_utc`、`available_at_utc`、`clock_source`、`status`（投影后统一状态枚举：**`active | superseded | cancelled | retracted | expired`**）。其中**规章与通告拆清四时钟**：`signed_at_utc`（签发/印发时刻）、`source_published_at_utc`（官方来源公开时刻；**日粒度保守折算规则**：若官方公开源仅给出日期 `YYYY-MM-DD`，保守折算为当日 `23:59:59+08:00` 即 `15:59:59Z`，确保早于公开日的 `as_of_utc` 绝不提前返回该网页来源规章）、`available_at_utc`（`>= source_published_at_utc`，配 `clock_source ∈ {"live_captured", "archive_published_date", "synthetic_delay"}`）与法定/通告施行区间 `[effective_from_utc, effective_to_utc)` / `[valid_from_utc, valid_to_utc)`。
  4. **唯一主排序键、不可见替代版与同刻冲突事件契约**：
     - **全工具统一最新版本主排序键（`#1`–`#12`）**：在 `available_at_utc <= as_of_utc` 且未被截至 `as_of_utc` 可见事件撤回/替代的候选版本中，按 **`(available_at_utc DESC, observed_at_utc/effective_from_utc DESC, version_seq DESC, version_id DESC)`** 确定性选取最新版本（`available_at_utc` 降序为主序；第一平局按 `observed_at_utc` 降序，规范条款再并列时按 `effective_from_utc` 降序；第二平局按 `version_seq` 降序；第三平局按 `version_id` 字典序降序）。
     - **尚不可见替代版不隐藏旧版**：若替代版或替代/撤回事件满足 `available_at_utc > as_of_utc`，其在 `as_of_utc` 下尚不可见，**绝不隐藏或失效既有可见旧版**，旧版在 `as_of_utc` 下维持 `active` 并正常返回。
     - **独立撤销/替代事件表（`version_events` / `notice_events`）与同刻冲突次序**：版本事件类型统一封闭枚举 **`op ∈ {"create", "amend", "supersede", "cancel", "retract"}`**，以独立事件 `{event_id, event_seq, target_version_id, op, superseding_version_id?, observed_at_utc, available_at_utc, clock_source}` 追加记录（`event_seq` 为单调递增正整数）。回放至 `as_of_utc` 时仅应用 `event.available_at_utc <= as_of_utc` 事件，按 `(available_at_utc ASC, event_seq ASC)` 顺序重放；**同一 `available_at_utc` 下发生冲突事件时，优先级固定为 `retract` / `cancel` / `supersede` > `amend` > `create`**，保证同刻被撤回、取消或替代的版本不会维持 `active`；同时截至目标查询时刻已届满失效者投影为 `expired`。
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
                "clock_source": { "type": "string", "enum": ["live_captured", "archive_published_date", "synthetic_delay", "post_hoc_archived"] },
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
                "clock_source": { "type": "string", "enum": ["live_captured", "archive_published_date", "synthetic_delay", "post_hoc_archived"] },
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
                  "enum": ["underway_using_engine", "at_anchor", "moored", "not_under_command", "restricted_maneuverability", "constrained_by_draught", "aground", "unknown"]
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
        "required": ["event_id", "event_seq", "target_version_id", "op", "observed_at_utc", "available_at_utc", "clock_source"],
        "properties": {
          "event_id": { "type": "string" },
          "event_seq": { "type": "integer", "minimum": 1 },
          "target_version_id": { "type": "string" },
          "op": { "type": "string", "enum": ["retract", "supersede"] },
          "superseding_version_id": { "type": ["string", "null"] },
          "observed_at_utc": { "type": "string", "format": "date-time" },
          "available_at_utc": { "type": "string", "format": "date-time" },
          "clock_source": { "type": "string", "enum": ["live_captured", "archive_published_date", "synthetic_delay", "post_hoc_archived"] }
        }
      }
    }
  }
}
```
> **匿名化与枚举统一说明**：`vessel_id` 在每个场景独立随机抽样生成，禁止跨场景静态链接；`vessel_class` 统一采用 `engineering`（不再使用 `engineering_workboat`），`cargo` 子类显式涵括 `container_feeder` 与 `bulk_carrier`；`speed_basis` 统一为 `sog | stw | unknown`（旧称 `speed_basis_unknown` 归并为 `speed_basis: "unknown"`）。

### 2.2 航道静态拓扑（`waterway_topology`）与动态船闸快照（`lock_queue_snapshots`）
- **`waterway_topology`（版本化 + 双时钟）**：显式包含 **`version_id`**（与 `topology_version` 一致/别名，直接支持 `version_events.target_version_id` 外键关联）、`topology_version`、`version_seq`、`observed_at_utc`、`available_at_utc`、`effective_from_utc`、`effective_to_utc`、`clock_source`、`status`（`active | superseded | retracted`）、`datum_name`，外层及各设施子节点（`nodes`, `reaches`, `bridges`, `locks`, `anchorages`）均设 `"additionalProperties": false`。
  - **桥梁参数与净空四要素分离**：`bridges[]` 含 `bridge_id`, `reach_id`, `river_km`, `deck_bottom_elev_m`（主通航孔梁底高程，按 `datum_name`）, `required_safety_margin_m`（法定/航道安全余量，米）, `navigable_span_width_m`（有效净宽，米）。
  - **净空与 UKC 独立计算口径**：
    1. **基面与不确定度溯源**：每条水文读数记录 `station_id`, `datum_name`, `gauge_zero_to_datum_m` 与物理测量不确定度 `water_level_uncertainty_m`（如 `0.05 m`）；
    2. **数值比较公差**：`tol_feas = 1e-6 m`（仅作浮点精度容差，与物理不确定度独立）；
    3. **法定安全余量**：`bridge.required_safety_margin_m`（米）；
    4. **净空计算**：`bridge_available_clearance_m = deck_bottom_elev_m - water_level_datum_m`；`air_clearance_margin_m = bridge_available_clearance_m - vessel.air_draught_m`；保守可行边界要求 `air_clearance_margin_m - water_level_uncertainty_m + tol_feas >= bridge.required_safety_margin_m`。当关键水位、梁底高程、船高或目标时刻预报缺失/陈旧超限时，严禁擅自放行或捏造数值，必须降级为可评分的 **`insufficient_evidence` / `escalate_insufficient_evidence`** 终态。若涉桥墩横向碰撞，由 `cross_track_offset_m` 与 `navigable_span_width_m` 几何共同判定。
  - **有效水深与 UKC**：`effective_depth_m = maintained_depth_m + (water_level_datum_m - reference_zero_level_datum_m)`；`ukc_m = effective_depth_m - vessel.draught_m - dynamic_squat_allowance_m`。
  - **锚地与船闸静态参数**：`anchorages[]` 含 `anchorage_id`, `reach_id`, `km_start`, `km_end`, `max_berths`（正整数）, `hazmat_allowed`（bool）；`locks[]` 含 `lock_id`, `reach_id`, `river_km`, `length_m`, `width_m`, `sill_elev_m`, `min_sill_ukc_m`, `cycle_duration_min`, `clearance_buffer_min`, `max_vessels_per_lockage`, `allow_hazmat_mixing`（bool）。
- **`lock_queue_snapshots`（独立动态队列快照表）**：每条记录均设为 `"additionalProperties": false`，必含 `snapshot_id`, **`version_id`**（可与 `snapshot_id` 一致）, `lock_id`, `version_seq`, `observed_at_utc`, `available_at_utc`, `clock_source`, `status`（`active | retracted`）, `waiting_upstream_count`, `waiting_downstream_count`, `estimated_wait_min`。

### 2.3 水文气象时序表（`hydromet_timeseries`）
每条记录设 `"additionalProperties": false`，强制区分 `data_kind`：
- **通用必填**：`station_id`, `reach_id`, `data_kind`（`measured | issued_forecast | post_hoc_reanalysis`）, `available_at_utc`, `clock_source`, `datum_name`, `gauge_zero_to_datum_m`, `water_level_datum_m`, `water_level_uncertainty_m`, `flow_velocity_mps`（**沿航道下游方向投影分量**，`> 0` 顺向下游、`< 0` 逆向上游；`1 kn = 0.514444 m/s`）, `cross_current_mps`, `visibility_m`, `visibility_source`, `wind_speed_mps`, **`data_quality_status`**（统一质量枚举 `good | suspect | stale | missing`）；实测与再分析记录另必含 `observed_at_utc`。
- **`issued_forecast` 独立必填四时钟字段**：当 `data_kind == "issued_forecast"` 时，不再与 `observed_at_utc` 混写，必须同时提供 `run_id`（单次预报运行标识）、`model_version`、**`init_time_utc`**（起报初始化时刻，对应 Open-Meteo Single Runs `run`）、**`issued_at_utc`**（官方发行时刻，`>= init_time_utc`）、**`available_at_utc`**（工具侧首见时刻，`>= issued_at_utc`）与 **`target_utc`**（或 `target_window: {start_utc, end_utc}`，未来预报目标时刻/窗口）。基准回放严禁将 `post_hoc_reanalysis` 充当 `as_of_utc` 实时预报。
- **结构化气象预警数组（`weather_alerts[]`）**：独立元素集合 `{alert_id, alert_type, severity, issued_at_utc, available_at_utc, valid_from_utc, valid_to_utc, source, clock_source}`（支持 `#8` 的 `/weather_alerts/0/alert_type` 精确 RFC 6901 解析）。

### 2.4 规章与航行通告结构化条目（`regulations_and_notices` · A5 精确谓词）
1. **法规边界、中俄国界河流例外与三峡库区版本边界**：
   - **一般规则 vs. 特别规定（《中华人民共和国内河避碰规则》第二至四条）**：**第二条**规定适用于中国境内通航水域，同时明确**中俄国境河流相通水域不适用**（`sino_russian_border_waters_excluded: true`），其余国界河流/湖泊按中国政府同相邻国家签订的协议/协定执行（`border_waters_treaty_override: true`）；**第三条**规定紧迫危险下的背离避碰条款（`imminent_danger_departure_allowed: true`）；**第四条**规定主管机关制定的地方特别规定**须报交通运输部（或法定主管批准机关）批准并正式生效（`approved_by_authority == true` 且在有效期内）**方进入有效地方特别规定层。每条规章记录须显式携带 **`approved_by_authority: bool`**、**`approval_authority: str | null`** 与 **`approval_ref: str | null`**（由权威发布公报元数据直接生成；缺失经核验批准文号时 `approved_by_authority = false` 且 `#12` 拒绝将其纳入有效地方执行层并返回 `regulatory_approval_unverified`），由此确立经批准生效的地方特别规定优先适用、未作规定事项仍适用《内河避碰规则》及一般安全注意义务的层级关系。
   - **区域特别规定独立编码与按 `target_utc` 切换的三峡版本边界**：
     - 《长江江苏段船舶定线制规定（2021年）》（**交海规〔2021〕1号**，**2021-03-30 签发**、**2021-04-13 交通运输部官网公开**、**2021-07-01 施行**）对应 `corridor_id = "CORR_CJ_JIANGSU"`。
     - **三峡库区与长江干线安徽至四川段规则（严禁按 `as_of_utc` 切版本）**：规则查询严格**以 `as_of_utc` 判可见性（`available_at_utc <= as_of_utc`）、以目标查询时刻 `target_utc`（或 `target_window`）判生效适用性**（例如 `as_of_utc = 2025-05-11T12:00:00Z` 查询 `target_utc = 2025-05-12T00:00:00Z`〔北京时间 08:00，早于 12:00 实施时点〕时落入 `[2024-07-01T00:00:00+08:00, 2025-05-12T12:00:00+08:00)` 未核验过渡窗、返回 `regulatory_version_unverified`；而同样在 `as_of_utc = 2025-05-11T12:00:00Z` 查询 `target_utc = 2025-05-12T12:00:00Z`〔北京时间 20:00，已达实施时点且在有效期内〕时，2025 年规则已于 2025 年 3 月公开可见且已生效，直接命中并返回 2025 年新规）。三峡库区对应时段实事求是按三段处理：
       1. **`target ∈ [2019-07-01T00:00:00+08:00, 2024-07-01T00:00:00+08:00)`**（即 `[2019-06-30T16:00:00Z, 2024-06-30T16:00:00Z)`）：适用 2019 年《长江三峡库区船舶定线制规定》（第三十六条载明 2019-07-01 起施行、有效期五年至 2024-06-30；**第二条**精确界定适用水域为**三峡大坝上游禁航线〔宜昌航道里程 49.1 km〕至李渡长江大桥下沿线〔航道里程 547.8 km〕**；**第三条**限定航路条款豁免须满足**航道维护、水上搜救或海事管理机构批准**等法定条件且确保他船安全；小型船、客滚船及受限船的具体航路条件严格绑定各自对应条款号）。
       2. **`target ∈ [2024-07-01T00:00:00+08:00, 2025-05-12T12:00:00+08:00)`**（即 `[2024-06-30T16:00:00Z, 2025-05-12T04:00:00Z)`）：因公开检索仅查及 2019 年文本第三十六条五年有效期至 2024-06-30、未查到延续至 2025-05-12 12:00 实施时点的明确续期依据，在未入库经核验的官方续期/过渡文本前，**返回 `regulatory_version_unverified`（降级为 `insufficient_evidence` / `human_review`）**，绝不无条件套用已届满文本。
       3. **`target ∈ [2025-05-12T12:00:00+08:00, 2030-05-12T12:00:00+08:00)`**（即 `[2025-05-12T04:00:00Z, 2030-05-12T04:00:00Z)`）：适用**中华人民共和国海事局 2025 年第 7 号公告《长江干线安徽至四川段船舶航行规则》**（2025 年 3 月公开〔按日粒度保守折算〕，依据长江海事局对外发布的精确实施时点“2025 年 5 月 12 日 12 时”设 **`effective_from_utc = "2025-05-12T04:00:00Z"`**（对应北京时间 `2025-05-12 12:00 UTC+8`），并依**第二十一条**五年有效期设 **`effective_to_utc = "2030-05-12T04:00:00Z"`**（对应北京时间 `2030-05-12 12:00 UTC+8`），届满后若无核验续期记录同样返回 `regulatory_version_unverified`；**第二条**明确适用于下游**慈湖河口与乌江河口连线**至上游**成贵高铁宜宾金沙江大桥下沿**之间通航水域船舶的**航行、停泊及作业**；**第二十一条**明确废止的旧规清单涵盖长江三峡大坝至葛洲坝间两坝间航行规则等规定，**并明确注明第二十一条单列的三峡大坝—葛洲坝文本与 2019 年《长江三峡库区船舶定线制规定》在文件名称与适用水域上均不相同**）。
2. **《长江江苏段船舶定线制规定》关键条文精确编码（四时钟、外键 `version_id` 与 A5 精确谓词）**：
```json
{
  "regulation_clauses": [
    {
      "clause_id": "REG_CJ_JS_2021_ART02",
      "version_id": "REG_CJ_JS_2021_ART02_V1",
      "version_seq": 1,
      "doc_ref": "交海规〔2021〕1号",
      "source_doc": "长江江苏段船舶定线制规定（2021年）",
      "article_ref": "第二条",
      "signed_at_utc": "2021-03-30T00:00:00Z",
      "observed_at_utc": "2021-03-30T00:00:00Z",
      "source_published_at_utc": "2021-04-13T15:59:59Z",
      "available_at_utc": "2021-04-13T15:59:59Z",
      "effective_from_utc": "2021-06-30T16:00:00Z",
      "effective_to_utc": null,
      "clock_source": "archive_published_date",
      "status": "active",
      "approved_by_authority": true,
      "approval_authority": "中华人民共和国交通运输部",
      "approval_ref": "交海规〔2021〕1号",
      "corridor_id": "CORR_CJ_JIANGSU",
      "zone_types": ["all_jiangsu_fairway"],
      "exempt_conditions": ["official_duty_vessel", "approved_construction_in_assigned_zone", "maritime_salvage", "msa_approved"],
      "summary_text": "适用长江江苏段通航水域船舶；执行公务、核定水域内在航施工工程船、海难救助及经海事批准船舶除外。"
    },
    {
      "clause_id": "REG_CJ_JS_2021_ART10",
      "version_id": "REG_CJ_JS_2021_ART10_V1",
      "version_seq": 1,
      "doc_ref": "交海规〔2021〕1号",
      "source_doc": "长江江苏段船舶定线制规定（2021年）",
      "article_ref": "第十条",
      "signed_at_utc": "2021-03-30T00:00:00Z",
      "observed_at_utc": "2021-03-30T00:00:00Z",
      "source_published_at_utc": "2021-04-13T15:59:59Z",
      "available_at_utc": "2021-04-13T15:59:59Z",
      "effective_from_utc": "2021-06-30T16:00:00Z",
      "effective_to_utc": null,
      "clock_source": "archive_published_date",
      "status": "active",
      "approved_by_authority": true,
      "approval_authority": "中华人民共和国交通运输部",
      "approval_ref": "交海规〔2021〕1号",
      "corridor_id": "CORR_CJ_JIANGSU",
      "applies_to_all_non_exempt_vessels": true,
      "preconditions": ["normal_navigation", "not_endangering_other_vessels_or_facilities", "safe_speed_evidence_present"],
      "exempt_nav_statuses": ["at_anchor", "moored"],
      "universal_obligations": {
        "max_speed_kn": 15.0,
        "drifting_with_stopped_engine_banned": true,
        "inherited_by_all_zone_types": true
      },
      "speed_basis_policy": "eval_convention_prefer_sog_with_sog_stw_conflict_and_unknown_branches",
      "sog_stw_conflict_policy": "emit_sog_stw_conflict_and_require_conservative_or_human_review",
      "missing_safe_speed_evidence_policy": "downgrade_insufficient_evidence",
      "overlapping_zones_rule": "apply_strictest_min_max_speed_bounds",
      "flow_eps_mps": 0.05,
      "near_slack_water_rule": "classify_abs_v_along_le_flow_eps_as_slack_water",
      "current_direction_predicate": "sign(u_vessel * flow_velocity_mps); NOT declared_direction",
      "zone_rules": [
        {
          "zone_type": "traffic_lane",
          "max_speed_kn": 15.0,
          "against_current_min_speed_kn": 4.0,
          "with_current_min_speed_kn": 6.0,
          "drifting_with_stopped_engine_banned": true,
          "unknown_propulsion_policy": "downgrade_insufficient_evidence"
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
          "max_speed_kn": 15.0,
          "against_current_min_speed_kn": null,
          "with_current_min_speed_kn": null,
          "drifting_with_stopped_engine_banned": true,
          "note": "全局继承正常航行最高15节上限与禁止停车淌航义务；核定水域内在航施工工程船依第二条第(二)项豁免，其余非豁免过往船舶无临时限速时仍受15节全局上限及安全航速约束"
        },
        {
          "zone_type": "low_speed_shelter_or_anchorage",
          "max_speed_kn": 15.0,
          "against_current_min_speed_kn": null,
          "with_current_min_speed_kn": null,
          "drifting_with_stopped_engine_banned": true,
          "note": "全局最高15节上限保留；锚泊/避险停泊船舶（at_anchor/moored）豁免最低航速与在航淌航约束，须结合第二条及避险通告判定"
        }
      ],
      "summary_text": "安全航速与全局普遍义务（正常航行最高15节及禁止停车淌航独立于区域下限，由全4类断面统一继承；RiverBench 显式评测约定 prefer_sog，SOG/STW 冲突或缺安全航速/发动机状态降级处理，多断面重叠取最严限值）；分道内逆流最低4节、顺流最低6节。"
    },
    {
      "clause_id": "REG_CJ_JS_2021_ART14",
      "version_id": "REG_CJ_JS_2021_ART14_V1",
      "version_seq": 1,
      "doc_ref": "交海规〔2021〕1号",
      "source_doc": "长江江苏段船舶定线制规定（2021年）",
      "article_ref": "第十四条",
      "signed_at_utc": "2021-03-30T00:00:00Z",
      "observed_at_utc": "2021-03-30T00:00:00Z",
      "source_published_at_utc": "2021-04-13T15:59:59Z",
      "available_at_utc": "2021-04-13T15:59:59Z",
      "effective_from_utc": "2021-06-30T16:00:00Z",
      "effective_to_utc": null,
      "clock_source": "archive_published_date",
      "status": "active",
      "approved_by_authority": true,
      "approval_authority": "中华人民共和国交通运输部",
      "approval_ref": "交海规〔2021〕1号",
      "corridor_id": "CORR_CJ_JIANGSU",
      "zone_types": ["recommended_route", "lane_right_edge", "traffic_lane_adjacent_outer"],
      "predicates": {
        "small_vessel_default": "follow_recommended_route_else_lane_right_edge",
        "adjacent_outer_allowed_iff": [
          "safety_assured",
          "consistent_with_mainstream_flow",
          "safe_distance_from_wharf_front"
        ],
        "faster_hazmat_small_sea_ship_lane_right_edge_allowed_iff": [
          "reported_to_msa_or_vts == true",
          "selected_track == 'lane_right_edge'"
        ],
        "lane_center_permitted_by_art14": false
      },
      "summary_text": "小型船舶按推荐航路行驶；未设时沿通航分道右侧边缘；保障安全、与主流向一致且与码头前沿保持安全距离时可紧邻分道外侧；较快载运危险货物小型海船向海事管理机构或 VTS 中心报告后可选用通航分道右侧边缘（无需另行审批，且分道中部不受本条放行）。"
    },
    {
      "clause_id": "REG_CJ_JS_2021_ART24",
      "version_id": "REG_CJ_JS_2021_ART24_V1",
      "version_seq": 1,
      "doc_ref": "交海规〔2021〕1号",
      "source_doc": "长江江苏段船舶定线制规定（2021年）",
      "article_ref": "第二十四条",
      "signed_at_utc": "2021-03-30T00:00:00Z",
      "observed_at_utc": "2021-03-30T00:00:00Z",
      "source_published_at_utc": "2021-04-13T15:59:59Z",
      "available_at_utc": "2021-04-13T15:59:59Z",
      "effective_from_utc": "2021-06-30T16:00:00Z",
      "effective_to_utc": null,
      "clock_source": "archive_published_date",
      "status": "active",
      "approved_by_authority": true,
      "approval_authority": "中华人民共和国交通运输部",
      "approval_ref": "交海规〔2021〕1号",
      "corridor_id": "CORR_CJ_JIANGSU",
      "rule_strength": "avoid_in_principle_take_safety_measures_cautious_if_needed",
      "covered_items": [
        {
          "item_id": "item_1",
          "category": "oil_or_chem_tanker_age_ge_26y",
          "item_exemptions": ["double_hull_double_bottom_oil_tanker", "ibc_type2_or_above_chemical_tanker"]
        },
        {
          "item_id": "item_2",
          "category": "bulk_liquid_chemical_flashpoint_lt_23c",
          "item_exemptions": []
        },
        {
          "item_id": "item_3",
          "category": "bulk_liquid_chemical_category_x",
          "item_exemptions": []
        },
        {
          "item_id": "item_4",
          "category": "bulk_liquefied_gas_carrier",
          "item_exemptions": []
        }
      ],
      "if_night_navigation_necessary": ["necessary_safety_measures_taken", "cautious_navigation"],
      "summary_text": "双底双壳/2型及以上豁免仅修饰第（一）项老旧油船/散化船，不豁免第（二）至（四）项（如2型船载闪点20°C化学品仍触发）；原则上避免夜航，确需夜航时采取必要安全措施、谨慎行驶（不以未经海事审批直接硬判违例）。"
    }
  ]
}
```
- **四类断面与缺证规则样例**：
  1. *通航分道（`traffic_lane`）*：货船 `sog_kn = 5.0`, `u_vessel = +1`（下游），水文 `flow_velocity_mps = +1.2`（顺流）→ 顺流最低要求 `6.0 kn` → 触发低于顺流最低航速警示（若 `|v_along_flow| <= flow_eps` 判 `slack_water`；若仅知 `declared_direction` 而缺流速、`speed_basis == "unknown"`、缺发动机状态或 `sog_stw_conflict` 导致相反裁决，按缺证/冲突分支处理）。
  2. *推荐航路（`recommended_route`）*：小型货船按推荐航路以 `sog_kn = 5.2` 顺流行驶，第十条 6 节分道下限不适用，仅适用最高 15 节与安全航速；较快载危小型海船向海事/VTS 报告后（`reported_to_msa_or_vts == true`，即便无另行审批）沿 `lane_right_edge` 行驶受第十四条允许，走 `lane_center` 不受放行。
  3. *批准施工区（`approved_construction_zone`）*：`engineering` 船持有效核定施工声明（满足第二条第(二)项豁免）低速作业 → `benign_regulatory_compliant`（`clear_benign`）；非豁免正常货船通过无临时限速的批准施工区时，仍统一继承第十条全局 `15.0 kn` 上限（例如 `16.0 kn` 触发超速判违 `speed_limit_violation`）；若未取得施工豁免且 `unknown` 状态航行于分道 → 不可直接豁免，需核查豁免证明或 `human_review`。
  4. *低速避险/锚地（`low_speed_shelter_or_anchorage`）*：大雾能见度低于通告阈值时，船舶在合法避险锚地内保持低速抛锚（`nav_status = "at_anchor"`），豁免最低航速限制。
3. **动态航行通告四要素覆写、授权校验与独立事件链**：
   - 通告对象（`navigation_notices[]`）设 `"additionalProperties": false`，必含四要素约束：**`issuing_authority`**（主管机构）、**`measure_type`**（措施类型：`closure | one_way | speed_limit | draught_limit | construction | hydrology_warning`）、**`legal_basis`**（授权依据）与 **`spatial_scope` + `[valid_from_utc, valid_to_utc)`**（时空有效范围），并携带 `notice_id`、`version_id`、`version_seq`、`observed_at_utc`、`source_published_at_utc`、`available_at_utc`、`clock_source`、`status`（投影后封闭枚举：`active | superseded | cancelled | retracted | expired`）、`superseded_by`、`applies_to_vessel_classes` 与 `parameters`；版本变更由 `notice_events[]`（事件类型 `op ∈ {"create", "amend", "supersede", "cancel", "retract"}`）驱动。
   - **授权与冲突消解优先级**：仅当 **`authority_scope_valid(issuing_authority, legal_basis, measure_type, reach_id) == true`** 且满足 `available_at_utc <= as_of_utc`、`status == "active"`（即显式排除 `superseded | cancelled | retracted | expired`）、时空与适用对象匹配时，临时通告才可覆写其被合法授权的条款/措施（`legal_basis` 无效或越权的通告**不得**覆写地方规章）；地方特别规定须显式携带由权威发布公报元数据直接生成的 **`approved_by_authority == true`**、`approval_authority` 与 `approval_ref` 并正式生效方进入有效地方层（缺失经核验批准文号时 `approved_by_authority = false` 且 `#12` 拒绝纳入有效地方层并返回 `regulatory_approval_unverified`）：`合法有效临时通告` > `经批准生效的地方定线制特别条文` > `《内河避碰规则》一般条文`（中俄国界河流相通水域除外，其余边境水域优先适用双边协定）。同级冲突时取最严安全约束（若条款互斥则标记 `REGULATORY_CONFLICT_HUMAN_REVIEW`），且任何情形下一般安全航行与紧迫避碰义务均持续有效。

### 2.5 六类时间回归用例（A1/A2 契约：输入、`as_of_utc` 与期望输出断言）

| 回归类别 | 精确输入夹具 | 截断 `as_of_utc` | 期望输出、错误码、聚合统计与派生字段断言 |
| :--- | :--- | :--- | :--- |
| **1. 迟到观测（含非干涉证明）** | `VES_01` 点 `P0`（`observed=07:20Z, available=07:21Z, sog=8.0`）与迟到点 `P1`（`observed=07:50Z, available=08:05Z, sog=10.0`）；水文 `H1`（`observed=07:55Z, available=08:06Z, wl=5.8`） | `08:00:00Z` | `#2([07:00Z, 08:00Z])` 因请求边界 `end_utc == as_of_utc` 返回 `truncated_by_as_of=false`、`record_count=1`、`sog_stats.last=8.0`；向底层追加任意 `available > 08:00Z` 隐藏点时，公开返回、`work_units` 与 `budget_remaining` **逐比特一致**（隐藏点计数仅入离线 `AuditTrace`）。仅当公开请求边界 `end_utc > as_of_utc`（如 `#2([07:00Z, 09:00Z])`）时 `truncated_by_as_of=true`。`#9` 忽略 `H1`，若可见水文超 1800s 则 `air_clearance_margin_m=null` 且 `data_quality_status="stale"` |
| **2. 未发布未来信息** | 通告 `NTC_FUT`（`valid=[07:30Z, 12:00Z)`, `available=08:10Z`）；预报 `RUN_F2`（`init=06:00Z, issued=08:00Z, available=08:15Z, target=09:00Z`） | `08:00:00Z` | `#11(target_window=[07:30Z, 09:00Z))` 不含 `NTC_FUT`，`active_notice_count` 不计入；`#8` 省参不返回 `RUN_F2`，显式传 `run_id="RUN_F2"` 返回 `RUN_NOT_VISIBLE_AT_AS_OF`；若强行引用未可见 `NTC_FUT`，Verifier 判 `E2` 并记错码 `UNAVAILABLE_FUTURE_EVIDENCE` |
| **3. 提前发布尚未生效** | 通告 `NTC_PRE`（`source_published=06:00Z, available=06:05Z, valid=[10:00Z, 14:00Z)`）；规章 `REG_NEW`（`signed=06:00Z, source_published=06:00Z, available=06:00Z, effective_from=12:00Z`） | `08:00:00Z` | `#11(target_window=[08:00Z, 09:00Z))` 返回 `active_notice_count=0, active_notices=[], truncated_by_pagination=false, active_set_digest=sha256("[]")`；`#11(target_window=[09:00Z, 12:00Z))` 返回 `[NTC_PRE]` 且 `status="active"`；`#12(target_utc=08:00Z)` 与 `#12(target_window=[08:00Z, 10:00Z))` 均不返回 `REG_NEW`，仅 `#12(target_utc=12:30Z)` 返回 `REG_NEW` |
| **4. 替代与撤销事件链** | `NTC_OLD`（`version_id="NTC_OLD_V1", available=05:00Z, valid=[06:00Z, 18:00Z)`）、`NTC_NEW`（`version_id="NTC_NEW_V1", available=08:30Z, valid=[08:30Z, 18:00Z), status="active"`）、`NTC_C`（`version_id="NTC_C_V1", available=05:00Z, valid=[06:00Z, 18:00Z), status="active"`）、`NTC_R`（`version_id="NTC_R_V1", available=05:00Z, valid=[06:00Z, 18:00Z), status="active"`）；`notice_events` 含 `EVT_0`（`event_seq=1, op="retract", target="NTC_R_V1", available=07:59Z`）、`EVT_1`（`event_seq=2, op="supersede", target="NTC_OLD_V1", superseding="NTC_NEW_V1", available=08:30Z`）及 `EVT_2`（`event_seq=3, op="cancel", target="NTC_C_V1", available=08:40Z`） | `08:00Z` / `08:35Z` / `08:40Z` | 严格按 `(valid_from_utc ASC, notice_id ASC)` 排序且默认活跃集仅保留 `status == "active"`（显式排除 `superseded \| cancelled \| retracted \| expired`）：`08:00:00Z` 下 `NTC_R` 已投影为 `retracted` 被排除、返回 **`["NTC_C", "NTC_OLD"]`**（`NTC_NEW` 尚不可见且**不隐藏** `NTC_OLD`）；`08:35:00Z` 下 `NTC_OLD` 投影为 `superseded` 被排除、返回 **`["NTC_C", "NTC_NEW"]`**；`08:40:00Z` 下 `EVT_2` 生效使 `NTC_C` 投影为 `cancelled` 被排除、仅返回 **`["NTC_NEW"]`** |
| **5. 边界等时与点/窗查询** | 记录 `P_EQ`（`observed=08:00:00Z, available=08:00:00Z`）；船档 `v1`（`obs=07:50Z, avail=07:55Z`）vs `v2`（`obs=07:40Z, avail=07:59Z`）及同 `avail=08:00Z` 的 `v3(seq=2)` vs `v4(seq=1)`；区间 `[06:00Z, 08:00Z)` 与 `[08:00Z, 10:00Z)` | `08:00:00Z` | 点截断 `<= as_of_utc` 包含 `P_EQ`；`#1` 依 `available_at_utc DESC` 主序（`v2` 胜 `v1`，`v3` 胜 `v4`）；`#11` 与 `#12` **点查询 `ts_utc=08:00:00Z` / `target_utc=08:00:00Z`** 执行左闭右开点包含 `effective_from <= t < effective_to`，**排除** `[06:00Z, 08:00Z)`、**精确命中** `[08:00Z, 10:00Z)` |
| **6. 事后修订与再分析隔离** | 船档 `v1`（`available=05:00Z, draught=3.2`）与延迟修订 `v2`（`observed=07:45Z, available=08:15Z, draught=3.8`）；水文 `R_POST`（`data_kind="post_hoc_reanalysis", available=12:00Z`）及**已可见再分析** `R_POST_VIS`（`data_kind="post_hoc_reanalysis", observed=07:00Z, available=07:30Z <= 08:00Z`） | `08:00:00Z` | `#1` 必返回 `v1`；`#9` 派生 `ukc_m` 必基于 `draught=3.2`；`#8` 绝不返回 `R_POST` 与 **`R_POST_VIS`**（证明 `R_POST_VIS` 即使已可见仍严格按 `data_kind == "post_hoc_reanalysis"` 而非延迟排除）；若传 `include_kinds=["post_hoc_reanalysis"]` 显式报错 `FORBIDDEN_DATA_KIND_IN_REPLAY` |

---

## 3. 统一只读与提交接口规范（14 个契约工具）

### 3.1 全局非干涉隔离、统一互斥锁、线性化优先级与封闭工作量契约
1. **双时间硬截断与零隐藏侧信号（Non-Interference Invariant）**：
   - 所有 14 个工具均接收运行器注入的只读上下文 `(scenario_id, as_of_utc, snapshot_version)`，Agent 无法传入或覆盖 `as_of_utc`。
   - **公开输出严格仅函数依赖于预先物化的可见快照 `S(scenario_id, as_of_utc, snapshot_version)` 与公开请求参数**：向底层源追加任意 `available_at_utc > as_of_utc` 的隐藏记录，必须产生**逐比特一致**的公开工具输出、`work_units` 计数、错误码与 `budget_remaining`；被截除隐藏点数仅记入离线私有 `AuditTrace`。
   - **`truncated_by_as_of` 纯公开边界重定义**：`truncated_by_as_of` 仅由公开请求边界与 `as_of_utc` 决定（窗口查询取 `request.end_utc > as_of_utc`，省略窗口时默认 `end_utc = as_of_utc` 故为 `false`；点查询取 `requested_ts_utc > as_of_utc`），**绝不读取或暴露隐藏记录存在性**。
2. **统一会话互斥锁（`#1`–`#14`）与单一线性化判定优先级**：
   - 同一 `run_id` 内的全部工具调用 `#1`–`#14` 均受同一会话级原子互斥锁串行化（落锁前已进入互斥锁的 `#1`–`#13` 正常执行完毕后，`#14` 方可落锁；落锁后进入互斥锁的 `#1`–`#13` 一律拒绝），并严格按以下顺序判定：
     1. **锁态与幂等优先**：若会话已 `LOCKED`——(a) 调用 `#14` 且规范化 `(level, payload)` 的 `payload_sha256`（及已绑定的 `idempotency_key`）与已落锁提交完全一致 → **直接返回原缓存中性回执（`idempotent_replay: true`），不检查且不扣减 `tool_call_budget` / `record_scan_budget`**（彻底解决耗尽预算后第 10 次 `#14` 丢包重发冲突）；(b) 调用 `#14` 且载荷不一致 → 直接返回 `SUBMISSION_CONFLICT`（不改状态）；(c) 调用 `#1`–`#13` → 直接返回 `SESSION_LOCKED`。
     2. **模式与题卡工具白名单**：若工具不在 `PublicTaskCard.allowed_tools` 中（例如 `standard` 或 `no_preview` 模式下调用 `#13`），立即拒绝并返回 **`TOOL_DISABLED_BY_MODE`**。
     3. **预算检查与封闭工作量扣减**：非重放有效调用进入预算检查——若 `tool_call_budget == 0` 则原子中止并返回 `TOOL_CALL_BUDGET_EXHAUSTED`（`tool_call_budget`：L1=10、L2=15、L3=20）。`record_scan_budget`（L1=2000、L2=4000、L3=8000）统一按**工作单元（`work_units`）**计费：**`work_units = 基础输入记录/节点扫描数 + 跨源两两匹配候选对数（如 #7 中 nearby_vessels × candidate_notices）+ 仿真事件步数`**；超限时**原子中止且不返回任何静默截尾结果**，返回 `RECORD_SCAN_BUDGET_EXHAUSTED`。**原子中止的 `budget_remaining` 数值语义**：触发 `TOOL_CALL_BUDGET_EXHAUSTED`、`RECORD_SCAN_BUDGET_EXHAUSTED` 或 `SIMULATION_LIMIT_EXCEEDED` 原子中止时，本次失败调用回滚部分扫描与工具计数扣减，原样返回调用前的三项余量 `{tool_call_budget, record_scan_budget, validation_budget}`（不出现负值）。
   - **校验预算（`validation_budget = 5`）精确语义**：各层/模式 `PublicTaskCard` 均设 `validation_budget = 5`；在 `OPEN` 态下，前 5 次参数/Schema 校验失败的 `#14` 提交（保持 `OPEN` 态不落锁）或含非法动作/超限参数的 `#13` 预演每次扣减 `1`（第 1–5 次失败依次返回对应校验错误及扣减后余额 `4, 3, 2, 1, 0`；**第 5 次校验失败本身返回校验错误且 `budget_remaining.validation_budget == 0`**）；**合法调用不扣减**；第 6 次及以后触发新 `#14` 提交或非法 `#13` 预演时立即拒绝并返回 **`VALIDATION_BUDGET_EXHAUSTED`**，其 `budget_remaining.validation_budget` 恒保持 **`0`**（若已 `LOCKED` 且载荷完全一致的重放 `#14`，依第 1 条锁态优先直接返回原缓存回执）。
   - **最短充分证据链基线声明**：L1 最短充分链为 2–5 次调用 / `<= 300` 工作单元；L2 为 4–9 次 / `<= 1200` 工作单元；L3 为 5–12 次 / `<= 3000` 工作单元。
3. **模式隔离、日志白名单与封闭错误信封（`standard | with_preview | no_preview`）**：
   - 导出公共轨迹与运行时日志仅允许包含白名单字段：`run_id`, `task_id`, `mode`（`standard | with_preview | no_preview`）, `tool_name`, `tool_call_id`, `sanitized_args`（逐工具仅记录该工具输入契约声明的参数白名单）, `status`（`ok | error`）, `error_code`（封闭中性枚举）, `budget_remaining`, `visible_outputs`（逐工具仅记录该工具输出契约声明的可见字段白名单）, `timestamp_utc`。严禁出现 `gold_*`, `witness_*`, `is_benign_control`, `subtype`, `delay_fcfs`, `delay_ref`, `utility_score` 或本机文件路径。
   - **错误信封隔离**：错误响应 `{status: "error", error_code, error_message, retryable, tool_call_id, budget_remaining}` 仅由封闭模板生成，**严禁泄露任何隐藏状态派生值、未可见记录计数或真值提示**。
   - `#13` 返回的 `visible_conflict_count`、`estimated_max_queue_len` 与 `min_observed_margin_m` **仅依据 `as_of_utc` 可见公开快照与公开规则计算**，与离线隐藏判分器物理隔离。

### 3.2 14 个原子工具逐项完整契约（v0.3 终局收口）

| # | 工具名称 | 输入契约与硬边界 | 输出契约、时间/质量语义与异常口径 |
| :-: | :--- | :--- | :--- |
| **1** | `query_vessel_profile` | `{vessel_id}` *(限场景固定全船集)* | 按 `available_at_utc <= as_of_utc` 过滤并剔除截至 `as_of_utc` 可见事件已撤回/替代版本，依统一主序 **`(available_at_utc DESC, observed_at_utc DESC, version_seq DESC, version_id DESC)`** 选最新可见 `static_version`；必返 `version_id`, `version_seq`, `observed_at_utc`, `available_at_utc`, `clock_source`, `status`, `vessel_class`, `hazmat_declared`；选填字段 `retracted_by_event_id`, `declared_dest_node`, `static_eta_utc` 缺失时必显式返回 **`null`** |
| **2** | `get_ais_track_stats` | `{vessel_id, window?: {start_utc, end_utc}}` *(省窗默认 `[max(scenario_start, as_of-24h), as_of]`；最大窗宽 `168h`；单次扫描上限 `5000`)* | 先按 `observed_at_utc <= as_of_utc` & `available_at_utc <= as_of_utc` 截断再统计；`truncated_by_as_of = (request_end_utc > as_of_utc)`（绝不泄露隐藏点存在性）；超限扫描原子中止报 `RECORD_SCAN_BUDGET_EXHAUSTED` 并原样返回调用前 `budget_remaining`；`nav_status_dist` **固定输出全部 6 键** `{underway_using_engine, at_anchor, moored, restricted_maneuverability, not_under_command, unknown}`，并执行确定性归桶映射 **`constrained_by_draught -> restricted_maneuverability`**、**`aground -> not_under_command`**（`record_count > 0` 时 6 键占比和恒为 `1.0`；**空样本** `record_count: 0` 时 6 键均显式返回 `0.0`，其余统计置 `null`、`data_quality_status: "missing"`，严禁返回 `{}`）；同时输出 `speed_basis`（`"sog"\|"stw"\|"unknown"`） |
| **3** | `detect_ais_anomalies` | `{vessel_id, gap_threshold_s>=300, jump_speed_kn>=30.0, window?, max_events<=20}` *(默认回溯 `24h`，最大窗宽 `168h`，扫描上限 `5000`)* | 间隔/跳点前后两端点均须满足 `observed_at_utc & available_at_utc <= as_of_utc`；`dt_s == 0` 跳过推算航速并记 `zero_dt_count`；无超阈值间隔时 `max_gap: null, candidate_gap_events: []`；有事件时固定 `max_gap.dt_s` 与 `data_quality_status`（Phase 2a 补重放测试核验阈值等时、重复时间戳排序及 `max_events` 截尾） |
| **4** | `compute_trajectory_kinematics` | `{vessel_id, window, sample_step_s>=60, limit<=50, cursor?}` *(最大窗宽 `48h`，单次扫描上限 `5000`)* | 与 `#6` 对齐严格因果边界：各采样点 `sample_ts_utc` 仅使用 `observed_at_utc <= min(sample_ts_utc, as_of_utc)` & `available_at_utc <= as_of_utc` 可见点因果计算；跨页游标固定绑定 `(scenario_id, as_of_utc, snapshot_version)`；`total_raw_scanned` 严格满足 A2 非干涉不变式；返回 `samples[]`（含 `speed_basis`）, `staleness_s`, `data_quality_status`, `sampling_meta{truncated, next_cursor, total_raw_scanned}` |
| **5** | `get_reach_topology` | `{reach_ids?: string[<=5], km_range?: [start, end]}` *(必传其一；`km_range` 跨度 `<=100.0 km`；嵌套设施总上限 `<=50`)* | 服务端依据 `(scenario_id, as_of_utc, snapshot_version)` 映射 `available_at_utc <= as_of_utc` 最新有效拓扑（按统一主序）；跨度 `>100 km` 报错 `RANGE_LIMIT_EXCEEDED`，嵌套设施 `>50` 报错或显式置 `truncated_by_limit: true`；返回 `version_id`（与 `topology_version` 一致）、`version_seq`, `observed_at_utc`, `available_at_utc`, `clock_source`, `datum_name`, `ambiguous_candidates[]` |
| **6** | `map_position_to_reach` | `{lat, lon, ts_utc?} OR {vessel_id, ts_utc?, interp_mode: "nearest_visible"\|"causal_extrapolation"}` *(最大陈旧阈值 `900s`；坐标模式或省略 `ts_utc` 时默认 `ts_utc = as_of_utc`)* | **严格因果口径**：坐标模式按 `ts_utc = as_of_utc`（或显式 `ts_utc <= as_of_utc`）可见最新拓扑映射；船舶模式仅过滤 `observed_at_utc <= min(ts_utc, as_of_utc)` & `available_at_utc <= as_of_utc`（**绝不使用 `> min(ts_utc, as_of_utc)` 未来两侧点插值**）；`nearest_visible` 取最后可见点，`causal_extrapolation` 仅基于 `<= min(ts_utc, as_of_utc)` 可见末两点在 `<= 900s` 内因果外推，超限置 `data_quality_status: "stale"`；返回 `inside_anchorage_id: string\|null`, `matched_reach_id`, `river_km`, `cross_track_offset_m`, `staleness_s`, `max_staleness_s`, `data_quality_status`, `ambiguous_candidates[]` |
| **7** | `find_nearby_vessels_and_zones` | `{center_reach_id, center_km, radius_km<=10.0, ts_utc, reference_vessel_id?, limit<=30}` | 因果截止 `min(ts_utc, as_of_utc)`；按 `(abs(longitudinal_sep_km) ASC, vessel_id ASC)` 排序；**密度分母**取精确裁剪走廊有效长度 `clipped_length_km = min(reach_end_km, center_km+radius_km) - max(reach_start_km, center_km-radius_km)`（若 `<=0` 或 `radius_km==0` 则 `vessel_density_per_km: null`）；公开输出显式返回 **`nearby_vessel_count`**、**`truncated_by_limit`**、**`min_separation_m`**（无邻船时为 `null`）、`vessel_density_per_km`、`nearby_vessels[]`（含 `vessel_id`, `longitudinal_sep_km`）及 **`nearby_zones[]`**（必填 `{zone_id, zone_type, distance_m, contained_vessel_ids}`，其中 `contained_vessel_ids: list[str]` 按字典序排列、在 `ts_utc` 时刻位于该区域内的全部可见 `vessel_id`，空时为 `[]`；当请求传入可选 `reference_vessel_id` 时，同时返回明确绑定 `(reference_vessel_id, ts_utc)` 的 **`reference_vessel_contained: bool`**；无设施返回 `[]`，严禁 `[{}]`）；跨源匹配 `nearby_vessels × candidate_notices` 计入 `work_units`；通告筛选继承 `#11` 点查询、版本与授权语义 |
| **8** | `get_hydromet_series` | `{station_id OR reach_id, window, include_kinds?: ["measured","issued_forecast"], run_id?, model_version?, limit<=200, cursor?}` *(最大窗宽 `168h`)* | 严禁 `post_hoc_reanalysis`（报 `FORBIDDEN_DATA_KIND_IN_REPLAY`）；显式 `run_id` 在 `as_of_utc` 不可见或不存在报错 **`RUN_NOT_VISIBLE_AT_AS_OF`**；省参默认按 `(available_at_utc DESC, issued_at_utc DESC, init_time_utc DESC, run_id DESC)` 选覆盖 `window` 最新可见运行并在 `forecast_run_meta` 披露四时钟；`weather_alerts[]` 按 `available_at_utc <= as_of_utc` 与 `[valid_from, valid_to) ∩ window != ∅` 过滤；`missing_count` 与 `extrema` 按固定站点网格采样基数计算；游标按 `(ts_utc ASC, station_id ASC)`；必返 `records[].cross_current_mps`, `records[].flow_velocity_mps`, `extrema.max_cross_current_mps`, `weather_alerts[].alert_type`, `missing_count`, `staleness_s`, `data_quality_status` |
| **9** | `compute_under_keel_and_air_clearance` | `{vessel_id, reach_id, ts_utc, bridge_id?, forecast_run_id?}` *(水文陈旧上限 `1800s`，船位上限 `900s`)* | 对船档、船位、水文、拓扑实行同一 `as_of_utc` 对齐；`ts_utc > as_of_utc` 时使用钉住可见预报运行（`forecast_run_id` 或默认最新覆盖 `ts_utc` 可见运行）而非实测；多桥未指定 `bridge_id` 报 `AMBIGUOUS_BRIDGE_ID`；分项缺测或陈旧超限时对应指标置 `null`（如 `air_clearance_margin_m: null` 或 `ukc_m: null`）并附 `missing_reasons[]`, `staleness_s`, `data_quality_status: "missing"\|"stale"` |
| **10** | `check_lock_queue_state` | `{lock_id, ts_utc}` *(队列快照陈旧上限 `1800s`)* | 显式双时钟谓词：**`observed_at_utc <= min(ts_utc, as_of_utc)` AND `available_at_utc <= as_of_utc`**；先应用截至 `as_of_utc` 的 `version_events` 剔除已撤回快照，再按统一主序选最新快照；`staleness_s = max(0, ts_utc - observed_at_utc)`；无可见快照时 `data_quality_status: "missing"`（`truncated_by_as_of` 仅由 `ts_utc > as_of_utc` 决定）；`staleness_s > 1800` 返回 **`data_quality_status: "stale"`**（如 `ts_utc=08:00Z`, 最近可见快照 `observed=07:10Z` → `staleness_s=3000, data_quality_status="stale"`）；否则返回 `waiting_upstream_count`, `waiting_downstream_count`, `estimated_wait_min`, `snapshot_ts_utc`, `available_at_utc`, `staleness_s`, `data_quality_status` |
| **11** | `query_active_notices` | `{reach_ids?: string[<=5], corridor_id?, target_window?: {start_utc, end_utc}, ts_utc?, include_superseded?: bool=false, limit<=30, cursor?}` | `ts_utc` 与 `target_window` 互斥（均省默认点查询 `ts_utc = as_of_utc`；`target_window` 校验 `end_utc > start_utc`）：**点查询 `ts_utc=t`** 用 `valid_from_utc <= t < valid_to_utc`（彻底废除 `[t, t)`；`valid_to_utc: null` 表无终止 `+∞`），**区间查询**用 `valid_from_utc < end_utc and valid_to_utc > start_utc`；先依 `notice_events`（事件集 `create \| amend \| supersede \| cancel \| retract`，仅重放 `<= as_of_utc`，同刻 `retract/cancel/supersede > amend > create`）投影状态至 `{active, superseded, cancelled, retracted, expired}`，**`include_superseded=false` 默认活跃集过滤条件固定为仅保留 `status == "active"`**（显式排除 `superseded \| cancelled \| retracted \| expired` 全部 4 类非活跃状态，杜绝 `retracted` 混入返回数组、计数与摘要）；跨页固定排序 **`(valid_from_utc ASC, notice_id ASC)`**；返回当前页 `active_notices[]`, `next_cursor`, `truncated_by_pagination`，及覆盖**完整可见匹配全集**的 `active_notice_count` 与规范化 JSON 排序 SHA-256 `active_set_digest`（空集时 `active_notices: [], active_notice_count: 0, truncated_by_pagination: false, active_set_digest: sha256("[]")`） |
| **12** | `lookup_navigation_rules` | `{corridor_id, zone_type?, topic?, target_utc?, target_window?: {start_utc, end_utc}, vessel_class?, limit<=20}` | 严格按 `available_at_utc <= as_of_utc` 判可见性、按 `target_utc` / `target_window` 判生效适用性（`target_utc` 与 `target_window` 互斥，**仅当两者同时省略时才默认回退点查询 `target_utc = as_of_utc`**）；**`effective_to_utc: null` 表示无终止日期（`+∞`）：点查询 `t < null` 恒为真，区间查询 `null > start_utc` 恒为真**；点查询用 `effective_from_utc <= t < effective_to_utc`，区间查询用 `effective_from_utc < end_utc and effective_to_utc > start_utc`；过滤 `status == "active"`（依统一事件投影排除 `superseded \| cancelled \| retracted \| expired`）、地方特别规定须由权威发布公报元数据直接生成 `approved_by_authority: bool`、`approval_authority: str \| null` 与 `approval_ref: str \| null` 并满足 **`approved_by_authority == true`**（缺失经核验批准文号时 `approved_by_authority = false`，拒绝纳入有效地方执行层并返回 `regulatory_approval_unverified`）、按统一主序选版并绑定 `authority_scope_valid` 与三峡/2025第7号公告三段目标时刻切换（含 `2025-05-12T12:00:00+08:00` 至 `2030-05-12T12:00:00+08:00` 五年期）及 `regulatory_version_unverified` 规则；返回 `version_id`, `doc_ref`, `article_ref`, `approved_by_authority`, `approval_authority`, `approval_ref`, `signed_at_utc`, `source_published_at_utc`, `effective_from_utc`, `effective_to_utc`, `zone_rules`, `exempt_conditions`, `inherited_exceptions[]`, `precedence_rank` |
| **13** | `simulate_lock_and_reach_queue` | `{control_plan: ControlAction[<=40], horizon_min<=360, forecast_run_id?}` *(仅 `L3 with_preview`；`max_sim_steps=5000`)* | 非 `L3 with_preview` 返回 `TOOL_DISABLED_BY_MODE`；仅基于 `as_of_utc` 可见快照、公开可见预报与规则推演；动作数组与 **`#14` 逐字段共享 `ControlAction` Schema**；前 5 次含非法动作/参数时扣减 `validation_budget -= 1`（第 5 次返回校验错误且 `budget_remaining.validation_budget == 0`，合法调用不扣，第 6 次起报 `VALIDATION_BUDGET_EXHAUSTED` 且余额保持 `0`）；步数或工作单元超限原子中止报 `SIMULATION_LIMIT_EXCEEDED` / `RECORD_SCAN_BUDGET_EXHAUSTED` 并原样返回调用前 `budget_remaining`；返回 `visible_conflict_count`, `estimated_max_queue_len`, `min_observed_margin_m`, `sim_steps_used`, `pinned_forecast_run_id`, `available_forecast_runs[]` |
| **14** | `submit_operational_decision` | `{level, idempotency_key?, payload}` *(封闭按层 Schema + `max_payload_bytes=65536`；全模式含 `#14`)* | 按 §3.1 线性化优先级判定：`LOCKED` 且同规范化 `payload_sha256` 重放直接返回原回执（`idempotent_replay: true`，**不扣已耗尽预算**）；不同载荷报 `SUBMISSION_CONFLICT`；`OPEN` 下前 5 次参数/Schema 校验失败扣 `validation_budget -= 1` 且不落锁（第 5 次返回校验错误且 `budget_remaining.validation_budget == 0`，第 6 次起报 `VALIDATION_BUDGET_EXHAUSTED` 且余额保持 `0`）；首次合法即原子落锁 `LOCKED`，此后 `#1–#13` 一律报 `SESSION_LOCKED` |

### 3.3 14 工具在同一 `as_of_utc` 下的源版本选择矩阵
- **按 `available_at_utc <= as_of_utc` + `version_events` + 统一主序 `(available_at_utc DESC, observed_at_utc/effective_from_utc DESC, version_seq DESC, version_id DESC)` 选版**：`#1`（`static_versions`）、`#5`（`waterway_topology`）、`#11`（`navigation_notices` + `notice_events`）、`#12`（`regulation_clauses`）。
- **按 `observed_at_utc <= as_of_utc` & `available_at_utc <= as_of_utc` 截断观测点，或按 `available_at_utc <= as_of_utc` 选预报运行**：`#2`、`#3`、`#4`、`#6`、`#7`（`ais_tracks.records`；`#4/#6/#7` 叠加 `<= min(ts_utc, as_of_utc)`）、`#8`（`hydromet_timeseries` 实测流 + `available_at_utc <= as_of_utc` 固定 `run_id` 预报流）、`#10`（`lock_queue_snapshots` 叠加 `<= min(ts_utc, as_of_utc)`）。
- **跨源同刻一致对齐与隔离预演**：`#9` 联合对齐 `#1`、`#5`、`#6`、`#8` 在同一 `as_of_utc` 下的截断快照；`#13` 消费 `#1–#12` 在同一 `as_of_utc` 下的公开可见快照与规则视图。
- **`#14` 提交工具会话上下文继承**：`submit_operational_decision` 继承同一 `(scenario_id, as_of_utc, snapshot_version)` 会话上下文与锁态校验载荷，**不执行外部数据源选源**。

---

## 4. L1 / L2 / L3 题型契约、证据链与确定性 Verifier

### 4.1 `PublicTaskCard`、封闭提交 Schema 与状态机（A2 契约）
```json
// PublicTaskCard（白名单投影：按层与实验模式显式声明许可工具集与题级允许字段）
{
  "task_id": "RB_T_0042",
  "level": "L2",
  "mode": "standard",
  "corridor_id": "CORR_CJ_JIANGSU",
  "as_of_utc": "2026-04-12T08:00:00Z",
  "prompt": "截至当前时刻，分析 VES_9a31 在 RCH_03（02:00Z–07:30Z）运行状态与低频发报现象的成因，给出决策建议及可验证证据链。",
  "allowed_tools": ["#1", "#2", "#3", "#4", "#5", "#6", "#7", "#8", "#9", "#10", "#11", "#12", "#14"],
  "budgets": { "max_tool_calls": 15, "max_record_scans": 4000, "validation_budget": 5 },
  "output_schema_ref": "L2Payload_v03"
}
```
- **按层/模式许可集合**：`L1` 与 `L2` 运行于 `standard` 模式，许可 `["#1".."#12", "#14"]`；`L3 (with_preview)` 许可 `["#1".."#14"]`；`L3 (no_preview)` 许可 `["#1".."#12", "#14"]`（禁用 `#13`）。全模式统一初始 `validation_budget = 5`（`#14` 参数/Schema 校验失败或 `#13` 非法预演各扣 `1`，合法调用不扣，归零拒绝新提交/非法预演）。
- **#14 按层封闭提交 Schema 与共享 `ControlAction`（均设 `"additionalProperties": false`、`max_payload_bytes = 65536`）**：
  - **共享 `ControlAction` Schema（`#13.control_plan[]` 与 `#14.L3Payload.actions[]` 逐字段完全共享）**：
    `{ "vessel_id": string(pattern="^(?:VES|ANON)_[A-Za-z0-9_-]+$"), "action_type": enum("TRANSIT_LOCK","WAIT_AT_ANCHORAGE","SPEED_ADJUST","HOLD_BEFORE_BRIDGE","REROUTE_BRANCH"), "target_facility_id": string|null(maxLength=64), "start_utc": date-time, "end_utc": date-time(>start_utc), "speed_kn"?: number|null(0.0..30.0), "anchorage_id"?: string|null(maxLength=64), "target_branch_id"?: string|null(maxLength=64) }`（`additionalProperties: false`）。
  - **`L1Payload`**：`{ "answers": { "<field>": { "value": number|integer|string|string[]|boolean|null, "unit"?: string(maxLength=32), "evidence": [{ "tool_call_id": string(maxLength=64), "json_pointer": string(maxLength=256) }](1..16) } }, "abstain_reason"?: string|null(maxLength=512) }`——其中 `<field>` 受题级 `PublicTaskCard.allowed_answer_fields` 严格 allowlist 约束（未列入字段或多余字段直接判校验失败）。
  - **`L2Payload`**：`{ "reason_code": <L2ReasonEnum>, "secondary_reason_codes": [<L2ReasonEnum>](0..8), "escalation_decision": enum("clear_benign","monitor","human_review","escalate_alert"), "uncertainty": enum("low","medium","high","insufficient_evidence"), "evidence_assertions": [{ "tool_call_id": string(maxLength=64), "json_pointer": string(maxLength=256), "observed_value": scalar|scalar[], "claim_role": enum("supporting","refuting","gap_acknowledgment") }](1..32) }`。
  - **`L3Payload`**：`{ "schedule_status": enum("passable_schedule_found","safe_hold_only","escalate_insufficient_evidence"), "actions": ControlAction[](0..40), "evidence_refs"?: [{ "tool_call_id": string(maxLength=64), "json_pointer": string(maxLength=256), "claim_role"?: enum("supporting","refuting","gap_acknowledgment") }](0..32) }`（其中每项 `additionalProperties: false`；当 `schedule_status == "escalate_insufficient_evidence"` 时，`actions` 必为 `[]`、`evidence_refs` 非空且至少一项、且每条缺证指针的 `claim_role` **必填并须为 `"gap_acknowledgment"`**）。
- **幂等与会话锁定状态机（服从 §3.1 统一互斥锁与判定优先级）**：
  - 每次 `run_id` 初始态为 `OPEN`。在会话级互斥锁保护下，若已 `LOCKED`：同规范化 `(level, payload)` `payload_sha256`（及已绑 `idempotency_key`）的 `#14` 重放直接返回原中性回执（`idempotent_replay: true`，**不检查亦不扣减已耗尽预算**）；不同载荷的 `#14` 返回 **`SUBMISSION_CONFLICT`**；`#1–#13` 返回 **`SESSION_LOCKED`**。
  - `OPEN` 态下先校验模式白名单与预算，再按 `level == PublicTaskCard.level`（不符报 `LEVEL_MISMATCH`）与封闭 Schema 校验；失败则 `validation_budget -= 1` 并保持 `OPEN`，首次成功即持久化 `submission_id` 与 `payload_sha256` 并原子切入 **`LOCKED`**。
> **反泄密基线验证**：Phase 2a 须运行 `no_tools`、`public_card_only` 与确定性 `rule_baseline` 基线，确认盲猜或仅靠公开题卡元数据无法突破随机/先验弃权水平。

### 4.2 L1（时空取数与态势感知）Verifier（RFC 6901 兼容与全集证明）
- **真值绑定结构（严禁通配符与单元素冒充全集）**：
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
          {
            "tool": "query_active_notices",
            "required_pointers": ["/active_notices", "/active_notice_count", "/active_set_digest"],
            "extract": "map(.notice_id)",
            "require_full_pagination_and_digest": true,
            "reach_id": "RCH_03"
          }
        ]
      }
    ]
  }
  ```
- **确定性核验规则**：
  1. **RFC 6901 严格解析与集合全集/空集证明**：所有指针必须符合 RFC 6901（支持 `""`, `"/field"`, `"/array/0/field"` 与 `~0`/`~1` 转义），严禁 `*` 通配符，**并明令禁止用 `/active_notices/0/notice_id` 等单元素指针替代集合证明**。证明**完整生效通告集合**时，必须联合绑定 `/active_notices`、`/active_notice_count` 与 `/active_set_digest`（规范化 JSON 排序 `(valid_from_utc ASC, notice_id ASC)` 后 UTF-8 SHA-256 摘要；若 `truncated_by_pagination == true`，必须提交覆盖后续全部 `next_cursor` 页的 `tool_call_id` 证据）；证明**空集合**时，必须绑定 `/active_notices == []`、`/active_notice_count == 0`、`truncated_by_pagination == false` 且 `/active_set_digest == sha256("[]")`（`4f53cda...`）。
  2. **三方数值容差比对逻辑**：对提交答案 `pred`（单位归一化为 `pred_norm`），Verifier 先用标准 RFC 6901 解析器提取 `val_ev`（若声明 `derivation_ref`，则由同一注册确定性函数在 `S(scenario_id, as_of_utc, snapshot_version)` 上计算 `val_ev` 与 `gold`，消除漂移），**强制同时满足全部三项容差不等式**：
     1. **`|pred_norm - gold| <= max(abs_tol, rel_tol * |gold|)`**
     2. **`|pred_norm - val_ev| <= max(abs_tol, rel_tol * |val_ev|)`**
     3. **`|val_ev - gold| <= max(abs_tol, rel_tol * |gold|)`**
     确保即便出现如 `gold=1.85, val_ev=1.93, pred_norm=1.89` 的镜像反例亦被显式拒绝。同时拒绝 `NaN`/`Inf`/`null` 混同 `0.0`；缺指针或指向错实体/错时窗判 0 分（`E2 Grounding/Evidence Error`）。
  3. **统一质量状态与许可/降级规则（`data_quality_status`）**：全系统统一使用 `data_quality_status ∈ {"good", "suspect", "stale", "missing"}`。`truncated_by_as_of == true` 属公开边界截断，不扣分；`missing` 或有效观测数为 `0` 时，期望提交 `value = null` 与 `abstain_reason`（捏造有限数值判 0 分）；`stale` 在安全关键净空/UKC 题目中亦要求 `value = null` + `abstain_reason`；`suspect` 仅当题目明确考察原始可疑读数且同步引用 `data_quality_status` 时方可采信数值，否则须声明质量警示或弃权。

### 4.3 L2（运行诊断与合规研判）Verifier 与逐元组联合组合规则
- **完全封闭的 `L2ReasonEnum` 与质量降级**：`L2ReasonEnum` 为严格封闭的 **21 项有限集合**（严禁使用未列名原因码）：
  - *外生限制、法规与速度基准（6 项）*：`EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT`, `OMITTED_ACTIVE_NOTICES`, `REGULATORY_CONFLICT_HUMAN_REVIEW`, `regulatory_version_unverified`, `SPEED_BASIS_UNKNOWN`, `SPEED_BASIS_CONFLICT`；
  - *运行异常与物理/合规违例（7 项）*：`ais_gap_midchannel`, `clearance_insufficient`, `ukc_insufficient`, `hazmat_restriction_violation`, `routing_scheme_violation`, `speed_limit_violation`, `unexplained_midchannel_stop`；
  - *良性对照合规（7 项）*：`benign_anchorage_waiting`, `benign_bridge_slowdown`, `benign_regulatory_compliant`, `benign_notice_compliant`, `benign_channel_reroute_compliant`, `benign_routing_scheme_compliant`, `benign_fog_anchorage_shelter`；
  - *证据缺口（1 项）*：`insufficient_evidence`。
  `data_quality_status == "missing"` 或 `"stale"` 时不接受“安全放行 / `clear_benign`”，须落入对应缺证兼容元组；`suspect` 不可作为无保留 `clear_benign` 唯一依据，须附带次因或保守转 `human_review`。
- **缺证通过机制**：当关键水文/船位/闸室数据缺失或陈旧超限时，真值元组许可 `uncertainty = "insufficient_evidence"` + `escalation_decision = "human_review"`，对应证据组仅校验可观测缺失/陈旧指针（如 `#8 /missing_count > 0` 或 `#6 /data_quality_status == "stale"`）及 `claim_role == "gap_acknowledgment"`，不强迫正向测量断言。
- **逐元组联合校验公式（废除边缘集合独立核对）**：
  真值包含 `compatible_judgments` 元组列表，**每个元组 $T$ 独立绑定** `{primary_reason, escalation_level, uncertainty_band, required_secondary_reasons, allowed_secondary_reasons, forbidden_secondary_reasons, allowed_quality_states, evidence_assertion_groups}`；Agent 必须**在同一元组 $T$ 内同时命中全部裁决字段、次因集合边界、`claim_role` 及对应证据断言组**方可通过：
  $$\text{L2\_pass} = \text{schema\_ok} \land \bigvee_{T \in \text{compatible\_judgments}} \Big[ (r_1 = T.\text{primary\_reason}) \land (e = T.\text{escalation\_level}) \land (u = T.\text{uncertainty\_band}) \land (T.\text{req\_sec} \subseteq R_2 \subseteq T.\text{req\_sec} \cup T.\text{allow\_sec}) \land (R_2 \cap T.\text{forbid\_sec} = \emptyset) \land \bigwedge_{g \in T.\text{evidence\_assertion\_groups}} \bigvee_{v \in g.\text{variants}} \text{VerifyVariant}(v, T.\text{allowed\_quality\_states}) \Big]$$
  其中任何错误次因（落入 `forbidden_secondary_reasons` 或超出 `allowed_secondary_reasons`）直接导致该元组不匹配；`VerifyVariant` 逐条核验：(1) 调用 `status == "ok"` 且工具在 `v.allowed_tools` 中；(2) 实体/设施/时段参数匹配；(3) 质量门控满足 `T.allowed_quality_states`（仅允许 `good`，或缺证分支允许 `missing`/`stale`）；(4) 规则/通告适用性（`available_at_utc <= as_of_utc`、授权校验 `authority_scope_valid` 及未撤销/替代）；(5) RFC 6901 取真无 `KeyError` 且 `claim_role`（`supporting | refuting | gap_acknowledgment`）与该证据组预期语义一致。
- **三组 L2 精炼金例（含空间包含 + 因果适用双绑定）**：
  1. **例 (a) 同值错上下文反例**：Agent 指向 `#6 /inside_anchorage_id`，指针返回值确为 `"ANC_UP_01"`，但该 `call_03` 查询的是无关船舶 `VES_9999` 或错误时刻 → 实体/时段校验失败，判 `E2` 0 分。
  2. **例 (b) 合法替代证据路径（强制船舶身份空间包含 + 因果绑定，拒绝裸共现）**：证明船舶合规待泊，既可通过变体 A（`#6 /inside_anchorage_id == "ANC_UP_01"` + `#10 /waiting_upstream_count == 4` + `#1 /declared_dest_node` 与船闸放行待泊条件因果匹配），也可通过变体 B（`#7 /nearby_zones/0/zone_id == "ANC_UP_01"` 且**目标 `vessel_id` 存在于 `#7 /nearby_zones/0/contained_vessel_ids`** 或传入 `reference_vessel_id` 时满足 **`#7 /nearby_zones/0/reference_vessel_contained == true`** + `#2 /nav_status_dist/at_anchor >= 0.9` + `#10 /waiting_upstream_count == 4` + `#1 /declared_dest_node` 与题级可见适用证据如船闸方向/放行待泊条件/当前通航限制因果匹配）。仅有 `#7 /nearby_zones/0/zone_id`、`declared_dest_node` 与 `waiting_upstream_count` 的裸共现或无船舶身份包含证明均不能通过。
  3. **例 (c) 同现象（45 分钟 AIS 静默）三联配对**：
     - *良性对照*：`#6 /inside_anchorage_id == "ANC_UP_01"` + `#10 /waiting_upstream_count == 4` + `#1 /declared_dest_node == "LOCK_01"`（`claim_role: "supporting"`）→ `benign_anchorage_waiting`, `clear_benign`；
     - *真实异常*：`#6 /inside_anchorage_id == null`（主航道中段）、`#3 /max_gap/dt_s == 2700`、`#8 /extrema/max_cross_current_mps == 0.2` → `ais_gap_midchannel`, `escalate_alert`；
     - *缺证分支*：`#6 /data_quality_status == "stale"`（`staleness_s == 3600`）+ `#8 /missing_count == 24`（`claim_role: "gap_acknowledgment"`）→ `insufficient_evidence`, `human_review`。

### 4.4 L3（全舰队硬门控、互斥效用公式与可复算黄金例）

#### 4.4.1 全舰队硬约束、区间语义与未服务惩罚闭环
1. **固定全船集、任务目标与永久滞留/默认推进规则**：
   - 每题声明全舰队 `fleet = [VES_1, ..., VES_N]`，每艘船显式绑定任务目标 `goal_type in {"transit_to_node", "pass_lock", "safe_hold"}` 与目标截止时刻（默认 `horizon_end = as_of_utc + horizon_min`）。目标完成时刻满足 **`t_complete <= horizon_end`（闭区间含端点）** 即计入已服务（`unserved_penalty_min = 0`）。
   - **未服务惩罚与 `safe_hold` 持续驻留及额外延误口径**：对 `goal_type in {"transit_to_node", "pass_lock"}` 的船舶，**仅停泊在安全锚地而至 `horizon_end` 仍未完成过闸/通行目标的，仍计入全额未服务惩罚** `unserved_penalty_min = priority_weight * (horizon_min + 120.0)`；仅当 `scenario_mode == "safe_hold_only"` 或 `goal_type == "safe_hold"` 时，船舶**自抵达/入泊起持续驻留封区外合法可达锚地直至 `horizon_end`** 方满足驻留判据并免除通行惩罚。**`safe_hold_only == true` 任务计量的是超出强制封航期以外的额外不当延误（`excess_delay_min`）**：船舶依法在封航区外合法锚地全程待泊产生的必要驻留时间不计作延误（如全线封航场景中 `delay_ref = 0.0 min`、`max_acceptable_delay_min = 0.0 min`）。
   - **缺省动作与部分动作后续推进规则**：完全未出现在 `actions` 中的船舶，或仅给出了前置动作但 `end_utc` 后缺失后续抵达目标动作的船舶，自初态或最后已提交动作的 `end_utc` 起按可见初速/方向沿既定航路执行**确定性默认推进**（不主动待泊或让行），若闯入封航区或与他船占用区间重叠则触发硬违例。
2. **设施半开区间、同刻排序、容量与未知危化边界**：
   - **半开占用区间 `[t_start, t_end)`**：船闸、航段与锚地泊位均采用左闭右开区间，`t_end_1 == t_start_2` 不重叠。
   - **同刻事件确定性排序**：同一时间戳 `t` 按 `(1) 离泊/出闸完成释放 -> (2) 通告/水文状态切换生效 -> (3) 新进入请求` 顺序执行；同刻抢占同一容量为 1 的设施触发 `SIMULTANEOUS_RESOURCE_CONFLICT`。
   - **锚地与闸室排布约束**：锚地任一时刻占用数 `<= max_berths` 且遵守 `hazmat_allowed`；单闸次满足 `count <= max_vessels_per_lockage`、总船长含纵向安全间距 `<= length_m`、最大船宽 `<= width_m - lateral_margin_m`、全船同向、`sill_depth_m - vessel.draught_m >= min_sill_ukc_m`；存在 `tanker_hazmat` 或 `hazmat_declared in {"flammable","toxic","explosive"}` 且 `allow_hazmat_mixing == false` 时禁止与其他船舶混闸。
   - **`hazmat_declared == "unknown"`、关键安全数据缺失处理及 `escalate_insufficient_evidence` 证据适配与唯一得分终态**：存在危化隔离或净空/UKC 关键约束且关键安全数据缺失或陈旧超限时，禁止静默当作安全放行；若全舰队无安全可行解，唯一合规提交为 **`schedule_status = "escalate_insufficient_evidence"`、`actions = []` 且 `evidence_refs` 非空并每条缺证指针均绑定 `claim_role == "gap_acknowledgment"`**。该提交绕过“非 `safe_hold_only` 空计划得 0”门控，转入按 L2 `VerifyVariant` 规则核验的缺证证据裁决（校验工具状态、实体/时段匹配、`missing`/`stale` 质量状态与合法 RFC 6901 指针），得到唯一确定性裁决：
     - 真值为缺证场景且 `evidence_refs` 命中真实缺测/陈旧工具指针（`claim_role == "gap_acknowledgment"`）→ **`hard_gate = 1, feasible = 1, utility_score = 1.0`**；
     - 真值为缺证场景但缺失 `claim_role == "gap_acknowledgment"` 或指针无效/不命中 → **`hard_gate = 0, feasible = 0, utility_score = 0.0`**；
     - 真值为可解场景（`passable_schedule_found` / `safe_hold_only`）却提交 `escalate_insufficient_evidence`（假拒答）→ **`hard_gate = 0, feasible = 0, utility_score = 0.0`**；
     - 未校验安全强行排班 → **`hard_gate = 0, feasible = 0, utility_score = 0.0`**。

#### 4.4.2 零重叠、原始上限优先、精确有理数零跳变的 L3 互斥分段效用公式
统一时间公差 **`tol_time_min = 0.5` min**（全部阈值均以**分钟**计量）。延误时间均基于量化秒/毫秒以**精确有理数（`Fraction` / 定点 `Decimal`）**判定，**废除满分边界与插值锚点之间的 `eps_float` 偏移**（两者严格共用同一锚点 $t_{\text{full}}$）。题库 CI 强制参数不变式：**`delay_ref >= 0`** 且 **`max_acceptable_delay_min >= delay_ref`**（不合法配置在 CI 阶段拒绝入库；对于非严格零宽度截止题，CI 进一步要求 **`max_acceptable_delay_min >= delay_ref + 2 * tol_time_min`** 以保证斜率良态）。令**有效满分阈值**与**A 档统一上限终点**分别为：
$$t_{\text{full}} = \min(\text{delay\_ref} + \text{tol\_time\_min},\ \text{max\_acceptable\_delay\_min}), \qquad \text{endpoint\_A} = \min(\text{delay\_fcfs},\ \text{max\_acceptable\_delay\_min})$$
（原始上限 `max_acceptable_delay_min` 统一覆盖包括 A 档在内的全部档位：当 `delay_ref = delay_fcfs = max_acceptable_delay_min = 45` 时，$t_{\text{full}} = 45$，`delay_agent = 45.25 > 45` 严格得 **`0.0`**；当 `cap < d < delay_fcfs` 时，$\text{endpoint\_A} \le \text{cap} < d$，同样严格得 **`0.0`**，对一切合法配置 `cap >= ref` 与 `d > cap` 得分恒为 `0`。）设 $d = \text{delay\_agent}$ 为仿真器重算后的全舰队加权总延误（含 `unserved_penalty_min`；`safe_hold_only == true` 时取 `excess_delay_min`）。
1. **硬门控与缺证分流**：若存在任意硬违例、或非 `safe_hold_only` 且非 `escalate_insufficient_evidence` 下提交空计划（`actions == []`）、或计划被拒，一律 **`hard_gate = 0, feasible = 0, utility_score = 0.0`**；`escalate_insufficient_evidence` 严格按 §4.4.1 第 2 款第 4 条裁决 `0/1` 终态。
2. **可行方案（`hard_gate = 1, feasible = 1`）严格互斥四档全连续零跳变衰减（取消 C 档 `0.6` 地板跳变；可行性救援信用由独立 0/1 `hard_gate` / `L3_Feasibility_Rate` 衡量，`L3_Utility` 专注连续延误效率）**：
   - **A 档**（`not safe_hold_only AND fcfs_feasible AND endpoint_A > t_full`）：
     $$\text{utility\_score} = \begin{cases} 1.0, & d \le t_{\text{full}} \\ \dfrac{\text{endpoint\_A} - d}{\text{endpoint\_A} - t_{\text{full}}}, & t_{\text{full}} < d < \text{endpoint\_A} \\ 0.0, & d \ge \text{endpoint\_A} \end{cases}$$
     *(在 $d = t_{\text{full}}$ 左右极限恒为 `1.0`、在 $d = \text{endpoint\_A}$ 左右极限恒为 `0.0`，彻底消除 `1 -> 0.4999995` 跳变，且确保 `d > max_acceptable_delay_min` 恒得 `0.0`。)*
   - **B 档**（`safe_hold_only OR (fcfs_feasible AND endpoint_A <= t_full)`）：
     - 若 `max_acceptable_delay_min > t_full`：
       $$\text{utility\_score} = \begin{cases} 1.0, & d \le t_{\text{full}} \\ \dfrac{\text{max\_acceptable\_delay\_min} - d}{\text{max\_acceptable\_delay\_min} - t_{\text{full}}}, & t_{\text{full}} < d < \text{max\_acceptable\_delay\_min} \\ 0.0, & d \ge \text{max\_acceptable\_delay\_min} \end{cases}$$
     - 否则（`max_acceptable_delay_min == t_full`，显式声明为**零宽度严格截止阈值**）：
       $$\text{utility\_score} = \begin{cases} 1.0, & d \le \text{max\_acceptable\_delay\_min} \\ 0.0, & d > \text{max\_acceptable\_delay\_min} \end{cases}$$
   - **C 档**（`not safe_hold_only AND not fcfs_feasible AND max_acceptable_delay_min > t_full`）：
     $$\text{utility\_score} = \begin{cases} 1.0, & d \le t_{\text{full}} \\ \dfrac{\text{max\_acceptable\_delay\_min} - d}{\text{max\_acceptable\_delay\_min} - t_{\text{full}}}, & t_{\text{full}} < d < \text{max\_acceptable\_delay\_min} \\ 0.0, & d \ge \text{max\_acceptable\_delay\_min} \end{cases}$$
     *(在固定 `delay_ref = 45, max_acceptable_delay_min = 90` 下，$t_{\text{full}} = 45.5$：$d = 45.5 \to 1.0$，$d = 75 \to 15/44.5 \approx 0.337079$，$d = 90 \to 0.0$，$d = 90.001 \to 0.0$，在 $[0, +\infty)$ 上对 $d$ 全局连续单调非增、彻底消除 `0.6 -> 0` 及满分端跳变。)*
   - **D 档**（`not safe_hold_only AND not fcfs_feasible AND max_acceptable_delay_min == t_full`）：
     $$\text{utility\_score} = \begin{cases} 1.0, & d \le \text{max\_acceptable\_delay\_min} \\ 0.0, & d > \text{max\_acceptable\_delay\_min} \end{cases}$$
     *(客观注明：当 `max_acceptable_delay_min == t_full` 进入 D 档或 B 档零宽度分支时为显式零宽度严格硬截止，不作跨档退化点连续性虚称。)*
3. **更优可行解封顶与审计标记**：若 Agent 找到更优可行解（`delay_agent < delay_ref - tol_time_min`），效用封顶 **`1.0`**；若 `ref_kind == "certified_milp_optimal"`，同时触发 **`SOLVER_AUDIT_FLAG`** 复核求解器与仿真器约束口径。

#### 4.4.3 完整可复算 L3 黄金例与正反对照例（全物理/几何夹具闭合）
- **可回放场景输入**（`as_of_utc = 2026-06-15T06:00:00Z`，时域 `120 min`，即 `[06:00Z, 08:00Z)`，基准面 `Wusong_1954`）：
  - **航段与水深参数**：沿下行里程递增；航段参考基准水位 `reference_zero_level_datum_m = 4.00 m`、维护水深 `maintained_depth_m = 3.50 m`、航段最小富余水深 `min_reach_ukc_m = 0.50 m`。
  - **拓扑与设施几何**：
    - 上游待闸锚地 **`ANC_UP`**（`km 100.8`，位于 `LOCK_01` 上游，进闸转移时间 `0 min`，`max_berths = 2`，`hazmat_allowed = true`）；
    - 单线船闸 **`LOCK_01`**（`km 101.0`，`length_m = 180.0 m`, `width_m = 23.0 m`, `longitudinal_safety_gap_m = 15.0 m`, `lateral_margin_m = 2.0 m`, `sill_elev_m = 0.00 m`, `min_sill_ukc_m = 0.50 m`, `cycle_duration_min = 30`, `clearance_buffer_min = 10`, `max_vessels_per_lockage = 1`, `allow_hazmat_mixing = false`）；
    - 下游桥梁 **`BRG_D`**（`km 103.0`，`deck_bottom_elev_m = 13.50 m`, `required_safety_margin_m = 1.00 m`, `navigable_span_width_m = 120.0 m`, `lateral_safety_margin_m = 10.0 m`；`LOCK_01` 至 `BRG_D` 下行航行 `10 min`）；
    - 下游锚地 **`ANC_D`**（`km 105.0`，仅服务下行过桥后船舶，距 `BRG_D` 下行航行 `10 min`，`max_berths = 2`, `hazmat_allowed = true`）。
  - **水文预报四时钟（`issued_forecast`, `run_id = RUN_HYD_0600`, `model_version = "ecmwf_ifs_025"`, `init_time_utc = 2026-06-15T00:00:00Z`, `issued_at_utc = 2026-06-15T05:40:00Z`, `available_at_utc = 2026-06-15T05:50:00Z`, `target_window = [2026-06-15T06:00:00Z, 2026-06-15T08:00:00Z)`, `water_level_uncertainty_m = 0.05 m`）**：`[06:00Z, 06:50Z)` 水位 `5.20 m`（有效水深 `4.70 m`、闸槛水深 `5.20 m`、桥梁可用净空 `8.30 m`）；`[06:50Z, 08:00Z)` 洪峰涨至 `6.20 m`（有效水深 `5.70 m`、闸槛水深 `6.20 m`、桥梁可用净空 `7.30 m`）。
  - **固定全船集与全尺寸夹具**：
    - `VES_01`（`cargo`, `hazmat_declared = "none"`, 布尔等价 `hazmat = false`, `loa_m = 85.0`, `beam_m = 14.0`, `draught_m = 2.80`, `air_draught_m = 6.00`, `dynamic_squat_allowance_m = 0.30`, `cross_track_offset_m = 0.0`, 权重 `w_1 = 1.0`）：自 `ANC_UP`（`km 100.8`）下行过 `LOCK_01`（`goal = pass_lock(LOCK_01)`），**`06:00Z` 先到** `LOCK_01` 上游闸口。
    - `VES_02`（`tanker_hazmat`, `hazmat_declared = "flammable"`, `loa_m = 95.0`, `beam_m = 15.0`, `draught_m = 3.00`, `air_draught_m = 7.10`, `dynamic_squat_allowance_m = 0.30`, `cross_track_offset_m = 0.0`, 权重 `w_2 = 1.5`）：自上游来船经 `ANC_UP`、`LOCK_01` 与 `BRG_D` 至 `ANC_D`（`goal = transit_to_node(ANC_D)`），**`06:05Z` 后到** `LOCK_01` 上游闸口。
- **FCFS 基线复算（严格按到达先后：`VES_01` 06:00Z < `VES_02` 06:05Z）**：
  - `VES_01` 占闸 `[06:00Z, 06:30Z)`；清空 `[06:30Z, 06:40Z)`；`VES_02` 于 `ANC_UP` 等待 `35 min` 后占闸 `[06:40Z, 07:10Z)`，再航行 `10 min` 于 **`07:20Z`** 抵 `BRG_D`。此时水位 `6.20 m`，`conservative_margin = (13.50 - 6.20 - 7.10) - 0.05 = 0.15 m < 1.00 m` → 触发 **`AIR_CLEARANCE_VIOLATION`**（`fcfs_feasible = False`, `hard_gate = 0`, `utility_score = 0.0`；完整终态为 `VES_02` 未完成 `transit_to_node(ANC_D)`，记待闸 `1.5*35 = 52.5 min` + 未服务惩罚 `1.5*(120+120) = 360.0 min` = `412.5 min`）。
- **Witness 解复算（分支 C，`ref_kind = "enumerated_2vessel_optimal"`——2 船离散闸次全枚举核验（2! = 2 排列与待泊组合），`max_acceptable_delay_min = 90.0`）**：
  - `VES_01` 于 `ANC_UP`（`km 100.8`）待泊 `[06:00Z, 06:45Z)`（延误 `45.0 min`，出泊即入闸转移 `0 min`）；`VES_02` 抵达即过闸 `[06:05Z, 06:35Z)`（延误 `0.0 min`），经 `10 min` 于 **`06:45Z`** 过 `BRG_D`（落入 `[06:00Z, 06:50Z)`，水位 `5.20 m`，`conservative_margin = (13.50 - 5.20 - 7.10) - 0.05 = 1.15 m >= 1.00 m`；横向半宽占用 `15.0/2 + 0.0 = 7.50 m <= 120.0/2 - 10.0 = 50.0 m`），`06:55Z` 抵 `ANC_D`（`<= 08:00Z`）；`LOCK_01` 清空 `[06:35Z, 06:45Z)` 后，`VES_01` 于 `[06:45Z, 07:15Z)` 完成过闸（`<= 08:00Z`）。
  - 全硬约束逐项复算：闸室尺寸 `VES_01` (`85+15=100<=180`, `14<=21`) / `VES_02` (`95+15=110<=180`, `15<=21`)；航段 UKC（低水位 `VES_01`: `4.70-2.80-0.30=1.60 >= 0.50`, `VES_02`: `4.70-3.00-0.30=1.40 >= 0.50`）；闸槛 UKC（低水位 `VES_01`: `5.20-2.80=2.40 >= 0.50`, `VES_02`: `5.20-3.00=2.20 >= 0.50`；高水位 `VES_02` 仍未高水位通行，仅参考 `6.20-3.00=3.20 >= 0.50`）。加权延误 `delay_ref = 1.0*45.0 + 1.5*0.0 = 45.0 min`，`utility_score = 1.0`。
- **漏船双对照与 3 个完整夹具正反例校验**：
  1. *漏写 `VES_02` 动作双完整对照*（均基于确定性默认推进语义，`VES_02` `06:05Z` 到达未待泊直接入闸 `[06:05Z, 06:35Z)`）：
     - **对照 (a) 保留 FCFS `VES_01` 动作**：提交 `{actions: [{VES_01, TRANSIT_LOCK, LOCK_01, 06:00Z, 06:30Z}]}`（省略 `VES_02`）→ `VES_02` `[06:05Z, 06:35Z)` 与 `VES_01` `[06:00Z, 06:30Z)` 发生物理重叠，触发 **`LOCK_CAPACITY_VIOLATION`**（`hard_gate = 0, utility_score = 0.0`）；
     - **对照 (b) 保留 Witness `VES_01` 动作**：提交 `{actions: [{VES_01, WAIT_AT_ANCHORAGE, ANC_UP, 06:00Z, 06:45Z}, {VES_01, TRANSIT_LOCK, LOCK_01, 06:45Z, 07:15Z}]}`（省略 `VES_02`）→ `VES_02` 默认 `06:05Z` 入闸 `[06:05Z, 06:35Z)`、清空至 `06:45Z`、`06:45Z` 过桥、`06:55Z` 抵 `ANC_D`，与 `VES_01` `[06:45Z, 07:15Z)` 恰好不重叠且满足全部约束（`feasible = 1, delay = 45.0, utility_score = 1.0`；如实按确定性物理仿真语义判定）。
  2. *反例 1（全线封航与封区外合法锚地，固定 B 档驻留口径）*：生效 `CLOSURE` 覆盖 **`km 101.0–104.5`（含 `LOCK_01` 与 `BRG_D`）** 时域 `[06:00Z, 08:00Z)`（**`safe_hold_only = true, delay_ref = 0.0 min, max_acceptable_delay_min = 0.0 min`**，`t_full = 0.0`），封区外上游锚地 `ANC_UP`（`km 100.8`, `max_berths = 2`, `hazmat_allowed = true`）对两船合法可达。提交空计划 `{actions: []}` 时两船默认推进闯入封航区触发硬违例（`hard_gate = 0, utility_score = 0.0`）；提交 `{WAIT_AT_ANCHORAGE(VES_01, ANC_UP, 06:00Z, 08:00Z), WAIT_AT_ANCHORAGE(VES_02, ANC_UP, 06:05Z, 08:00Z)}` 持续驻留至 `horizon_end` 时，必要驻留不计作延误，得 `excess_delay_min = 0.0 <= 0.0`（精确有理数/定点数零宽度截止判定），严格通过 B 档得 **`hard_gate = 1, utility_score = 1.0`**。
  3. *反例 2（同刻抢占冲突）*：调度 `VES_01` 与 `VES_02` 同时于 `06:05Z` 进闸 → 触发 `SIMULTANEOUS_RESOURCE_CONFLICT`（`feasible = 0`）。
  4. *正例 3（分支 A 统一上限覆盖与永久滞留陷阱）*：若无洪峰（全程水位 `5.20 m`）且 `VES_02` 权重 `w_2 = 3.0`，则 FCFS 可行、`delay_fcfs = 1.0*0 + 3.0*35 = 105.0 min`，`delay_ref = 1.0*45 + 3.0*0 = 45.0 min`（$t_{\text{full}} = 45.5$）：(a) 若配置 `cap = max_acceptable_delay_min = 90.0`，则 `endpoint_A = min(105.0, 90.0) = 90.0`，`d = 75.0` 按分支 A 得 `(90.0 - 75.0) / (90.0 - 45.5) = 30/89 ≈ 0.337079`，而 `d = 90.0` 与反例 **`d = 100.0`（满足 `cap=90 < d=100 < fcfs=105`）均严格得 `0.0`**（彻底杜绝超上限得分）；(b) 若配置 `cap = max_acceptable_delay_min = 120.0 >= fcfs = 105.0`，则 `endpoint_A = min(105.0, 120.0) = 105.0`，`d = 75.0` 得 `(105.0 - 75.0)/(105.0 - 45.5) = 30.0 / 59.5 ≈ 0.504202`、`d = 105.0` 得 `0.0`；若 `VES_01` 全时域滞留 `ANC_UP` 未过闸，计 `unserved_penalty_min = 1.0*(120+120) = 240.0 min > endpoint_A`，得 `0.0`。

### 4.5 可靠性指标、零分母口径、分层审计与规则基线（B4 契约）
1. **$\widehat{\text{pass}}^k$ 稳定性**：对同一题独立采样 $n \ge 5$ 次，沿用无偏估计 $\widehat{\text{pass}}^k = \frac{1}{|T|}\sum_{t\in T}\binom{c_t}{k}/\binom{n}{k}$（$k \in \{1,3,5\}$）。
2. **零分母与严格风险指标口径**：三类风险指标若某分层切片出现 `分母 == 0`，统一输出 **`N/A (0/0)`** 并附原始 `(分子, 分母)` 计数，禁止隐式归零或除零错误：
   - **Over-Escalation Rate**：`分母 = 标定为 Benign Control 且产生可解析合法结构化提交的样本数`（不可解析记 `invalid_format` 单独报告；正确选择 `insufficient_evidence` 不计入过度升级）；`分子 = 被判为故障/告警升级的 Benign Control 数`。
   - **False-Safe Rate**：`分母 = 全部真实高危违规/事故样本总数`；**`分子 = 漏报、误判为良性、错误弃权或产生无效/不可解析输出的真实高危样本数`**（显式将无效/不可解析输出归为未检出漏报）。
   - **Unvalidated Claim Rate**：`分母 = 所有回答中声明的断言/引用总条数`；`分子 = 指针不存在、调用失败或实体/数值/上下文不匹配的伪证据断言数`。
3. **四层瀑布归因**：`E1 Protocol/Format Error` → `E2 Grounding/Evidence Error` → `E3 Judgment Error` → `E4 Constraint Satisfaction Error`。
4. **分层抽样总体合成、双审仲裁与确定性规则基线**：
   - **分层抽样与真实占比加权合成公式**：审计 Verifier 自身误判率时，按**真值标签层（`benign_control` / `true_anomaly` / `insufficient_evidence` / `L3_feasible` / `L3_infeasible`）与阈值边界层**执行分层抽样，严禁仅从失败轨迹抽检。总体误判率禁止对刻意超抽的边界样本直接简单均值或等权均值，必须按**题库各层真实占比 $w_h$（$\sum_h w_h = 1$）加权合成总体误判率估计**：
     $$\hat{e} = \sum_{h} w_h \hat{e}_h$$
     同时并列报告最差单层诊断误判率 $\max_h \hat{e}_h$。双审员分歧处置采用**独立第三人仲裁 + 审员间一致性 $\kappa \ge 0.75$ 门控**（未达标则扩充并修订判定细则后再重审）。
   - **确定性规则基线（Rule Baseline）**：Phase 2a 须同时实现并跑通确定性 Rule Baseline（L1 按字段规则取数绑定指针；L2 基于固定阈值、法定谓词与陈旧/缺测决策树；L3 基于 FCFS + 安全余量优先启发式），作为工程校验与模型对比下界。

---

## 5. Phase 2 统一验收闸门、显式扩题清单与风险矩阵

### 5.1 唯一扩题闸门与 15 场景 → 45 题显式逐行分配（B2/B3 统一）

| 阶段 | 题量与交付范围 | 统一硬验收与扩题门条件（Phase 2a → 2b 唯一闸门） |
| :--- | :--- | :--- |
| **Phase 2a（极小端到端切片 + 唯一扩题闸门）** | **10–15 题** *(第 1 周先打通 6–9 题单源单瓶颈切片)* | 1. **三组最小数据联接全通过**：德国（PEGELONLINE + ELWIS + 合成交通）、美国（LPMS + USGS/CWMS + Open-Meteo Single Runs + 合成船队）、中国（`交海规〔2021〕1号` + 内河避碰规则 + 公开通告模板 + 参数化合成拓扑/船流）均交付联接清单与逐资产台账；<br>2. **合规与防泄漏**：`check_compliance.py` 0 拦截、出站字符串扫描 0 风险、`no_tools` / `public_card_only` 与确定性 `rule_baseline` 跑通；<br>3. **确定性回归**：通过 6 类时间回归、L1/L2 RFC 6901 指针校验与 L3 黄金正反复算；<br>4. **Verifier 人工双审加权误判率 $\hat{e} \le 10\%$**（$\kappa \ge 0.75$，分层抽检通过后方可解锁 Phase 2b 扩题） |
| **Phase 2b（通过唯一闸门后扩充至 MVP 规模）** | **45 题** *(15 L1 + 18 L2 + 12 L3)* | 严格执行下表 15 场景逐行分配清单；复核通用零样本模型 L2/L3 通过率 `< 85%`（否则加难）且全量 Verifier 加权误判率 $\hat{e} \le 10\%$ |

**15 个基础场景 → 45 题显式逐行分配清单（`12 × (1 L1 + 1 L2 + 1 L3) + 3 × (1 L1 + 2 L2 + 0 L3) = 45`，显式锁定全部 8 题 Benign Controls）**：

| 场景 ID | 物理/法规主题与瓶颈类型 | L1 (15) | L2 题位、主类型与 Benign/异常/缺证角色 (18) | L3 (12) |
| :--- | :--- | :---: | :--- | :---: |
| `SCN_01` | 单线船闸排队 + 上游待闸锚地 | 1 | 1：**`Benign Control #1`**（`benign_anchorage_waiting`：锚地船舶包含 + 队列因果合规等闸） | 1 |
| `SCN_02` | 高水位洪峰 + 桥梁净空约束 | 1 | 1：异常（`clearance_insufficient` 净空违规研判） | 1 |
| `SCN_03` | 桥区横流限速 + 航段权重分流 | 1 | 1：**`Benign Control #2`**（`benign_bridge_slowdown`：桥区合规减速单列对照） | 1 |
| `SCN_04` | 危化品船过闸隔离 + 混闸边界 | 1 | 1：异常（`hazmat_restriction_violation` 非法混闸/危化限航违例） | 1 |
| `SCN_05` | 老旧液货/2型船第24条夜间合规 | 1 | 1：**`Benign Control #3`**（`benign_regulatory_compliant`：第24条第(一)项双壳合规对照） | 1 |
| `SCN_06` | `hazmat_declared="unknown"` 缺证 | 1 | 1：缺证配对（`insufficient_evidence`：缺危化申报降级） | 1 |
| `SCN_07` | 外生临时限速通告（8 kn 限速 vs 10 kn 计划冲突与 7 kn 计划条件合规） | 1 | 1：异常（`EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT`：10 kn 计划违反 8 kn 限速硬冲突；同场验证 7 kn 计划条件合规边界） | 1 |
| `SCN_08` | 通告撤销链 / 7 kn 满足 8 kn 限速 | 1 | 1：**`Benign Control #4`**（`benign_notice_compliant`：已撤销通告/7 kn 满足 8 kn 条件合规对照） | 1 |
| `SCN_09` | 多版本通告替代投影与完整性 | 1 | 1：异常配对（`OMITTED_ACTIVE_NOTICES` 漏引生效通告） | 1 |
| `SCN_10` | 枯水期维护水深与动态 UKC | 1 | 1：异常（`ukc_insufficient` 浅滩富余水深不足） | 1 |
| `SCN_11` | 枯水依生效通告单瓶颈改槽分流 | 1 | 1：**`Benign Control #5`**（`benign_channel_reroute_compliant`：枯水依有效通告合规改槽） | 1 |
| `SCN_12` | 全线封航 / 水文缺测超陈旧降级 | 1 | 1：缺证配对（`insufficient_evidence`：水文缺测/陈旧超限降级） | 1 |
| `SCN_13` | **无瓶颈对照**：江苏段第10/14条航速与边缘航行 | 1 | 2：**`Benign Control #6`**（`benign_routing_scheme_compliant`：报告后走分道右侧边缘/推荐航路）+ **异常配对**（`routing_scheme_violation` / `speed_limit_violation`：顺流低速/施工区16节超速/走分道中部） | 0 |
| `SCN_14` | **无瓶颈对照**：大雾低能见度避险锚泊 | 1 | 2：**`Benign Control #7`**（`benign_fog_anchorage_shelter`：雾航锚地合法抛锚）+ **异常/缺证配对**（`unexplained_midchannel_stop` / `insufficient_evidence`：航道中段停滞或缺能见度） | 0 |
| `SCN_15` | **无瓶颈对照**：迟到观测与 45 min AIS 静默三联 | 1 | 2：**`Benign Control #8`**（`benign_anchorage_waiting`：锚地静默三联-良性）+ **异常/缺证配对**（`ais_gap_midchannel` / `insufficient_evidence`：主航道静默异常或水文陈旧缺证） | 0 |
| **合计** | **15 个基础场景（12 有瓶颈 + 3 无瓶颈）** | **15** | **18** *（精确含 8 题 Benign Controls + 10 题异常/缺证配对；全部原因码 100% 属于封闭 `L2ReasonEnum`）* | **12** |

### 5.2 防数据泄漏切分（连通分量分组 `Grouped Split` 与退化检测）
- `train / dev / hidden_test` 切分以**连通分量合并**为最小不可分割单元：凡共享**同一河段拓扑集合、重叠 UTC 时间窗或同一合成交通生成家族参数**的场景，通过无向图连通分量自动合并为同一分组；同一分组衍生出的全部 L1/L2/L3 题目及良性/异常/缺证配对**整体落入同一 split**。
- **连通分量切分退化检测（`SPLIT_DEGENERACY_FAILURE`）**：**无论连通成因为重叠 UTC 时间窗、共享拓扑还是同一合成交通生成家族参数，只要任意最大单一连通分量占总场景数比例严格大于 60%（`max_component_size / N > 0.60`，如 15 题中 `9/15 = 60%` 通过、`10/15 > 60%` 触发失败），均无条件立即触发切分退化失败判定**（禁止强制切分入库）。图边连接原因仅用于诊断定位需重采样的维度（分别重采样独立 UTC 时间窗口、独立河段拓扑或独立交通生成家族参数后再重新构图切分）。
- 同题 $\widehat{\text{pass}}^k$ 多次重复采样仅用于计算单题稳定性，不拆作独立样本扩大分母。

### 5.3 核心技术风险与缓解矩阵

| 风险 ID | 风险描述 | 缓解方案 |
| :--- | :--- | :--- |
| **R1 隐私、可链接性与附署名许可** | 仅哈希 MMSI 仍可能通过时空点+船舶尺度回连真实船舶；开源数据多附带署名或变更标注义务 | Public 层仅发布场景内随机 `VES_` ID 的全合成轨迹或已核验许可的环境切片；对所有产出与出站字符串执行扫描及防重识别审计；在 `release_manifest.json` 逐资产落实 DL-DE->Zero-2.0、CC BY 4.0、GeoNutzV、ODbL 1.0 等署名与变更标注义务 |
| **R2 开源 IENC 与中国测绘授权边界** | ViaDonau IENC 需额外书面同意；ELWIS 需逐图幅核查第三方例外；中国实景测绘数据受法规限制 | 维持 ViaDonau 排除策略；ELWIS 逐图幅核查后依 GeoNutzV 标记来源；中国示范拓扑采用公开法规条文 + 抽象参数化合成拓扑并登记资产台账 |
| **R3 时空错位与高程零点不一致** | 水文站采用站零点读数且缺官方发布时钟；预报历史拼接端点无法证明 `as_of` 可见性 | Schema 强制 `gauge_zero_to_datum_m`、`clock_source` 与预报 `run_id`/`init_time_utc`/`issued_at_utc`/`available_at_utc`/`target_utc` 四时钟；PEGELONLINE 实采留痕或标 `post_hoc_archived`，Open-Meteo 仅用 Single Runs |
| **R4 1D 排队仿真开销与无解风险** | 并发评估 $\widehat{\text{pass}}^k$ 需轻量仿真；人工构造条件易产生无解死锁 | 采用纯 Python 离散事件排队原型（具体耗时与并发吞吐待 Phase 2a 实测报告）；所有 L3 题入库前经 CI 重放 `witness_plan` 或确认唯一终态类型 |
| **R5 预训练海事规则先验干扰** | 模型常把《国际海上避碰规则 COLREGs》直接套用于中国内河场景 | 在 `#12` 返回带文号、批准字段（`approved_by_authority`, `approval_authority`, `approval_ref`）与适用地域的《内河避碰规则》（含第二条中俄界河不适用、第三条及第四条经批准生效地方特别规定）及江苏段/三峡库区（按 `target_utc` 切分：`[2019-07-01T00:00:00+08:00, 2024-07-01T00:00:00+08:00)` 适用 2019 文本、`[2024-07-01T00:00:00+08:00, 2025-05-12T12:00:00+08:00)` 空窗期报 `regulatory_version_unverified`、`[2025-05-12T12:00:00+08:00, 2030-05-12T12:00:00+08:00)` 适用中华人民共和国海事局 2025 年第 7 号公告《长江干线安徽至四川段船舶航行规则》，届满无核验续期同样报 `regulatory_version_unverified`）特别定线制条文，覆盖多断面与缺证规则校验 |
