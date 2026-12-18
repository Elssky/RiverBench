# 五大标杆 Agent Benchmark 源码级深度拆解与 RiverBench 调研基线

> **文档状态**：Phase 1 竞品与范式调研修订版（v0.2 · 已闭环盲审 A5/A6/B2/B4/B5/C1 意见）  
> **调研原则**：所有仓库路径、工具签名、评分公式与论文指标均依据公开 GitHub 仓库源码及论文正文/官方站点核验；对于源码未公开、LFS 指针托管或依赖商业软件的部分均如实标注，严格区分“机制设计意图”与“当前可实测保证”。

---

## 1. 调研总览与对比矩阵

为构建面向**内河受限航道交通运行监管与管控决策**的高可信评测基准（**RiverBench**），本阶段对五个领域交互式 Agent 基准开展了源码级与方法论级拆解，并补充参考 `GeoBenchX` 与 `TravelPlanner` / `ScienceAgentBench` 的约束验证机制。

| 基准名称 | 核心来源（论文 / 仓库） | 领域定位 | 公开状态与源码可及性核验 | 核心评测机制与局限观察 |
| :--- | :--- | :--- | :--- | :--- |
| **MariBench** | AAAI-27, [arXiv:2612.12986](https://arxiv.org/abs/2612.12986)<br>[luhe-research/MariBench](https://github.com/luhe-research/MariBench) | 海事 AIS 运行研判（开阔水域集装箱船） | 工具/框架/评测脚本全公开；`data/cases/` 暂未上传（README 注明 *coming soon*） | 原始记录藏于 9 个只读工具后；L1/L2/L3 同源分层；50 题良性低速对照揭露过度升级问题 |
| **GeoAgentBench (GABench)** | *Geo-spatial Info. Sci.* (2026)<br>DOI `10.1080/10095020.2026.2736957`<br>[GeoX-Lab/GABench](https://github.com/GeoX-Lab/GABench) | GIS 多步空间分析与专题制图 | 工具链、MCP 服务与评测源码全公开；`benchmark/benchmark.csv` 为 3 行 Git LFS 指针（目标对象 `size 193385` B） | FastMCP 反射工具链、PEA（逆向对齐 + 变量流映射）、VLM 视觉制图裁判；共享 `./output` 目录限制并行 |
| **GeoBenchX** *(辅参)* | GeoGenAgent '25, [arXiv:2503.18129](https://arxiv.org/abs/2503.18129)<br>[Solirinai/GeoBenchX](https://github.com/Solirinai/GeoBenchX) | 多步商业 GIS 工具调用 | 202 题任务集、23 个工具与评估代码全公开 | 含不可解任务与显式 `reject_task()`、3 裁判 LLM 面板（0/1/2 分制） |
| **MedAgentBench** | *NEJM AI* (2025), [arXiv:2501.14654](https://arxiv.org/abs/2501.14654)<br>[stanfordmlgroup/MedAgentBench](https://github.com/stanfordmlgroup/MedAgentBench) | 虚拟 EHR 临床工作流 | 300 题任务集、FHIR Docker 与评测入口公开；核心判分器 `refsol.py` 由 README 外链至 Box 托管 | HL7 FHIR R4 标准交互、时间戳抖动脱敏、GET 实时查询 + POST 拦截后验校验（外置托管本身不足以证实访问隔离或防污染） |
| **τ-bench** | [arXiv:2406.12045](https://arxiv.org/abs/2406.12045)<br>[sierra-research/tau-bench](https://github.com/sierra-research/tau-bench) | 高规则合规对话与数据库操作 | 环境、数据库、规则手册与评测器全公开（已演进至 `tau2`/`tau3-bench`） | Markdown 政策约束 + 模拟用户、SHA-256 数据库终态哈希等价、$\widehat{\text{pass}}^k$；哈希等价无法单独验证口头确认等对话过程约束 |
| **PowerAgentBench** | PowerAgentBench-SS ([arXiv:2606.18789](https://arxiv.org/abs/2606.18789))<br>PowerAgentBench-Dyn ([arXiv:2606.20401](https://arxiv.org/abs/2606.20401))<br>[Power-Agent/PowerAgentBench](https://github.com/Power-Agent/PowerAgentBench) | 电力系统稳态/动态运维规划 | 稳态子基准（含 RestoreBench）与自研 DC 求解器全公开；动态赛道部分依赖 PSS/E、PowerFactory 商业软件 | `AGENTS.md` 契约化仓规范、Public/Hidden 物理隔离、求解器硬门控、`false_safe_rate` 与 `anytime_risk_auc` |

---

## 2. 五大标杆基准源码级深度拆解

### 2.1 MariBench：海事 AIS 运行研判的直接领域近亲

#### 2.1.1 定位、数据规模与源码可及性
- **定位**：首个面向真实原始 AIS（Automatic Identification System）数据的交互式海事运行研判基准，聚焦集装箱船轨迹异常、ETA（预计到达时间）可靠性及航行状态研判。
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
  3. **过度升级判定 (`over_escalation`)**：当 `gold_reason == "no_operational_anomaly"` 且预测 `reason_code` 落入严重异常集合 `_severity = {"ais_gap", "repeated_ais_gap", "extreme_ais_gap", "position_jump", "impossible_speed"}` 时判定过度升级（无法解析的 `reason_code` 记为 `invalid` 并从过度升级分母排除）。
- **L3 (`scripts/score_l3.py`)**：限定 5 类离散动作本体（`escalate_alert`, `clear_benign`, `continue_monitoring`, `request_more_evidence`, `flag_human_review`），评估 `action_correct`、`over_commit`、`over_defer_serious` 与 `off_ontology`。

#### 2.1.5 实验发现、消融结论与迁移边界
- **主实验口径核实（基于 `arxiv_html.txt` 与项目页 Table 2）**：论文共评测来自 9 家厂商的 **17 个模型**，其中 `Claude-haiku-4-5` 在 L2–L3 **未发起任何工具调用（unmeasured）**，L1 Grounding 为 66%；其余 **16 个可测工具模型**的 L1 Grounding 达 **79%–100%**，但配对 L2 严格准确率仅 **45%–62%**（最高为 Qwen3.7-max 与 GLM-5.2 的 62%）。
- **过度升级现象与 4 项核心消融**：
  1. **过度升级分布**：在 50 个良性低速对照样本上，全部 **16 个可测工具模型**均存在过度升级（36%–98%，**中位数 87%**），且 L2 的过度升级会延续到 L3（共享对话下在 642 次可比较对照决策中建议升级 223 次，即 34.7%）。
  2. **证据触发消融（`--no-tools` + 无摘要）**：无工具且无摘要时，全部 17 个模型在作答的对照样本上均谨慎选择 `insufficient_evidence` 弃权；反之经工具看到真实良性间隔与低速记录后，便倾向把信号间隔直接当作异常。
  3. **其余三项消融**：论文同时开展了轨迹图输入消融（Track-Image Ablation）、跨多次采样稳健性检验（Robustness）与中性界面消融（Neutral-Interface Ablation，去除任务警示框定后过度升级仅部分下降）。
  4. **迁移边界声明**：上述 87% 中位数是这 16 个模型在 MariBench 海事集装箱 AIS 流与 9 工具接口下的实测性质；**迁移至内河航道多源场景后，RiverBench 的实际误报率与过度升级率须待 Phase 2 评测器与数据集建成后重新实测，不能直接沿用海事数值作结论**。

---

### 2.2 GeoAgentBench (GABench) 与 GeoBenchX：GIS 原子工具链与参数/拒答评测

#### 2.2.1 定位、数据规模与文件访问说明
- **GeoAgentBench (GABench)**：聚焦多步 GIS 空间分析与专题制图的动态执行基准。仓库 `toolbox/` 涵盖 7 大模块（`Data.py`, `GeoAI.py`, `Network.py`, `Raster.py`, `Spatial.py`, `Vector.py`, `Visual.py`），集成 100+ 原子 GIS 工具（对应论文报道 117–133 个工具、53–57 项跨 6 个 GIS 域的任务）。**源码可及性核实**：`benchmark/benchmark.csv` 在 GitHub 仓库中提交为 **3 行 Git LFS 指针文件**（其中 `size 193385` 为 LFS 目标对象字节数），未经 `git lfs pull` 无法直接读取任务明细，但 `core/mcp_server.py`、`agents/` 与 `evaluation/` 源码全量可读。
- **GeoBenchX**：提供 **202 项多步地理空间任务**（4 类复杂度，配备 23 个工具与 18 统计 / 21 矢量 / 11 栅格数据集），突出特色是包含**刻意不可解任务**与显式拒答工具 `reject_task()`。

#### 2.2.2 工具暴露与沙盒隐患
- **GABench (`core/mcp_server.py`)**：使用 `FastMCP("GeoBench Toolbox")` 在运行时遍历 `toolbox/*.py`，通过 `inspect.getmembers` 自动将公开函数注册为 MCP 工具，支持 `stdio` 与 `http`（`127.0.0.1:8000`）双模式。
- **并发状态隔离隐患（`README.md` L189）**：GABench 所有任务默认向共享的 `./output` 目录输出中间图层文件，文档显式声明**不支持并行评测**且新实验会覆盖旧输出。RiverBench 架构必须规避该缺陷，采用按 `run_id` / `task_id` 隔离的临时沙盒路径或纯内存态只读视图。

#### 2.2.3 确定性 Verifier 核心算法
1. **轨迹与参数执行准确率 PEA (`evaluation/step_by_step.py`)**：
   - 先过滤信息探查类可选工具（`OPTIONAL_TOOLS`，如 `get_vector_info`、`get_raster_info` 等），再计算 `TAO`（无序集合 P/R/F1）、`TIO`（保序子序列匹配）、`TEM`（严格前缀匹配）与 **PEA（Parameter Execution Accuracy）**。
   - **Two-Pass（Last-Attempt Alignment）机制**：Pass 1 从 `gt_toolchain` 末尾逆向匹配预测轨迹，自动忽略早期参数试错；Pass 2 正向核对参数，维护 `gt_outputs -> pred_outputs` 变量名双射 `var_map`（允许中间非制图产物重命名，同时核验 `output_dir` 下物理文件真实存在）。**源码局限观察**：`step_by_step.py` 仍强依赖每题预先标注的 `gt_toolchain` 序列，对于采用不同工具组合但等价完成的路径容易低估，RiverBench 需将 PEA 定位为过程诊断分而非唯一结局裁决。
2. **VLM 视觉裁判与效率评估**：`evaluation/vlm_judge.py` 拼接 GT 与预测地图图片并调用 VLM 打分（0–100），辅以 `JSON_VALUE`/`CSV_VALUE` 规则检查；`evaluation/end_to_end.py` 计算 `Eff_macro` 与 `Eff_micro`。
3. **GeoBenchX 不可解拒答评估 (`geobenchx/evaluation.py`)**：采用 3 模型裁判面板按 0/1/2 分制评估语义等价与 `reject_task()` 触发准确率（50 题人工调优集一致性 88%–96%）。实验显示模型在“完成求解”与“识别不可解任务”间存在显著权衡（如 `o4-mini` 不可解拒答率达 90%，部分高完成度模型却更易强行拼凑）。

---

### 2.3 MedAgentBench：高风险领域的 FHIR 沙盒与隐私脱敏范式

#### 2.3.1 定位与数据规模
- **定位**：Stanford ML Group 发布的虚拟电子病历（EHR）交互基准（*NEJM AI* 2025），涵盖 **100 名去标识化患者**（源自 Stanford STARR 数据仓库）、**700,000+ 条临床元素**，以及执业医师编写的 **300 个患者特定任务**（`data/medagentbench/test_data_v2.json` 核验确认为 300 条，分属 10 类临床工作流）。

#### 2.3.2 脱敏方法与 HL7 FHIR 交互机制
- **脱敏实践**：采用虚拟 MRN（如 `S6534835`）替换患者标识，并实施患者级**时间戳抖动（timestamp jittering）**以剥离真实就诊日历关联，同时保持单患者内部诊疗时序自洽。
- **GET/POST 分离拦截 (`src/server/tasks/medagentbench/__init__.py` L76–L92)**：Agent 通过 `funcs_v1.json` 定义的 9 个 HL7 FHIR R4 接口交互（每轮 1 次调用，默认 `max_round = 5`）。`GET` 查询实时请求 Docker FHIR 服务器；而 `POST` 写入仅在服务端检查 JSON 合法性后直接返回 `"POST request accepted and executed successfully"` 并将完整 Payload 记入 `session.history`，**不实际修改共享 FHIR 容器数据库**，从而支持并发无状态冲突的事后校验。
- **判分文件托管限制观察（B5 修正）**：主仓库 `eval.py` 通过动态导入 `src.server.tasks.medagentbench.refsol` 执行核验，该 `refsol.py` 由 `README.md` L45 指引从外部 Box 链接下载。外置下载虽能避免源码直接暴露在 Git 树中，但**公开可下载的外置托管本身无法独立证实严格访问控制或防止被后续训练语料抓取**。

---

### 2.4 τ-bench：政策约束、数据库终态核验与 $\widehat{\text{pass}}^k$ 稳定性范式

#### 2.4.1 定位、数据与交互形式
- **定位**：Sierra Research 提出的多轮 Tool-Agent-User 交互基准（已演进至 `tau2`/`tau3-bench`），检验 Agent 在遵循长篇领域政策手册（`wiki.md`）的同时，与 LLM 模拟用户沟通并调用 API 修改后端 JSON 数据库的能力（含 Retail 16 工具与 Airline 15 工具）。

#### 2.4.2 终态等价核验算法及其验证边界
依据 `tau_bench/envs/base.py`（L27–L42, L121–L164）：
1. **数据库终态哈希比对 (`get_data_hash`)**：对最终内存数据库递归执行字典键排序与不可变元组化（`to_hashable`），生成 SHA-256 摘要 `data_hash`；随后重载初始库并顺序执行参考答案的全部非对话动作 `self.task.actions` 计算 `gt_data_hash`，要求 `data_hash == gt_data_hash`。
2. **输出文本子串匹配（B5 精确口径）**：对于 `len(self.task.outputs) > 0` 的任务，源码（L148–L162）会遍历轨迹中**全部 `RESPOND_ACTION_NAME` 对话动作的文本内容**（转小写并删除逗号 `,`），检查每个目标字符串是否为子串——**其匹配范围覆盖整段对话所有回复，比“仅检查最终回复”更宽**。
3. **验证边界观察**：仅凭后端数据库终态哈希相等，**无法自动验证那些不落库的纯对话过程约束**（例如“在执行改签/退款前是否先获得了用户的明确二次口头确认”或“是否正确提示了免责声明”），仍需结合轨迹策略断言补齐。

#### 2.4.3 $\widehat{\text{pass}}^k$ 稳定性指标
依据 `tau_bench/run.py`（L180–L203），对重复运行 $n$ 次、成功 $c_t$ 次的任务 $t$ 计算无偏估计：
$$\widehat{\text{pass}}^k = \frac{1}{|T|} \sum_{t \in T} \frac{\binom{c_t}{k}}{\binom{n}{k}}$$
论文实测揭示单次与多次一致性的巨大落差：Airline 域上 GPT-4o 从 $\widehat{\text{pass}}^1 = 0.420$ 跌至 $\widehat{\text{pass}}^4 = 0.200$，Claude 3.5 Sonnet (20241022) 从 $0.460$ 跌至 $0.225$（Retail 域从 $0.692$ 跌至 $0.462$）。

---

### 2.5 PowerAgentBench（兼参 TravelPlanner / ScienceAgentBench）：物理硬约束与风险敏感评估

#### 2.5.1 定位、契约结构与 Public/Hidden Split
- **定位**：Harvard SEAS Power and AI Initiative 主导的电力系统运维规划基准套件，涵盖 **Steady-State**（`n1_mitigation`、`n2_contingency_search`、`powerflow_restoration` aka RestoreBench）与 **Dynamic**（`model_quality_review`、`fault_severity_prediction`、`bess_controller_tuning`）6 个子基准。
- **契约化仓库结构 (`AGENTS.md` + `tools/validate_benchmarks.py`)**：所有子基准强制维护 `benchmark.json`、`actionspace.json`（含明确 `locked`/`out_of_scope`）、`actioncost.json`（含预算与无效动作扣费规则）、`solution_template.json`、`baseline_summary.json` 与离线 `tests/`。
- **隔离机制与适用前提（B5 修正）**：例如 `powerflow_restoration` 将数据严格切分为 `full/`、`lean/`、`llm/` 与 `private/`（含 `witnesses.json` 见证解），确保有解性与防泄露；但仓库明确提醒（`README.md` L161）“通过各基准的离线单元测试并不等同于已跑通全量物理仿真”，且动态赛道中 `model_quality_review` 与 `fault_severity_prediction` 需 PSS/E 36.2 / DMView 3.4 / DIgSILENT PowerFactory 商业软件许可方可执行新仿真。

#### 2.5.2 确定性物理约束验证器与风险敏感指标
1. **求解器硬门控（RestoreBench）**：`pandapower` 潮流求解器裁决 AC 收敛性与发电机 P/Q、平衡节点及网络连通性约束（最多 10 步控制动作，无效/格式错同样扣 1 步预算）。
2. **证据绑定与风险指标（`n2_contingency_search/steady_state_agentic.py`）**：
   - 80 次 `validate` 验证预算下，主指标 `validated_top20_recall` 仅统计 `reported & found`（必须经真实验证工具核实），同时以 `unvalidated_claim_rate` 惩罚未经验证的空口申报；
   - 定义 `false_safe_rate`（漏报隐藏预言机前 5% 高危故障比例）、`severity_weighted_false_negative`、`severity_regret` 及预算曲线风险发现面积 `anytime_risk_auc` / `anytime_risk_at_{25,50,75,100}`。
3. **TravelPlanner / ScienceAgentBench 参照**：`TravelPlanner` 将校验解耦为 **Delivery Rate**、**Commonsense Constraints** 与 **Hard Constraints**，在多解规划中仅检验硬/常识约束全满足；`ScienceAgentBench` 则通过沙盒执行科学代码核对计算产物。

---

## 3. RiverBench 机制继承清单 vs. 内河特有可测维度矩阵

> **表达规范说明（C1 修正）**：本节仅对比客观机制特征与可验证的测试维度增量，不作主观修辞或未经实测的效果承诺。

### 3.1 拟继承的核心机制与工程前提

| 借鉴来源 | 拟继承的具体机制 | 必须在 RiverBench 中配套补齐的工程前提 |
| :--- | :--- | :--- |
| **MariBench** | 数据藏于只读工具后；L1/L2/L3 同源分层；良性对照负样本与 `Over-Escalation Rate` | 增设服务端 `as_of` / `available_at` 双时间截断；强制每项回答绑定具体 `tool_call_id` 与结构化字段证据 |
| **GABench / GeoBenchX** | FastMCP 原子工具接口；Last-Attempt Alignment PEA；显式 `insufficient_evidence` 拒答机制 | 用按 `run_id` 隔离的只读容器替代共享 `./output` 目录；PEA 仅作过程诊断，不绑定单一参考工具链序列 |
| **MedAgentBench** | 实体不可逆匿名化；`GET` 只读查询与提交动作拦截后验分离；判分真值隔离存储 | 补齐时空坐标可链接性审查与输出字段白名单；避免仅依赖“外置公开链接”替代访问权限隔离 |
| **τ-bench** | 结构化领域规则约束；数据库/调度终态等价核验；$\widehat{\text{pass}}^k$ 多次重复稳定性 | 在终态比对之外增设跨源证据引用校验与过程合规断言（弥补纯哈希无法覆盖对话/确认过程之局限） |
| **PowerAgentBench** | 契约化仓库模板（`actionspace`/`actioncost`/`baseline_summary`）；`private/` 见证解机制；`false_safe_rate` 与 `unvalidated_claim_rate` | 全量采用开源 Python 确定性物理/排队核验器（无商业许可依赖），且持平场景使用绝对可行效用阈值替代差值分母 |

### 3.2 RiverBench 面向内河场景的可测维度增量（对比开阔水域 AIS 基准）

| 评估维度 | MariBench（开阔水域单船 AIS） | RiverBench（内河受限航道与岸基 VTS 管控） | 对应可验证的评测任务增量 |
| :--- | :--- | :--- | :--- |
| **1. 空间表征与运动学** | 二维球面 `haversine_nm` 与 $360^\circ$ 航向 | **一维有向航段走廊拓扑**：河道里程（River KM）、横距、曲率半径、交汇口、分道通航、桥孔与船闸引航道 | 需通过拓扑映射区分“沿急弯正常转向压舵”与“失控偏离航道”；直线距离不再适用 |
| **2. 水文-净空物理耦合** | 静态海域假设，无实时水位/桥净高约束 | **水文水位直接决定通航极限**：实时水位相对桥底高程决定剩余净空，相对维护水深决定富余水深（$UKC$）；顺逆流速修正 $V_{SOG}$ 与 $V_{STW}$ | 可构造同一艘船在平水期正常、高水位触碰桥梁净空限制或枯水期浅滩触底的物理校验题 |
| **3. 法规与时变通告约束** | 依赖一般海事经验，无成文地方分道与临时通告输入 | **多层成文法规与时变通告**：《中华人民共和国内河避碰规则》、地方定线制（如《长江江苏段船舶定线制规定（2021年）》**第十条**安全航速与分道内 4/6–15 节门槛、**第二条**豁免、**第十四条**小型船舶航路）及动态施工/封航通告 | 需核验通告的 `available_at <= as_of`、替代/撤销链、船型适用性与时空重叠判定（`EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT`） |
| **4. 证据模态与良性对照** | 单船同构 AIS 记录 | **四维异构证据链**：`AIS + 航道拓扑 + 水文气象 + 规章/通告`（含邻船纵向分隔与船闸队列） | 内河专属良性对照（如锚地等闸、桥区减速单列、枯水依通告改槽、抗横流漂角、雾航临时停泊）必须交叉查核多源工具才能正确区分 |
| **5. L3 决策与硬约束验证** | 5 选 1 离散告警标签 | **多船与单瓶颈管控计划**：限速、锚泊等待、过闸分批放行、航路选择，经受 **0/1 硬约束门控 + 1D 事件驱动排队仿真效用评估** | 可量化评估全舰队净空/UKC/闸室/通告零违例前提下的延误改善率与未服务惩罚 |

---

## 4. RiverBench Public 开源层：公开合法数据源勘察与授权核验

> **合规铁律（A6 闭环）**：任何“公开可访问的网页或接口”均不自动等于“允许二次打包再分发进 GitHub 开源仓库”。纳入 Public 层的每份数据资产必须通过**许可协议、隐私去标识化、无受限测绘坐标**三项独立核验，并在文件级发布清单 `release_manifest.json` 中登记来源、版本、授权依据与转换说明。

| 类别 | 数据源与官方入口 | 许可与再分发条款核验（实查结论） | 数据特性与已查明的接口/字段限制 | 合规处置与阶段用途 |
| :--- | :--- | :--- | :--- | :--- |
| **水文（欧洲）** | **德国 WSV PEGELONLINE REST API**<br>`pegelonline.wsv.de/webservices/rest-api/v2/` | **DL-DE->Zero-2.0**（允许商业与非商业再利用、修改和分发；遵循缓存礼仪） | 实查 Bonn 站 `W` 端点仅返回测量时间、数值（通常为相对站零点厘米 cm）与状态，**无独立首次可见时间字段**；REST 默认约回溯近 30 天历史 | 可直接固化历史归档快照用于 Public 层，但须在元数据中标明“事后归档，无原生发布延迟时间戳” |
| **航道图（欧洲）** | **德国 ELWIS IENC**<br>`elwis.de` | 免费提供下载，但**需逐个图幅（Chart/Cell）核对具体条款**且严禁篡改官方航行数据语义 | S-57 Inland ENC 矢量含航道边界、桥孔与船闸位置、参考水深与高程 | 仅选用核验条款允许派生的图幅提取抽象拓扑并记录图幅版本与高程换算基准 |
| **航道图（奥地利）** | **ViaDonau / DoRIS Inland ENC** | **⛔ 非开放商用/任意再分发**：官方声明进一步利用（further utilization）及商业用途**须事先取得 BEV 与 ViaDonau 同意** | 高精度多瑙河 S-57/WMS | **未获授权前严禁纳入 RiverBench Public 开源发行包**（仅作研究参考或申请正式书面许可后使用） |
| **基础水系** | **OpenStreetMap / OpenSeaMap**<br>Overpass API / Geofabrik | **ODbL 1.0**（须严格署名并遵循相同方式共享 Share-Alike 义务） | 欧美航段 `seamark:*` 桥高与船闸标注较丰；**中国长江段仅有宏观水体轮廓，普遍缺少维护水深与精确桥孔净空** | 如打包 OSM 衍生矢量，须单独以 ODbL 分发或仅作为不构成实质性派生库的参数化参考骨架 |
| **公开 AIS** | **NOAA MarineCadastre (AccessAIS)** / **DMA (`aisdata.ais.dk`)** / **BarentsWatch** | NOAA 为 **CC0 1.0**；DMA 为丹麦开放政府数据；BarentsWatch 为 **NLOD**（须署名） | NOAA 覆盖美国沿海/河口/五大湖（未覆盖内陆大河干线）；DMA 仅覆盖丹麦海峡与港湾；BarentsWatch 限挪威海区与峡湾。**AISHub 禁止再分发原始流** | **B2 澄清**：当前无“欧美同一内河锁闸航段 + 同期免费公开逐船 AIS”的天然对齐包；涉及 DMA/NOAA 须明标为**海区/河口对照样本**或仅用于校准统计参数，不冒充内河实测联接 |
| **船闸与水文（美国）** | **USACE LPMS** / **USGS Water Data APIs** / **USACE CWMS (CDA)** | **U.S. Public Domain**（公开政府数据） | **B2 实查限制**：LPMS 排队接口为**近 24 小时**状态，聚合报告不直接提供历史全船到达/放行逐船序列；**USGS 旧 WaterServices 即将退役，须迁移至现行 Water Data APIs** | 仅用于获取可复现的船闸拥堵聚合统计、停闸时长分布与水位时间序列快照以校准合成仿真参数 |
| **气象与洪水** | **Open-Meteo API**<br>`open-meteo.com` | 数据 **CC BY 4.0（强制署名）**；免费 API **限非商用**（商用须付费授权） | **B2 实查限制**：历史再分析（ERA5）与历史预报归档端点分离；须按具体数值模型（如 ICON/GFS/ECMWF）逐一验证 `visibility` 可用性，严禁将事后再分析直接冒充实时可见预报 | 非商用研究可署名归档运行预报切片，在元数据中严格区分 `reanalysis` 与 `archived_forecast` |
| **中国法规与水文/通告** | 《中华人民共和国内河避碰规则》、交通运输部《长江江苏段船舶定线制规定(2021)》（**交海规〔2021〕1号**）及《长江三峡库区船舶定线制规定》；长江水文网/海事局政务公开 | 法律法规官方文本可依法引用与结构化转译；**政务网页可访问 ≠ 自动覆盖所有图件、附件、测绘坐标与整库再分发授权**（须遵守《著作权法》及《公开地图内容表示规范》） | 长江水文网与海事通告无公开标准化历史回放 REST API；涉密高清航道测绘坐标严格禁止公开 | **Public MVP 策略**：仅发布经逐条核验出处的法条转译谓词与**参数化合成示范航段/合成交通流**；涉密或未确权实景测绘坐标与附件严禁入库 |

### 4.1 面向 Phase 2 小切片的优先数据联接方案（B2 闭环）

为保证 Phase 2 首批极小切片可做到“同河段、同时间窗口、授权清晰、全链路可回放”，按以下三组规范执行联接核验（每组先验证 1 条最小切片）：
1. **德国莱茵河（如 Bonn / Kaub 代表断面）环境切片 + 合成交通**：使用 **PEGELONLINE（DL-DE Zero-2.0）** 单站实测水位时间序列（明确记录站点基准零点与事后归档属性）+ 已逐图幅核验许可的 **ELWIS IENC** 单桥/单段高程几何 + 场景内随机匿名 ID 合成船舶轨迹。
2. **美国密西西比/俄亥俄河单船闸切片 + 合成船队**：使用 **USACE LPMS**（仅保留排队聚合统计校准，不伪造历史逐船序列）+ **USGS现行 Water Data API / CWMS** 同站同日水文切片 + **Open-Meteo（CC BY 4.0 署名，仅用归档运行预报端点并实测 `visibility` 字段）**。
3. **中国长江江苏段/三峡库区法规与合成示范切片**：使用经文号核对的《长江江苏段船舶定线制规定（2021年）》（**第二条、第十条、第十四条**）与《内河避碰规则》结构化条款 + 经逐份核验权属的示范性公开通告模板 + **抽象参数化示范拓扑与全合成船舶轨迹**（零原始 MMSI、零受限测绘坐标）。
