# RiverBench 每日滚动任务看板

更新日期：2026-12-19

| 阶段 | 里程碑 | 当前状态 |
| --- | --- | --- |
| Phase 0 | 仓库分区、立项治理、提交拦截、公开数据服务器目录 | 已完成并合入 `main`（`343db0e` → `139a99b`，Antigravity 盲审 `APPROVE`） |
| Phase 1 | 调研相关基准、公开数据与交通约束，形成场景和评测设计 | 已完成并合入 `main`（`202d939` → `35cd09f`，Codex Round 7 盲审 `APPROVE`） |
| Phase 2a | 10–15 题端到端最小切片、德/美/中三组公开数据联接与资产许可实核、确定性 Verifier + 规则基线与加权误判率 `<=10%` 扩题闸门 | 第一波（线 A 公开数据切片/许可台账 `4532d2c9` → `a91fd311`，线 B 14 只读 MCP 工具/L1–L3 确定性 Verifier `6113f052` → `5c7f11e5`）、Phase 2a-3 端到端闭环（`Elssky/phase2a-e2e-slice`，`32ed7147` → `1dcf4dc1`，13 题/Oracle 13/13/规则基线 7/13/对抗 19/19）与 Phase 2a-4 多时段独立公开切片及三流域物理家族（`Elssky/phase2a-split-decouple`，`fb68f174` → `57600ead`，Antigravity 一次性盲审 `APPROVE`）均已 `--no-ff` 合入 `main`；连通分量降至 `[4, 4, 4]`（最大 `33.33% <= 60%`）、德中 `dev`（9 题）vs 美国 `hidden_test`（4 题）`errors == ()`，ADR-005 第一项切分收口门槛已完全闭环，Phase 2a 全部自动化工程与验证交付均已完成；扩题前仅剩最后一项收口门槛：使用 `probes/phase2a_e2e/review_annotator.html` 完成 13 题人工抽检并确认加权误判率 `<= 10%` |
| Phase 2 | 完成 30–50 题 MVP，跑通基线、Verifier 和四类门禁 | 待 Phase 2a 最后一项收口门槛（13 题人工抽检加权误判率 `<= 10%`）通过后启动 Phase 2b |
| Phase 3 | 冻结评测资产，扩展实验，准备开源与论文证据 | 待启动 |

GitHub 远端仓为 `Elssky/RiverBench`（`main` 为受控集成主干；开发期经仓库主人批准保持 Public，每次合入 `main` 与推送 `origin/main` 必经 `scripts/check_compliance.py --all` 全仓合规扫描与跨模型独立盲审，详见 ADR-004）。

当前无冻结资产。锁定时在这里记录目录、资产版本、提交 SHA 和复核人。

## 角色分工

| 角色 | 负责人职责 |
| --- | --- |
| 1 · 研究负责人 | 场景边界、交通机理、科学问题和阶段验收 |
| 2 · 数据架构 | 公开数据接入、脱敏、来源追踪与私有校准隔离 |
| 3 · 基础工程架构 | 运行接口、服务器目录、合规钩子与可复现执行 |
| 4 · 独立评测与复核 | 题目、Verifier、人工标注抽查和跨模型家族复核 |

## 高优先队列

1. 使用 `probes/phase2a_e2e/review_annotator.html` 完成 13 题人工抽检并确认加权误判率 `<= 10%` 扩题闸门。
2. 放行后启动 Phase 2b 扩展至 30–50 题 MVP 并跑通基线与四类放行门禁（多航段拓扑顺带采纳盲审建议为 `node_id` 加航段前缀）。
