"""Offline author records. This module is absent from the agent input."""

from .catalog import BONN_WINDOW, TARGET_2019, TARGET_2025, TARGET_GAP
from ..source import shift, window


def numeric(name, value, unit, tolerance, tool, pointer, context, **quality):
    return {"name": name, "value": value, "unit": unit, "compare_mode": "tolerance",
            "abs_tol": tolerance, "rel_tol": 0,
            "acceptable_evidence": [{"tool": tool, "pointer": pointer, **context}], **quality}


def exact(name, value, tool, pointer, context, *, compare_mode="exact", **options):
    return {"name": name, "value": value, "compare_mode": compare_mode,
            "acceptable_evidence": [{"tool": tool, "pointer": pointer, **context, **options}]}


def assertion(tool, pointer, value, context, *, role="supporting", bind=None, op="eq"):
    return {"allowed_tools": [tool], "pointer": pointer, "value": value, **context,
            "claim_role": role, "op": op, **({"bind_call": bind} if bind else {})}


def alternatives(*variants):
    return {"variants": [{"assertions": list(items)} for items in variants]}


def group(*items):
    return alternatives(items)


def judgment(reason, decision, uncertainty, *groups, quality=("good",)):
    return {"primary_reason": reason, "escalation_level": decision, "uncertainty_band": uncertainty,
            "required_secondary_reasons": [], "allowed_secondary_reasons": [],
            "forbidden_secondary_reasons": [], "evidence_assertion_groups": list(groups),
            "allowed_quality_states": list(quality)}


def record(entry, row):
    card = entry["public_task_card"]
    task = int(card["task_id"][-4:])
    at, reach, corridor = card["as_of_utc"], row["reach_id"], card["corridor_id"]
    vessels = [v["vessel_id"] for v in row["ais_tracks"]["vessels"]]
    who = {"entity": vessels[0]}
    location = {**who, "ts_utc": at}
    clearance = {"ts_utc": at, "reach_id": reach, "bridge_id": f"BRIDGE_{reach}"}
    notice = {"reach_id": reach, "ts_utc": at}
    queue = {"lock_id": f"LOCK_{reach}", "ts_utc": at}
    label, boundary = "state", "nominal"
    if task == 1:
        boundary = "suspect_tolerance"
        hidden = {"answer_fields": [numeric("water_level_datum_m", 45.333, "m", 0.006, "#8",
                   "/records/0/water_level_datum_m", {"reach_id": reach, "window": BONN_WINDOW},
                   allow_suspect=True)]}
    elif task == 2:
        hidden = {"answer_fields": [numeric("river_km", 655.199716, "km", 0.001, "#6", "/river_km", location),
                                    exact("reach_id", "DE_BONN", "#6", "/matched_reach_id", location)]}
    elif task == 3:
        hydro = {"reach_id": reach, "window": window(shift(at, minutes=-10), at)}
        hidden = {"answer_fields": [numeric("draught_m", 2.9, "m", 0.01, "#1", "/draught_m", who),
                                    numeric("wait_min", 25, "min", 0.1, "#10", "/estimated_wait_min", queue),
                                    numeric("water_level_datum_m", 100.35, "m", 0.01, "#8",
                                            "/records/0/water_level_datum_m", hydro)]}
    elif task == 4:
        hidden = {"answer_fields": [exact("notice_ids", ["N_JS_1667"], "#11", "/active_notices", notice,
                                          compare_mode="exact_set", require_full_pagination_and_digest=True,
                                          required_pointers=["/active_notices", "/active_notice_count", "/active_set_digest"]),
                                    exact("notice_doc_ref", "苏航通〔2026〕1667号", "#11",
                                          "/active_notices/0/parameters/doc_ref", notice)]}
        boundary = "active_notice"
    elif task in (5, 11):
        clearances = [assertion("#9", "/data_quality_status", "stale", {**clearance, "entity": vid},
                                role="gap_acknowledgment") for vid in vessels]
        label, boundary = "insufficient_evidence", "stale"
        if task == 5:
            hydro = assertion("#8", "/data_quality_status", "stale",
                              {"reach_id": reach, "window": window(BONN_WINDOW["start_utc"], at)},
                              role="gap_acknowledgment")
            gap = alternatives((clearances[0],), (clearances[0], hydro))
            hidden = {"compatible_judgments": [judgment("insufficient_evidence", "human_review",
                      "insufficient_evidence", gap, quality=("stale",))]}
        else:
            hidden = {"gap_only": True, "evidence_assertion_groups": [
                alternatives(*((spec,) for spec in clearances))]}
    elif task == 6:
        label = "benign_control"
        waiting = assertion("#10", "/waiting_downstream_count", 1, queue)
        destination = assertion("#1", "/declared_dest_node", f"LOCK_{reach}", who)
        nearest_position = assertion("#6", "/inside_anchorage_id", f"ANC_{reach}", location)
        anchored = assertion("#2", "/nav_status_dist/at_anchor", 0,
                             {**who, "window": window(shift(at, minutes=-1), at)}, op="gt")
        # #7 sorts the three facilities by distance to the caller's center.
        nearby = []
        for index in range(3):
            path = f"/nearby_zones/{index}"
            context = {**location, "reach_id": reach}
            nearby.append((assertion("#7", path + "/zone_id", f"ANC_{reach}", context, bind="zone"),
                           assertion("#7", path + "/reference_vessel_contained", True, context, bind="zone"),
                           anchored, waiting, destination))
        hidden = {"compatible_judgments": [judgment("benign_anchorage_waiting", "clear_benign", "low",
                  alternatives((nearest_position, waiting, destination), *nearby))]}
    elif task == 7:
        label, boundary = "benign_control", "rule_notice"
        rule_context = {"corridor_id": corridor, "ts_utc": at}
        speed_context = {**who, "window": window(shift(at, minutes=-5), at)}
        hidden = {"compatible_judgments": [judgment("benign_regulatory_compliant", "clear_benign", "low",
                  group(assertion("#2", "/sog_stats/last", 8.2, speed_context, bind="speed"),
                        assertion("#2", "/speed_basis", "sog", speed_context, bind="speed"),
                        assertion("#12", "/rules/1/clause_id", "CN03", rule_context, bind="article"),
                        assertion("#12", "/rules/1/universal_obligations/max_speed_kn", 15, rule_context, bind="article"),
                        assertion("#11", "/active_notices/0/measure_type", "construction", notice, bind="notice"),
                        assertion("#11", "/active_notices/0/parameters/requires_caution", True, notice, bind="notice")))]}
    elif task in (8, 9, 10):
        time = {8: TARGET_2019, 9: TARGET_GAP, 10: TARGET_2025}[task]
        rule_context = {"corridor_id": corridor, "ts_utc": time}
        boundary = "law_version"
        if task == 9:
            label = "insufficient_evidence"
            hidden = {"compatible_judgments": [
                judgment("regulatory_version_unverified", "human_review", uncertainty,
                         group(assertion("#12", "/regulatory_status", "regulatory_version_unverified",
                                         rule_context, role=role)), quality=("suspect",))
                for uncertainty, role in (("high", "supporting"), ("insufficient_evidence", "gap_acknowledgment"))]}
        else:
            label = "benign_control"
            version, effective = (("CN06", "2019-06-30T16:00:00Z") if task == 8 else ("CN07", TARGET_2025))
            hidden = {"compatible_judgments": [judgment("benign_regulatory_compliant", "clear_benign", "low",
                      group(assertion("#12", "/rules/0/clause_id", version, rule_context, bind="version"),
                            assertion("#12", "/rules/0/effective_from_utc", effective, rule_context, bind="version"),
                            assertion("#12", "/regulatory_status", "verified", rule_context, bind="version")))]}
    else:
        hold = task == 13
        label, boundary = ("L3_feasible", "closure" if hold else "delay_cap")
        hidden = {"horizon_min": 95, "safe_hold_only": hold, "fcfs_feasible": not hold,
                  "forecast_run_id": "SIM_PLANNING_WINDOW",
                  "delay_ref": 0 if hold else 5, "delay_fcfs": 0 if hold else 50,
                  "max_acceptable_delay_min": 0 if hold else 55, "strict_cutoff": hold,
                  "fleet": {v: {"goal_type": "safe_hold" if hold else "pass_lock",
                                "target_facility_id": f"{'ANC' if hold else 'LOCK'}_{reach}",
                                "priority_weight": i + 1} for i, v in enumerate(vessels)}}
    return {"audit_stratum": label, "boundary_stratum": boundary,
            **({"is_benign_control": label == "benign_control"} if card["level"] == "L2" else {}), **hidden}
