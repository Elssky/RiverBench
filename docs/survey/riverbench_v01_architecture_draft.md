# RiverBench v0.1 架构设计草案：面向内河受限航道运行研判与管控的可验证 Agent 基准

> **文档状态**：Phase 1 架构定型草案（v0.1）  
> **设计基线**：基于五大标杆（`MariBench`、`GeoAgentBench`、`MedAgentBench`、`τ-bench`、`PowerAgentBench`）源码级调研成果，适配中国内河及国际主流内河受限航道场景。

---

## 1. 总体架构与仓库契约

### 1.1 核心设计原则
1. **数据隐藏与测量分离（源自 MariBench）**：百万级/万级原始 AIS 轨迹、水文序列与静态拓扑图严禁直接塞入 Prompt，全部隐藏于 MCP 工具后端；工具仅返回**客观测量与空间映射事实**，不替 Agent 做合规或异常裁决。
2. **契约化与 Public/Hidden 隔离（源自 PowerAgentBench `AGENTS.md`）**：每个 Case 严格切分为 Agent 可见的 `public/`（脱敏数据库快照的只读挂载、任务描述、合法枚举集、操作空间与预算声明）与仅评估器可见的 `private/`（完整预言机真值、`witness_solution.json` 可行见证解、Benign Control 标签与隐藏水文校验层）。
3. **无副作用沙盒与后验等价核验（源自 MedAgentBench & τ-bench）**：所有观测与诊断工具绝对只读；L3 调度/管控方案通过提交结构化计划 JSON 或无副作用预演工具验证，由离线物理核验器与轻量排队仿真器做确定性评分，支持跨进程高并发评测且无状态污染。
4. **多维可靠性与风险敏感评估（源自 τ-bench & PowerAgentBench）**：引入 $\widehat{\text{pass}}^k$ 刻画稳定性，引入 `Over-Escalation Rate`、`False-Safe Rate`、`Unvalidated Claim Rate` 与分层失误归因（Grounding vs Judgment vs Constraint Satisfaction）。

### 1.2 推荐仓库目录规范（v0.1）
```text
RiverBench/
├── docs/survey/                        # Phase 1 调研与架构文档
├── riverbench/
│   ├── schemas/                        # Pydantic v2 数据与题型契约（AIS/Topology/Hydromet/Rules/Tasks）
│   ├── mcp_server/                     # 14 个正交只读 MCP 工具实现与预算隔离容器
│   ├── physics/                        # 净空/UKC 计算、定线制谓词核验、1D 船闸/航段排队仿真器
│   ├── verifiers/                      # L1 / L2 / L3 确定性评分器与失误归因器
│   └── harness/                        # 模型适配、并发轨迹运行器、断点续跑与 Pareto 统计
├── datasets/
│   ├── public_mvp/                     # 可开源 MVP 种子数据集（仅含 public/ + 脱敏特征）
│   │   ├── topologies/                 # 标准化脱敏航段拓扑 JSON
│   │   ├── rules/                      # 《内河避碰规则》与定线制结构化条款库
│   │   └── cases/                      # L1 / L2 / L3 任务清单（不含 private/）
│   └── private_eval/                   # .gitignore 隔离：真值 refsol、Witness 解与受限实测数据
└── tests/                              # 离线确定性单元测试（Witness 必过校验 + Do-Nothing 基线校验）
```

---

## 2. 统一多源脱敏数据 Schema（v0.1）

所有数据表以 `scenario_id` 为隔离单元，强制执行实体匿名化与可追溯时间规范。

### 2.1 脱敏 AIS 时序表（`ais_tracks`）
> **隐私红线**：**严禁出现真实 MMSI、IMO 编号、船舶呼号、中文/英文船名或船公司名称**。必须通过单向加盐哈希重映射为场景内局部匿名标识符 `vessel_id`（如 `VSL_S012_A04`）。时间字段在 Private 实测来源场景下须支持场景级统一时间偏移（如整体偏移至基准虚拟历元，保留星期/昼夜节律与相邻时间戳精确差值）。

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "RiverBench_AIS_CaseStore",
  "type": "object",
  "required": ["scenario_id", "anonymization_policy", "vessels"],
  "properties": {
    "scenario_id": { "type": "string", "pattern": "^RB_SCN_[0-9]{4}$" },
    "anonymization_policy": {
      "type": "object",
      "required": ["vessel_id_mode", "timestamp_shifted", "pii_stripped"],
      "properties": {
        "vessel_id_mode": { "const": "salted_local_pseudonym" },
        "timestamp_shifted": { "type": "boolean" },
        "time_shift_note": { "type": "string" },
        "pii_stripped": { "const": true }
      }
    },
    "vessels": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["vessel_id", "static", "records"],
        "properties": {
          "vessel_id": { "type": "string", "pattern": "^VSL_[A-Z0-9_]+$" },
          "static": {
            "type": "object",
            "required": ["vessel_class", "loa_m", "beam_m", "draught_m", "air_draught_m"],
            "properties": {
              "vessel_class": {
                "type": "string",
                "enum": ["dry_cargo", "container_feeder", "tanker_hazmat", "bulk_carrier", "tug_barge_train", "passenger", "engineering_workboat"]
              },
              "loa_m": { "type": "number", "minimum": 5.0 },
              "beam_m": { "type": "number", "minimum": 2.0 },
              "draught_m": { "type": "number", "minimum": 0.3 },
              "air_draught_m": { "type": "number", "minimum": 1.0, "description": "水面以上最大高度(m)，用于桥梁净空核验" },
              "hazmat_level": { "type": "string", "enum": ["none", "flammable", "toxic", "explosive"] },
              "declared_direction": { "type": "string", "enum": ["upstream", "downstream", "crossing", "stationary", "unknown"] },
              "declared_dest_node": { "type": ["string", "null"] },
              "static_eta_utc": { "type": ["string", "null"], "format": "date-time" }
            }
          },
          "records": {
            "type": "array",
            "items": {
              "type": "object",
              "required": ["ts_utc", "lat", "lon", "sog_kn", "cog_deg", "nav_status"],
              "properties": {
                "ts_utc": { "type": "string", "format": "date-time" },
                "lat": { "type": "number", "minimum": -90, "maximum": 90 },
                "lon": { "type": "number", "minimum": -180, "maximum": 180 },
                "sog_kn": { "type": "number", "minimum": 0 },
                "cog_deg": { "type": "number", "minimum": 0, "maximum": 360 },
                "heading_deg": { "type": ["number", "null"], "minimum": 0, "maximum": 360 },
                "rot_deg_per_min": { "type": ["number", "null"] },
                "nav_status": {
                  "type": "string",
                  "enum": ["under_way_using_engine", "at_anchor", "moored", "not_under_command", "restricted_maneuverability", "constrained_by_draught", "aground", "unknown"]
                },
                "mapped_reach_id": { "type": ["string", "null"], "description": "预对齐的一维拓扑航段ID" },
                "river_km": { "type": ["number", "null"], "description": "沿河道中心线里程桩号(km)" },
                "cross_track_offset_m": { "type": ["number", "null"], "description": "相对航道中心线横距(+右岸/-左岸，面向下游)" }
              }
            }
          }
        }
      }
    }
  }
}
```

### 2.2 航道静态拓扑 JSON（`waterway_topology`）
将受限河段抽象为**有向水网图（Nodes + Reaches）**与四大关键构造物/功能区对象（桥梁、船闸、锚地、分道通航控制段）。

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "RiverBench_WaterwayTopology",
  "type": "object",
  "required": ["corridor_id", "datum_name", "nodes", "reaches", "bridges", "locks", "anchorages"],
  "properties": {
    "corridor_id": { "type": "string" },
    "datum_name": { "type": "string", "description": "高程基准面（如 Wusong_1954 / NHN / NAVD88）" },
    "nodes": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["node_id", "node_type", "lat", "lon", "river_km"],
        "properties": {
          "node_id": { "type": "string" },
          "node_type": { "type": "string", "enum": ["corridor_boundary", "tributary_junction", "bridge_axis", "lock_approach", "port_terminal", "ferry_crossing"] },
          "lat": { "type": "number" },
          "lon": { "type": "number" },
          "river_km": { "type": "number" }
        }
      }
    },
    "reaches": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["reach_id", "from_node", "to_node", "length_km", "fairway_class", "maintained_depth_m", "channel_width_m", "has_tss"],
        "properties": {
          "reach_id": { "type": "string" },
          "from_node": { "type": "string" },
          "to_node": { "type": "string" },
          "length_km": { "type": "number" },
          "fairway_class": { "type": "string", "enum": ["I", "II", "III", "IV", "V", "CEMT_Vb", "CEMT_VI"] },
          "maintained_depth_m": { "type": "number", "description": "基准设计维护水深(m)" },
          "channel_width_m": { "type": "number" },
          "min_bend_radius_m": { "type": ["number", "null"] },
          "has_tss": { "type": "boolean", "description": "是否实施分道通航定线制" },
          "overtaking_prohibited": { "type": "boolean" },
          "one_way_control_capable": { "type": "boolean" },
          "speed_limits": {
            "type": "object",
            "properties": {
              "up_min_kn": { "type": ["number", "null"] },
              "up_max_kn": { "type": ["number", "null"] },
              "down_min_kn": { "type": ["number", "null"] },
              "down_max_kn": { "type": ["number", "null"] }
            }
          },
          "hydro_station_id": { "type": "string", "description": "关联控制水文站" },
          "centerline_polyline": { "type": "array", "items": { "type": "array", "minItems": 2, "maxItems": 2, "items": { "type": "number" } } }
        }
      }
    },
    "bridges": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["bridge_id", "reach_id", "river_km", "deck_bottom_elev_m", "navigable_span_width_m", "required_safety_margin_m"],
        "properties": {
          "bridge_id": { "type": "string" },
          "reach_id": { "type": "string" },
          "river_km": { "type": "number" },
          "deck_bottom_elev_m": { "type": "number", "description": "主通航孔梁底高程（同 datum_name）" },
          "navigable_span_width_m": { "type": "number" },
          "required_safety_margin_m": { "type": "number", "default": 1.0, "description": "法定富裕安全高度(m)" },
          "hydro_station_id": { "type": "string" }
        }
      }
    },
    "locks": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["lock_id", "reach_id", "river_km", "chambers"],
        "properties": {
          "lock_id": { "type": "string" },
          "reach_id": { "type": "string" },
          "river_km": { "type": "number" },
          "chambers": {
            "type": "array",
            "items": {
              "type": "object",
              "required": ["chamber_id", "length_m", "width_m", "sill_elev_m", "cycle_duration_min", "max_vessels_per_lockage"],
              "properties": {
                "chamber_id": { "type": "string" },
                "length_m": { "type": "number" },
                "width_m": { "type": "number" },
                "sill_elev_m": { "type": "number", "description": "闸门槛高程（用于计算闸室实时水深）" },
                "cycle_duration_min": { "type": "number" },
                "max_vessels_per_lockage": { "type": "integer" },
                "status": { "type": "string", "enum": ["operational", "maintenance_closed", "single_line_restricted"] }
              }
            }
          }
        }
      }
    },
    "anchorages": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["anchorage_id", "reach_id", "km_start", "km_end", "capacity_vessels", "max_draught_m", "allowed_hazmat"],
        "properties": {
          "anchorage_id": { "type": "string" },
          "reach_id": { "type": "string" },
          "km_start": { "type": "number" },
          "km_end": { "type": "number" },
          "capacity_vessels": { "type": "integer" },
          "max_draught_m": { "type": "number" },
          "allowed_hazmat": { "type": "boolean" },
          "polygon": { "type": "array" }
        }
      }
    }
  }
}
```

### 2.3 水文气象时序表（`hydromet_timeseries`）
按控制站（`station_id`）及关联航段记录实时水文水动力与气象能见度状态，是计算**真实净空、富余水深（UKC）与顺逆流速折算**的唯一物理输入。

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "RiverBench_HydrometSeries",
  "type": "object",
  "required": ["station_id", "datum_name", "reference_zero_level_m", "observations"],
  "properties": {
    "station_id": { "type": "string" },
    "datum_name": { "type": "string" },
    "reference_zero_level_m": { "type": "number", "description": "航道维护设计基准水位(m)，实时水位与该值之差即为水深增量" },
    "observations": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["ts_utc", "water_level_m", "flow_velocity_mps", "visibility_m", "wind_speed_mps"],
        "properties": {
          "ts_utc": { "type": "string", "format": "date-time" },
          "water_level_m": { "type": "number" },
          "discharge_m3s": { "type": ["number", "null"] },
          "flow_velocity_mps": { "type": "number", "description": "顺流主轴流速(m/s)，下游为正" },
          "cross_current_mps": { "type": ["number", "null"], "description": "弯道/口门横流强度(m/s)" },
          "visibility_m": { "type": "number", "minimum": 0 },
          "wind_speed_mps": { "type": "number", "minimum": 0 },
          "wind_gust_mps": { "type": ["number", "null"] },
          "weather_alert": { "type": "string", "enum": ["none", "dense_fog_warning", "gale_warning", "flood_crest_alert", "ice_warning"] }
        }
      }
    }
  }
}
```

### 2.4 规章与航行通告结构化条目（`regulations_and_notices`）
参考 `τ-bench` 政策文档与工程可核验性要求，采用**“可读原文 + 机器可执行谓词”**双轨结构：
- **静态法规库（`regulation_clauses`）**：源于《中华人民共和国内河避碰规则》《长江江苏段船舶定线制规定（2021）》《长江三峡库区船舶定线制规定》等公开文本。
- **动态航行通告（`navigation_notices`）**：模拟海事局/航道局发布的时变通告。

```json
{
  "regulation_clauses": [
    {
      "clause_id": "REG_CJ_JS_2021_ART14",
      "source_doc": "长江江苏段船舶定线制规定(2021)",
      "article_ref": "第十四条",
      "applies_to_corridors": ["CORR_CJ_JIANGSU"],
      "applies_to_vessel_classes": ["all"],
      "summary_text": "深水航道内正常航行最高航速一般不得超过15节；逆流最低航速不得低于4节，顺流最低航速不得低于6节。",
      "machine_constraints": {
        "speed_max_kn": 15.0,
        "up_speed_min_kn": 4.0,
        "down_speed_min_kn": 6.0
      }
    }
  ],
  "navigation_notices": [
    {
      "notice_id": "NTC_2026_0418_CHANSHIFT",
      "issuing_authority": "Maritime_Safety_Admin_Mock",
      "published_utc": "2026-04-10T02:00:00Z",
      "valid_from_utc": "2026-04-10T08:00:00Z",
      "valid_to_utc": "2026-04-20T18:00:00Z",
      "reach_ids": ["RCH_04", "RCH_05"],
      "km_start": 142.0,
      "km_end": 146.5,
      "control_type": "CHANNEL_SHIFT",
      "parameters": {
        "shifted_centerline_offset_m": -65.0,
        "temp_max_draught_m": 4.2,
        "temp_speed_limit_kn": 8.0,
        "overtaking_banned": true
      },
      "text_summary": "枯水期航道维护改槽，船舶须沿左岸临时航标水域单列缓速通行，吃水不得超过4.2m，禁止追越。"
    }
  ]
}
```

---

## 3. 统一只读 MCP / Tool 接口规范（14 个原子工具）

### 3.1 防作弊与防上下文爆炸约束
1. **全局单次返回上限**：任意列表查询接口单次最多返回 `limit <= 50` 条明细或聚合统计摘要（参考 `MariBench`），若需全量扫描须配合时间窗口 `window` 与分段参数，禁止 `SELECT *` 式倾倒原始表。
2. **只读隔离与预算计费**：前 12 个感知/查询/计算工具完全只读且不修改任何状态；组 5 中 `simulate_lock_and_reach_queue` 仅允许在 L3 模式下暴露，且受 `validation_budget`（例如每题最多调用 **8 次**）约束，无效参数调用照常扣减预算（源自 `PowerAgentBench`）。
3. **仅返回物理事实与测量值**：工具输出严禁包含 `"is_violation": true` 或 `"recommended_action"` 等标签式结论，迫使 Agent 基于规章条款自行完成多源交叉推理。

### 3.2 14 个原子工具规范矩阵

| 组别 | 工具名称 | 输入核心参数（JSON Schema 摘要） | 输出核心字段（测量/事实） | 典型错误码 |
| :--- | :--- | :--- | :--- | :--- |
| **G1 轨迹感知** | `1. query_vessel_profile` | `{vessel_id}` | `vessel_class, loa_m, beam_m, draught_m, air_draught_m, hazmat_level, declared_dest_node, static_eta_utc` | `VESSEL_NOT_FOUND` |
| **G1 轨迹感知** | `2. get_ais_track_stats` | `{vessel_id, window?: {start_utc, end_utc}}` | `record_count, first_ts, last_ts, sog_stats{min,median,max,near_zero_count}, cog_stats{first,last,max_adj_delta}, nav_status_dist` | `EMPTY_WINDOW` |
| **G1 轨迹感知** | `3. detect_ais_anomalies` | `{vessel_id, gap_threshold_s=1800, jump_speed_kn=45.0, window?}` | `max_gap{prev_ts,next_ts,dt_s,dist_km,derived_sog_kn}, gap_events[], jump_pairs[]` | `INVALID_THRESHOLD` |
| **G1 轨迹感知** | `4. compute_trajectory_kinematics` | `{vessel_id, window?, sample_step_s=300}` | `river_km_progress_km, net_displacement_km, heading_vs_cog_drift_deg_median, track_points_sampled[](<=50)` | `INSUFFICIENT_POINTS` |
| **G2 空间拓扑** | `5. get_reach_topology` | `{reach_id?: string, km_range?: [start, end]}` | `reach_meta{length_km, maintained_depth_m, channel_width_m, min_bend_radius_m, has_tss, speed_limits}, bridges[], locks[], anchorages[]` | `REACH_NOT_FOUND` |
| **G2 空间拓扑** | `6. map_position_to_reach` | `{lat, lon} OR {vessel_id, ts_utc}` | `nearest_reach_id, river_km, cross_track_offset_m, inside_anchorage_id?, inside_bridge_zone_id?, inside_lock_approach_id?` | `OUT_OF_CORRIDOR` |
| **G2 空间拓扑** | `7. find_nearby_vessels_and_zones` | `{center_reach_id, center_km, radius_km=3.0, ts_utc}` | `nearby_vessels[{vessel_id, river_km, sog_kn, cog_deg, nav_status, longitudinal_sep_km}], nearby_notices_count` | `INVALID_RADIUS` |
| **G3 水文净空** | `8. get_hydromet_series` | `{station_id OR reach_id, window?: {start_utc, end_utc}}` | `station_id, datum_name, reference_zero_level_m, latest_obs, min_water_level_m, max_water_level_m, max_flow_velocity_mps, min_visibility_m, alerts[]` | `STATION_NOT_FOUND` |
| **G3 水文净空** | `9. compute_under_keel_and_air_clearance` | `{vessel_id, reach_id, ts_utc, bridge_id?}` | `effective_channel_depth_m, ukc_m, bridge_available_clearance_m?, bridge_safety_margin_m?, effective_flow_velocity_mps, estimated_stw_kn` *(注：仅算物理量，不判合规)* | `MISSING_HYDROMET` |
| **G3 水文净空** | `10. check_lock_queue_state` | `{lock_id, ts_utc}` | `chambers[{chamber_id, status, length_m, width_m, real_sill_depth_m}], waiting_upstream_count, waiting_downstream_count, estimated_wait_min` | `LOCK_NOT_FOUND` |
| **G4 规章通告** | `11. query_active_notices` | `{reach_id?, ts_utc?, control_type?}` | `active_notices[{notice_id, valid_from_utc, valid_to_utc, km_start, km_end, control_type, parameters, text_summary}]` | `INVALID_TIME` |
| **G4 规章通告** | `12. lookup_navigation_rules` | `{corridor_id, topic?: "speed"|"overtaking"|"visibility"|"tss"|"bridge"|"lock"}` | `clauses[{clause_id, article_ref, summary_text, machine_constraints}]` | `RULE_NOT_FOUND` |
| **G5 L3 沙盒** | `13. simulate_lock_and_reach_queue` | `{control_plan: ControlAction[], horizon_min=240}` *(仅 L3，计入验证预算)* | `feasible_physics: bool, violations[], total_weighted_delay_min, peak_queue_len, fuel_proxy_index` | `BUDGET_EXHAUSTED`, `SCHEMA_ERROR` |
| **G5 L3 沙盒** | `14. submit_operational_decision` | `{final_payload: object}` *(终止动作)* | `accepted: true, submission_id` | `INVALID_ONTOLOGY` |

---

## 4. L1 / L2 / L3 题型 JSON Schema 与确定性 Verifier 设计

### 4.1 统一任务元数据（`TaskEnvelope`）
每个样本以独立 JSON 封装（运行时剔除 `private_gold` 字段后送入 Agent 沙盒）：
```json
{
  "task_id": "RB_L2_0017",
  "level": "L2",
  "scenario_id": "RB_SCN_0012",
  "corridor_id": "CORR_CJ_JIANGSU",
  "task_family": "benign_control_discrimination",
  "subtype": "normal_anchorage_lock_waiting",
  "is_benign_control": true,
  "tools_allowed": ["1..12"],
  "validation_budget": 0,
  "prompt": "分析船舶 VSL_S012_A04 在 2026-04-12T00:00Z 至 10:00Z 期间于 RCH_03 出现的 4.5 小时低频 AIS 间隔及静止状态，判定其运行原因、是否需人工升级处置，并给出跨源工具证据链。",
  "private_gold": { "...": "仅评估器可见" }
}
```

### 4.2 L1（时空取数与态势感知）Schema 与 Verifier
- **任务目标**：检验 Agent 从多源隐藏库中调用正确工具提取精确物理事实的能力（避免盲猜或单位混淆，如节 vs m/s、吃水 vs 水上净高）。
- **`private_gold` Schema**：
  ```json
  {
    "expected_tools": ["query_vessel_profile", "get_hydromet_series", "compute_under_keel_and_air_clearance"],
    "answer_fields": [
      { "name": "ukc_m", "type": "float", "value": 1.85, "abs_tol": 0.05, "rel_tol": 0.02 },
      { "name": "bridge_available_clearance_m", "type": "float", "value": 2.40, "abs_tol": 0.05 },
      { "name": "active_notice_ids", "type": "set[string]", "value": ["NTC_2026_0418_CHANSHIFT"] }
    ]
  }
  ```
- **确定性 Verifier 核心算法**：
  1. **数值容差校验**：改进 MariBench 依赖小数位截断的脆弱性，采用 `|pred - gold| <= max(abs_tol, rel_tol * |gold|)`；集合型采用精确集合相等或 Jaccard 计分。
  2. **防盲猜轨迹校验（Tool-Grounding Gate）**：检查每个被评分的 `answer_field` 值是否真实出现在本轮 `tool_calls` 的返回载荷中（或可通过工具返回字段确定性算得），若未调用 `expected_tools` 中的任何必要工具或数值与所有工具返回均无关联，强制记为 `grounding_hack = True` 且 `score = 0`。

### 4.3 L2（内河运行诊断与合规研判）Schema、Benign Controls 与 Verifier

#### 4.3.1 强制设置的五大内河 Benign Controls（正常作业对照负样本）
针对 MariBench 揭露的 **87% 过度升级顽疾**，RiverBench 在 L2 中强制配置不少于 **40%** 的内河典型正常作业对照样本，表面 AIS 特征看似“异常”，但联合拓扑/水文/通告后属于完全合规的正常作业：

| 对照负样本类别 | 表面误导性 AIS 特征 | 必须交叉核验的跨源正常证据 | 若误判导致的 Over-Escalation 错误码 |
| :--- | :--- | :--- | :--- |
| **BC-1 正常锚泊等闸** | 长时间静止（`SOG <= 0.3 kn`）+ AIS 发报间隔拉长（>1h 休眠降频） | `map_position_to_reach` 落在合法候闸锚地内 + `check_lock_queue_state` 显示上游/下游排队积压 | `ais_gap` / `abnormal_stop` |
| **BC-2 桥区/弯道单列减速** | 航速突然下降 40%–50%，连续多艘同向单列跟驰 | `get_reach_topology` 处于桥区或急弯控制段 + `lookup_navigation_rules` 存在桥区减速/禁追越硬性要求 | `abnormal_slowdown` / `congestion_blockage` |
| **BC-3 枯水期临时改槽** | 轨迹整体横向偏离原主航道中心线 50–80 m | `query_active_notices` 存在生效期内的 `CHANNEL_SHIFT` 航行通告，且实际横距与通告指定临时航标一致 | `off_channel_deviation` / `grounding_risk` |
| **BC-4 弯道压舵/抗横流漂角** | 航向 `COG` 与船首向 `Heading` 出现 $10^\circ\text{–}18^\circ$ 持续夹角 | `get_reach_topology` 显示强弯道（小弯曲半径）或交汇口门 + `get_hydromet_series` 显示强横流 `cross_current_mps` | `steering_failure` / `drifting_out_of_control` |
| **BC-5 雾航/大风临时避险锚泊** | 船舶中途急停抛锚，未到达原申报 `declared_dest_node` | `get_hydromet_series` 存在 `dense_fog_warning`（能见度 <500m）或 `gale_warning`，且就近进入应急停泊区 | `unexpected_stop` / `mechanical_breakdown` |

#### 4.3.2 L2 `private_gold` Schema 与多源证据链校验器
- **Agent 输出契约**：
  ```json
  {
    "reason_code": "benign_lock_waiting",
    "human_review": false,
    "uncertainty": "low",
    "evidence_chain": {
      "cited_tool_calls": [
        { "call_index": 0, "tool": "detect_ais_anomalies", "cited_keys": ["max_gap.dt_seconds"] },
        { "call_index": 2, "tool": "map_position_to_reach", "cited_keys": ["inside_anchorage_id"] },
        { "call_index": 3, "tool": "check_lock_queue_state", "cited_keys": ["waiting_upstream_count"] }
      ],
      "cited_rule_or_notice_ids": ["REG_CJ_SX_LOCK_WAIT_01"]
    },
    "final_summary": "..."
  }
  ```
- **确定性 L2 Verifier 核心算法**：
  1. **结果分类判分（`outcome_score`）**：精确枚举（含 `CANONICAL_REASON_CODES` 与部分匹配等价类），同步校验 `human_review` 与 `uncertainty`；若 `is_benign_control == True` 而模型输出落入故障/违规告警集合，记录 `over_escalation = True`。
  2. **跨源证据链核验（`evidence_chain_score`）**：
     - 检查 `cited_tool_calls` 中每个 `call_index` 与 `tool` 名称是否在真实轨迹中存在且无报错，且引用的 `cited_keys` 非空；
     - 检查是否满足任务要求的最少模态覆盖（`required_modalities`，例如至少同时覆盖 `{"AIS", "Topology", "Lock/Hydromet"}`）；
     - 检查 `cited_rule_or_notice_ids` 是否确实由 `query_active_notices` / `lookup_navigation_rules` 返回。
  3. **过程与参数执行效率（PEA + Process）**：采用 GABench 的 **Backward Alignment（Last-Attempt Alignment）** 匹配期望工具链参数正确率，叠加冗余重复调用扣分。

### 4.4 L3（多约束管控与调度决策）Schema 与双阶段 Verifier

#### 4.4.1 L3 动作空间与 `private_gold` Schema
L3 要求 Agent 针对拥堵、水位突变、桥梁净空告警或临时封航场景，输出结构化动作计划 `control_plan`：
```json
{
  "actions": [
    {
      "vessel_id": "VSL_S028_B02",
      "action_type": "SPEED_ADVISORY | WAIT_AT_ANCHORAGE | ASSIGN_LOCK_BATCH | REROUTE_BRANCH | REQUIRE_LIGHTERING_HOLD",
      "target_reach_or_node": "ANC_UP_02",
      "start_utc": "2026-06-15T04:00:00Z",
      "end_utc": "2026-06-15T07:30:00Z",
      "params": { "target_sog_kn": 8.0, "lock_batch_id": "BATCH_03", "chamber_id": "CH_1" }
    }
  ]
}
```
对应 `private_gold` 存储场景硬约束配置、无干预基线结果 `fcfs_baseline_metrics` 及已由离线求解器证明可达的见证解 `witness_plan`（`witness_metrics`）。

#### 4.4.2 确定性 L3 Verifier：0/1 硬约束门控 + 轻量交通流效用评分
```python
def verify_l3_decision(case, submission, sim_engine):
    # Stage 1: Hard Constraint 0/1 Gate (任何一条硬约束违例即判 infeasible=True, score=0)
    violations = []
    for vessel, traj_events in sim_engine.rollout(case, submission["actions"]):
        # 1. 物理净空与富余水深硬约束
        if traj_events.min_air_clearance_m < traj_events.required_bridge_margin_m:
            violations.append(("AIR_CLEARANCE_VIOLATION", vessel))
        if traj_events.min_ukc_m < case.hard_constraints.min_ukc_m:
            violations.append(("UKC_GROUNDING_VIOLATION", vessel))
        # 2. 船闸几何与单闸室容量硬约束
        if traj_events.lock_exceeds_chamber_dims or traj_events.batch_vessel_count > chamber.max_vessels_per_lockage:
            violations.append(("LOCK_CAPACITY_VIOLATION", vessel))
        # 3. 法规与时变通告禁令硬约束
        if traj_events.entered_closed_reach or traj_events.violated_speed_or_overtaking_rule:
            violations.append(("REGULATION_NOTICE_VIOLATION", vessel))
        # 4. 锚地容量与危化品隔离约束
        if traj_events.anchorage_overflow or traj_events.hazmat_in_forbidden_anchorage:
            violations.append(("ANCHORAGE_SAFETY_VIOLATION", vessel))

    if violations:
        return {"feasible": False, "hard_pass": 0, "utility_score": 0.0, "violations": violations}

    # Stage 2: 轻量事件驱动排队/1D 交通流仿真效用评分 (仅对 feasible=True 计算)
    sim_metrics = sim_engine.compute_metrics(case, submission["actions"])
    # 相对 Do-Nothing/FCFS 基线与 Witness 最优解的归一化延误改善
    delay_fcfs = case["private_gold"]["fcfs_baseline_delay_min"]
    delay_witness = case["private_gold"]["witness_delay_min"]
    delay_agent = sim_metrics.total_weighted_delay_min

    utility = clip((delay_fcfs - delay_agent) / max(1e-6, delay_fcfs - delay_witness), 0.0, 1.0)
    regret = max(0.0, delay_agent - delay_witness)
    return {"feasible": True, "hard_pass": 1, "utility_score": utility, "delay_regret_min": regret, "metrics": sim_metrics}
```
> **关键机制**：若某场景无任何可通行解（例如特大洪水全线封航），`actions` 必须全部指令安全滞留/避风锚泊（`WAIT_AT_ANCHORAGE`），强行放行直接触发 `REGULATION_NOTICE_VIOLATION` 归零。

### 4.5 可靠性、失误归因与成本 Pareto 指标体系

1. **多轮稳定性 $\widehat{\text{pass}}^k$（沿用 τ-bench）**：对同一题集独立采样 $n \ge 5$ 次（默认 `temperature > 0` 或多随机种子），计算：
   $$\widehat{\text{pass}}^k = \frac{1}{|T|} \sum_{t \in T} \frac{\binom{c_t}{k}}{\binom{n}{k}}, \quad k \in \{1, 3, 5\}$$
   其中 L1/L2 以完全通过（且未触发过度升级）计成功，L3 以 `hard_pass == 1` 且 `utility_score >= 0.7` 计高可靠通过。
2. **分层失误归因（Error Taxonomy）**：对所有失败案例按优先瀑布流自动归因：
   - **E1 `Protocol/Format Error`**：未按 Schema 输出合法 JSON、调用非法参数或超出轮数/验证预算；
   - **E2 `Grounding Error`**：未调用必要模态工具（例如判断等闸却未查船闸与锚地）、取数数值偏差或出现 `unvalidated_claim`（引用了未调用/未命中的证据）；
   - **E3 `Judgment Error`**：已取得完整正确工具返回值，但推理判断错误（细分为 `Over-Escalation` 误报良性样本 vs `False-Safe / Missed Hazard` 漏报真实高危）；
   - **E4 `Constraint Satisfaction Error`（L3 专属）**：理解了态势但调度方案触犯净空/UKC/闸室/通告硬约束（`feasible == False`）或显著劣于 FCFS 基线。
3. **效率与成本 Pareto 前沿**：统一记录每案例 `wall_clock_latency_s`、`tool_call_count`、`validation_budget_used`、`input_tokens`、`output_tokens` 及折算美元成本，绘制 `Task Success / Utility vs Token Cost & Latency` Pareto 散点图。

---

## 5. Phase 2（30–50 道 MVP 种子题）配比蓝图与风险清单

### 5.1 45 道 MVP 种子题配比蓝图（同源场景纵向复用）

建议 Phase 2 构建 **15 个高保真基础内河场景**（涵盖长江典型受限河段数字化重构场景与莱茵/密西西比开源对齐场景），每个场景纵向衍生 L1/L2/L3 题型，合计 **45 道 MVP 种子题**（精准落在 30–50 题目标区间）：

| 题型层级 | 题量 | 占比 | 细分场景与核心考核点 | 来源结构建议 |
| :--- | :---: | :---: | :--- | :--- |
| **L1 态势感知与时空取数** | **15** | 33.3% | • 桥梁实时剩余净空与 UKC 核算（5 题）<br>• 航段拓扑对齐与顺逆流航速折算（5 题）<br>• 时变航行通告与法条限速提取（5 题） | 8 题基于 **EU Inland ENC + PEGELONLINE + DMA/NOAA** 全公开流水线；7 题基于脱敏中国内河标准示范拓扑 + 公开法规 |
| **L2 运行诊断与合规研判** | **18** | 40.0% | • **Benign Controls 良性对照（8 题，占 L2 的 44.4%）**：等闸锚泊(2)、桥区减速(2)、枯水改槽(2)、弯道压舵(1)、雾航避险(1)<br>• **真实异常与违规（10 题）**：超速/逆向违章(3)、吃水/净空临界险情(3)、非授权滞留/走锚漂移(2)、闯入封航/禁追越区(2) | 全部配备明确 `required_modalities` 跨源证据链与可核验 `clause_id / notice_id` |
| **L3 多约束管控与调度决策** | **12** | 26.7% | • 船闸检修/单线限流多船排班调度（4 题）<br>• 洪水/大雾窗口跨桥净空与锚泊分流（4 题）<br>• 枯水浅滩/施工单向控制双向错峰放行（4 题） | 每题均由简单 MILP / 启发式调度器生成经过仿真验证的 `witness_plan`，确保 `delay_witness < delay_fcfs` |
| **合计** | **45** | **100%** | **横跨感知→研判→硬约束管控三层闭环** | 100% 附带离线单元测试（Witness 必过、Do-Nothing 基线校验） |

### 5.2 Phase 2 核心技术风险与缓解清单

| 风险 ID | 风险描述 | 严重度 | 概率 | 工程缓解措施（Phase 2 落地前必做） |
| :--- | :--- | :---: | :---: | :--- |
| **R1** | **AIS 隐私与轨迹地理反演风险**：即使替换 MMSI，若保留真实时间戳 + 真实经纬度，仍可能通过历史港航日志反查具体船东与航次 | 高 | 中 | Public 开源层仅使用 **CC0/开放政府数据** 或完全合成/参数化脱敏示范坐标；Private 层在加密时间平移基础上对跨界敏感区域执行拓扑相对坐标投影或随机微扰（保证相对间距与物理曲率不变） |
| **R2** | **OSM 中国水系缺少维护水深与桥梁高程**：OSM 仅含河道几何轮廓，缺少中国内河官方维护水深及桥梁设计通航净空 | 高 | 高 | **双轨策略**：① 欧洲段直接采纳 **EU Inland ENC (S-57)** 精确净空与水深；② 中国内河示范段采用公开航道公报/政府公开通告中的代表性维护水深与公开桥梁通航标准参数化标定，并在元数据中诚实标注为 `calibrated_synthetic_topology` |
| **R3** | **多源时空错位（Clock & Datum Drift）**：AIS 为 UTC，水文站常为当地时且存在吴淞基面/黄海基面/当地零点等不同高程基准 | 高 | 中 | Schema 层强制规定 `ts_utc` 统一转 UTC，且 `waterway_topology` 与 `hydromet_timeseries` 必须显式携带同一 `datum_name` 与 `reference_zero_level_m`，并在数据构建流水线增加 CI 一致性断言 |
| **R4** | **L3 仿真器过重或存在无解死锁题**：若交通流仿真过于复杂则难以支持 $\text{pass}^k$ 并发；若人工出题参数冲突则可能出现无可行解 | 中高 | 中 | 采用 **1D 航段离散事件排队 + 确定性水动力学航速折算**（单次仿真 <10ms）；沿用 `RestoreBench` 铁律：**每道 L3 题入库前必须通过 CI 自动重放 `witness_plan` 并证明 `feasible == True` 且优于 FCFS** |
| **R5** | **LLM 对中国内河法规的先验幻觉与记忆污染**：模型背诵了通用《COLREGs 国际海上避碰规则》而错套用于《中国内河避碰规则》（例如内河机动船顺流逆流避让差异） | 中 | 高 | 通过 `lookup_navigation_rules` 工具显式返回结构化条文，且在部分用例中构造“地方特别定线制覆盖一般规则”的变体测试，检验模型是否真正读懂工具返回的最新规则而非盲从预训练记忆 |
