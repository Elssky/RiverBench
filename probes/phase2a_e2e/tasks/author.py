"""Offline author records. This module is absent from the agent input."""

from .catalog import BONN_WINDOW, TARGET_2019, TARGET_2025, TARGET_GAP
from ..source import shift, window


def numeric(name, value, unit, tolerance, tool, pointer, args, **quality):
    return {"name": name, "value": value, "unit": unit, "compare_mode": "tolerance",
            "abs_tol": tolerance, "rel_tol": 0,
            "acceptable_evidence": [{"tool": tool, "pointer": pointer, "arguments": args}], **quality}


def exact(name, value, tool, pointer, args, **options):
    return {"name": name, "value": value, "compare_mode": options.pop("compare_mode", "exact"),
            "acceptable_evidence": [{"tool": tool, "pointer": pointer, "arguments": args, **options}]}


def assertion(tool, pointer, value, args, *, role="supporting", bind=None):
    return {"allowed_tools": [tool], "pointer": pointer, "value": value, "arguments": args,
            "claim_role": role, **({"bind_call": bind} if bind else {})}


def group(*items):
    return {"variants": [{"assertions": list(items)}]}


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
    vid = vessels[0]
    who = {"vessel_id": vid}
    location = {**who, "ts_utc": at, "interp_mode": "nearest_visible"}
    clearance = {**who, "ts_utc": at, "reach_id": reach, "bridge_id": f"BRIDGE_{reach}"}
    notice = {"reach_ids": [reach], "ts_utc": at}
    queue = {"lock_id": f"LOCK_{reach}", "ts_utc": at}
    label, boundary = "state", "nominal"
    if task == 1:
        hidden = {"answer_fields": [numeric("water_level_datum_m", 45.333, "m", 0.006, "#8",
                   "/records/0/water_level_datum_m",
                   {"reach_id": reach, "window": BONN_WINDOW, "include_kinds": ["measured"]}, allow_suspect=True)]}
        label, boundary = "state", "suspect_tolerance"
    elif task == 2:
        hidden = {"answer_fields": [numeric("river_km", 655.23264, "km", 0.001, "#6", "/river_km", location),
                                    exact("reach_id", "DE_BONN", "#6", "/matched_reach_id", location)]}
    elif task == 3:
        hydro = {"reach_id": reach, "window": window(shift(at, minutes=-10), at), "include_kinds": ["measured"]}
        hidden = {"answer_fields": [numeric("draught_m", 2.4, "m", 0.01, "#1", "/draught_m", who),
                                    numeric("wait_min", 25, "min", 0.1, "#10", "/estimated_wait_min", queue),
                                    numeric("water_level_datum_m", 100.35, "m", 0.01, "#8",
                                            "/records/0/water_level_datum_m", hydro)]}
    elif task == 4:
        hidden = {"answer_fields": [exact("notice_ids", ["N_JS_1667"], "#11", "/active_notices", notice,
                                          compare_mode="exact_set", require_full_pagination_and_digest=True),
                                    exact("notice_doc_ref", "苏航通〔2026〕1667号", "#11",
                                          "/active_notices/0/parameters/doc_ref", notice)]}
        label, boundary = "state", "active_notice"
    elif task in (5, 11):
        gap = group(assertion("#9", "/data_quality_status", "stale", clearance, role="gap_acknowledgment"))
        label, boundary = "insufficient_evidence", "stale"
        if task == 5:
            hidden = {"compatible_judgments": [judgment("insufficient_evidence", "human_review",
                      "insufficient_evidence", gap, quality=("stale",))]}
        else:
            hidden = {"gap_only": True, "evidence_assertion_groups": [gap]}
    elif task == 6:
        label = "benign_control"
        hidden = {"compatible_judgments": [judgment("benign_anchorage_waiting", "clear_benign", "low",
                  group(assertion("#6", "/inside_anchorage_id", f"ANC_{reach}", location),
                        assertion("#10", "/waiting_upstream_count", 1, queue),
                        assertion("#1", "/declared_dest_node", f"LOCK_{reach}", who)))]}
    elif task == 7:
        label, boundary = "benign_control", "rule_notice"
        rule_args = {"corridor_id": corridor, "target_utc": at}
        speed_args = {**who, "window": window(shift(at, minutes=-5), at)}
        hidden = {"compatible_judgments": [judgment("benign_regulatory_compliant", "clear_benign", "low",
                  group(assertion("#2", "/sog_stats/last", 6.4, speed_args),
                        assertion("#2", "/speed_basis", "sog", speed_args),
                        assertion("#12", "/rules/1/clause_id", "CN03", rule_args, bind="article"),
                        assertion("#12", "/rules/1/universal_obligations/max_speed_kn", 15, rule_args, bind="article"),
                        assertion("#11", "/active_notice_count", 1, notice)))]}
    elif task in (8, 9, 10):
        time = {8: TARGET_2019, 9: TARGET_GAP, 10: TARGET_2025}[task]
        rule_args = {"corridor_id": corridor, "target_utc": time}
        boundary = "law_version"
        if task == 9:
            label = "insufficient_evidence"
            hidden = {"compatible_judgments": [judgment("regulatory_version_unverified", "human_review", "high",
                      group(assertion("#12", "/regulatory_status", "regulatory_version_unverified", rule_args)),
                      quality=("suspect",))]}
        else:
            label = "benign_control"
            version, effective = (("CN06", "2019-06-30T16:00:00Z") if task == 8 else ("CN07", TARGET_2025))
            hidden = {"compatible_judgments": [judgment("benign_regulatory_compliant", "clear_benign", "low",
                      group(assertion("#12", "/rules/0/clause_id", version, rule_args, bind="version"),
                            assertion("#12", "/rules/0/effective_from_utc", effective, rule_args, bind="version"),
                            assertion("#12", "/regulatory_status", "verified", rule_args, bind="version")))]}
    else:
        hold = task == 13
        label, boundary = ("L3_feasible", "closure" if hold else "delay_cap")
        hidden = {"horizon_min": 95, "safe_hold_only": hold, "fcfs_feasible": not hold,
                  "forecast_run_id": "SIM_PLANNING_WINDOW",
                  "delay_ref": 0 if hold else 35, "delay_fcfs": 0 if hold else 50,
                  "max_acceptable_delay_min": 0 if hold else 55, "strict_cutoff": hold,
                  "fleet": {v: {"goal_type": "safe_hold" if hold else "pass_lock",
                                "target_facility_id": f"{'ANC' if hold else 'LOCK'}_{reach}",
                                "priority_weight": i + 1} for i, v in enumerate(vessels)}}
    return {"audit_stratum": label, "boundary_stratum": boundary,
            **({"is_benign_control": label == "benign_control"} if card["level"] == "L2" else {}), **hidden}
