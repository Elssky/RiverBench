# 五大标杆 Agent Benchmark 源码级深度拆解与 RiverBench 调研基线

> **文档状态**：Phase 1 竞品与范式调研修订草案（v0.3 · 待独立复审验收）<br>
> **调研原则**：所有仓库路径、工具签名、评分公式与论文指标均依据公开 GitHub 仓库源码、论文正文/附录及官方站点核验；对于源码未公开、LFS 指针托管或依赖商业软件的部分均如实标注，严格区分“机制设计意图”与“当前可实测保证”。

---

## 1. 调研总览与对比矩阵

为构建面向**内河受限航道交通运行监管与管控决策**的高可信评测基准（**RiverBench**），本阶段对五个领域交互式 Agent 基准开展了源码级与方法论级拆解，并补充参考 `GeoBenchX` 与 `TravelPlanner` / `ScienceAgentBench` 的约束验证机制。

| 基准名称 | 核心来源（论文 / 仓库） | 领域定位 | 公开状态与源码可及性核验 | 核心评测机制与局限观察 |
| :--- | :--- | :--- | :--- | :--- |
| **MariBench** | AAAI-27, [arXiv:2612.12986v1](https://arxiv.org/html/2612.12986v1)<br>[luhe-research/MariBench (`214fbaa`)](https://github.com/luhe-research/MariBench/tree/214fbaa579580178c13bec74d5d9507fc980d59d) | 海事 AIS 运行研判（开阔水域集装箱船） | 工具/框架/评测脚本全公开；`data/cases/` 暂未上传（README 注明 *coming soon*） | 原始记录藏于 9 个只读工具后；L1/L2/L3 同源分层；50 题良性低速对照揭露过度升级问题 |
| **GeoAgentBench (GABench)** | *Geo-spatial Info. Sci.* (2026)<br>[DOI `10.1080/10095020.2026.2736957`](https://www.tandfonline.com/doi/full/10.1080/10095020.2026.2736957?af=R)<br>早期预印本 [arXiv:2604.13888v1](https://arxiv.org/abs/2604.13888v1)<br>[GeoX-Lab/GABench](https://github.com/GeoX-Lab/GABench) | GIS 多步空间分析与专题制图 | 工具链、MCP 服务与评测源码全公开；[`benchmark/benchmark.csv`](https://github.com/GeoX-Lab/GABench/blob/357d0f531d55bfbd701a79a77af86c1db3b22325/benchmark/benchmark.csv) 为 3 行 Git LFS 指针（目标对象 `size 193385` B） | FastMCP 反射工具链、PEA（逆向对齐 + 变量流映射）、VLM 视觉制图裁判；共享 `./output` 目录限制并行 |
| **GeoBenchX** *(辅参)* | GeoGenAgent '25, [arXiv:2503.18129](https://arxiv.org/abs/2503.18129)<br>[Solirinai/GeoBenchX](https://github.com/Solirinai/GeoBenchX) | 多步商业 GIS 工具调用 | 202 题任务集、23 个工具与评估代码全公开 | 含不可解任务与显式 `reject_task()`、3 裁判 LLM 面板（0/1/2 分制） |
| **MedAgentBench** | *NEJM AI* (2025), [arXiv:2501.14654](https://arxiv.org/abs/2501.14654)<br>[stanfordmlgroup/MedAgentBench (`9926011`)](https://github.com/stanfordmlgroup/MedAgentBench/tree/99260117137b09f04837a8c18d18a1107efa55ae) | 虚拟 EHR 临床工作流 | 300 题任务集、FHIR Docker 与评测入口公开；核心判分器 `refsol.py` 由 README 外链至 Box 托管 | HL7 FHIR R4 标准交互、时间戳抖动脱敏、GET 实时查询 + POST 拦截回执；外置托管本身不足以证实访问隔离或防污染（外置 grader 未审计） |
| **τ-bench** | [arXiv:2406.12045](https://arxiv.org/abs/2406.12045)<br>[sierra-research/tau-bench (`59a200c`)](https://github.com/sierra-research/tau-bench/tree/59a200c6d575d595120f1cb70fea53cef0632f6b) | 高规则合规对话与数据库操作 | 环境、数据库、规则手册与评测器全公开（已演进至 `tau2`/`tau3-bench`） | Markdown 政策约束 + 模拟用户、SHA-256 数据库终态哈希等价、$\widehat{\text{pass}}^k$；哈希等价无法单独验证口头确认等对话过程约束 |
| **PowerAgentBench** | PowerAgentBench-SS ([arXiv:2606.18789](https://arxiv.org/abs/2606.18789))<br>PowerAgentBench-Dyn ([arXiv:2606.20401](https://arxiv.org/abs/2606.20401))<br>[Power-Agent/PowerAgentBench (`1118954`)](https://github.com/Power-Agent/PowerAgentBench/tree/1118954a3816b73cda9c861f3f7f179af090c4fc) | 电力系统稳态/动态运维规划 | 稳态子基准（含 RestoreBench）与自研 DC 求解器全公开；动态赛道 `model_quality_review` 依赖 PSS/E + DMView、`fault_severity_prediction` 新仿真依赖 PowerFactory | `AGENTS.md` 契约化仓规范、运行器层隔离 `private/` 见证解、求解器硬门控、`false_safe_rate` 与 `anytime_risk_auc` |

---

## 2. 五大标杆基准源码级深度拆解

### 2.1 MariBench：海事 AIS 运行研判的直接领域近亲

#### 2.1.1 定位、数据规模与源码可及性
- **定位**：面向真实原始 AIS（Automatic Identification System）数据的交互式海事运行研判基准，聚焦集装箱船轨迹异常、ETA（预计到达时间）可靠性及航行状态研判。
- **数据规模**：
  - 基础语料来自 2023 年全年真实集装箱船（**128 艘船舶**）的 AIS 交通记录，共构建 **380 个单船案例**（单案例最长跨越数天）。
  - 依据 `README.md`、`scripts/run.py` 与论文文本，同一底层证据支撑三层任务：
    - **L1 (Perception / Grounding)**：`l1_grounding_380.jsonl`（380 题）；
    - **L2 (Operational Judgment)**：`l2_anomaly_168.jsonl`（168）+ `l2_eta_112.jsonl`（112）+ `l2_trajectory_100.jsonl`（100）= 380 题（跨越 3 个任务族、17 个子类型，含 **50 题 `benign low-motion controls`** 与 40 题 `dark-vessel over-commit` 模糊中断样本）；
    - **L3 (Operational Decision Support)**：`l3_decision_280.jsonl`（280 题，对应 L2 的 168 anomaly + 112 ETA 案例）。
- **源码可及性说明**：`maribench/tools.py`、`maribench/harness.py`、`maribench/scorer.py` 及 `scripts/run.py`、`score_l1.py`、`score_l2.py`、`score_l3.py` 均已公开（MIT 许可）；`data/cases/` 案例集当前尚未在仓库发布（`README.md` 与项目页均注明 *"coming soon"*）。

#### 2.1.2 原始数据 Schema（由工具与运行器源码核验）
依据 `maribench/tools.py`（L24–L42, L148–L192）与 `maribench/harness.py`（L299–L305），每个单船 Case 包含：
- `ais_data.records`：时序 AIS 点列表，包含 `timestamp_utc`（兼容 `ts_utc`/`timestamp`）、`lat`、`lon`、`sog`（或 `speed`，单位节）、`cog`（或 `course`，单位度）、`nav_status`（或 `navigation_status`）。
- `ais_data.static`：静态报文，含 `destination`、`eta`（兼容 `MM-DD HH:MM` 或 ISO 格式）、`ship_type`、`length`、`draught`。
- `derived_features`：预计算辅助特征（`destination_lat/lon`、`distance_to_destination_nm`、`bearing_to_destination`、`course_vs_destination_delta`、`median_speed_kn`）。
- `outcome_gold` & `process_gold`：结果真值（`reason_code`、等价/部分匹配码、`human_review`、`uncertainty`、L1 `answer_fields`、L3 `accepted_actions`/`over_commit_actions`/`over_defer_serious_actions`）与期望工具集（`expected_tools`）。

#### 2.1.3 工具暴露与数据隐藏机制
- **9 个确定性纯测量工具**（`maribench/tools.py`）：
  1. `ais_gap_detector(window?)`：计算相邻报文间隔 `dt_seconds`、两点 Haversine 海里距离 `distance_nm` 与推算航速 `derived_speed_kn`，返回最大中断 `max_gap`；
  2. `position_jump_detector(speed_threshold=80.0, window?)`：检索推算航速 $\ge 80$ kn 的异常跳点对；
  3. `speed_summary(window?)`：统计首/末/最小/最大/中位 SOG 及 `<= 0.5 kn` 的近零速计数；
  4. `eta_estimator(distance_nm?, speed_kn?, point_b?, window?)`：直线 Haversine 距离除以速度粗算 ETA，显式附带 `approximation_warning`；
  5. `eta_status_checker(window?)`：对比静态 ETA 与观察窗口起止时间差；
  6. `static_ais_field_checker(window?)`：读取船型、船长、吃水、目的港与静态 ETA 特征；
  7. `course_trend(window?)`：计算相邻航向变化 `min(|Δ|, 360-|Δ|)` 的最大值与中位数；
  8. `distance_calculator(point_a?, point_b?, window?)`：球面距离与方位角计算；
  9. `stationary_state_checker(window?)`：统计近零速比例、首尾位移漂移 `position_drift_nm` 与 `nav_status` 分布。
- **隐藏机制**（`maribench/harness.py` L257–L312）：在 L1、L3 及 `--no-summary` 模式下，Prompt 仅暴露 `task_family`、`task_prompt`、合法枚举集和工具列表，隐藏 `record_count`、`time_window`、`static` 与 `derived_feature_summary`，强迫 Agent 调用工具取数；另设 `--no-tools` 模式作为无工具基线对照。

#### 2.1.4 确定性 Verifier 核心算法
- **L1 (`scripts/score_l1.py`)**：按 `number`（取预测与真值小数位数的较小值 `min(_decimal_places(gold), pred_places)` 做 `ROUND_HALF_UP` 四舍五入）、`integer`、`dict`、`string`（小写去空格）进行精确比较，并记录 `tool_called = bool(expected & called)`。
- **L2 (`maribench/scorer.py`)**：
  1. **结果得分 (`_score_outcome`)**：18 个 `CANONICAL_REASON_CODES` + `REASON_ALIASES` 同义词映射；命中 `accepted_reason_codes` 得 1.0，命中 `partial_reason_codes` 得 0.5，独立核验 `human_review` 与 `uncertainty`。
  2. **过程得分 (`process_score`)**：由工具选择 F1（`_score_tool_selection`）、案例规则参数/结果断言（`_argument_check_for_case`）与路径有效性（`_score_path`，报错 `-0.25`、重复完全同参调用 `-0.25`、无终态答案 `-0.5`）三项平均构成，另统计步数冗余惩罚 `_score_efficiency`。
  3. **过度升级判定 (`over_escalation`)**：当 `gold_reason == "no_operational_anomaly"` 且预测 `reason_code` 落入严重异常集合 `_severity = {"ais_gap", "repeated_ais_gap", "extreme_ais_gap", "position_jump", "impossible_speed"}` 时判定过度升级（无法解析的 `reason_code` 记为 `invalid`，并按 `n/d` 口径从过度升级分母 `d` 中排除，同时在表中单独标出）。
- **L3 (`scripts/score_l3.py`)**：限定 5 类离散动作本体（`escalate_alert`, `clear_benign`, `continue_monitoring`, `request_more_evidence`, `flag_human_review`），评估 `action_correct`、`over_commit`、`over_defer_serious` 与 `off_ontology`。

#### 2.1.5 实验发现、消融结论与迁移边界
- **主实验口径核实（基于 `arxiv_html.txt` 与项目页 Table 2）**：论文共评测来自 9 家厂商的 **17 个模型**，其中 `Claude-haiku-4-5` 在 L2–L3 **未发起任何工具调用（unmeasured）**，L1 Grounding 为 66%；其余 **16 个可测工具模型**的 L1 Grounding 达 **79%–100%**，但配对 L2 严格准确率仅 **45%–62%**（最高为 Qwen3.7-max 与 GLM-5.2 的 62%）。所有表格中 `n/d` 均遵循**不可解析输出从过度升级分母 `d` 排除**的规则（例如部分模型在 50 个对照样本上的 `d < 50`）。
- **过度升级现象与消融全貌（核对正文 §4、[附录 B.2](https://arxiv.org/html/2612.12986v1#A2.SS2)、C.3、[附录 E.1–E.4](https://arxiv.org/html/2612.12986v1)）**：
  1. **过度升级分布与跨层延续（Table 7）**：在 50 个良性低速对照样本上，全部 **16 个可测工具模型**均存在过度升级（36%–98%，**中位数 87%**）。在[附录 B.2（Table 7）](https://arxiv.org/html/2612.12986v1#A2.SS2)中，针对模型在 L2 判为异常的良性对照样本，若 L2 与 L3 在**独立对话（separate conversations）**中运行，16 个模型在 L3 仍建议升级的比例为 **223/642（35%）**；而当 L3 在**同一共享对话（same conversation）**中紧随 L2 运行时，该比例升至 **482/639（75%）**，表明共享上下文会显著放大跨层错误延续。
  2. **四种证据通道条件对照（Figure 4 & Appendix C）**：固定同一组案例比较四类条件——(a) 正常工具调用条件（主条件）；(b) **摘要直给（无工具、提供派生特征摘要）**：过度升级仍达 31–50/50 个对照样本；(c) **无工具且无摘要（`--no-tools` + `--no-summary`）**：全部 17 个模型在作答的对照样本上均谨慎选择 `insufficient_evidence` 弃权（`Claude-haiku-4-5` 返回 5 个不可解析答案，其余作答均弃权）；(d) **轨迹渲染图条件（`+Image`）**：在 50 个对照中仅帮助原本低于半数的 `GPT-5.4-mini`（19→35）和 `Grok-4.3`（18→42）抬高过度升级，且在 Appendix C.3（Table 11）轨迹任务族上，对 4 个核心视觉模型准确率影响不超过 2 个百分点，而 `Gemini-2.5-pro` 从 88% 骤降至 69%。
  3. **稳健性与提示/接口消融（Appendix E.1–E.4）**：
     - **E.1 重复运行稳健性**：种子 17/27 重复运行下过度升级仍持续存在；
     - **E.2 中性界面消融（Neutral-Interface）**：去除告警性标签措辞改用中性代码后，772 对可解析配对上的过度升级仅部分下降；
     - **E.3 成本提示消融（Cost Instruction）**：在系统提示词中明确强调误报与漏报代价并要求权衡后，16 个模型的中位过度升级率虽从 **87% 降至 80%**，但其真异常检出率的**模型均值（model average）**也同步从 **81% 降至 70%**，并未改善模型判别力；
     - **E.4 跨年份与跨船型泛化（Table 17）**：在另采的 50 个 **2024 年集装箱船**良性低速对照与 50 个 **2023 年油轮/液货船**良性低速对照上，16 个模型的中位过度升级率分别达到 **98.0%** 与 **97.9%**，证明该现象并非单一 2023 集装箱子集特有。
  4. **迁移边界声明**：上述指标是在 MariBench 海事集装箱 AIS 流与 9 工具接口下的实测结果；迁移至内河航道多源场景后，RiverBench 的实际误报率与过度升级率须待 Phase 2 评测器与数据集建成后重新实测。

---

### 2.2 GeoAgentBench (GABench) 与 GeoBenchX：GIS 原子工具链与参数/拒答评测

#### 2.2.1 定位、数据规模与文件访问说明
- **GeoAgentBench (GABench)**：聚焦多步 GIS 空间分析与专题制图的动态执行基准。仓库 `toolbox/` 涵盖 7 大模块（`Data.py`, `GeoAI.py`, `Network.py`, `Raster.py`, `Spatial.py`, `Vector.py`, `Visual.py`）。**版本规模口径核实**：正式发表于 [*Geo-spatial Information Science* (2026)](https://www.tandfonline.com/doi/full/10.1080/10095020.2026.2736957?af=R) 的论文规模为 **133 个原子 GIS 工具、57 项跨 6 个 GIS 域的任务**（早期预印本 [arXiv:2604.13888v1](https://arxiv.org/abs/2604.13888v1) 记录为 117 工具 / 53 任务）。**源码可及性核实**：[`benchmark/benchmark.csv`](https://github.com/GeoX-Lab/GABench/blob/357d0f531d55bfbd701a79a77af86c1db3b22325/benchmark/benchmark.csv) 在固定仓库树中提交为 **3 行 Git LFS 指针文件**（其中 `size 193385` 为 LFS 目标对象字节数），未经 `git lfs pull` 无法直接读取任务明细，但 `core/mcp_server.py`、`agents/` 与 `evaluation/` 源码全量可读。
- **GeoBenchX**：提供 **202 项多步地理空间任务**（4 类复杂度，配备 23 个工具与 18 统计 / 21 矢量 / 11 栅格数据集），突出特色是包含**刻意不可解任务**与显式拒答工具 `reject_task()`。

#### 2.2.2 工具暴露与沙盒隐患
- **GABench (`core/mcp_server.py`)**：使用 `FastMCP("GeoBench Toolbox")` 在运行时遍历 `toolbox/*.py`，通过 `inspect.getmembers` 自动将公开函数注册为 MCP 工具，支持 `stdio` 与 `http`（`127.0.0.1:8000`）双模式。
- **并发状态隔离隐患（`README.md` L189）**：GABench 所有任务默认向共享的 `./output` 目录输出中间图层文件，文档显式声明**不支持并行评测**且新实验会覆盖旧输出。RiverBench 架构必须规避该缺陷，采用按 `run_id` 隔离的临时沙盒路径或纯内存态只读视图。

#### 2.2.3 确定性 Verifier 核心算法
1. **轨迹与参数执行准确率 PEA (`evaluation/step_by_step.py`)**：
   - 先过滤信息探查类可选工具（`OPTIONAL_TOOLS`，如 `get_vector_info`、`get_raster_info` 等），再计算 `TAO`（无序集合 P/R/F1）、`TIO`（保序子序列匹配）、`TEM`（严格前缀匹配）与 **PEA（Parameter Execution Accuracy）**。
   - **Two-Pass（Last-Attempt Alignment）机制**：Pass 1 从 `gt_toolchain` 末尾逆向匹配预测轨迹，自动忽略早期参数试错；Pass 2 正向核对参数，维护 `gt_outputs -> pred_outputs` 变量名双射 `var_map`（允许中间非制图产物重命名，同时核验 `output_dir` 下物理文件真实存在）。**源码局限观察**：`step_by_step.py` 仍强依赖每题预先标注的 `gt_toolchain` 序列，对于采用不同工具组合但等价完成的路径容易低估，RiverBench 需将 PEA 定位为过程诊断分并配合结局与证据断言联合判分。
2. **VLM 视觉裁判与效率评估**：`evaluation/vlm_judge.py` 拼接 GT 与预测地图图片并调用 VLM 打分（0–100），辅以 `JSON_VALUE`/`CSV_VALUE` 规则检查；`evaluation/end_to_end.py` 计算 `Eff_macro` 与 `Eff_micro`。
3. **GeoBenchX 不可解拒答评估 (`geobenchx/evaluation.py`)**：采用 3 模型裁判面板按 0/1/2 分制评估语义等价与 `reject_task()` 触发准确率（50 题人工调优集一致性 88%–96%）。实验显示模型在“完成求解”与“识别不可解任务”间存在显著权衡（如 `o4-mini` 不可解拒答率达 90%，部分高完成度模型却更易强行拼凑）。

---

### 2.3 MedAgentBench：高风险领域的 FHIR 沙盒与隐私脱敏范式

#### 2.3.1 定位与数据规模
- **定位**：Stanford ML Group 发布的虚拟电子病历（EHR）交互基准（*NEJM AI* 2025），涵盖 **100 名去标识化患者**（源自 Stanford STARR 数据仓库）、**700,000+ 条临床元素**，以及执业医师编写的 **300 个患者特定任务**（`data/medagentbench/test_data_v2.json` 核验确认为 300 条，分属 10 类临床工作流）。

#### 2.3.2 脱敏方法与 HL7 FHIR 交互机制
- **脱敏实践**：采用虚拟 MRN（如 `S6534835`）替换患者标识，并实施患者级**时间戳抖动（timestamp jittering）**以剥离真实就诊日历关联，同时保持单患者内部诊疗时序自洽。
- **GET/POST 分离拦截 (`src/server/tasks/medagentbench/__init__.py` L76–L92)**：Agent 通过 `funcs_v1.json` 定义的 9 个 HL7 FHIR R4 接口交互（每轮 1 次调用，默认 `max_round = 5`）。`GET` 查询实时请求 Docker FHIR 服务器；而 `POST` 写入分支仅在服务端解析并校验 JSON 合法性后直接返回 `"POST request accepted and executed successfully"`，**未单独将解析后的 JSON 结构写入 `session.history` 且不修改共享 FHIR 容器数据库**，后续由外置判分器通过 `TaskOutput` 接收结果与对话历史执行核验。
- **判分文件托管限制观察**：主仓库 `eval.py` 通过动态导入 `src.server.tasks.medagentbench.refsol` 执行核验，该 `refsol.py` 由 `README.md` L45 指引从外部 Box 链接下载。此处属于**公开说明的外置托管（外置 grader 具体实现未经审计）**，单靠外链托管并不足以独立证实严格的访问权限控制或防训练语料抓取。

---

### 2.4 τ-bench：政策约束、数据库终态核验与 $\widehat{\text{pass}}^k$ 稳定性范式

#### 2.4.1 定位、数据与交互形式
- **定位**：Sierra Research 提出的多轮 Tool-Agent-User 交互基准（已演进至 `tau2`/`tau3-bench`），检验 Agent 在遵循长篇领域政策手册（`wiki.md`）的同时，与 LLM 模拟用户沟通并调用 API 修改后端 JSON 数据库的能力。
- **工具注册口径核实**：在固定评测提交版本的仓库源码中，域业务工具注册数为 **Retail 16 个、Airline 14 个**（若将对话应答动作统一计入工具/动作空间，则两域均加 1，即 Retail 17 / Airline 15）。

#### 2.4.2 终态等价核验算法及其验证边界
依据 `tau_bench/envs/base.py`（L27–L42, L121–L164）：
1. **数据库终态哈希比对 (`get_data_hash`)**：对最终内存数据库递归执行字典键排序与不可变元组化（`to_hashable`），生成 SHA-256 摘要 `data_hash`；随后重载初始库并顺序执行参考答案的全部非对话动作 `self.task.actions` 计算 `gt_data_hash`，要求 `data_hash == gt_data_hash`。
2. **输出文本子串匹配**：对于 `len(self.task.outputs) > 0` 的任务，源码（L148–L162）会遍历轨迹中**全部 `RESPOND_ACTION_NAME` 对话动作的文本内容**（转小写并删除逗号 `,`），检查每个目标字符串是否为子串——其匹配范围覆盖整段对话所有回复，涵盖面宽于“仅检查最终回复”。
3. **验证边界观察**：仅凭后端数据库终态哈希相等，无法单独验证那些不落库的纯对话过程约束（例如“在执行改签/退款前是否先获得了用户的明确二次口头确认”或“是否正确提示了免责声明”），仍需结合轨迹策略断言补齐。

#### 2.4.3 $\widehat{\text{pass}}^k$ 稳定性指标
依据 `tau_bench/run.py`（L180–L203），对重复运行 $n$ 次、成功 $c_t$ 次的任务 $t$ 计算无偏估计：
$$\widehat{\text{pass}}^k = \frac{1}{|T|} \sum_{t \in T} \frac{\binom{c_t}{k}}{\binom{n}{k}}$$
仓库官方 Leaderboard（**function-calling / native tool-calling 配置**下）实测揭示单次与多次一致性的显著落差：Airline 域上 GPT-4o 从 $\widehat{\text{pass}}^1 = 0.420$ 跌至 $\widehat{\text{pass}}^4 = 0.200$，Claude 3.5 Sonnet (20241022) 从 $0.460$ 跌至 $0.225$（Retail 域从 $0.692$ 跌至 $0.462$）。引用此类指标时必须同步注明对应的 tool-calling 配置。

---

### 2.5 PowerAgentBench（兼参 TravelPlanner / ScienceAgentBench）：物理硬约束与风险敏感评估

#### 2.5.1 定位、契约结构与运行器隔离边界
- **定位**：Harvard SEAS Power and AI Initiative 主导的电力系统运维规划基准套件，涵盖 **Steady-State**（`n1_mitigation`、`n2_contingency_search`、`powerflow_restoration` aka RestoreBench）与 **Dynamic**（`model_quality_review`、`fault_severity_prediction`、`bess_controller_tuning`）6 个子基准。
- **契约化仓库结构 (`AGENTS.md` + `tools/validate_benchmarks.py`)**：所有子基准强制维护 `benchmark.json`、`actionspace.json`（含明确 `locked`/`out_of_scope`）、`actioncost.json`（含预算与无效动作扣费规则）、`solution_template.json`、`baseline_summary.json` 与离线 `tests/`。
- **隔离边界与软件依赖核实**：例如 `powerflow_restoration` 将数据切分为 `full/`、`lean/`、`llm/` 与 `private/`（含 `witnesses.json` 见证解），但 **`private/` 与 witness 文件仍位于[固定公开树](https://github.com/Power-Agent/PowerAgentBench/tree/1118954a3816b73cda9c861f3f7f179af090c4fc)中可被直接读取**，实际防泄密隔离依赖**运行器（runner）在评测沙盒中裁剪挂载范围**实现，属于运行器层约束。同时仓库 `README.md` L161 提醒“通过各基准的离线单元测试并不等同于已跑通全量物理仿真”，且动态赛道中需商业软件许可的组件按 `README.md` 逐项归属于对应子基准：**`model_quality_review`** 依赖 **PSS/E 36.2 + DMView 3.4**，**`fault_severity_prediction`** 的新仿真依赖 **DIgSILENT PowerFactory**，而稳态赛道基于开源 `pandapower` 与自研 DC 求解器运行。

#### 2.5.2 确定性物理约束验证器与风险敏感指标
1. **求解器硬门控（RestoreBench）**：`pandapower` 潮流求解器裁决 AC 收敛性与发电机 P/Q、平衡节点及网络连通性约束（最多 10 步控制动作，无效/格式错同样扣 1 步预算）。
2. **证据绑定与风险指标（[`n2_contingency_search/steady_state_agentic.py`](https://github.com/Power-Agent/PowerAgentBench/blob/1118954a3816b73cda9c861f3f7f179af090c4fc/benchmarks/steady/n2_contingency_search/n2_contingency_search/steady_state_agentic.py#L1065)）**：
   - 80 次 `validate` 验证预算下，主指标 `validated_top20_recall` 仅统计 `reported & found`（必须经真实验证工具核实），同时以 `unvalidated_claim_rate` 惩罚未经验证的空口申报；
   - 定义 `false_safe_rate`（依据**可配置的经验分位或绝对严重度阈值**界定隐藏高危故障集合，且同时报告与验证该危险集口径，避免写成固定百分比）、`severity_weighted_false_negative`、`severity_regret` 及预算曲线风险发现面积 `anytime_risk_auc` / `anytime_risk_at_{25,50,75,100}`。
3. **TravelPlanner / ScienceAgentBench 参照**：`TravelPlanner` 将校验解耦为 **Delivery Rate**、**Commonsense Constraints** 与 **Hard Constraints**，在多解规划中检验硬/常识约束全满足；`ScienceAgentBench` 则通过沙盒执行科学代码核对计算产物。

---

## 3. RiverBench 机制继承清单 vs. 内河特有可测维度矩阵

> **表达规范说明**：本节对比客观机制特征与可验证的测试维度增量，不作主观修辞或未经实测的效果承诺。

### 3.1 拟继承的核心机制与工程前提

| 借鉴来源 | 拟继承的具体机制 | 必须在 RiverBench 中配套补齐的工程前提 |
| :--- | :--- | :--- |
| **MariBench** | 数据藏于只读工具后；L1/L2/L3 同源分层；良性对照负样本与 `Over-Escalation Rate` | 增设服务端 `as_of` / `available_at` 双时间截断；强制每项回答绑定具体 `tool_call_id` 与 RFC 6901 JSON Pointer 证据 |
| **GABench / GeoBenchX** | FastMCP 原子工具接口；Last-Attempt Alignment PEA；显式 `insufficient_evidence` 拒答机制 | 用按 `run_id` 隔离的只读容器替代共享 `./output` 目录；PEA 仅作过程诊断并配合结局/证据断言联合裁决 |
| **MedAgentBench** | 实体不可逆匿名化；`GET` 只读查询与提交动作拦截回执；判分文件外置托管说明 | 补齐时空坐标可链接性审查、进程/文件系统隔离及输出字段白名单（外置公开链接本身未经审计，必须由运行器沙盒实现真正隔离） |
| **τ-bench** | 结构化领域规则约束；数据库/调度终态等价核验；$\widehat{\text{pass}}^k$ 多次重复稳定性 | 在终态比对之外增设跨源证据引用校验与过程合规断言（弥补纯哈希无法覆盖对话/规则前提之局限） |
| **PowerAgentBench** | 契约化仓库模板（`actionspace`/`actioncost`/`baseline_summary`）；`private/` 见证解机制；`false_safe_rate` 与 `unvalidated_claim_rate` | 全量采用开源 Python 确定性物理/排队核验器（无商业许可依赖），将 `private/` 移出 Agent 容器挂载路径，且对持平/FCFS 不可行场景设计严格互斥的分段效用函数 |

### 3.2 RiverBench 面向内河场景的可测维度增量（对比开阔水域 AIS 基准）

| 评估维度 | MariBench（开阔水域单船 AIS） | RiverBench（内河受限航道与岸基 VTS 管控） | 对应可验证的评测任务增量 |
| :--- | :--- | :--- | :--- |
| **1. 空间表征与运动学** | 二维球面 `haversine_nm` 与 $360^\circ$ 航向 | **一维有向航段走廊拓扑**：河道里程（River KM）、横距、曲率半径、交汇口、分道通航、桥孔与船闸引航道 | 需通过拓扑映射区分“沿急弯正常转向压舵”与“失控偏离航道”；直线距离不再适用 |
| **2. 水文-净空物理耦合** | 静态海域假设，无实时水位/桥净高约束 | **水文水位直接决定通航极限**：实时水位相对桥底高程决定剩余净空，相对维护水深决定富余水深（$UKC$）；沿航道流向投影 $v_{\text{flow}}$ 修正 $V_{SOG}$ 与 $V_{STW}$ | 可构造同一艘船在平水期正常、高水位触碰桥梁净空限制或枯水期浅滩触底的物理校验题 |
| **3. 法规与时变通告约束** | 依赖一般海事经验，无成文地方分道与临时通告输入 | **多层成文法规与时变通告**：《中华人民共和国内河避碰规则》（**第二条**一般适用、国界协定例外与**中俄国境河流相通水域不适用**，**第三条**紧迫避碰背离，**第四条**经法定批准并正式生效的地方特别规定授权）、地方定线制（《长江江苏段船舶定线制规定(2021)》`交海规〔2021〕1号` **第二条**四类豁免、**第十条**正常航行/安全前提与分道 4/6–15 节门槛、**第十四条**小型船舶及向海事/VTS 报告的航速较高危化小型海船**通航分道右侧边缘**航行规则、**第二十四条**特定老旧油船/散化船第（一）项双壳/2型例外及第（二）至（四）项高危化学品/液化气船原则上避免夜航与谨慎行驶要求；以及《长江三峡库区船舶定线制规定》2019 年文本五年有效期界限〔`[2019-07-01T00:00:00+08:00, 2024-07-01T00:00:00+08:00)`，`[2024-07-01T00:00:00+08:00, 2025-05-12T12:00:00+08:00)` 未见明确续期依据返回 `regulatory_version_unverified`〕与 `[2025-05-12T12:00:00+08:00, 2030-05-12T12:00:00+08:00)` 施行的**中华人民共和国海事局 2025 年第 7 号公告《长江干线安徽至四川段船舶航行规则》**衔接，届满无核验续期同样返回 `regulatory_version_unverified`）与动态临时通告 | 需核验通告的 `available_at <= as_of`、独立撤销/替代事件链、授权与船型/安全前提适用性及实际违约冲突判定（`EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT` / `OMITTED_ACTIVE_NOTICES`） |
| **4. 证据模态与良性对照** | 单船同构 AIS 记录 | **四维异构证据链**：`AIS + 航道拓扑 + 水文气象 + 规章/通告`（含邻船纵向分隔与船闸队列） | 内河专属良性对照（如锚地等闸、桥区减速单列、枯水依通告改槽、抗横流漂角、雾航临时停泊）必须交叉查核多源工具才能正确区分 |
| **5. L3 决策与硬约束验证** | 5 选 1 离散告警标签 | **多船与单瓶颈管控计划**：限速、锚泊等待、过闸分批放行、航路选择，经受 **0/1 硬约束门控 + 1D 事件驱动排队仿真效用评估** | 可量化评估全舰队净空/UKC/闸室/通告零违例前提下的延误改善率与未服务惩罚 |

---

## 4. RiverBench Public 开源层：公开合法数据源勘察与授权核验

> **合规前提（A6 发布许可与资产门禁）**：任何“公开可访问的网页或接口”均不自动等于“允许二次打包再分发进 GitHub 开源仓库”。纳入 Public 层的每份数据资产必须建立**逐资产台账**，登记**来源与版本、许可协议与署名义务、允许分发范围、脱敏变换说明、三项独立核验结果（许可合规、隐私去标识化、无受限测绘坐标）及防时空重识别链接审计**，汇总于文件级发布清单 `release_manifest.json`。

| 类别 | 数据源与官方入口 | 许可与再分发条款核验（实查结论） | 数据特性与已查明的接口/字段限制 | 合规处置与阶段用途 |
| :--- | :--- | :--- | :--- | :--- |
| **水文（欧洲）** | **德国 WSV PEGELONLINE REST API**<br>`pegelonline.wsv.de/webservices/rest-api/v2/` | **DL-DE->Zero-2.0**（允许商业与非商业再利用、修改和分发；遵循缓存礼仪） | **实查接口限制**：REST 测值历史回溯上限为 **31 天**；实查 Bonn 站 `W` 端点仅返回测量时间、测值与两项状态，**无官方发布时钟（publication clock）** | 可实时采集留痕并记录采集时刻，或将已归档静态快照明确标为 `clock_source = "post_hoc_archived"` / 合成可控发布延迟，**严禁由事后归档反推原生发布时钟** |
| **航道图（欧洲）** | **德国 ELWIS IENC**<br>`elwis.de` | **GeoNutzV 依据核验**：ELWIS 下载模块明示遵循 **GeoNutzV** 提供免费下载，**允许修改和再分发，并设有来源署名与变更标记义务**；同时**第三方权利例外须逐个图幅（Chart/Cell）核查**且严禁篡改官方航行语义 | S-57 Inland ENC 矢量含航道边界、桥孔与船闸位置、参考水深与高程基准 | 逐图幅核验无第三方权利限制后，在台账登记 GeoNutzV 来源与变更标注义务，提取抽象拓扑并记录图幅版次与高程基准 |
| **航道图（奥地利）** | **ViaDonau / DoRIS Inland ENC** | **⛔ 排除策略（非开放任意再分发）**：德文官方下载条款明确后续利用（further utilization）与商业用途**须事先取得 BEV 与 ViaDonau 同意** | 高精度多瑙河 S-57/WMS | **维持排除策略：未获正式书面许可前严禁纳入 RiverBench Public 开源发行包** |
| **基础水系** | **OpenStreetMap / OpenSeaMap**<br>Overpass API / Geofabrik | **ODbL 1.0**（须严格署名并遵循相同方式共享 Share-Alike 义务） | 欧美航段 `seamark:*` 桥高与船闸标注较丰；中国长江段仅有宏观水体轮廓，普遍缺少维护水深与精确桥孔净空 | 如打包 OSM 衍生矢量，须单独以 ODbL 署名并履行 Share-Alike 义务，或仅作为参数化参考骨架 |
| **公开 AIS** | **NOAA MarineCadastre (AccessAIS)** / **DMA (`aisdata.ais.dk`)** / **BarentsWatch** | NOAA 为 **CC0 1.0**；DMA 为丹麦开放政府数据；BarentsWatch 为 **NLOD**（须署名） | NOAA 覆盖美国沿海/河口/五大湖（未覆盖内陆大河干线）；DMA 仅覆盖丹麦海峡与港湾；BarentsWatch 限挪威海区与峡湾。**AISHub 禁止再分发原始流** | 当前无“欧美同一内河锁闸航段 + 同期免费公开逐船 AIS”的天然对齐包；DMA/NOAA 仅作为海区/河口对照或统计校准参考，不冒充内河实测联接 |
| **船闸与水文（美国）** | **USACE LPMS** / **USGS Water Data APIs** / **USACE CWMS (CDA)** | **逐站/逐项许可核验（撤回“一律 Public Domain”过宽表述）**：USGS 官方数据声明**明列第三方贡献数据版权例外**；USACE CWMS 公共端点**仅返回标记为公开（public）的数据记录**，须逐站核验第三方约束；USGS 旧 WaterServices 即将退役，须迁移至现行 Water Data APIs | **接口回溯与分离限制**：LPMS 排队接口为 **24 小时**实时状态，流量/过闸接口为 **30 天**窗口（**与网页历史归档分离**），聚合统计不直接提供历史逐船到达/放行序列 | 仅在逐站核验无第三方限制后归档水位与船闸拥堵聚合统计快照，用于校准合成排队仿真参数，并留存每站许可核验记录 |
| **气象与洪水** | **Open-Meteo API**<br>`open-meteo.com` | **数据 CC BY 4.0（强制署名）与免费 API 非商用条款分离**（商用须付费授权） | **单次运行归档限制**：`Historical Forecast` 端点将多次预报运行的初始时段拼接，**不能直接证明固定 `as_of_utc` 下的可见性**；须钉住 **Single Runs**（单次运行 `run_id`、发行/首可见时间、预报目标范围与 `model_version`）并逐模型核验 `visibility` 字段 | 非商用研究下使用 Single Runs 归档单次预报运行，登记 CC BY 4.0 署名义务，在元数据中严格区分 `issued_forecast` 与 `post_hoc_reanalysis` |
| **中国法规与水文/通告** | 《中华人民共和国内河避碰规则》、交通运输部《长江江苏段船舶定线制规定(2021)》（**交海规〔2021〕1号**，2021-03-30 印发 / 2021-07-01 施行）、《长江三峡库区船舶定线制规定》（2019-07-01 施行，第三十六条载明有效期五年至 2024-06-30）及**中华人民共和国海事局 2025 年第 7 号公告《长江干线安徽至四川段船舶航行规则》**（2025 年 3 月公开，2025-05-12 12:00 起施行，第二十一条载明有效期五年至 2030-05-12 12:00） | 法律法规官方文本可依法引用与结构化转译；政务网页可访问不代表覆盖所有图件、附件、测绘坐标与整库再分发授权（须遵守《著作权法》及《公开地图内容表示规范》） | 长江水文与海事通告缺少统一标准历史回放 REST API；涉密高清航道测绘坐标严格禁止公开 | **Public MVP 策略**：发布经条文核对的法规结构化谓词、经权属核验的公开示范通告模板，以及**参数化合成示范航段与全合成匿名轨迹** |

### 4.1 面向 Phase 2a 的三组最小数据联接与资产验收清单（B2 联接清单）

为确保架构阶段与调研阶段在验收口径上对齐，**德国、美国、中国三组最小数据联接切片均纳入 Phase 2a（向 Phase 2b 45 题扩充前的唯一准出闸门）完成联接核验与资产台账归档**：

| 最小切片组 | 选定数据源组合 | 必交联接字段清单（交付验收项） | 资产级许可与脱敏验收项 |
| :--- | :--- | :--- | :--- |
| **1. 德国莱茵河最小环境切片 + 合成交通** | **PEGELONLINE**（如 Bonn/Kaub 站）+ 已逐图幅核验的 **ELWIS IENC** + **OSM 骨架（如使用）** + 合成船舶轨迹 | 同河段/断面 `reach_id` 与 `river_km`；同一 UTC 日期窗口；站号 `station_id`、桥梁 ID；ELWIS 图幅编号及版次；统一高程基面 `datum_name` 与 `gauge_zero_to_datum_m`；`clock_source = "post_hoc_archived"` 或实采留痕时间戳 | `DL-DE->Zero-2.0` + `GeoNutzV`（含来源/变更标注义务与逐图幅第三方权利核查记录）+ `ODbL`（若含 OSM）；全合成 `VES_` 轨迹 + 链路重识别审计 |
| **2. 美国密西西比/俄亥俄河单船闸切片 + 合成船队** | **USACE LPMS**（仅取队列/流量统计校准）+ **USGS Water Data API / CWMS** + **Open-Meteo Single Runs** + 合成船队 | 同船闸设施 `lock_id` 与上下游 `reach_id`；同一 UTC 日期窗口；USGS/CWMS 站号与 public 标记核验；单次预报 `run_id`、`model_version`、`init_time_utc`、`issued_at_utc`、`available_at_utc`、`target_window`；统一 `NAVD88`/当地基面偏移 | 逐站核验 USGS 无第三方例外、CWMS 仅含公开数据、Open-Meteo CC BY 4.0 署名及非商用 API 边界记录；全合成 `VES_` 船队 |
| **3. 中国长江江苏段/三峡库区法规与合成示范切片** | 《内河避碰规则》+《长江江苏段船舶定线制规定(2021)》（**交海规〔2021〕1号**）+《三峡库区定线制》（`[2019-07-01T00:00:00+08:00, 2024-07-01T00:00:00+08:00)`；`[2024-07-01T00:00:00+08:00, 2025-05-12T12:00:00+08:00)` 缺续期依据记 `regulatory_version_unverified`）+ 中海局 2025 年第 7 号公告《长江干线安徽至四川段船舶航行规则》（`[2025-05-12T12:00:00+08:00, 2030-05-12T12:00:00+08:00)`，届满无核验续期同样记 `regulatory_version_unverified`）+ 公开示范通告模板 + 参数化合成拓扑/船流 | 明确 `corridor_id`（区分江苏段 vs 三峡库区及按 `target_utc` 判定的 2019/空窗/2025-05-12 12:00 版本界限 vs 边境/中俄界河例外）；同河段断面 `reach_id`；同日期窗口；抽象参数化桥梁/船闸几何与统一假定基准面（`Wusong_1954` 示范参数）；`signed_at_utc` / `source_published_at_utc` / `available_at_utc` / `effective_from_utc` 四时钟及通告事件链 | 法规文号与条款原文逐条核对记录；公开通告模板逐份权属核验；零真实 MMSI/船名、零受限测绘坐标；`check_compliance.py` 通过 |
