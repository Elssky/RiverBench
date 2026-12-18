# `RIVER-Agent` 既有应用场景、工具体系与 RiverBench 三层架构重构映射报告

> **盘点对象**：`E:/github/RIVER-Agent`（严格只读审计，未对仓库做任何修改）  
> **基准版本**：`main` 分支最新提交 `96dd1c4` 及其工作区未提交 MVP-0 变更（共 4 个已跟踪修改文件 + 12 项未跟踪新增目录/文件，均为盘点前既定状态）  
> **对齐目标**：RiverBench v0.1 主战场视角——**岸端内河航段交通运行监管与管控决策（VTS / 航道管理视角）**  
> **修订记录（v0.2 · 盲审 B1 闭环）**：增补 K01–K13、C01–C23、T01–T25 至 RiverBench 工具/题型/阶段的显式全量覆盖与延后对照矩阵；固化 `EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT` 与 `OMITTED_ACTIVE_NOTICES` 中立语义；对齐 `tanker` / `tanker_hazmat` / `unknown` 船型及速度口径。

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

基于 `docs/TASK_CAPABILITY_TOOL_CATALOG.md`（§5–§8、§12）、`docs/DISCUSSION_ROADMAP.md` 与 `docs/MVP0_IMPLEMENTATION_SPEC.md`，`RIVER-Agent` 已梳理的应用场景覆盖 **K01–K13 单任务场景** 与 **复合/主动运行场景**：

| 编号 | 场景名称 | 典型自然语言请求（源自目录文档） | 规划工具链 | 当前实现状态 |
| :--- | :--- | :--- | :--- | :--- |
| **K01** | 区域交通态势查询 | “现在南京某桥区有多少艘船？”“哪些航段船舶密度高？”“分析当前某交汇区整体交通情况” | `T01 -> T03 -> T07`（按需 `T05, T06`） | ⏳ 规划（P1） |
| **K02** | 单船状态与历史轨迹 | “查一下这艘船最近30分钟的航行轨迹”“过去两小时平均航速”“刚才经过了哪些航段” | `T02 -> T04`（按需 `T05, T12`） | ⏳ 规划（P1） |
| **K03** | 多船轨迹预测 | “预测这艘船未来5分钟位置”“预测桥区附近5艘船未来轨迹”“哪些船未来10分钟进入交汇区” | `T03/T02 + T04 -> T05 -> T08`（按需 `T01, T06`） | ⏳ 规划（P1） |
| **K04** | 多船冲突与碰撞风险 | “未来5分钟哪些船可能发生冲突？”“两船是否存在碰撞风险？”“分析某交汇区当前风险最高船舶” | `T03/T04 -> T05 -> T08 -> T11 -> T19`（按需 `T02, T06, T13-T15`） | ⏳ 规划（P1） |
| **K05** | 船舶异常行为分析 | “这艘船为什么突然减速？”“找出最近一小时异常偏航船舶”“哪些船舶超速或异常停航？” | `T04 -> T05 -> T12`（按需 `T02, T06, T13, T14, T18`） | ⏳ 规划（P1） |
| **K06** | 航道拥堵现状分析 | “目前哪个航段最拥堵？”“为什么最近30分钟该航段船速持续降低？”“某桥区是否形成瓶颈？” | `T01 -> T03 -> T07 -> T10`（按需 `T09, T14, T05`） | ⏳ 规划（P1） |
| **K07** | 交通流与拥堵预测 | “预测未来一小时/24小时某航段流量”“未来两小时哪些航段可能拥堵？”“上游增长是否影响下游？” | **MVP-0**：`T01 -> T25 -> T09 -> T14 -> T19`；完整：`+ T10, T05` | ✅ **MVP-0 模拟切片已实现**（不含拥堵分析 `T10`） |
| **K08** | 航行规则与通航条件 | “某桥区目前有什么通航限制？”“这艘船现在能否通过指定航段？”“最近有哪些新发布航行通告？” | **MVP-0**：`T01 -> T14 -> T19`；完整：`+ T13, T15` | ✅ **MVP-0 通告检索已实现**（不含规则库 `T13` 与单船通行约束校核 `T15`） |
| **K09** | 通航事件影响分析 | “临时封航会影响哪些船舶？”“桥区施工会不会造成周边拥堵？”“水位下降可能影响哪些船舶？” | `T01, T03, T14, T15`（按需 `T06, T07, T09, T10`） | ⏳ 规划（P2） |
| **K10** | 航路规划与推荐 | “从当前位置到目标港区有哪些可行航路？”“推荐低风险航路”“比较两条候选航路风险与通行时间” | `T02, T13, T14, T15, T16, T19`（按需 `T08, T11, T09`） | ⏳ 规划（P2） |
| **K11** | 交通组织与协同优化 | “未来10分钟进入桥区船舶如何安排通行顺序？”“上游船流增加如何调整交通组织？”“如何降低交汇区冲突与等待？” | `T03, T07, T11, T17, T19`（按需 `T08, T09, T14, T15`） | ⏳ 规划（P2） |
| **K12** | 综合分析与报告 | “生成今天某航段交通运行报告”“总结过去一周异常事件和拥堵”“综合分析某交汇区问题并提建议” | `T23 + T03/T04/T07`（按需 `T09, T11, T12, T14`） | ⏳ 规划（P1） |
| **K13** | 自动任务管理（跨业务） | “每天早8点分析桥区未来5分钟碰撞风险并在高风险时通知我”（K13+K04）；“持续监测某船直至离开桥区”（K13+K02+K04） | `T20`（定时）/`T21`（监测）/`T22`（状态）/`T24`（通知） | ⏳ 规划（P1，事件触发暂缓） |

**核心端到端代表场景（已贯通回放）**：  
在 `2026-11-10T20:00:00+08:00` 对南京长江大桥桥区（`M-02`）执行未来 24 小时流量预测（K07），并检索同期通告（K08）。预测窗口 `2026-11-10T19:00`–`2026-11-11T18:00` 与 `NTC-2026-001`（`2026-11-11T08:00`–`14:00` 桥墩养护单向限时通航）重叠，独立验证器 `verify_analysis` 返回 `verdict="pass_with_caveats"` 与 `EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT`。

---

### 1.3 目标角色、输入数据模态与工具/Skill 清单

1. **目标角色**（见 `README.md`, `docs/presentation/river-agent-intro.tex`）：
   - **区域交通管理人员 / 岸基值班人员（VTS / 航道监管）**：掌控辖区交通态势、瓶颈拥堵、冲突风险、定时巡检告警与交通组织建议（**主视角**，且明确声明不替代海事部门发出强制指令）。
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
   - **Skill 状态**：仓库中 **不存在任何自研 Agent Skill**；相反，`dsh_config/river-agent.patch.yml` 显式设置了 `tool-skill: disabled: true`（连同 `tool-bash`、`tool-pwsh`、`tool-fs`、`tool-subagent` 等共 14 个内置工具全部禁用），通过 `system-prompt.personaPrefix` 和 `plan-mode.section` 注入航运分析工作流约束。

---

### 1.4 交互流架构与已有测试基础

1. **交互流架构（无自研前端代码）**：
   - `RIVER-Agent` 通过 `src/river_agent/runner.py` 驱动预构建 `deepseek-harness-sdk-runtime-win-x64.exe` 执行 ReAct 循环，并借由 `dsh web` 复用内置 Web UI（`dsh-plan-mode` 为纯系统提示词软引导）。
2. **已有测试现状**：
   - `tests/` 包含 **45 个工程单元测试**（覆盖数据生成不变量、`as_of_time` 防泄漏截断、Model Registry 降级与科研模式严格报错、SHA-256 篡改检测、跨源冲突检测、MCP stdio 全链路及本地 HTTP SSE 模型打桩）。
   - `docs/DISCUSSION_ROADMAP.md` 明确将“阶段 07：Benchmark 与科研验证”列为 `⏳ 待系统讨论`，当前**尚无**评测集切分或端到端 Agent 评测指标。

---

## 2. 去耦审计与中立业务映射（v0.2 增量固化）

### 2.1 K01–K13、C01–C23、T01–T25 → RiverBench 题型 / 工具 / 阶段显式对照表

> **边界原则**：RiverBench v0.1 仅将已有确定性输入、可验证工具通道与物理/法规判据的内容计入“已覆盖”，未定义预测模型/碰撞几何接口/调度运维的功能**显式标为延后项（Deferred）**，不虚标覆盖。

| `RIVER-Agent` 任务 | 关联能力（C01–C23）与逻辑工具（T01–T25） | RiverBench v0.1 对应工具（#1–#14） | RiverBench 题型与阶段状态 | 延后项与边界说明 |
| :--- | :--- | :--- | :--- | :--- |
| **K01 区域交通态势** | `C01, C03, C06, C07` / `T01, T03, T05, T06, T07` | `#5 get_reach_topology`, `#6 map_position_to_reach`, `#7 find_nearby_vessels_and_zones`, `#8 get_hydromet_series` | **L1**（Phase 2a 小切片纳入区域断面密度与实体消歧测试） | `T01` 实体消歧与 `T25/T05` 质量诊断须在 `#5/#6/#8` 中显式输出 `ambiguous_candidates` 与 `quality_flags` |
| **K02 单船状态与轨迹** | `C02, C04, C05` / `T02, T04, T05, T12` | `#1 query_vessel_profile`, `#2 get_ais_track_stats`, `#3 detect_ais_anomalies`, `#4 compute_trajectory_kinematics` | **L1 & L2**（Phase 2a 核心） | 单船轨迹查询全面按服务端 `as_of_utc` 截断并统一标注速度口径（SOG/STW） |
| **K03 多船轨迹预测** | `C08` / `T08` | *无对应工具* | **延后（Phase 3+）** | v0.1 不包含独立预测引擎，**不计为已覆盖** |
| **K04 多船冲突与碰撞** | `C11` / `T11` | *无 DCPA/TCPA 独立计算工具* | **延后（Phase 3+）** | v0.1 仅支持 `#7` 当前纵向分隔距离查询；精确 DCPA/TCPA 多船碰撞风险推迟至 Phase 3 |
| **K05 船舶异常行为** | `C12` / `T12` | `#2, #3, #4, #5, #8, #11, #12` | **L2**（Phase 2a/2b 核心，含 5 类 Benign Controls） | 跨源归因替代单纯 AIS 异常检测 |
| **K06 航道拥堵现状** | `C10` / `T10` | `#7, #10 check_lock_queue_state`（局部） | **部分覆盖 / 核心延后** | 船闸排队可由 `#10` 表达；宏观自由流-拥堵密度指标 `T10` 延后至 Phase 3 |
| **K07 交通流与拥堵预测** | `C09` / `T09, T25` | *无流量预测工具* | **延后（时间基础先行验证）** | 预测引擎延后；但其防泄漏内核（`available_at <= as_of`、窗口重叠冲突 `EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT`）通过**时序区间/通告查询与运行窗口兼容性检验**先在 Phase 2a/2b 落地 |
| **K08 航行规则与通航条件** | `C13, C14, C15` / `T01, T13, T14, T15` | `#9 compute_under_keel_and_air_clearance`, `#11 query_active_notices`, `#12 lookup_navigation_rules` | **L1 & L2**（Phase 2a 核心） | 通过 `#9/#11/#12` 补全 `RIVER-Agent` 尚未实现的 `T13`/`T15` |
| **K09 通航事件影响分析** | `C14, C15` / `T01, T03, T14, T15` | `#5, #7, #9, #11, #12` | **L2**（Phase 2b 纳入） | 分析封航/施工/枯水对给定区段在航船舶的约束影响 |
| **K10 航路规划与推荐** | `C16` / `T16` | `#13 simulate_lock_and_reach_queue`, `#14 submit_operational_decision` | **L3 子集**（Phase 2b 单瓶颈分支/锚泊决策） | 全域多分支拓扑路由延后；Phase 2 覆盖单瓶颈分流与停泊抉择 |
| **K11 交通组织协同优化** | `C17` / `T17` | `#13`, `#14` | **L3 核心**（Phase 2a 单瓶颈排班 → Phase 2b 多约束） | 受 0/1 物理/法规硬门控与排队效用评估 |
| **K12 综合分析与报告** | `C18, C23` / `T18, T23` | *无自由文本报告评分* | **延后 / 非主指标** | 长文报告生成不列入确定性自动评分，仅在输出字段保留简要可溯源结构化摘要 |
| **K13 自动任务管理** | `C19–C22` / `T20–T22, T24` | *不纳入评测协议* | **剥离（Out of Scope）** | 定时轮询/任务运维属于宿主系统调度，不属于交通研判模型能力；仅提取“面对态势变化的**中性分级预警决策输出**”入 L2/L3 |

### 2.2 外生限制冲突、船型与速度语义的中立对齐

1. **外生限制冲突中立定义（对齐 `EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT` 与 `OMITTED_ACTIVE_NOTICES`）**：
   - 抽象定义：**当目标运行窗口或评估窗口 $[t_{\text{start}}, t_{\text{end}}]$ 与截至 `as_of_utc` 已可见且生效的外生通航管制（封航、单向控制、施工缩窄、临时吃水/限速、水文预警）发生时空及适用对象重叠时，构成 `EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT`**。
   - **分层区分**：必须区分“使既定航行/通行计划**被实际证伪**（不可行）”与“仅产生**运行适用性条件化**（如须降速至 8 节后仍可通行）”，且强制同步校验：
     - `OMITTED_ACTIVE_NOTICES`：漏引或漏查生效期内适用通告；
     - 尚未可见过滤（`available_at_utc > as_of_utc` 的未来通告严禁引用）；
     - 替代/撤销过滤（`status in {"superseded", "cancelled"}` 的失效通告严禁作为现行约束）；
     - 船型豁免（例如通告仅针对危化品船时，普通货船不触发冲突）；
     - 邻接未重叠窗口（例如 06:00 结束通过而管制 08:00 生效，不得误报冲突）。
2. **船型映射与安全边界（禁止默认把普通液货船判为危化品船）**：
   - 在 RiverBench 中立枚举中严格区分：**`cargo`（干散/件杂/集装箱等普通货船）**、**`tanker`（一般非危化/未指明危化等级液货船）**、**`tanker_hazmat`（明确载运易燃/有毒/爆炸等危险货物船舶）**、**`passenger`（客船）**、**`engineering`（工程施工船）**、**`tug_barge_train`（顶推/拖带船队）** 与 **`unknown`（静态类型未知）**。
   - 涉及危化品夜间禁航或隔离间距规章时，仅对 `tanker_hazmat` 触发强禁令；对 `tanker` 或 `unknown` 且缺少危化声明数据时，必须触发“核实声明或标记 `insufficient_evidence` / `human_review`”，严禁静默按危化品船一刀切拦截。
3. **速度语义规范化**：统一区分 **`sog_kn`（对地航速，Speed Over Ground）**、**`stw_kn`（对水航速，Speed Through Water）** 与 **`speed_basis_unknown`**；流速修正仅在取得同一时空快照的水文 `flow_velocity_mps` 时计算，否则保持 `stw_kn = null` 与质量警示。

### 2.3 去耦审计：中立业务定义 vs. `RIVER-Agent` 实现耦合

| 审计维度 | 应吸纳进 RiverBench 的中立内河业务定义 | 必须剥离的 `RIVER-Agent` 特有实现与 UI 耦合 |
| :--- | :--- | :--- |
| **运行框架与 Agent 形态** | 单一岸端 VTS/航道监管视角；证据不足/歧义时主动澄清或安全拒答；辅助决策可溯源边界 | `deepseek-harness-sdk`、`dsh_config/river-agent.patch.yml`、14 个禁用工具清单、`dsh-plan-mode` 软提示词、`dsh web` |
| **工具契约与数据通道** | 水域消歧（`ambiguous_candidates`）、`observed_at` / `available_at` / `as_of` 三元组防泄漏、数据质量与陈旧度指标 | `mcp__river__*` 命名空间、`ResultStore` SQLite/TTL/`ser_`/`fct_` 引用协议、`TraceStore` JSONL 信封 |
| **预测与模型约束** | “严格科研不可降级”与“容错运行”差异语义；`EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT` 等中性证据约束 | `model_registry.yaml` 硬编码、`DsfNetMockAdapter` 合成公式、具体模型权重 |
| **数据规模与原型假数据** | 桥区/交汇区/港区/分汊/船闸分类、通告替代链（`superseded_by`）与撤销（`cancelled`）语义 | `generate_mock_data.py` 1,680 行正弦流与 8 条虚构 `NTC-2026-*` 文本 |

---

## 3. 面向 Phase 2 落地的可复用与补齐路径

基于上述对齐，Phase 2 的首要任务不是一次性建设全部 13 类场景，而是按照“**双时间防泄漏 + 船型/速度口径统一 + K01/K02/K05/K08/K11 最小垂直贯通切片**”原则，先交付可独立审计与可复现的小切片，再依据四类硬门禁向完整 MVP 演进（详见 [riverbench_v01_architecture_draft.md](riverbench_v01_architecture_draft.md) §5）。
