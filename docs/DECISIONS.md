# RiverBench 决策记录

日期：2026-12-18

## ADR-001 · 立项范围与发布路径

状态：已采纳

1. 创建独立 RiverBench 仓库与正式评测入口，分隔数据、评测、探针、主干实现和论文。
2. 研究同时满足 AI 评测复现和交通机理证据的要求。
3. 从公开合规数据起步，服务器承载大数据，私有校准与公开资产分轨。
4. 范围锁定内河受限航段的岸端 VTS 与航道管理，按 L1 状态识别、L2 风险诊断、L3 管控决策推进。
5. 放行正式资产须通过数据合规、交通机理、判分有效性、工程复现四类硬门禁。
6. Phase 2 MVP 为 30–50 题。通用模型零样本 L2 或 L3 通过率达到 85% 须加难，Verifier 误判率超过 10% 须重构。

对应冻结版本见 [研究契约 v1.0](RESEARCH_CONTRACT.md)。

GitHub 远端使用 `Elssky/RiverBench`，待仓库主人在网页创建空仓后首推同步。现阶段在本地独立工作树提交。

## ADR-002 · Phase 0 与 Phase 1 跨模型盲审准入 `main`

状态：已采纳

1. Phase 0 脚手架与合规守卫（`343db0e`）经 Antigravity 跨模型盲审给出 `APPROVE` 结论，已通过 `--no-ff` 合入 `main`（`139a99b`）。
2. Phase 1 基准调研、场景映射与 v0.1 架构设计（`202d939`）经 Codex Round 7 跨模型盲审给出 `APPROVE` 结论，已通过 `--no-ff` 合入 `main`（`35cd09f`）。
3. 进入下一阶段前须保持已审 `docs/survey/*.md` 正文与 `scripts/check_compliance.py` 稳定，下一阶段按 Phase 2a（10–15 题端到端最小切片、德/美/中公开数据联接与许可实核、确定性 Verifier + 规则基线、加权误判率 `<=10%` 扩题闸门）推进。

## ADR-003 · Phase 2a 第一波双分支跨模型盲审准入 main

日期：2026-12-19
状态：已采纳

1. 线 A（`Elssky/phase2a-data-slices`，提交 `4532d2c9`，覆盖 `docs/data/**` 与 `probes/phase2a_data/**` 共 21 个文件，包含德/美/中三组公开数据切片与资产许可台账）经 Antigravity Round 2 跨模型独立盲审签发 `APPROVE`（0 阻塞缺陷），已通过 `--no-ff` 合入 `main`（`a91fd311`）。
2. 线 B（`Elssky/phase2a-mcp-verifier`，提交 `6113f052`，覆盖 `benchmark/**` 与 `tests/phase2a_core/**` 共 16 个文件，包含 14 个只读 MCP 工具、L1–L3 确定性 Verifier 与 6 类时间回归测试）经 Antigravity Round 2 跨模型独立盲审签发 `APPROVE`（0 阻塞缺陷），已通过 `--no-ff` 合入 `main`（`5c7f11e5`）。
3. 双分支合入 `main` 后路径完全互斥、零冲突，已通过全仓合规扫描（`python scripts/check_compliance.py --all`，0 拦截）与双套单元测试回归（`probes/phase2a_data/tests` 15/15 PASS、`tests/phase2a_core` 61/61 PASS）。
4. Phase 2a-3 须以已过审的 `docs/data/`、`probes/phase2a_data/` 与 `benchmark/` 为受控基线，完成三组切片与沙盒/Verifier 端到端接线、10–15 题 L1–L3 最小闭环、确定性规则基线，并通过分层/加权误判率 `<=10%` 扩题闸门后再进入 Phase 2 扩题。

## ADR-004 · 开发期 Public 仓库合规推送口径

日期：2026-12-19
状态：已采纳

1. 经仓库主人正式拍板，允许 `Elssky/RiverBench` 在开发期保持 Public 可见性。
2. 每次合入 `main` 与推送 `origin/main` 前，必须强制通过 `scripts/check_compliance.py --all` 全仓合规扫描与跨模型独立盲审。
3. 严禁保密通航管控记录原文、原始未脱敏 MMSI、涉密高精度航道测绘坐标及各类密钥/Token 入库或外发。
4. 对外正式发布公开数据集版本（如 Hugging Face / Zenodo）、正式宣发或提交预印本/论文仍保留主人审批硬门禁。

## ADR-005 · Phase 2a-3 端到端闭环准入 main 与扩题前两项收口门槛

日期：2026-12-19
状态：已采纳

1. Phase 2a-3 分支 `Elssky/phase2a-e2e-slice`（`32ed7147` → `1dcf4dc1`）经 Antigravity Round 2 跨模型独立盲审签发 `APPROVE`（0 阻塞缺陷），已通过 `--no-ff` 合入 `main`。
2. 本次合入完成 13 题、14 个只读 MCP 工具与 L1–L3 Verifier 的端到端贯通：Oracle 13/13 通过、确定性规则基线 7/13 通过、对抗测试 19/19 通过、6 类时间回归与零预算幂等通过，离线 HTML 标注器 `probes/phase2a_e2e/review_annotator.html` 已就绪。
3. `split_audit` 诚实触发 fail-closed：因 Wave-1 单日 4h UTC 窗与单一合成交通参数家族导致样本连通分量达到 12/12 = 100%，未达到零泄漏切分阈值。
4. 进入 Phase 2b（45 题扩题）前须先完成以下两项收口门槛：（1）补充 2–3 个不重叠历史 UTC 时段公开切片与独立合成交通参数家族，满足单连通分量 `<=60%` 零泄漏切分；（2）使用离线 HTML 标注器 `probes/phase2a_e2e/review_annotator.html` 完成人工抽检，验证加权误判率 `<=10%`。

## ADR-006 · Phase 2a-4 多时段独立公开切片与三流域物理家族准入 main（切分闸门通过）

日期：2026-12-19
状态：已采纳

1. Phase 2a-4 分支 `Elssky/phase2a-split-decouple`（`fb68f174` → `57600ead`）一次性通过 Antigravity 跨模型独立盲审并签发 `APPROVE`（0 A 级、0 B 级、0 C 级缺陷），已通过 `--no-ff` 合入 `main`。
2. 本次交付引入三组严格不重叠历史 UTC 窗（最小跨流域间隔 `164.0 h >= 72 h`；服务器实采归档 `47/47` 文件 SHA-256 全一致）与三流域差异化物理交通参数家族，在未修改 `benchmark/splits.py`（受保护目录 `benchmark/**` 零改动）的前提下，将样本连通分量从 100% 降至 `[4, 4, 4]`（最大 `33.33% <= 60%`），实现德中 `dev`（9 题）vs 美国 `hidden_test`（4 题）`errors == ()`（0 泄漏、0 退化）。
3. 至此，ADR-005 两项收口门槛的第一项（切分 `<= 60%` 零泄漏）已完全闭环，Phase 2a 全部自动化工程与验证交付均已完成；仅待最后一项收口门槛（使用 `probes/phase2a_e2e/review_annotator.html` 完成 13 题人工抽检并确认加权误判率 `<= 10%`）通过后，即放行 Phase 2b（45 题 MVP 扩题，顺带采纳盲审非阻塞建议在多航段拓扑中为 `node_id` 加航段前缀）。
