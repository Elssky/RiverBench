# RiverBench Phase 2a 核心接入

使用 Python 3.10 或更高版本，从仓库根目录运行。核心只使用标准库。

- 离线评估运行 `python -m benchmark.runner public_slice.json author_records.json`。公开切片为数组，每项含 `snapshot`、`public_task_card` 与可选的 `baseline_selectors`。作者记录按公开题号索引，由离线评估进程单独读取。审计表按层级、预演模式、标签和边界层汇总。有人工复判覆盖各层时，按实际题集分布计算加权误判率。
- MCP 运行 `python -m benchmark.runner public_case.json --mcp`，每进程承载一个会话。部署时由运行器限制 Agent 容器的挂载，只向 MCP 进程提供通过发布审核的公开快照。调用方可用 `SandboxSession.call(tool, arguments)`。证据指针以响应的 `visible_outputs` 为根。MCP 的 `structuredContent` 和离线轨迹的 `visible_outputs` 是同一结构，记录状态以 `/status` 引用。调用状态位于外层信封。
- 可用 `--baseline no_tools` 和 `--baseline public_card_only` 重放弃权对照。规则基线在 L1 按公开字段映射取数，L2 根据固定规则和可见证据裁决，L3 根据公开航路、到达时刻和净空证据选择闸次顺序。

## 数据适配

`SnapshotSource.load(scenario_id, snapshot_version)` 返回架构第 2 节的标准化数据。静态拓扑按版本数组输入，`regulations_and_notices` 可作为独立对象或直接展开至快照。输入标识与 `scenario_start_utc` 固定回放上下文。仅有日期的公开档案可用 `archive_publication_utc()` 生成保守的公开时钟。

- `reaches[].centerline` 按沿线顺序提供 `lat`、`lon` 与 `river_km`，供坐标匹配。
- `station_grids[]` 按站点提供 `station_id`、`reach_id`、`start_utc`、`end_utc`、`step_s` 与 `available_at_utc`，供缺测核算。
- `authority_grants[]` 提供已核验的机构、依据、措施、航段与 `available_at_utc`。三峡版本依据可见且已批准的条目与其半开生效区间解析。自定义三峡走廊 ID 在 `verified_rule_corridors` 登记。
- `motion_routes[]` 按场景固定船集提供 `available_at_utc`、`arrival_utc`、方向、初速和初始待泊点。每段 `legs[]` 标明 `kind`（`reach`、`lock`、`bridge` 或 `node`）、航段、首末里程及适用的设施、航行时长和合法前置待泊点。`branches` 可按分支 ID 提供同形航路。任务截止时刻和优先权重由离线 `fleet` 提供。

L3 基线的公开题卡可提供 `navigation_context`。它含 `horizon_min` 与 `vessels[]`，后者列出船舶标识、公开计划到达时间、船闸、待泊锚地、计划航段与里程区间，以及可选的下游桥梁和预计航行时间。题卡内容须来自截断时刻可见的公开调度信息，并与评测对象一致。基线从 `#1` 获取船档、`#5` 获取设施与闸次周期、`#12` 获取经授权的通告、`#9` 查询预计到桥时刻的净空。每项查询都进入会话预算和轨迹。

未来净空查询用截断时刻前最新可见船位核验数据是否新鲜，目标航段由请求指定。当查询时刻不晚于截断时刻，船位仍须匹配目标航段。仿真按航段核验预报覆盖。普通双向航段允许相向并发，航段可通过 `one_way` 或 `alternating_direction` 声明方向约束。

## 判分和测试

`verifier.verify_l1/l2/l3` 接收提交载荷、离线作者记录与同一会话轨迹。L2 每个 `evidence_assertion_group` 提供可替代的 `variants`。每个变体的 `assertions` 指定工具、RFC 6901 指针、断言角色、比较条件和实体/时间绑定。需要联合绑定同次调用的断言共用 `bind_call`。`splits.check_splits()` 接收场景的拓扑集、UTC 时间窗、生成家族参数及题目切分，返回连通分量、连接原因与错误码。

运行 `python -m unittest discover -s tests/phase2a_core -v` 重放合成时间与判分夹具。
