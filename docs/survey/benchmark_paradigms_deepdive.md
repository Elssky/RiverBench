# 五大标杆 Agent Benchmark 源码级深度拆解与 RiverBench 调研基线

> **文档状态**：Phase 1 竞品与范式调研定稿（v0.1）  
> **调研原则**：所有仓库路径、工具签名、评分公式与论文指标均依据公开 GitHub 仓库源码及论文正文/预印本核验；若目标仓库部分文件暂未公开或采用 LFS/私有托管，均在对应章节中显式标注。

---

## 1. 调研总览与对比矩阵

为构建面向**内河航道运行研判与管控决策**的高可信 Benchmark（**RiverBench**），本阶段选取五个最具代表性的领域交互式 Agent 评测基准开展源码级与方法论级拆解，并补充参考 `GeoBenchX` 与 `TravelPlanner` / `ScienceAgentBench` 的约束验证机制。

| 基准名称 | 核心来源（论文 / 仓库） | 领域定位 | 公开状态与源码可及性核验 | 核心方法论标签 |
| :--- | :--- | :--- | :--- | :--- |
| **MariBench** | AAAI-27, [arXiv:2612.12986](https://arxiv.org/abs/2612.12986)<br>[luhe-research/MariBench](https://github.com/luhe-research/MariBench) | 海事 AIS 运行研判（开阔水域） | 工具/框架/评测脚本全公开；`data/cases/` 暂未上传（README 注明 *coming soon*） | 原始记录藏于工具后、L1/L2/L3 同源分层、Benign Controls 负样本、87% 过度升级诊断 |
| **GeoAgentBench (GABench)** | *Geo-spatial Info. Sci.* (2026)<br>DOI `10.1080/10095020.2026.2736957`<br>[GeoX-Lab/GABench](https://github.com/GeoX-Lab/GABench) | GIS 多步空间分析与制图 | 工具链、MCP 服务与评测源码全公开；`benchmark/benchmark.csv` 为 Git LFS 指针（193,385 B） | FastMCP 原子工具链、PEA（逆向对齐 + 变量流映射）、VLM 视觉制图裁判 |
| **GeoBenchX** *(辅参)* | GeoGenAgent '25, [arXiv:2503.18129](https://arxiv.org/abs/2503.18129)<br>[Solirinai/GeoBenchX](https://github.com/Solirinai/GeoBenchX) | 多步商业 GIS 工具调用 | 任务集（202 题）、工具与评估代码全公开 | 含不可解任务与显式 `reject_task()`、3 裁判 LLM 面板（0/1/2 分制） |
| **MedAgentBench** | *NEJM AI* (2025), [arXiv:2501.14654](https://arxiv.org/abs/2501.14654)<br>[stanfordmlgroup/MedAgentBench](https://github.com/stanfordmlgroup/MedAgentBench) | 虚拟 EHR 临床工作流 | 任务集（300 题）、FHIR Docker 与评测入口公开；核心判分器 `refsol.py` 托管于独立外链防泄露 | HL7 FHIR R4 标准交互、时间戳抖动脱敏、GET 实时查询 + POST 拦截后验校验 |
| **τ-bench** | [arXiv:2406.12045](https://arxiv.org/abs/2406.12045)<br>[sierra-research/tau-bench](https://github.com/sierra-research/tau-bench) | 高规则合规对话与数据库操作 | 环境、数据库、规则手册与评测器全公开（已演进至 `tau2`/`tau3-bench`） | Markdown 政策约束 + 模拟用户、SHA-256 数据库终态哈希等价、$\text{pass}^k$ 稳定性 |
| **PowerAgentBench** | PowerAgentBench-SS ([arXiv:2606.18789](https://arxiv.org/abs/2606.18789))<br>PowerAgentBench-Dyn ([arXiv:2606.20401](https://arxiv.org/abs/2606.20401))<br>[Power-Agent/PowerAgentBench](https://github.com/Power-Agent/PowerAgentBench) | 电力系统稳态/动态运维规划 | 稳态子基准（含 RestoreBench）与自研 DC 求解器全公开；动态赛道部分依赖 PSS/E、PowerFactory 商业软件 | 契约化仓规范（`AGENTS.md`）、Public/Hidden 物理隔离、求解器硬约束、`false_safe_rate` 与 `anytime_risk_auc` |

---

## 2. 五大标杆基准源码级深度拆解

### 2.1 MariBench：海事 AIS 运行研判的直接领域近亲

#### 2.1.1 定位、数据规模与源码可及性
- **定位**：首个面向真实原始 AIS（Automatic Identification System）数据的交互式海事运行研判 Benchmark，聚焦远洋/沿海集装箱船轨迹异常、ETA（预计到达时间）可靠性及航行状态研判。
- **数据规模**：
  - 基础语料源自 2023 年全年真实集装箱船 AIS 交通数据，共构建 **380 个案例**（单案例时间跨度最高达数天）。
  - 依据 `README.md` 与 `scripts/run.py` 默认配置，同一底层证据贯穿三个认知层级：
    - **L1 (Perception / Grounding)**：`l1_grounding_380.jsonl`（380 题）；
    - **L2 (Operational Judgment)**：`l2_anomaly_168.jsonl`（168）+ `l2_eta_112.jsonl`（112）+ `l2_trajectory_100.jsonl`（100）= 380 题；
    - **L3 (Operational Decision Support)**：`l3_decision_280.jsonl`（280 题）。
- **源码可及性说明**：`maribench/tools.py`、`maribench/harness.py`、`maribench/scorer.py` 及 `scripts/run.py`、`score_l1.py`、`score_l2.py`、`score_l3.py` 均已完整开源；`data/cases/` 数据文件目前尚未发布（`README.md` 标注 *"The benchmark cases are coming soon."*）。

#### 2.1.2 原始数据 Schema（由工具与运行器源码反演确认）
依据 `maribench/tools.py`（L24–L42, L148–L192）与 `maribench/harness.py`（L299–L305），每个 Case 对象包含：
- `ais_data.records`：时序 AIS 点列表，字段包括 `timestamp_utc`（兼容 `ts_utc`/`timestamp`）、`lat`、`lon`、`sog`（或 `speed`，单位节）、`cog`（或 `course`，单位度）、`nav_status`（或 `navigation_status`）。
- `ais_data.static`：静态报文，含 `destination`、`eta`（兼容 `MM-DD HH:MM` 或 ISO 格式）、`ship_type`、`length`、`draught`。
- `derived_features`：预计算的辅助特征（如 `destination_lat/lon`、`distance_to_destination_nm`、`bearing_to_destination`、`course_vs_destination_delta`、`median_speed_kn`）。
- `outcome_gold` & `process_gold`：真值标签与期望工具集合（`expected_tools`）。

#### 2.1.3 工具暴露与数据隐藏机制
- **9 个确定性纯测量工具**（`maribench/tools.py`）：
  1. `ais_gap_detector(window?)`：计算相邻报文间隔 `dt_seconds`、两点 Haversine 海里距离 `distance_nm` 与推算航速 `derived_speed_kn`，返回最大中断 `max_gap`；
  2. `position_jump_detector(speed_threshold=80.0, window?)`：检索推算航速 $\ge 80$ kn 的异常跳点对；
  3. `speed_summary(window?)`：统计首/末/最小/最大/中位 SOG 及 `<= 0.5 kn` 的近零速计数；
  4. `eta_estimator(distance_nm?, speed_kn?, point_b?, window?)`：用直线 Haversine 距离除以中位速度粗算 ETA，显式附带 `approximation_warning`；
  5. `eta_status_checker(window?)`：对比静态 ETA 与观察窗口起止时间差；
  6. `static_ais_field_checker(window?)`：读取船型、船长、吃水、目的港与静态 ETA 特征；
  7. `course_trend(window?)`：计算相邻航向变化 `min(|Δ|, 360-|Δ|)` 的最大值与中位数；
  8. `distance_calculator(point_a?, point_b?, window?)`：球面距离与方位角计算；
  9. `stationary_state_checker(window?)`：统计近零速比例、首尾位移漂移 `position_drift_nm` 与 `nav_status` 分布。
- **隐藏机制**（`maribench/harness.py` L257–L312）：在 L1、L3 及 `--no-summary` 模式下，Prompt 仅暴露 `task_family`、`task_prompt`、合法枚举集（`allowed_reason_codes` / `allowed_actions`）和工具列表，**严格隐藏** `record_count`、`time_window`、`static` 与 `derived_feature_summary`，强迫 Agent 通过工具获取原始测量值；同时提供 `--no-tools` 模式作为无工具基线对照。

#### 2.1.4 确定性 Verifier 核心算法
- **L1 (`scripts/score_l1.py`)**：从 `final_answer` 提取目标字段，按 `number`（取预测与真值小数位数的较小值 `min(_decimal_places(gold), pred_places)` 做 `ROUND_HALF_UP` 四舍五入）、`integer`、`dict`、`string`（小写去空格）进行精确比较，并核验是否调用了期望工具（`bool(expected & called)`）。
- **L2 (`maribench/scorer.py`)**：
  1. **结果得分 (`_score_outcome`)**：定义了 18 个 `CANONICAL_REASON_CODES` 与 `REASON_ALIASES` 同义词映射；命中 `accepted_reason_codes` 得 1.0，命中 `partial_reason_codes`（如 `ais_gap` 与 `repeated_ais_gap`、`position_jump` 与 `impossible_speed` 互为部分匹配）得 0.5，另独立判别 `human_review` 布尔值和 `uncertainty`（4 级枚举）。
  2. **过程得分 (`process_score`)**：取三项均值——工具选择 F1（`_score_tool_selection`）、案例规则参数/证据断言（`_argument_check_for_case`）、路径有效性（`_score_path`，出现工具报错 `-0.25`、重复相同参数调用 `-0.25`、未正常输出 `final_answer` `-0.5`）；另统计步数冗余惩罚 `_score_efficiency`。
  3. **过度升级判定（核心负样本逻辑）**：当 `gold_reason == "no_operational_anomaly"`（良性对照样本）且模型输出落在严重异常集合 `_severity = {"ais_gap", "repeated_ais_gap", "extreme_ais_gap", "position_jump", "impossible_speed"}` 时，标记 `over_escalation = True`。例如 `low_motion_gap_control` 案例要求同时检索 `ais_gap_detector`（`dt >= 3600s`）和 `speed_summary`（`median_speed <= 0.5 kn`），即停泊/低速期间的正常信号间隔不应升级为告警。
- **L3 (`scripts/score_l3.py`)**：限定 5 类离散动作本体 `ACTION_ONTOLOGY = {escalate_alert, clear_benign, continue_monitoring, request_more_evidence, flag_human_review}`，判定 `action_correct`、`over_commit`（对不充分证据或良性事件强行告警/放行）、`over_defer_serious`（对严重异常过度推诿）及 `off_ontology`。

#### 2.1.5 防作弊与核心实验发现
- **防作弊**：`data_behind_tools` 阻止上下文直读；L2 过程分检查 `argument_checks` 确保工具真实返回有效测量值而非空转；系统 Prompt 声明 *"Tools return measurements only; you must decide the operational interpretation."* 防止把规则判断外包给工具。
- **核心发现**：跨 9 家厂商 17 个模型的测试表明：**瓶颈在研判而非取数（Grounding 79%–100% vs Judgment 45%–62%）**；工具调用模式下，Agent 在良性对照样本上出现高达 **87% 的中位数过度升级率（Over-Escalation Bias）**——模型在没有工具时倾向谨慎弃权，一旦通过工具看到“6 小时 AIS 间隔”等真实良性伪影，便反射性地将其判为异常。

---

### 2.2 GeoAgentBench (GABench) 与 GeoBenchX：GIS 原子工具链与参数/拒答评测

#### 2.2.1 定位与数据规模
- **GeoAgentBench (GABench)**：聚焦多步 GIS 空间分析与专题制图的动态执行基准。仓库 `toolbox/` 涵盖 7 大模块（`Data.py`、`GeoAI.py`、`Network.py`、`Raster.py`、`Spatial.py`、`Vector.py`、`Visual.py`），论文报道集成了 100+ 原子 GIS 工具（对应版本含 117–133 个函数，涵盖矢量、栅格、路网、GeoAI 与制图），任务集约 53–57 项跨 6 个 GIS 域（注：`benchmark/benchmark.csv` 以 Git LFS 存储，raw 下载为 193,385 B 指针文件，需本地 LFS 拉取后查看明细）。
- **GeoBenchX**：补充提供了 **202 项多步地理空间任务**（4 类复杂度，配备 23 个工具与 50 份数据表/矢量/栅格数据集），其突出贡献是引入**刻意不可解任务（Unsolvable Tasks）**检验模型识别工具/数据边界的能力。

#### 2.2.2 工具暴露与沙盒机制
- **GABench (`core/mcp_server.py`)**：采用 `FastMCP("GeoBench Toolbox")`，在启动时遍历 `toolbox/*.py`，通过 Python `inspect.getmembers` 动态反射注册所有非下划线开头的函数为 MCP 工具，支持 `stdio`（默认隔离单次运行）和 `http`（`127.0.0.1:8000`）双传输模式。
- **缺陷警示（源码 `README.md` L189）**：GABench 所有工具将中间矢量/栅格文件写入共享的 `./output` 目录，导致**不支持并行评测且存在跨实验文件覆盖风险**。RiverBench 必须从第一天起采用按 `run_id/task_id` 隔离的临时工作区或内存态只读视图。

#### 2.2.3 确定性 Verifier 核心算法
1. **轨迹与参数执行准确率 PEA (`evaluation/step_by_step.py`)**：
   - 过滤掉纯信息探查类可选工具（`OPTIONAL_TOOLS`，如 `get_vector_info`、`get_raster_info` 等），避免因“多看了一眼元数据”惩罚 Agent。
   - 计算三层序列指标：**`TAO`**（无序工具集合 P/R/F1）、**`TIO`**（保持相对顺序的子序列匹配）、**`TEM`**（严格前缀完全匹配）。
   - **PEA（Parameter Execution Accuracy）的“两遍扫描（Two-Pass）”算法**：
     - **Pass 1（Backward Alignment / Last-Attempt Alignment）**：从 GT 工具链末尾逆向回溯匹配预测轨迹中的对应工具，**自动吸收中间试错与参数重试**，仅锚定最终成功采纳的调用；
     - **Pass 2（Forward Variable Flow & Path Check）**：正向逐参数比对，允许非制图工具的 `output_name` 与后续 `*_path` 参数进行同构变量重命名映射（维护 `gt_outputs -> pred_outputs` 双射表 `var_map`），同时严格检查物理文件是否在 `output_dir` 中真实生成；对于列表参数采用回溯无序等价匹配，同时忽略无关展示参数（如 `title`）。
2. **多模态 VLM 裁判 (`evaluation/vlm_judge.py`) & 效率 (`evaluation/end_to_end.py`)**：
   - 使用 PIL 将 GT 地图与预测地图横向拼接（`stitch_images`）送入 VLM 裁判打分（0–100），并对标注数值规则的指标做 `JSON_VALUE` / `CSV_VALUE` 硬校验；
   - 计算步数效率 `Eff_macro = mean(N_gt / max(N_gt, N_pred))` 与 `Eff_micro`。
3. **GeoBenchX 的不可解拒答验证 (`geobenchx/evaluation.py`)**：
   - 在工具集中注入 `reject_task()`；评测由 3 个异构 LLM 裁判（Claude Sonnet 3.5、GPT-4.1、Gemini 2.5 Pro）按 0（不匹配）/ 1（部分匹配）/ 2（完全匹配）打分（与 50 题人工标注的一致性达 88%–96%）。实验揭示了明显的“解题 vs 拒答”权衡：`o4-mini` 不可解识别率达 90%，而部分强执行模型在不可解任务上仍易产生强行拼凑工具的幻觉。

---

### 2.3 MedAgentBench：高风险领域的 FHIR 沙盒与隐私脱敏范式

#### 2.3.1 定位与数据规模
- **定位**：Stanford ML Group 发布的虚拟电子病历（EHR）Agent 基准（发表于 *NEJM AI* 2025），针对临床真实交互而非静态医学选择题。
- **规模**：基于去标识化临床数据仓库（STARR）抽取 **100 名患者**、**700,000+ 条临床数据元素**（检验、体征、医嘱、诊断、用药），配以由执业医师编写的 **300 个患者特定任务**（覆盖 10 大临床类别，`data/medagentbench/test_data_v2.json` 核验确认为 300 条）。

#### 2.3.2 原始数据脱敏与 HL7 FHIR 沙盒接口
- **隐私脱敏实践**：所有患者标识替换为虚拟 MRN（如 `S6534835`），并在患者级别施加**时间戳抖动（timestamp jittering）**以抹除真实就诊日期关联，同时保留单个患者内部的临床时序因果关系。
- **接口暴露 (`data/medagentbench/funcs_v1.json`)**：基于国际医疗互操作标准 HL7 FHIR R4 构建 9 个标准 API 规范（6 个 `GET` 查询：`Condition`, `Observation(Labs)`, `Observation(Vitals)`, `MedicationRequest`, `Procedure`, `Patient`；3 个 `POST` 写入：`Observation`, `MedicationRequest`, `ServiceRequest`），通过 Docker 化 FHIR 服务运行（默认每任务 `max_round = 5`，每轮仅允许一次单调用）。

#### 2.3.3 确定性 Verifier 与防作弊亮点
- **非破坏性 POST 拦截与后验核验 (`src/server/tasks/medagentbench/__init__.py` L76–L92)**：源码级精巧设计在于：`GET` 请求实时穿透至只读 Docker FHIR 服务器获取真实返回；而当 Agent 发起 `POST` 写入医嘱或检查单时，任务循环仅校验其 JSON 格式是否合法，随即返回 `"POST request accepted and executed successfully"` 并将完整 Payload 保留在 `session.history` 中——**既避免了并发评测污染共享数据库状态，又使每个 Case 无需重刷百万级 FHIR 容器即可独立评分**。
- **判分器分离防污染 (`eval.py`)**：源码中仅留存调度壳 `eval()`，真正的任务级终态核验函数 `refsol.py`（核验 `resourceType`、`status`、`intent`、`subject.reference`、标准医学编码 LOINC/CPT/NDC 及数值/时间逻辑）托管于独立受控链接，有效防范基准源码被预训练语料抓取导致答案泄露。
- **实验发现**：全套基准远未饱和，前沿模型 Claude 3.5 Sonnet v2 成功率为 **69.67%**，GPT-4o 为 **64.00%**，暴露出多步 API 检索与严格 Schema 构造的稳定性短板。

---

### 2.4 τ-bench：政策约束、数据库终态核验与 $\text{pass}^k$ 稳定性范式

#### 2.4.1 定位与数据规模
- **定位**：由 Sierra Research 提出的多轮人机协同 Tool-Agent-User 基准（目前已迭代至 `tau2-bench` / `tau3-bench`），核心检验 Agent 在严格公司规章制度约束下，经多轮沟通与 API 调用完成状态变更的**合规性与跨次一致性**。
- **规模**：涵盖 **Retail**（零售退换货/改址/支付修改，16 个工具）与 **Airline**（航空订票/改签/行李/补偿券，15 个工具）两大领域，每个领域配套关系型 JSON 数据库（`users.json`、`orders.json`/`reservations.json`、`products.json`/`flights.json`）和详尽的 Markdown 政策文本（`wiki.md`）。

#### 2.4.2 确定性数据库终态等价核验算法
依据 `tau_bench/envs/base.py`（L27–L42, L121–L164）：
1. **递归可哈希归一化 (`to_hashable` + `consistent_hash`)**：对任意嵌套的 Dict/List/Set 递归按 Key 排序并转为不可变 Tuple，计算 SHA-256 摘要 `get_data_hash()`。
2. **终态对比流程 (`calculate_reward`)**：
   - 记录 Agent 交互结束后的数据库状态哈希 `data_hash`；
   - 重新加载初始数据库 `self.data = self.data_load_func()`，依次重放标准答案的写操作序列 `self.task.actions`（跳过只读与结束对话工具），计算理想终态哈希 `gt_data_hash`；
   - **当且仅当 `data_hash == gt_data_hash`（且所有 `task.outputs` 关键信息出现在对用户的最终回复文本中）时，`reward = 1.0`**。
- **方法论价值**：完全解耦“中间查询顺序与话术风格”和“最终业务状态正确性”，即使 Agent 多查了几次用户信息或改了调用顺序，只要写库终态与政策完全等价即判定成功；反之若违反政策（如未经用户确认直接退款或错算差价），哈希必然失配。

#### 2.4.3 $\text{pass}^k$ 工业级稳定性指标
依据 `tau_bench/run.py`（L180–L203），对于重复运行 $n$ (`num_trials`) 次、成功 $c_t$ 次的任务 $t$，系统计算无偏估计：
$$\widehat{\text{pass}}^k = \frac{1}{|T|} \sum_{t \in T} \frac{\binom{c_t}{k}}{\binom{n}{k}}$$
该指标刻画“**连续 $k$ 次独立执行均一次通过**”的概率，而非宽松的 $\text{pass}@k$（$k$ 次里蒙对一次即可）。实验数据显示了惊人的工业级可靠性落差：在 Airline 领域，GPT-4o 的 $\text{pass}^1$ 为 **0.420**，但 $\text{pass}^4$ 骤降至 **0.200**；Claude 3.5 Sonnet (20241022) 从 **0.460** 降至 **0.225**（Retail 域从 **0.692** 降至 **0.462**）。这证明单次测评会严重高估 Agent 在关键业务中的可用性。

---

### 2.5 PowerAgentBench（兼参 TravelPlanner / ScienceAgentBench）：物理硬约束与风险敏感评估

#### 2.5.1 定位、架构契约与 Public/Hidden Split
- **定位**：由 Harvard SEAS Power and AI Initiative 主导的电力系统运维规划 Agent 基准套件，包含 **Steady-State**（`n1_mitigation`、`n2_contingency_search`、`powerflow_restoration` aka RestoreBench）与 **Dynamic**（`model_quality_review`、`fault_severity_prediction`、`bess_controller_tuning`）六大自包含子基准。
- **仓库工程标准 (`AGENTS.md` + `tools/validate_benchmarks.py`)**：所有子基准强制遵循统一契约文件：`benchmark.json`（元数据与主次指标定义）、`actionspace.json`（含明确 `locked` / `out_of_scope` 边界声明）、`actioncost.json`（动作代价与预算上限，明确无效动作是否消耗预算）、`solution_template.json`、`baseline_summary.json`（含 do-nothing 基线）与离线单元测试 `tests/`。
- **严格隔离设计（以 `powerflow_restoration` 为例）**：每个语料库明确切分 `full/`（完整电网快照，仅评估器读取）、`lean/`（缩减版运行时快照）、`llm/`（可读 Scenario Card）与 **`private/`（`labels.json` 与已验证可达的 `witnesses.json` 见证解）**，确保每个题目都有经过求解器验证的确定性可行解，同时严防真值泄露。

#### 2.5.2 确定性物理约束验证器与风险敏感指标
1. **物理求解器拥有一票否决权**：
   - 在 `powerflow_restoration`（92 个 IEEE 118-bus 与 PEGASE 89-bus 非收敛快照）中，Agent 仅能从 3 类无功控制动作中最多执行 **10 步**；每步操作经隔离的 `pandapower` 潮流求解器判定，不仅要求 AC 潮流收敛，还必须满足发电机 P/Q 边界、平衡节点界限与全网连通性（电压越限则分离为质量分，不混入 0/1 可行性）。**无效或格式错误的动作照常扣减 1 步预算**。
2. **证据绑定的风险敏感评估 (`n2_contingency_search/steady_state_agentic.py`)**：
   - 面对海量 N-2 线路开断组合，Agent 只有 **80 次**精确 `validate` 预算和 12 轮交互，最终需上报 Top-20 高危故障及缓解调度。
   - **反空口猜题机制**：主指标 `validated_top20_recall` 仅计算 `reported & found`（必须消耗真实 `validate` 预算查核过的故障才予计分），同时显式追踪 `unvalidated_claim_rate = len(reported - found) / len(reported)`。
   - **安全与遗憾指标**：
     - `false_safe_rate`：隐藏预言机前 5% 高危故障（`danger_quantile = 0.95`）中被漏报的比例；
     - `severity_weighted_false_negative`：按真实严重度加权的漏报损失；
     - `severity_regret`：$\text{best\_oracle} - \text{best\_validated}$；
     - `anytime_risk_auc` 与 `anytime_risk_at_{25,50,75,100}`：刻画随 `validate` 预算消耗比例线性推进时，发现危险总风险的曲线下面积（越早发现最严重故障得分越高）。
3. **参照对比 `TravelPlanner` 与 `ScienceAgentBench`**：
   - `TravelPlanner` 将验证拆分为 **Delivery Rate**、**Commonsense Constraints**（时空连续性、餐饮/住宿常识）与 **Hard Constraints**（明确数值与偏好上限），在“无唯一标准解”的多约束规划中，验证器只检查约束集全部满足（Final Pass Rate）而非匹配单一参考轨迹。
   - `ScienceAgentBench` 则通过沙盒执行科学代码并核对数据产物与可视化脚本，强调可复现的科学计算链条。

---

## 3. RiverBench 必抄作业 vs 必须超越的代差矩阵

### 3.1 “必抄作业”：从五大标杆直接继承的工程与评测支柱

| 借鉴来源 | RiverBench v0.1 必抄工程机制 | 落地价值 |
| :--- | :--- | :--- |
| **MariBench** | ① 大表隐藏于确定性只读工具之后（`data_behind_tools`）；② L1/L2/L3 同源证据分层递进；③ 强制设置 **Benign Controls** 对照负样本与 `Over-Escalation Rate` 指标 | 避免模型依靠上下文暴力扫描或盲猜；直接诊断“高取数、低研判、高误报”核心顽疾 |
| **GABench / GeoBenchX** | ① FastMCP 标准工具暴露 + 按任务隔离的输出目录；② **PEA（Last-Attempt Alignment）** 过滤中间重试噪声；③ **显式拒答/证据不足通道**与不可解负样本 | 允许合理试错探索而不误伤最终参数评估；精准区分工具调用能力与边界自知能力 |
| **MedAgentBench** | ① 实体匿名化 + **时间偏移脱敏**；② `GET` 只读库直连 + 写入/控制动作拦截暂存后验校验；③ `refsol` 与数据集分离防污染 | 解决内河真实 AIS 的 MMSI/商业敏感性与合规壁垒，保持沙盒并发无状态污染 |
| **τ-bench** | ① 领域规章（避碰规则/定线制）作为结构化政策输入；② 不绑定唯一动作顺序的**终态等价核验**；③ $\widehat{\text{pass}}^k$ 多次重复稳定性评测 | 避免因正常操作顺序差异误杀合法方案；暴露关键管控场景下的随机波动风险 |
| **PowerAgentBench** | ① `AGENTS.md` 契约化仓结构（`actionspace/actioncost/baseline_summary`）+ Public/Hidden Split + Witness 可行解校验；② 物理硬约束 0/1 门控；③ 预算约束、`false_safe_rate`、`unvalidated_claim_rate` 与 `anytime_risk_auc` | 确保每道 L3 题均有可验证真解；杜绝“未查证先报警”和“漏报高危碰撞/触礁/擦碰桥梁” |

### 3.2 “必须超越的代差矩阵”：RiverBench 相对 MariBench 及通用基准的不可替代性

`MariBench` 解决的是**海洋开阔水域的单船 AIS 孤立诊断**，将其直接平移至内河航道会遭遇结构性失效。RiverBench 必须在以下 **5 个核心维度**实现代差级超越：

| 对比维度 | MariBench（海事开阔水域） | RiverBench（内河受限航道与管控） | 带来的评测范式跃迁（不可替代性） |
| :--- | :--- | :--- | :--- |
| **1. 空间几何与拓扑** | 无边界二维球面空间；距离仅用直线 `haversine_nm`，航向自由度 $360^\circ$ | **一维带状受限航段 + 有向拓扑图**：干支流交汇口、分汊水道、急弯窄槽、分道通航分隔带、桥区跨孔、船闸引航道与锚地多边形 | 直线距离完全失效，必须引入**航道里程（River KM）与拓扑路径距离**；弯曲河段正常压舵转向与船舶失控打横必须结合河道曲率半径区分 |
| **2. 物理环境耦合** | 几乎静态化假设；不校验实时水深、桥梁净空或流态 | **强水文-净空物理耦合**：实时水位决定富余水深（$UKC$）与桥梁剩余净空（$Air\ Clearance$）；流速直接修正顺逆流对地航速（$V_{SOG} = V_{STW} \pm V_{flow}$）；能见度/大风触发禁限航 | 同一艘船在丰水期安全过桥但在洪水期触碰桥墩、在枯水期于浅滩搁浅；静止或航速异常下降必须结合当地流速与水文告警才能归因 |
| **3. 法规与时变通告** | 无细粒度区域航行规则与临时通告输入，仅靠通用海事经验枚举 | **多层级刚性规则约束**：①《中华人民共和国内河避碰规则》；② 分段《船舶定线制》（如限速 4/6–15 节、分边靠右、禁追越段、推荐航路）；③ 时变《航行通告》（施工封航、临时改槽、单向放行） | 引入 $\tau$-bench 式刚性规章冲突检测：合规性不再是常识直觉，而是“AIS 实测行为 × 时变通告生效窗 × 空间作用范围”的精确谓词求值 |
| **4. 证据链异构度** | **单模态同构**：9 个工具全部消费同一份单船 AIS JSON | **四维异构交叉证据链**：`AIS 轨迹 + 航道静态拓扑 + 水文气象时序 + 有效通告/规章`（含周边多船态势） | 仅看 AIS 必然触发大量误判——例如停泊 6 小时究竟是非法滞留还是“合理锚泊等闸/雾航避险”，必须同时调取船闸队列、锚地边界与能见度数据才能闭环 |
| **5. L3 决策与验证机制** | 5 选 1 离散告警标签（`escalate_alert` 等），无物理状态转移与调度仿真 | **多约束管控与调度序列生成**：针对多船/瓶颈给出限速、排闸批次、错峰待泊、分道改槽方案，经受 **0/1 物理硬约束核验 + 轻量排队/交通流效用仿真** | 实现从“静态贴标签”到“带硬约束的工程控制决策”的代差跨越，可直接测算净空违规、航道容量溢出及排队延误/拥堵削减效用 |

---

## 4. RiverBench Public 开源层：公开合法数据源勘察表

为保证 RiverBench 具备**双层结构（Public 可全量开源复现层 + Private 脱敏评测层）**，以下对全球及中国内河相关的公开合法数据源进行可行性、许可协议与技术适配度勘察：

| 数据类别 | 数据源名称与官方入口 | 地理覆盖 | 核心字段与格式 | 许可协议 / 合规等级 | 获取难度与更新频次 | 内河场景痛点与工程适配建议 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **公开 AIS** | **NOAA MarineCadastre (AccessAIS)**<br>`marinecadastre.gov` | 美国沿海、五大湖及部分入海河口/感潮段 | 历史 AIS 点/轨迹（CSV/Parquet），含匿名化或原始 MMSI、Lat/Lon、SOG、COG、VesselType、Length、Draft | **CC0 1.0 Public Domain**<br>（合规度极高，可商用再分发） | **低**：直接批量下载历史归档 | 仅覆盖入海口与五大湖，密西西比河等内陆干线未覆盖；**适合构建河口/感潮港区与五大湖通航连接段基础轨迹**，使用前须重编码映射为匿名 `vessel_id` |
| **公开 AIS** | **Danish Maritime Authority (DMA)**<br>`aisdata.ais.dk` | 丹麦海峡及周边内水/港湾 | 每日/每月压缩 CSV（高频点位、船型、吃水、航行状态） | **开放政府数据政策**<br>（允许研究与二次发布） | **低**：HTTP 直链每日压缩包 | 为海峡/港湾密集通航场景，非典型窄长内河；可作为高密度交叉/避碰与锚泊状态对照语料 |
| **公开 AIS** | **BarentsWatch Open AIS API**<br>`barentswatch.no` | 挪威经济区与峡湾水道 | 实时/历史 AIS REST API（JSON），排除 `<15m` 渔船与 `<45m` 游艇 | **NLOD（挪威开放政府数据许可）**<br>（需署名，允许再分发） | **中低**：免费注册 API Client | 峡湾窄水道地形与单向受限航段特性极佳，但缺失内河船闸与浅水数据 |
| **公开 AIS** | **AISHub**<br>`aishub.net` | 全球众包陆基站（含欧美部分大河岸基覆盖） | NMEA / JSON / CSV 实时聚合流 | **共享换取权限（禁止直接再分发原始流）** | **中高**：需架设接收机回馈或伙伴授权 | **合规注意**：条款禁止直接再分发原始流，仅可用于内部清洗衍生脱敏特征或科研分析，**不可直接打包进 Public Git 仓库** |
| **水系拓扑** | **OpenStreetMap / OpenSeaMap**<br>Overpass API / Geofabrik | 全球（含长江干支流、京杭运河、莱茵/多瑙/密西西比河） | `waterway=river/canal/fairway`, `waterway=lock`, `seamark:type=bridge/fairway`, `seamark:bridge:clearance_height` | **ODbL 1.0**<br>（开放数据库许可，需署名与相同方式共享） | **低**：Overpass QL / PBF 离线切片提取 | **核心痛点**：欧洲莱茵/多瑙河 `seamark:*` 桥高与船闸标注较全；**中国长江水系几何轮廓完整，但专业维护水深、实时航标与桥孔净空多缺失**，需结合公开航道公告补齐或参数化标定 |
| **水系拓扑** | **EU RIS / EuRIS / 国家 Inland ENC**<br>ViaDonau / WSV / Rijkswaterstaat | 欧洲核心内河干线（莱茵、多瑙、易北河等） | IHO S-57 / S-101 内河电子航道图（Inland ENC）：深水边界、航标、锁闸与精确桥梁净空 | **欧盟/各国开放数据政策**（通常等价 CC BY / 政府开放许可） | **中**：官方门户按河段下载 S-57 解析 | **质量最高的内河专业开源矢量图**，可直接提取真实航道宽度、分道、桥高与锁闸几何作为 Public 层黄金拓扑 |
| **水文气象** | **德国 WSV PEGELONLINE REST API**<br>`pegelonline.wsv.de/webservices/rest-api/v2/` | 德国联邦内河与沿海航道（莱茵、易北、多瑙德国段等） | 免密钥 JSON/CSV：实时与近 30 天水文站水位（cm）、流量、预报与航道警戒水位 | **DL-DE->Zero-2.0（等价 CC0）**<br>（完全开放无限制） | **极低**：免注册 REST API 直接拉取 | 原始实测数据无担保声明（仅作历史快照固化），与 EU Inland ENC 空间对齐度极高，是 Public 层水文净空耦合测试的**首选真实源** |
| **水文气象** | **USGS Water Services & USACE CWMS Data API (CDA)**<br>`waterservices.usgs.gov` / USACE CDA | 全美内河流域（密西西比、俄亥俄、哥伦比亚河等） | JSON/WaterML：实时及历史瞬时水位（gage height）、流量、降雨与水库调度数据 | **U.S. Public Domain (CC0 等价)** | **低**：标准 REST API（含 Swagger 文档） | 与 USACE 船闸数据天然匹配，可用于构建北美内河水文时序切片 |
| **水文气象** | **Open-Meteo API**<br>`open-meteo.com` | 全球网格（含中国长江、欧美内河全流域） | JSON（ERA5 历史再分析 / GFS / ICON / GloFAS 洪水流量）：风速风向、阵风、降水、能见度、河道径流 | **CC BY 4.0（数据）** / 非商用 API 免费（商用需订阅） | **极低**：免 API Key（非商用科研） | 极佳的全球气象与洪水径流补充源，可为任何河段补齐风速、大雾低能见度与暴雨强对流事件 |
| **水文与通告（中国）** | **长江水文网（实时水情）& 长江海事局 / 航道局官网**<br>`cjh.com.cn` / 交通运输部 & 长江海事局政务公开 | 中国长江干线与主要支流 | 寸滩/宜昌/汉口/九江/大通等站水位流量表；航行通告/航道维护尺度公报（网页/PDF） | **政务公开信息（无统一标准化开放接口，需人工整理/科研引用并注明出处）** | **中**：无官方公开 REST API，需合规采集历史公开通告归档固化 | **严禁高频爬虫冲击政务网站**；Phase 2 推荐手工或低频归档少量公开典型通告与代表性水文月报作为标准化快照，避免运行期依赖实时抓取 |
| **船闸运行** | **USACE LPMS (Lock Performance Monitoring System)**<br>`ndc.ops.usace.army.mil` | 美国陆军工程兵团管辖内河船闸群 | 船闸队列、过闸等待/耗时统计、停闸通告与货运量（REST / XML / JSON） | **U.S. Public Domain** | **低**：官方开放数据服务 | 极其稀缺的**真实船闸排队与过闸服务时间分布数据源**，可用于校准 RiverBench L3 轻量船闸排队仿真器的服务时间与拥堵参数 |
| **法定规章** | **《中华人民共和国内河避碰规则》/《长江江苏段船舶定线制规定(2021)》/《长江三峡库区船舶定线制规定》**<br>交通运输部官网规章库 `mot.gov.cn` | 中国内河及长江关键受限段 | 公开法定条文全文（总则、避让、声号、分道通航、最低/最高航速 4/6–15 kn、禁追越/横越区等） | **官方公开法律法规文本（无版权限制，可自由引用与结构化编码）** | **极低**：官方公开文本直接结构化 | 需由领域人工将其转译为**“条文编号 + 原文摘要 + 机器可校验条件谓词”**的结构化规则表，作为 Public 规则知识库发布 |

### 4.1 立即可采集的 Top 3 公开数据源建议（面向 Phase 2 MVP 启动）

1. **德国 PEGELONLINE (DL-DE Zero-2.0) + EU Inland ENC + OpenStreetMap/OpenSeaMap (ODbL)**：  
   - **理由**：三者全部免密钥/开源合法，且在莱茵河/多瑙河段实现了**“高精度 S-57 航道拓扑 + 桥梁净空 + 真实船闸位置 + 实时/历史水位时序”的 100% 闭环对齐**，零测绘与版权风险，可在 1 周内直接生成首批可全量开源的 Public 测试拓扑与水文快照。
2. **USACE LPMS (Public Domain) + USGS/USACE CWMS + Open-Meteo (CC BY 4.0)**：  
   - **理由**：提供真实的**船闸排队时长、停闸事件、河道流量水位与气象能见度**数据，直接支撑 L2“锚泊等闸/雾航避险”良性对照样本与 L3 船闸排队仿真器参数标定，且无数据再分发障碍。
3. **交通运输部公开法规文本（《内河避碰规则》+《长江江苏段/三峡库区船舶定线制规定》）+ 归档历史公开长江航行通告**：  
   - **理由**：无需涉密电子航道图即可构建中国内河最核心的**规章与定线制约束库**（如分边靠右、4/6–15 kn 航速窗口、桥区/交汇区管制规则）；配合基于 OSM 几何框架与代表性水文站公开水情构建的“脱敏标准长江示范航段拓扑”，即可高质量支撑中国内河高价值场景而严守数据合规红线。
