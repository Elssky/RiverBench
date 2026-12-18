# RiverBench

RiverBench 面向内河受限航段的交通运行监管与管控决策，从岸端船舶交通服务（VTS）和航道管理视角评测 AI Agent。Agent 获取场景状态、调用工具并提出行动，评测验证其判断、工具使用和决策是否符合可检查的约束。

项目兼顾 AI 顶会要求的可复现工程与交通顶刊要求的机理深度。场景与判分分别保留可执行证据和交通约束依据。

## 仓库结构

| 目录 | 职责 |
| --- | --- |
| `data/` | 脱敏公开小样例、数据来源与校验清单，锁定后只读 |
| `eval/` | 正式题目、基线和判分资产，锁定后只读 |
| `probes/` | 自由实验与探针 |
| `benchmark/` | 正式运行入口、工具接口和受控实现 |
| `paper/` | 论文、图表与证据索引 |

## 当前阶段

Phase 0 建立治理文档、目录骨架、提交检查和服务器公开数据目录。每日进度与任务入口见 [研究看板](docs/BOARD.md)，立项边界见 [研究契约 v1.0](docs/RESEARCH_CONTRACT.md)。

在仓库根目录安装本地提交钩子并检查当前工作树。

```sh
python scripts/install_hooks.py
python scripts/check_compliance.py --all
```