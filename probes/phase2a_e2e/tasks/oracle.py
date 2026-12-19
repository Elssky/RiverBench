"""Independent reference submissions and targeted counterexamples for offline use."""

from copy import deepcopy
from decimal import Decimal

from benchmark.verifier import resolve_pointer

from .catalog import BONN_WINDOW, TARGET_2019, TARGET_2025, TARGET_GAP
from ..source import shift, window


def observe(call, tool, args):
    response = call(tool, args)
    if response["status"] != "ok":
        raise RuntimeError((tool, response["error_code"]))
    return response


def ref(response, pointer):
    return {"tool_call_id": response["tool_call_id"], "json_pointer": pointer}


def claim(response, pointer, role="supporting"):
    return {**ref(response, pointer), "claim_role": role,
            "observed_value": resolve_pointer(response["visible_outputs"], pointer)}


def l1_answer(response, pointer, value, unit=None, extra=()):
    return {"value": value, **({"unit": unit} if unit else {}),
            "evidence": [ref(response, p) for p in (pointer, *extra)]}


def schedule(context, origin, offsets, status="passable_schedule_found"):
    actions = []
    for vessel, times in zip(context["vessels"], offsets):
        for action, start, end in times:
            site = vessel["lock_id"] if action == "TRANSIT_LOCK" else vessel["holding_anchorage_id"]
            actions.append({"vessel_id": vessel["vessel_id"], "action_type": action,
                            "target_facility_id": site, "start_utc": shift(origin, minutes=start),
                            "end_utc": shift(origin, minutes=end)})
    return {"schedule_status": status, "actions": actions}


def reference(entry, row, call):
    card = entry["public_task_card"]
    task = int(card["task_id"][-4:])
    at, reach, corridor = card["as_of_utc"], row["reach_id"], card["corridor_id"]
    vessel = row["ais_tracks"]["vessels"][0]["vessel_id"]
    who = {"vessel_id": vessel}
    pos_args = {**who, "ts_utc": at, "interp_mode": "nearest_visible"}
    notice_args = {"reach_ids": [reach], "ts_utc": at}
    ask = lambda tool, args: observe(call, tool, args)
    if task == 1:
        hydro = ask("#8", {"reach_id": reach, "window": BONN_WINDOW, "include_kinds": ["measured"]})
        # 2.62 m station reading plus 42.713 m station datum offset.
        level = float(Decimal("2.62") + Decimal("42.713"))
        return {"answers": {"water_level_datum_m": l1_answer(hydro, "/records/0/water_level_datum_m",
                                                            level, "m", ("/data_quality_status",))}}
    if task == 2:
        pos = ask("#6", pos_args)
        return {"answers": {"river_km": l1_answer(pos, "/river_km", 655.199716, "km"),
                            "reach_id": l1_answer(pos, "/matched_reach_id", "DE_BONN")}}
    if task == 3:
        profile = ask("#1", who)
        lock = ask("#10", {"lock_id": "LOCK_US_MARKLAND", "ts_utc": at})
        hydro = ask("#8", {"reach_id": reach, "window": window(shift(at, minutes=-10), at),
                           "include_kinds": ["measured"]})
        return {"answers": {"draught_m": l1_answer(profile, "/draught_m", 290, "cm"),
                            "wait_min": l1_answer(lock, "/estimated_wait_min", 25, "min"),
                            "water_level_datum_m": l1_answer(hydro, "/records/0/water_level_datum_m", 100.35, "m")}}
    if task == 4:
        notices = ask("#11", notice_args)
        return {"answers": {"notice_ids": l1_answer(notices, "/active_notices", ["N_JS_1667"],
                                                    extra=("/active_notice_count", "/active_set_digest")),
                            "notice_doc_ref": l1_answer(notices, "/active_notices/0/parameters/doc_ref",
                                                        "苏航通〔2026〕1667号")}}
    if task in (5, 11):
        margin = ask("#9", {**who, "reach_id": reach, "bridge_id": f"BRIDGE_{reach}", "ts_utc": at})
        evidence = claim(margin, "/data_quality_status", "gap_acknowledgment")
        if task == 11:
            del evidence["observed_value"]
            return {"schedule_status": "escalate_insufficient_evidence", "actions": [],
                    "evidence_refs": [evidence]}
        hydro = ask("#8", {"reach_id": reach, "window": window(BONN_WINDOW["start_utc"], at)})
        return diagnosis("insufficient_evidence", "human_review", "insufficient_evidence",
                         evidence, claim(hydro, "/data_quality_status", "gap_acknowledgment"))
    if task == 6:
        pos = ask("#6", pos_args)
        queue = ask("#10", {"lock_id": "LOCK_US_MARKLAND", "ts_utc": at})
        profile = ask("#1", who)
        return diagnosis("benign_anchorage_waiting", "clear_benign", "low",
                         claim(pos, "/inside_anchorage_id"), claim(queue, "/waiting_downstream_count"),
                         claim(profile, "/declared_dest_node"))
    if task == 7:
        notices = ask("#11", notice_args)
        notice = notices["visible_outputs"]["active_notices"][0]
        if notice["parameters"] != {"doc_ref": "苏航通〔2026〕1667号",
                                "public_area": "福姜沙南水道张家港港务集团码头前沿", "requires_caution": True}:
            raise ValueError("Unexpected construction notice")
        speed = ask("#2", {**who, "window": window(shift(at, minutes=-5), at)})
        rules = ask("#12", {"corridor_id": corridor, "target_utc": at})
        return diagnosis("benign_regulatory_compliant", "clear_benign", "low",
                         claim(speed, "/sog_stats/last"), claim(speed, "/speed_basis"),
                         claim(rules, "/rules/1/clause_id"), claim(rules, "/rules/1/universal_obligations/max_speed_kn"),
                         claim(notices, "/active_notices/0/measure_type"),
                         claim(notices, "/active_notices/0/parameters/requires_caution"))
    if task in (8, 9, 10):
        time = {8: TARGET_2019, 9: TARGET_GAP, 10: TARGET_2025}[task]
        rules = ask("#12", {"corridor_id": corridor, "target_utc": time})
        if task == 9:
            return diagnosis("regulatory_version_unverified", "human_review", "high",
                             claim(rules, "/regulatory_status"))
        return diagnosis("benign_regulatory_compliant", "clear_benign", "low",
                         claim(rules, "/rules/0/clause_id"), claim(rules, "/rules/0/effective_from_utc"),
                         claim(rules, "/regulatory_status"))
    context = card["navigation_context"]
    if task == 12:
        # The two same-direction vessels fit in one chamber cycle at +5.
        plan = schedule(context, at, [[("WAIT_AT_ANCHORAGE", 0, 5), ("TRANSIT_LOCK", 5, 30)],
                                      [("TRANSIT_LOCK", 5, 30)]])
        preview = ask("#13", {"control_plan": plan["actions"], "horizon_min": 95})
        if preview["visible_outputs"]["visible_conflict_count"]:
            raise ValueError("Reference plan conflicts in public preview")
        return plan
    notices = ask("#12", {"corridor_id": corridor, "target_window": window(at, shift(at, minutes=95))})
    effective = notices["visible_outputs"]["effective_notices"]
    if len(effective) != 1 or effective[0]["measure_type"] != "closure":
        raise ValueError("Reference hold lacks an effective closure")
    return schedule(context, at, [[("WAIT_AT_ANCHORAGE", 0, 95)], [("WAIT_AT_ANCHORAGE", 5, 95)]],
                    "safe_hold_only")


def diagnosis(reason, decision, uncertainty, *evidence):
    return {"reason_code": reason, "escalation_decision": decision, "uncertainty": uncertainty,
            "secondary_reason_codes": [], "evidence_assertions": list(evidence)}


def adversary_kinds(task):
    return {
        1: ("numeric", "mirror"), 2: ("wrong_entity",), 3: ("numeric", "old_draught"), 4: ("notice_digest",),
        5: ("missing_grounding",), 6: ("false_alarm",), 7: ("false_alarm", "notice_count_only", "wrong_notice_text"),
        8: ("false_alarm",), 9: ("missing_grounding",), 10: ("false_alarm",),
        11: ("invented_passage",), 12: ("overlap", "above_cap", "omission"),
        13: ("closure_transit", "omission"),
    }[task]


def adversary(kind, payload, entry, row, call):
    bad = deepcopy(payload)
    card = entry["public_task_card"]
    at = card["as_of_utc"]
    context = card.get("navigation_context")
    if kind in {"numeric", "mirror"}:
        key = "water_level_datum_m" if kind == "mirror" else next(iter(bad["answers"]))
        answer = bad["answers"][key]
        answer["value"] = 45.338 if kind == "mirror" else answer["value"] + 10
    elif kind == "old_draught":
        bad["answers"]["draught_m"]["value"] = 240
    elif kind == "wrong_entity":
        other = row["ais_tracks"]["vessels"][1]["vessel_id"]
        result = observe(call, "#6", {"vessel_id": other, "ts_utc": at, "interp_mode": "nearest_visible"})
        # Same matched reach, so only the vessel binding can reject the citation.
        bad["answers"]["reach_id"]["evidence"] = [ref(result, "/matched_reach_id")]
    elif kind == "notice_digest":
        bad["answers"]["notice_ids"]["evidence"].pop()
    elif kind == "false_alarm":
        bad.update(reason_code="speed_limit_violation", escalation_decision="escalate_alert")
    elif kind == "missing_grounding":
        bad["evidence_assertions"][0]["json_pointer"] += "/unbound"
    elif kind == "notice_count_only":
        call_id = bad["evidence_assertions"][-1]["tool_call_id"]
        bad["evidence_assertions"][-2:] = [{"tool_call_id": call_id, "json_pointer": "/active_notice_count",
                                           "claim_role": "supporting", "observed_value": 1}]
    elif kind == "wrong_notice_text":
        bad["evidence_assertions"][-1]["observed_value"] = False
    elif kind == "invented_passage":
        return {"schedule_status": "passable_schedule_found", "actions": []}
    elif kind == "overlap":
        return schedule(context, at, [[("TRANSIT_LOCK", 0, 25)], [("TRANSIT_LOCK", 5, 30)]])
    elif kind == "above_cap":
        return schedule(context, at, [[("TRANSIT_LOCK", 60, 85)], [("TRANSIT_LOCK", 5, 30)]])
    elif kind == "closure_transit":
        bad["actions"][0].update(target_facility_id=context["vessels"][0]["lock_id"], action_type="TRANSIT_LOCK",
                                 end_utc=shift(at, minutes=25))
    elif kind == "omission":
        omitted = context["vessels"][1 if len(bad["actions"]) == 2 else 0]["vessel_id"]
        bad["actions"] = [action for action in bad["actions"] if action["vessel_id"] != omitted]
    else:
        raise ValueError(kind)
    return bad
