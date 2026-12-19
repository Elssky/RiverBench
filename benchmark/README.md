# RiverBench Phase 2a 核心接入

使用 Python 3.10 或更高版本，从仓库根目录运行。核心只使用标准库。

- 离线评估运行 `python -m benchmark.runner public_slice.json author_records.json`。公开切片为数组，每项含 `snapshot`、`public_task_card` 与可选的 `baseline_selectors`。作者记录按公开题号索引，由离线评估进程单独读取。审计表按层级、预演模式、标签和边界层汇总。有人工复判覆盖各层时，按实际题集分布计算加权误判率。
- MCP 运行 `python -m benchmark.runner public_case.json --mcp`，每进程承载一个会话。部署时由运行器限制 Agent 容器的挂载，只向 MCP 进程提供通过发布审核的公开快照。调用方可用 `SandboxSession.call(tool, arguments)`，离线评分器使用 `audit()` 中的工具输出解析证据指针。工具信封的 `status` 表示调用状态，`version_status` 表示记录状态。证据文档保留记录的 `status` 字段。
- 可用 `--baseline no_tools` 和 `--baseline public_card_only` 重放弃权对照。规则基线在 L1 按公开字段映射取数，L2 根据固定规则和可见证据裁决，L3 根据公开航路、到达时刻和净空证据选择闸次顺序。

## 数据适配

`SnapshotSource.load(scenario_id, snapshot_version)` 返回架构第 2 节的标准化数据。静态拓扑按版本数组输入，`regulations_and_notices` 可作为独立对象或直接展开至快照。输入标识与 `scenario_start_utc` 固定回放上下文。仅有日期的公开档案可用 `archive_publication_utc()` 生成保守的公开时钟。

- `reaches[].centerline` 按沿线顺序提供 `lat`、`lon` 与 `river_km`，供坐标匹配。
- `station_grids[]` 按站点提供 `station_id`、`reach_id`、`start_utc`、`end_utc`、`step_s` 与 `available_at_utc`，供缺测核算。
- `authority_grants[]` 提供已核验的机构、依据、措施、航段与 `available_at_utc`。三峡版本依据可见且已批准的条目与其半开生效区间解析。自定义三峡走廊 ID 在 `verified_rule_corridors` 登记。
- `motion_routes[]` 按场景固定船集提供 `available_at_utc`、`arrival_utc`、方向、初速和初始待泊点。每段 `legs[]` 标明 `kind`（`reach`、`lock`、`bridge` 或 `node`）、航段、首末里程及适用的设施、航行时长和合法前置待泊点。`branches` 可按分支 ID 提供同形航路。任务截止时刻和优先权重由离线 `fleet` 提供。

## 判分和测试

`verifier.verify_l1/l2/l3` 接收提交载荷、离线作者记录与同一会话轨迹。L2 每个 `evidence_assertion_group` 提供可替代的 `variants`。每个变体的 `assertions` 指定工具、RFC 6901 指针、断言角色、比较条件和实体/时间绑定。需要联合绑定同次调用的断言共用 `bind_call`。`splits.check_splits()` 接收场景的拓扑集、UTC 时间窗、生成家族参数及题目切分，返回连通分量、连接原因与错误码。

运行 `python -m unittest discover -s tests/phase2a_core -v` 重放合成时间与判分夹具。
