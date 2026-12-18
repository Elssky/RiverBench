# `RIVER-Agent` 既有应用场景、工具体系与 RiverBench 三层架构重构映射报告

> **盘点对象**：`RIVER-Agent` 仓库（独立只读对照审计，未对该仓库做任何修改）<br>
> **基准版本**：`main` 分支提交 `96dd1c4` 及其工作区既定 MVP-0 变更（共 4 个已跟踪修改文件 + 12 项未跟踪新增目录/文件，均为盘点前既定状态）<br>
> **对齐目标**：RiverBench v0.1 主战场视角——**岸端内河航段交通运行监管与管控决策（VTS / 航道管理视角）**<br>
> **修订记录（v0.3 · 待复审验收）**：核对 `RIVER-Agent`《任务、能力与工具体系设计》（`TASK_CAPABILITY_TOOL_CATALOG.md`），补全 K01–K13、C01–C23、T01–T25（含 `T19`）逐项精确映射与延后对照；将 `EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT` 与 `OMITTED_ACTIVE_NOTICES` 正式收入架构输出契约；统一船型枚举（`engineering`）、速度基准（`speed_basis`）与 `flow_velocity_mps` 投影换算口径。

---

## 1. `RIVER-Agent` 既有文档、场景与代码全面盘点

### 1.1 仓库结构与工程成熟度总览

| 模块/目录 | 相对路径 | 盘点状态与核心内容 |
| :--- | :--- | :--- |
| 项目总览与路线 | `README.md`, `readme-zh.md`, `docs/DISCUSSION_ROADMAP.md` | 定义 7 阶段路线（01–03 阶段已归档，04 阶段进行中，05–07 阶段待展开）；明确 **MVP-0 仅运行 K07 + K08 模拟垂直切片** |
| Agent Core 架构 | `docs/AGENT_CORE_DESIGN.md`, `output/pdf/river-agent-architecture.pdf` | 确定“单一中央 Agent + 默认 ReAct + 可选只读 Plan Mode + 独立专业工具 + 独立验证 + Result Store 外置 + World State（待第 05 阶段设计）” |
| 任务/能力/工具目录 | `docs/TASK_CAPABILITY_TOOL_CATALOG.md` | 完整梳理 **13 类业务/管理任务（K01–K13）**、**23 项原子能力（C01–C23）**、**25 个逻辑工具（T01–T25）** 及第 04 阶段 Model Registry/Adapter 设计 |
| MVP-0 实施与底座探针 | `docs/MVP0_IMPLEMENTATION_SPEC.md`, `docs/DSH_SPIKE_REPORT.md`, `docs/presentation/river-agent-intro.tex` | 选定 `deepseek-harness-sdk==0.2.3a3`（MIT）作为运行底座；给出 K07+K08 垂直切片精确规范与演示汇报稿 |
| 领域内核（Python） | `src/river_agent/`（`config.py`, `domain_service.py`, `mcp_server.py`, `runner.py`, `data/`, `forecasting/`, `verification/`, `store/`, `schemas/`） | **实际落地 5 个工具**：`resolve_waterway`（T01）、`get_segment_flow_series`（T25）、`forecast_traffic_flow`（T09）、`get_navigation_notices`（T14）、`verify_analysis`（T19），搭配 `ResultStore`（SQLite+JSON+SHA-256+24h TTL）与 `TraceStore`（JSONL） |
| 模拟数据与生成器 | `scripts/generate_mock_data.py`, `data/mock/{waterways.json,traffic_flow_hourly.csv,navigation_notices.json,model_registry.yaml}` | 固定种子 `20261112` 生成 5 条连通航段（`M-01`~`M-05`）、14 天小时流量（1,680 行）、8 条边界通告（`NTC-2026-001`~`008`）及 2 个预测模型元数据（`dsf_net_mock`, `seasonal_naive`） |
| 运行时配置与测试 | `dsh_config/river-agent.patch.yml`, `tests/`（8 个测试文件，45 个用例）, `data/runtime/` | 禁用 `dsh` 14 个通用编码/子代理工具，挂载 `mcp-river-domain`；45 项离线单测/MCP stdio/本地 HTTP SSE 回环测试在 `data/runtime/validation/pytest.log` 中全通过 |

---

### 1.2 既有内河航运应用场景全集

基于 `RIVER-Agent` 仓库 `docs/TASK_CAPABILITY_TOOL_CATALOG.md`（§3–§8、§12）、`docs/DISCUSSION_ROADMAP.md` 与 `docs/MVP0_IMPLEMENTATION_SPEC.md`，既有应用覆盖 **K01–K13 单任务场景** 与 **复合/主动运行场景**：

| 编号 | 场景名称 | 典型自然语言请求（源自目录文档） | 规划专项能力与工具链（对照原目录） | 当前实现状态 |
| :--- | :--- | :--- | :--- | :--- |
| **K01** | 区域交通态势查询 | “现在南京某桥区有多少艘船？”“哪些航段船舶密度高？”“分析当前某交汇区整体交通情况” | 专项 `C10, C13`；典型 `T01 -> T03 -> T07`（按需 `T05, T06`） | ⏳ 规划（P1） |
| **K02** | 单船状态与历史轨迹 | “查一下这艘船最近30分钟的航行轨迹”“过去两小时平均航速”“刚才经过了哪些航段” | 专项 `C11`（必要时 `C02`）；典型 `T02 -> T04`（按需 `T05, T12`） | ⏳ 规划（P1） |
| **K03** | 多船轨迹预测 | “预测这艘船未来5分钟位置”“预测桥区附近5艘船未来轨迹”“哪些船未来10分钟进入交汇区” | 专项 `C11, C12, C14`；典型 `T03/T02 + T04 -> T05 -> T08`（按需 `T01, T06`） | ⏳ 规划（P1） |
| **K04** | 多船冲突与碰撞风险 | “未来5分钟哪些船可能发生冲突？”“两船是否存在碰撞风险？”“分析某交汇区当前风险最高船舶” | 专项 `C12, C14, C17`；典型 `T03/T04 -> T05 -> T08 -> T11 -> T19`（按需 `T02, T06, T13-T15`） | ⏳ 规划（P1） |
| **K05** | 船舶异常行为分析 | “这艘船为什么突然减速？”“找出最近一小时异常偏航船舶”“哪些船舶超速或异常停航？” | 专项 `C11, C12, C18`；典型 `T04 -> T05 -> T12`（按需 `T02, T06, T13, T14, T18`） | ⏳ 规划（P1） |
| **K06** | 航道拥堵现状分析 | “目前哪个航段最拥堵？”“为什么最近30分钟该航段船速持续降低？”“某桥区是否形成瓶颈？” | 专项 `C10, C13, C16`；典型 `T01 -> T03 -> T07 -> T10`（按需 `T09, T14, T05`） | ⏳ 规划（P1） |
| **K07** | 交通流与拥堵预测 | “预测未来一小时/24小时某航段流量”“未来两小时哪些航段可能拥堵？”“上游增长是否影响下游？” | 专项 `C13, C15, C16`；**MVP-0**：`T01 -> T25 -> T09 -> T14 -> T19`；完整：`+ T10, T05` | ✅ **MVP-0 模拟切片已实现**（不含拥堵分析 `T10`） |
| **K08** | 航行规则与通航条件 | “某桥区目前有什么通航限制？”“这艘船现在能否通过指定航段？”“最近有哪些新发布航行通告？” | 专项 `C19`（含 `C05` 核验）；**MVP-0**：`T01 -> T14 -> T19`；完整：`+ T13, T15`（按需 `T02, T06`） | ✅ **MVP-0 通告检索已实现**（不含规则库 `T13` 与单船通行约束校核 `T15`） |
| **K09** | 通航事件影响分析 | “临时封航会影响哪些船舶？”“桥区施工会不会造成周边拥堵？”“水位下降可能影响哪些船舶？” | 专项 `C10, C15, C16, C19`；典型 `T01, T03, T14, T15`（按需 `T06, T07, T09, T10`） | ⏳ 规划（P2） |
| **K10** | 航路规划与推荐 | “从当前位置到目标港区有哪些可行航路？”“推荐低风险航路”“比较两条候选航路风险与通行时间” | 专项 `C17, C19, C20`（复杂 `C14`）；典型 `T02, T13, T14, T15, T16, T19`（按需 `T08, T11, T09`） | ⏳ 规划（P2） |
| **K11** | 交通组织与协同优化 | “未来10分钟进入桥区船舶如何安排通行顺序？”“上游船流增加如何调整交通组织？”“如何降低交汇区冲突与等待？” | 专项 `C13, C14, C15, C17, C19, C21`；典型 `T03, T07, T11, T17, T19`（按需 `T08, T09, T14, T15`） | ⏳ 规划（P2） |
| **K12** | 综合分析与报告 | “生成今天某航段交通运行报告”“总结过去一周异常事件和拥堵”“综合分析某交汇区问题并提建议” | 专项 `C22`（组合 `C13, C16, C17, C18, C19`）；典型 `T23 + T03/T04/T07`（按需 `T09, T11, T12, T14`） | ⏳ 规划（P1） |
| **K13** | 自动任务管理（跨业务） | “每天早8点分析桥区未来5分钟碰撞风险并在高风险时通知我”（K13+K04）；“持续监测某船直至离开桥区”（K13+K02+K04） | 专项 `C07, C08, C04, C23`；典型 `T20`（定时）/`T21`（监测）/`T22`（状态）；按需 `T24`（通知） | ⏳ 规划（P1，事件触发暂缓） |

**核心端到端代表场景（已贯通回放）**：
在 `2026-11-10T20:00:00+08:00` 对南京长江大桥桥区（`M-02`）执行未来 24 小时流量预测（K07），并检索同期通告（K08）。预测窗口 `2026-11-10T19:00`–`2026-11-11T18:00` 与 `NTC-2026-001`（`2026-11-11T08:00`–`14:00` 桥墩养护单向限时通航）重叠，独立验证器 `verify_analysis` 返回 `verdict="pass_with_caveats"` 与 `EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT`。

---

### 1.3 目标角色、输入数据模态与工具/Skill 清单

1. **目标角色**（见 `README.md`, `docs/presentation/river-agent-intro.tex`）：
   - **区域交通管理人员 / 岸基值班人员（VTS / 航道监管）**：掌控辖区交通态势、瓶颈拥堵、冲突风险、定时巡检告警与交通组织建议（主视角，且声明不替代海事部门发出强制指令）。
   - **船舶与岸基航行服务人员**：查询桥区限航通告、适用船型限制、候选航路与单船风险提示。
   - **科研与评测人员**：在 `forecast_traffic_flow(mode="research")` 下固定模型版本与严格防泄漏回放窗口开展实验（见 `docs/TASK_CAPABILITY_TOOL_CATALOG.md` §12.1）。

2. **输入数据模态**：
   - **已实现（Mock）**：
     - 航段静态拓扑与属性字典（`data/mock/waterways.json`：ID、类别 `segment|bridge_area|confluence`、别名、上下游拓扑、里程 `km_start/km_end`、静态限速 `speed_limit_kn`）；
     - 航段小时级聚合交通时序（`data/mock/traffic_flow_hourly.csv`：5 航段 × 336h，含 `observed_at`, `available_at`, 总流量、货/危化/客/工程/其他五类船型分流、平均航速 `avg_speed_kn`、`quality_flag`）；
     - 非结构化+半结构化航行通告（`data/mock/navigation_notices.json`：发布/可见/生效区间、限制类型 `one_way|construction|speed_limit|restriction|closure|hydrology_warning`、状态 `active|superseded|cancelled`、受影响船型、原文 `raw_text`）；
     - 模型能力元数据（`data/mock/model_registry.yaml`）。
   - **规划待接入**：AIS 分钟/秒级船舶位置与轨迹、岸基雷达、北斗/GNSS、水文与气象观测（水位/流速/能见度）、桥区/船闸设施状态、海事法规条文库、历史经核验案例库。

3. **工具 / API / Skill 清单**：
   - **逻辑工具目录（T01–T25，见 `docs/TASK_CAPABILITY_TOOL_CATALOG.md` §4）**：
     - **已实现 MCP 工具（5 个，均标注 `readOnlyHint=True`）**：`resolve_waterway`（T01）、`get_segment_flow_series`（T25）、`forecast_traffic_flow`（T09）、`get_navigation_notices`（T14）、`verify_analysis`（T19）。
     - **未实现规划工具（20 个）**：实体与感知（T02 `resolve_vessel`、T03 `get_vessels_in_area`、T04 `get_vessel_tracks`、T05 `assess_data_quality`、T06 `get_auxiliary_observations`）、计算与风险（T07 `compute_traffic_metrics`、T08 `predict_trajectories`、T10 `analyze_congestion`、T11 `assess_collision_risk`、T12 `detect_vessel_anomalies`）、规则与优化（T13 `get_navigation_rules`、T15 `check_navigation_constraints`、T16 `recommend_routes`、T17 `optimize_traffic_coordination`、T18 `retrieve_verified_cases`）、调度与交付（T20 `manage_scheduled_tasks`、T21 `manage_monitoring_tasks`、T22 `get_task_status`、T23 `generate_report`、T24 `send_notification`）。
   - **Skill 状态**：仓库中不存在任何自研 Agent Skill；相反，`dsh_config/river-agent.patch.yml` 显式设置了 `tool-skill: disabled: true`（连同 `tool-bash`、`tool-pwsh`、`tool-fs`、`tool-subagent` 等共 14 个内置工具全部禁用），通过 `system-prompt.personaPrefix` 和 `plan-mode.section` 注入航运分析工作流约束。

---

### 1.4 交互流架构与已有测试基础

1. **交互流架构（无自研前端代码）**：
   - `RIVER-Agent` 通过 `src/river_agent/runner.py` 驱动预构建 `deepseek-harness-sdk-runtime-win-x64.exe` 执行 ReAct 循环，并借由 `dsh web` 复用内置 Web UI（`dsh-plan-mode` 为纯系统提示词软引导）。
2. **已有测试现状**：
   - `tests/` 包含 **45 个工程单元测试**（覆盖数据生成不变量、`as_of_time` 防泄漏截断、Model Registry 降级与科研模式严格报错、SHA-256 篡改检测、跨源冲突检测、MCP stdio 全链路及本地 HTTP SSE 模型打桩）。
   - `docs/DISCUSSION_ROADMAP.md` 明确将“阶段 07：Benchmark 与科研验证”列为 `⏳ 待系统讨论`，当前**尚无**评测集切分或端到端 Agent 评测指标。

---

## 2. 去耦审计与中立业务映射（v0.3 全量对齐）

### 2.1 `K01–K13`、`C01–C23`、`T01–T25` → RiverBench 全量对照矩阵

> **边界原则**：RiverBench v0.1 仅将已有确定性输入、可验证工具通道与物理/法规判据的内容计入“已覆盖”，未定义独立预测模型/碰撞几何接口/调度运维的功能**显式标为延后（Deferred）或剥离（Out of Scope）**，确保与 `TASK_CAPABILITY_TOOL_CATALOG.md` 编号逐一严格对齐。

#### 2.1.1 业务任务 `K01–K13` 对照表

| `RIVER-Agent` 任务 | 关联专项能力（与原目录一致） | 关联逻辑工具（含按需与核验） | RiverBench v0.1 对应工具（#1–#14） | RiverBench 题型与阶段状态 | 延后项与出参对齐说明 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **K01 区域交通态势** | `C10, C13`（基础 `C02, C05`） | `T01, T03, T07`（按需 `T05, T06`） | `#5 get_reach_topology`, `#6 map_position_to_reach`, `#7 find_nearby_vessels_and_zones`, `#8 get_hydromet_series` | **L1**（Phase 2a/2b 区域断面密度与实体消歧测试） | `#5` 输出 `ambiguous_candidates[]`，`#7` 输出 `nearby_vessel_count`、`vessel_density_per_km`、`truncated_by_limit`、`min_separation_m` 及 `nearby_zones[].contained_vessel_ids`，`#6/#8` 输出 `data_quality_status` 与 `staleness_s`，对齐架构 §3.2 |
| **K02 单船状态与轨迹** | `C11, C02`（按需 `C12, C18`） | `T02, T04`（按需 `T05, T12`） | `#1 query_vessel_profile`, `#2 get_ais_track_stats`, `#3 detect_ais_anomalies`, `#4 compute_trajectory_kinematics` | **L1 & L2**（Phase 2a 核心） | 单船轨迹查询统一按服务端 `as_of_utc` 截断并标注速度口径 `speed_basis`（`sog` / `stw` / `unknown`），`#2` 与 `#4` 分别提供 `data_quality_status`（`#4` 另含 `staleness_s`） |
| **K03 多船轨迹预测** | `C11, C12, C14`（工具 `T08` 对应 `C14`） | `T02, T03, T04, T05, T08`（按需 `T01, T06`） | *无独立轨迹预测引擎* | **延后（Phase 3+）** | v0.1 不包含独立多船轨迹预测引擎（`T08/C14` 整体延后，**不计为已覆盖**） |
| **K04 多船冲突与碰撞** | `C12, C14, C17`（基础 `C05`） | `T03, T04, T05, T08, T11, T19`（按需 `T02, T06, T13–T15`） | `#7` 仅提供瞬时 `min_separation_m` 与 `nearby_vessels[].longitudinal_sep_km`；无 DCPA/TCPA 工具 | **延后（Phase 3+）** | 精确 DCPA/TCPA 多船碰撞风险（`T11/C17`）推迟至 Phase 3；v0.1 仅在 `#7` 提供瞬时 `min_separation_m` 与 `nearby_vessels[].longitudinal_sep_km` |
| **K05 船舶异常行为** | `C11, C12, C18` | `T04, T05, T12`（按需 `T02, T06, T13, T14, T18`） | `#2, #3, #4, #5, #6, #8, #11, #12` | **L2**（Phase 2a/2b 核心，含 Benign Controls 与缺证对照） | 跨源归因替代单纯 AIS 异常检测（关联锚地定位、水文横流/能见度与通告约束） |
| **K06 航道拥堵现状** | `C10, C13, C16` | `T01, T03, T07, T10`（按需 `T05, T09, T14`） | `#7, #10 check_lock_queue_state`（局部） | **部分覆盖 / 核心延后** | 船闸排队现况可由 `#10` 表达；宏观自由流-拥堵密度指标 `T10/C16` 延后至 Phase 3 |
| **K07 交通流与拥堵预测** | `C13, C15, C16`（核验 `C05`） | `T01, T25, T09, T14, T19`（按需 `T05, T10`） | *无流量预测引擎*（其核验语义由 `#11`, `#12` 与 Verifier `T19` 承接） | **预测引擎延后 / 核验先行** | `T09/T25` 交通流预测引擎延后；但其防泄漏内核（`available_at <= as_of`、窗口重叠冲突 `EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT` 与 `OMITTED_ACTIVE_NOTICES`）在 Phase 2a/2b 先行落地于 L2/L3 核验 |
| **K08 航行规则与通航条件** | `C19`（基础 `C02, C05`） | `T01, T13, T14, T15, T19`（按需 `T02, T06`） | `#9 compute_under_keel_and_air_clearance`, `#11 query_active_notices`, `#12 lookup_navigation_rules` | **L1 & L2**（Phase 2a 核心） | 通过 `#9/#11/#12` 补全 `RIVER-Agent` 尚未实现的 `T13`/`T15`，并纳入 `交海规〔2021〕1号` 与《内河避碰规则》结构化谓词 |
| **K09 通航事件影响分析** | `C10, C15, C16, C19` | `T01, T03, T14, T15`（按需 `T06, T07, T09, T10`） | `#5, #7, #9, #11, #12` | **L2**（Phase 2b 纳入） | 分析封航/施工/枯水对给定区段在航船舶的约束影响（预测性外推部分延后） |
| **K10 航路规划与推荐** | `C17, C19, C20`（复杂 `C14`） | `T02, T13, T14, T15, T16, T19`（按需 `T08, T09, T11`） | `#13 simulate_lock_and_reach_queue`, `#14 submit_operational_decision` | **L3 子集**（Phase 2b 单瓶颈分支/锚泊抉择） | 全域多分支拓扑路由（完整 `T16/C20`）延后；Phase 2 覆盖单瓶颈分流、临时改槽与停泊抉择 |
| **K11 交通组织协同优化** | `C13, C14, C15, C17, C19, C21`（工具 `T17` 对应 `C21`） | `T03, T07, T11, T17, T19`（按需 `T08, T09, T14, T15`） | `#13`, `#14` | **L3 核心**（Phase 2a 单闸室排班 → Phase 2b 多约束） | 对应 `T17/C21` 单瓶颈通行排序与锚泊协同，受 0/1 物理/法规硬门控与排队效用评估 |
| **K12 综合分析与报告** | `C22`（组合 `C13, C16–C19`） | `T23` + `T03/T04/T07`（按需 `T09, T11, T12, T14`） | *无自由文本报告评分* | **延后 / 非主指标** | 长文报告生成 `T23/C22` 不列入确定性自动评分，仅在提交结构中保留可溯源枚举与证据指针 |
| **K13 自动任务管理** | `C07, C08, C04, C23` | `T20, T21, T22`（按需 `T24`） | *不纳入评测工具协议* | **剥离（Out of Scope）** | 定时轮询/任务生命周期运维（`T20–T22, T24`）属于宿主系统调度，不纳入工具协议；仅抽取态势升级时的**中性分级预警决策**进 L2/L3 |

#### 2.1.2 原子能力 `C01–C23` 与逻辑工具 `T01–T25` 完整覆盖对照表

| 编号范围 | `RIVER-Agent` 原生定义（见原目录 §3–§4） | RiverBench v0.1 映射落点与阶段状态 |
| :--- | :--- | :--- |
| **共性能力 C01–C06, C23** | `C01` 自然语言理解、`C02` 时空与实体解析（`T01/T02`）、`C03` 动态规划、`C04` 短期记忆（`T22` 兼支 `C04/C07/C08`）、`C05` 证据与结果验证（`T19`）、`C06` 结果输出（`T24` 兼支 `C06/C08`）、`C23` 异常恢复与重规划 | `C01/C03/C23` 由被测 Agent 模型自身承担；`C02` 落入 `#1, #5, #6`；`C05` 落入服务端双时间截断、L1–L3 Verifier 及 `#13` 有界预演；`C06` 落入 `#14` 封闭提交契约；`C04` 短期任务状态查询与通知发送运维（`T22 -> C04/C07/C08`，`T24 -> C06/C08`）整体剥离出受测工具协议 |
| **运维与记忆 C07–C09** | `C07` 定时任务管理（`T20, T22`）、`C08` 事件触发与持续监测（`T21, T22, T24`）、`C09` 长期经验记忆（`T18`） | `C07/C08`（`T20, T21, T22, T24`）剥离（宿主调度与状态/通知运维不属于受测交通能力）；`C09`（`T18` 历史案例检索）延后至 Phase 3+ |
| **航运专项 C10–C21, C22** | `C10` AIS 状态（`T03`）、`C11` 轨迹分析（`T04`）、`C12` 质量与辅助融合（`T05/T06/T25`）、`C13` 交通统计（`T07/T25`）、`C14` 多船轨迹预测（`T08`）、`C15` 交通流预测（`T09`）、`C16` 拥堵分析（`T10`）、`C17` 冲突风险（`T11`）、`C18` 异常行为（`T12`）、`C19` 规则通告（`T13–T15`）、`C20` 航路推荐（`T16`）、`C21` 交通组织协同（`T17`）、`C22` 综合报告（`T23`） | **v0.1 已覆盖**：`C10`（`#7` 含 `nearby_vessels[]`, `min_separation_m`, `nearby_zones[].contained_vessel_ids`）、`C11`（`#2, #4`）、`C12`（`#2, #3, #4, #6, #8, #9, #10` 内嵌 `data_quality_status`，其中 `#4, #6, #8, #9, #10` 含 `staleness_s`）、`C13` 局部（`#7` `nearby_vessel_count`, `vessel_density_per_km`, `truncated_by_limit`）、`C18`（`#3` 候选异常）、`C19`（`#9, #11, #12`）、`C20` 单瓶颈子集（`#13, #14`）、`C21` 单瓶颈排班（`#13, #14`）。<br>**延后（Phase 3+）**：`C14`（`T08`）、`C15`（`T09`）、`C16` 宏观拥堵（`T10`）、`C17` DCPA/TCPA（`T11`）、`C22` 自由文本报告（`T23`） |
| **逻辑工具 T01–T25 全表核对** | `T01` resolve_waterway<br>`T02` resolve_vessel<br>`T03` get_vessels_in_area<br>`T04` get_vessel_tracks<br>`T05` assess_data_quality<br>`T06` get_auxiliary_observations<br>`T07` compute_traffic_metrics<br>`T08` predict_trajectories<br>`T09` forecast_traffic_flow<br>`T10` analyze_congestion<br>`T11` assess_collision_risk<br>`T12` detect_vessel_anomalies<br>`T13` get_navigation_rules<br>`T14` get_navigation_notices<br>`T15` check_navigation_constraints<br>`T16` recommend_routes<br>`T17` optimize_traffic_coordination<br>`T18` retrieve_verified_cases<br>`T19` verify_analysis<br>`T20` manage_scheduled_tasks<br>`T21` manage_monitoring_tasks<br>`T22` get_task_status<br>`T23` generate_report<br>`T24` send_notification<br>`T25` get_segment_flow_series | • **已映射入 v0.1 工具（14 工具与内核）**：<br>  `T01` → `#5, #6`（含 `ambiguous_candidates[]`）<br>  `T02` → `#1, #6`<br>  `T03` → `#7`<br>  `T04` → `#2, #4`<br>  `T05` → `#2, #4, #6, #8, #9, #10` 内置 `data_quality_status`（其中 `#4, #6, #8, #9, #10` 含 `staleness_s`）<br>  `T06` → `#8, #10`<br>  `T07` → `#7` 局部（计数/密度；宏观统计延后）<br>  `T12` → `#3`（候选测量事件，无标签）<br>  `T13` → `#12`<br>  `T14` → `#11`<br>  `T15` → `#9` + `#11/#12` + 规则谓词校验<br>  `T16` → `#13, #14`（单瓶颈分支子集）<br>  `T17` → `#13, #14`（单瓶颈排班核心）<br>  **`T19`（`verify_analysis`, `C05`）** → 不暴露给 Agent 作黑盒代答；其职责分别落入**服务端双时间拦截**、**`#13` 有界公开状态预演**及 **离线确定性 Verifier**（含 `EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT` 与 `OMITTED_ACTIVE_NOTICES` 校验）<br>• **延后（Phase 3+）**：`T08`, `T09`, `T10`, `T11`, `T18`, `T23`, `T25`（小时聚合序列输入待流量预测接入后启用）<br>• **剥离（Out of Scope）**：`T20`（`C07`）、`T21`（`C08`）、`T22`（原目录同时支撑 `C04, C07, C08`）、`T24`（原目录同时支撑 `C06, C08`） |

---

### 2.2 外生限制冲突、船型、速度与水文流速语义的中立对齐

1. **外生限制冲突中立定义（已正式写入架构草案 §2.4、§3.2 与 §4.3）**：
   - 抽象定义：**当目标运行窗口或评估窗口 $[t_{\text{start}}, t_{\text{end}})$ 与截至 `as_of_utc` 已可见、授权合法且生效的外生通航管制（封航、单向控制、施工缩窄、临时吃水/限速、水文预警）发生时空及适用对象重叠，且计划/船舶运行参数确实违反其约束条件时，构成 `EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT`**。
   - **分层区分与强制校验枚举**：架构草案在 L2 `reason_code` / `secondary_reason_codes` 及 Verifier 断言中正式纳入：
     - `EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT`：严格区分两类语义——(a) **使计划确实不可行的硬冲突**（如计划航速 `10 kn` 违反通告 `8 kn` 限速，或在有效 `closure` 时段内强行通过封航区段）；(b) **仅新增条件限制但计划仍合规（非冲突）**（如通告新增 `8 kn` 限速，而既定计划航速为 `7 kn` 且满足其余约束，则计划**可行，不判硬冲突**）；
     - `OMITTED_ACTIVE_NOTICES`：漏引或漏查截至 `as_of_utc` 可见且与目标区间重叠的适用通告（须通过 `#11` 全集合及摘要 `/active_set_digest` 校验覆盖完整生效集）；
     - **过滤与豁免边界**：`available_at_utc > as_of_utc` 的未来通告严禁引用；`status != "active"`（即 `status in {"superseded", "cancelled", "retracted", "expired"}`）或 `authority_scope_valid == false` 的失效/无权通告严禁作为有效覆写约束；须校验船型豁免（例如通告仅针对 `tanker_hazmat` 时，`cargo` 不触发冲突）；邻接未重叠半开区间（例如 `[06:00Z, 08:00Z)` 通行结束而管制 `[08:00Z, 12:00Z)` 生效）不触发冲突。
2. **统一船型枚举与危化边界（与架构草案统一对齐）**：
   - RiverBench 中立枚举统一为 9 项：**`cargo`**（一般货船）、**`container_feeder`**（集装箱支线船，`cargo` 子类）、**`bulk_carrier`**（散货船，`cargo` 子类）、**`tanker`**（一般非危化/未指明危化等级液货船）、**`tanker_hazmat`**（载运易燃/有毒/爆炸等危险货物船舶）、**`tug_barge_train`**（顶推/拖带船队）、**`passenger`**（客船）、**`engineering`**（工程施工船，废弃旧称 `engineering_workboat`）与 **`unknown`**（静态类型未知）。
   - 依据《长江江苏段船舶定线制规定（2021年）》（`交海规〔2021〕1号`）**第二十四条**：双底双壳或 2 型及以上散化船的法定豁免**仅修饰第（一）项**（船龄 26 年及以上老旧油船/化学品船），**不得全局豁免第（二）至（四）项**（如 2 型散化船载运闪点 `< 23°C` 化学品仍触发第（二）项）；法规原文表述为“原则上尽可能避免夜间航行；确需夜航的，应当采取必要的安全措施，谨慎行驶”（不虚设“未经海事审批即硬性禁止”条款）；对 `tanker` 或 `hazmat_declared == "unknown"` 缺证情形触发保守核验或降级为 `insufficient_evidence` / `human_review`。
   - 依据《定线制规定》**第十条**与**第二条**，不把第十条简化为静态船型白名单：未获第二条“核定水域内在航施工”豁免的 `engineering` 船与 `unknown` 类别仍须进入正常航行/安全前提及证据完整性分支评估。
3. **速度基准、单位换算与沿航道流速投影规范**：
   - **速度基准枚举与映射**：统一使用 `speed_basis: "sog" | "stw" | "unknown"`。旧原型文档中的标识 `speed_basis_unknown` 在接入 RiverBench 时映射为 `speed_basis = "unknown"`，并同步附带质量/原因标识 `SPEED_BASIS_UNKNOWN`（当规则判定依赖航速且基准未知且无法换算时，须触发 `insufficient_evidence` 分支或保守区间核查）。
   - **单位换算系数**：固定采用国际标准换算 **`1 kn = 0.514444 m/s`**（即 `1 m/s = 1.943844 kn`）。
   - **水文流速 `flow_velocity_mps` 投影正负号约定**：水文工具 `#8` 返回的 `flow_velocity_mps` 定义为**沿航道中心线下游方向（downstream channel-axis）投影分量**（`> 0` 表示顺流向下游流动，`< 0` 表示涨潮流等向上游逆向流动）。船舶沿航道方向矢量 `u_vessel`（下游取 `+1`，上游取 `-1`）与流速共同决定顺逆流状态：
     - `v_along_flow = u_vessel * flow_velocity_mps`；
     - `v_along_flow > +flow_eps` 判定为**顺流（with_current）**，`v_along_flow < -flow_eps` 判定为**逆流（against_current）**，`|v_along_flow| <= flow_eps` 判定为**近静水死区（`slack_water`）**；**严禁用船档静态字段 `declared_direction`（`upstream`/`downstream`）直接等价代替实测顺逆流**；
     - 对水航速换算（仅在取获同一时空快照 `flow_velocity_mps` 且 `speed_basis == "sog"` 时执行）：沿航道矢量关系 `v_sog_along_kn = v_stw_along_kn + (flow_velocity_mps / 0.514444)`；缺测流速时保持 `stw_kn = null` 并标记质量警示。

---

### 2.3 去耦审计：中立业务定义 vs. `RIVER-Agent` 实现耦合

| 审计维度 | 应吸纳进 RiverBench 的中立内河业务定义 | 必须剥离的 `RIVER-Agent` 特有实现与 UI 耦合 |
| :--- | :--- | :--- |
| **运行框架与 Agent 形态** | 单一岸端 VTS/航道监管视角；证据不足/歧义时主动澄清或安全拒答；辅助决策可溯源边界 | `deepseek-harness-sdk`、`dsh_config/river-agent.patch.yml`、14 个禁用工具清单、`dsh-plan-mode` 软提示词、`dsh web` |
| **工具契约与数据通道** | 水域/桥梁消歧（`ambiguous_candidates`）、`observed_at` / `available_at` / `as_of` 双时间防泄漏、数据质量与陈旧度指标 | `mcp__river__*` 命名空间、`ResultStore` SQLite/TTL/`ser_`/`fct_` 引用协议、`TraceStore` JSONL 信封 |
| **预测与模型约束** | “严格科研不可降级”与“容错运行”差异语义；`EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT` 与 `OMITTED_ACTIVE_NOTICES` 中性证据约束 | `model_registry.yaml` 硬编码、`DsfNetMockAdapter` 合成公式、具体模型权重 |
| **数据规模与原型假数据** | 桥区/交汇区/港区/分汊/船闸分类、通告独立撤销/替代事件链（`superseded_by` / `cancelled` / `retracted`）语义 | `generate_mock_data.py` 1,680 行正弦流与 8 条虚构 `NTC-2026-*` 文本 |

---

## 3. 面向 Phase 2 落地的可复用与补齐路径

基于上述对齐，Phase 2 的推进遵循“**双时间防泄漏 + 船型/速度/流速投影口径统一 + K01/K02/K05/K08/K11 最小垂直贯通切片**”路线：在 Phase 2a 交付德国、美国、中国三组最小数据联接与 `check_compliance.py` / 规则基线 / 6 类时间回归 / Verifier 误判率审计，达到唯一准出闸门后再扩充至 Phase 2b 的 45 题 MVP 题集（详见 [riverbench_v01_architecture_draft.md](riverbench_v01_architecture_draft.md) §5）。
