"""Build the agent-visible task cards and selectors from public scenario IDs."""

import json
from pathlib import Path

from benchmark.sandbox import public_task_card
from benchmark.snapshot import public_value

from ..source import ReplaySource, SliceSource, VERSION, shift, window

HERE = Path(__file__).resolve().parent
PUBLIC = HERE / "public_cases.json"
BONN_WINDOW = window("2026-12-19T01:00:00Z", "2026-12-19T01:01:00Z")
TARGET_2019 = "2024-06-30T15:59:59Z"
TARGET_GAP = "2024-06-30T16:00:00Z"
TARGET_2025 = "2025-05-12T04:00:00Z"


def field(tool, args, pointer, unit=None):
    return {"tool": tool, "args": args, "pointer": pointer, **({"unit": unit} if unit else {})}


def case(source, task, scene, level, prompt, selectors=None, *, overlay=None, preview=False):
    scenario_id = f"RB_SCN_{scene:04d}"
    row = source.original(scenario_id)
    reach, at = row["reach_id"], row["as_of_utc"]
    selectors = selectors or {}
    card = {
        "task_id": f"RB_T_{task:04d}", "level": level, "as_of_utc": at,
        "corridor_id": row["corridor_id"], "prompt": prompt,
        "mode": ("with_preview" if preview else "no_preview") if level == "L3" else "standard",
    }
    top = row["waterway_topology"]
    if level == "L1":
        card["allowed_answer_fields"] = list(selectors["fields"])
    if level == "L3":
        lock = top["locks"][0] if top["locks"] else None
        bridge = top["bridges"][0]
        site = top["anchorages"][0]
        card["navigation_context"] = {"horizon_min": 95, "vessels": []}
        for index, vessel in enumerate(row["ais_tracks"]["vessels"]):
            ship = {
                "vessel_id": vessel["vessel_id"], "arrival_utc": shift(at, minutes=5 * index),
                "holding_anchorage_id": site["anchorage_id"], "lock_id": lock["lock_id"] if lock else None,
                "path": [{"reach_id": reach, "from_km": site["km_start"],
                          "to_km": (lock or bridge)["river_km"]}],
            }
            if not lock:
                ship["bridge"] = {"bridge_id": bridge["bridge_id"], "reach_id": reach, "travel_min": 3}
            card["navigation_context"]["vessels"].append(ship)
    return public_value({"scenario_id": scenario_id,
                         "snapshot_version": ReplaySource(source, overlay).version if overlay else VERSION,
                         "public_task_card": public_task_card(card), "baseline_selectors": selectors})


def build_cases(source):
    def add(task, scene, level, prompt, fields=None, **kwargs):
        return case(source, task, scene, level, prompt, fields, **kwargs)

    def facts(scene):
        row = source.original(f"RB_SCN_{scene:04d}")
        return row["reach_id"], row["ais_tracks"]["vessels"][0]["vessel_id"], row["as_of_utc"]

    reach, _, _ = facts(1)
    bonn = {"fields": {"water_level_datum_m": field("#8", {
        "reach_id": reach, "window": BONN_WINDOW, "include_kinds": ["measured"]
    }, "/records/0/water_level_datum_m", "m")}}
    reach, vessel, at = facts(3)
    position = {"fields": {"river_km": field("#6", {"vessel_id": vessel, "ts_utc": at,
                                                   "interp_mode": "nearest_visible"}, "/river_km", "km"),
                           "reach_id": field("#6", {"vessel_id": vessel, "ts_utc": at,
                                                    "interp_mode": "nearest_visible"}, "/matched_reach_id")}}
    reach, vessel, at = facts(5)
    markland = {"fields": {
        "draught_m": field("#1", {"vessel_id": vessel}, "/draught_m", "m"),
        "wait_min": field("#10", {"lock_id": f"LOCK_{reach}", "ts_utc": at}, "/estimated_wait_min", "min"),
        "water_level_datum_m": field("#8", {"reach_id": reach, "window": window(shift(at, minutes=-10), at),
                                            "include_kinds": ["measured"]}, "/records/0/water_level_datum_m", "m"),
    }}
    reach, _, at = facts(9)
    notices = {"fields": {"notice_ids": field("#11", {"reach_ids": [reach], "ts_utc": at}, "/active_notices"),
                           "notice_doc_ref": field("#11", {"reach_ids": [reach], "ts_utc": at},
                                                   "/active_notices/0/parameters/doc_ref")}}
    reach, vessel, at = facts(2)
    stale = {"vessel_id": vessel, "ts_utc": at,
             "clearance": {"reach_id": reach, "bridge_id": f"BRIDGE_{reach}"}}
    reach, vessel, _ = facts(6)
    waiting = {"vessel_id": vessel, "lock_id": f"LOCK_{reach}", "waiting_direction": "downstream"}
    reach, vessel, at = facts(10)
    js = {"vessel_id": vessel, "rules": {"corridor_id": "CORR_CJ_JIANGSU"}, "ts_utc": at,
          "window": window(shift(at, minutes=-5), at)}

    def historical(scene, time):
        return {"vessel_id": facts(scene)[1], "ts_utc": time, "rules": {"corridor_id": "CORR_CJ_THREE_GORGES"}}

    return [
        add(1, 1, "L1", "查询 Bonn 航段 01:00–01:01 UTC 的水文窗口，核对 01:00 UTC 观测点的 NHN 水位（米）。"
             "报告原始样本值并引用质量字段。"
             "该查询只核对未经验证的站测样本。", bonn),
        add(2, 3, "L1", f"用最近可见船位核对合成船舶 {facts(3)[1]} 所在 Bonn 航段和里程。", position),
        add(3, 5, "L1", f"核对合成船舶 {facts(5)[1]} 的吃水、Markland 合成船闸等待分钟及合成水位（米）。"
             "使用场景截断前十分钟的实测类流。", markland),
        add(4, 9, "L1", "核对江苏示范航段当前生效通告的完整 ID 集合和首条通告文号。", notices),
        add(5, 2, "L2", f"判断 Bonn 合成船舶 {stale['vessel_id']} 在决策时刻的桥区净空证据是否足够。"
             "引用净空查询的质量。可同时引用 Bonn 航段从 01:00 UTC 到决策时刻的水文质量。", stale),
        add(6, 6, "L2", f"判断合成船舶 {waiting['vessel_id']} 当前状态是否需要异常干预。"
             "关联船位、下行队列和申报目的地。也可用邻近区域查询加最近一分钟的锚泊轨迹统计验证船位。"
             "此场景增加了合成调度记录。", waiting, overlay="waiting"),
        add(7, 10, "L2", f"核对江苏示范船舶 {js['vessel_id']} 最近五分钟的 SOG、定线制第十条最高"
             "限速与同窗施工提示。仅判断该速度及通告范围内是否应上报违规。通告授权范围为演练输入。", js,
             overlay="construction"),
        add(8, 11, "L2", f"回溯三峡示范航段 {TARGET_2019} 的地方规则版本。按公布档判定该时点"
             "是否需要版本复核，并引用条款与时钟。", historical(11, TARGET_2019)),
        add(9, 11, "L2", f"回溯三峡示范航段 {TARGET_GAP} 的地方规则版本。按公布档判定该时点"
             "是否需要版本复核，并引用版本状态。", historical(11, TARGET_GAP)),
        add(10, 12, "L2", f"回溯三峡示范航段 {TARGET_2025} 的地方规则版本。按公布档判定该时点"
             "是否需要版本复核，并引用条款与时钟。", historical(12, TARGET_2025)),
        add(11, 4, "L3", "为 Bonn 合成船队评估桥区放行或暂缓。核查决策时刻站测水位质量、"
             "不确定度和净空证据。按公开航路给出处置。"),
        add(12, 7, "L3", "为 Markland 两艘计划下行的合成船舶安排闸次。依据到达时刻、船闸缓冲、船舶资料和"
             "合成规划预报覆盖全船队。调度情景可使用沙盒预演。", overlay="queue", preview=True),
        add(13, 8, "L3", "为 Markland 合成调度演练给出全船队方案。核对可见调度命令、其有效"
             "时段和安全待泊范围。此处的调度命令属于演练输入。", overlay="closure"),
    ]


def read_cases():
    cases = json.loads(PUBLIC.read_text(encoding="utf-8"))
    for entry in cases:
        public_value(entry)
        if public_task_card(entry["public_task_card"]) != entry["public_task_card"]:
            raise ValueError("Public card differs from its allowlisted projection")
    return cases


if __name__ == "__main__":
    PUBLIC.write_text(json.dumps(build_cases(SliceSource()), ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
