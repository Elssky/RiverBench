# RiverBench 服务器环境巡检

巡检日期：2026-12-18

SSH 别名：`root_seetacloud`

| 项目 | 实测结果 |
| --- | --- |
| 公开原始数据目录 | `/root/autodl-tmp/riverbench_data/public_raw` 已建，`test -d` 通过 |
| 公开处理数据目录 | `/root/autodl-tmp/riverbench_data/public_processed` 已建，`test -d` 通过 |
| 数据盘 | `/dev/md0` 挂载于 `/root/autodl-tmp`，总量 2.0T，已用 1.5T，可用 479G，使用率 77% |
| Python | Python 3.10.12，`/usr/bin/python3` |
| 工具 | `/usr/bin/git`、`/usr/bin/curl`、`/usr/bin/wget` 可解析 |
| 网络 | 本机到服务器的 SSH 连接成功。出站网络未测试。 |

巡检范围为创建和确认两个公开目录、查询挂载容量、查询 Python 版本和工具路径。
