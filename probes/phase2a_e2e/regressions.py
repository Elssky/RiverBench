"""Temporal replay and split diagnostics over the pinned release."""

from collections import Counter
from dataclasses import asdict

from benchmark.splits import check_splits

from .pipeline import open_session, source_for
from .source import FAMILY, ReplaySource, shift, window
from .tasks.oracle import observe


def _case(cases, number):
    return next(case for case in cases if case["public_task_card"]["task_id"] == f"RB_T_{number:04d}")


def _open(source, case, variant, cutoff=None, overlay=None):
    if overlay:
        source = ReplaySource(source, overlay)
        case = {**case, "snapshot_version": source.version}
    return open_session(source, case, variant, cutoff=cutoff)


def _query(session, tool, args):
    return observe(session.call, tool, args)["visible_outputs"]


def future_observation(source, cases):
    case = _case(cases, 2)
    raw = source.original(case["scenario_id"])
    at = raw["as_of_utc"]
    vessel = raw["ais_tracks"]["vessels"][0]
    session = _open(source, case, "future-observation", overlay="clock")
    period = window(vessel["records"][0]["observed_at_utc"], shift(at, minutes=2))
    args = {"vessel_id": vessel["vessel_id"], "window": period}
    stats = _query(session, "#2", args)
    kinetics = _query(session, "#4", {**args, "sample_step_s": 60})
    samples = [row for row in kinetics["samples"] if row["sample_ts_utc"] > at]
    assert stats["record_count"] == 3 and stats["sog_stats"]["max"] == 6.4
    assert stats["truncated_by_as_of"] and kinetics["truncated_by_as_of"]
    assert samples and all(sample["sog_kn"] == 6.4 for sample in samples)
    return {"region": raw["region"], "scenario_id": raw["scenario_id"],
            "overlay": "clock", "visible_track_rows": stats["record_count"],
            "excluded_counterfactual_sog_kn": 23, "truncated_by_as_of": True}


def delayed_publication(source, cases):
    case = _case(cases, 1)
    raw = source.original(case["scenario_id"])
    rows = raw["hydromet_timeseries"]
    args = {"reach_id": raw["reach_id"], "window": window(rows[0]["observed_at_utc"], rows[-1]["observed_at_utc"]),
            "include_kinds": ["measured"]}
    seen = rows[0]["available_at_utc"]
    before = _query(_open(source, case, "pre-capture", shift(seen, seconds=-1)), "#8", args)
    at = _query(_open(source, case, "during-capture", seen), "#8", args)
    assert not before["records"] and len(at["records"]) == 5
    assert all(r["data_quality_status"] == "suspect" and r["water_level_uncertainty_m"] is None
               for r in at["records"])
    return {"region": raw["region"], "scenario_id": raw["scenario_id"],
            "available_at_utc": seen, "before": 0, "at": 5, "clock_source": "post_hoc_archived"}


def forecast_clocks(source, cases):
    case = _case(cases, 3)
    raw = source.original(case["scenario_id"])
    run = next(h for h in raw["hydromet_timeseries"] if h["data_kind"] == "issued_forecast")
    target, clock = run["target_utc"], run["available_at_utc"]
    args = {"reach_id": raw["reach_id"], "window": window(target, shift(target, seconds=1)),
            "include_kinds": ["issued_forecast"], "run_id": run["run_id"]}
    assert run["init_time_utc"] < run["issued_at_utc"] < clock < target
    before = _open(source, case, "issued-unavailable", run["issued_at_utc"]).call("#8", args)
    assert before["error_code"] == "RUN_NOT_VISIBLE_AT_AS_OF"
    session = _open(source, case, "forecast-available", clock)
    after = _query(session, "#8", args)
    assert len(after["records"]) == 1 and after["forecast_run_meta"]["target_utc"] == target
    assert after["forecast_run_meta"]["available_at_utc"] == clock
    vid = raw["ais_tracks"]["vessels"][0]["vessel_id"]
    result = _query(_open(source, case, "forecast-clearance"), "#9",
                    {"vessel_id": vid, "reach_id": raw["reach_id"], "ts_utc": target,
                     "forecast_run_id": run["run_id"], "bridge_id": "BRIDGE_US_MARKLAND"})
    assert result["forecast_run_id"] == run["run_id"] and result["air_clearance_feasible"] is True
    return {"region": raw["region"], "scenario_id": raw["scenario_id"], "issued_but_hidden": before["error_code"],
            **after["forecast_run_meta"], "future_clearance_air_feasible": True}


def retracted_notice(source, cases):
    case = _case(cases, 4)
    raw = source.original(case["scenario_id"])
    at = raw["as_of_utc"]
    args = {"reach_ids": [raw["reach_id"]], "ts_utc": at, "include_superseded": True}
    before = _query(_open(source, case, "pre-retraction", shift(at, seconds=-1), "retraction"), "#11", args)
    after = _query(_open(source, case, "retracted", at, "retraction"), "#11", args)
    assert [r["notice_id"] for r in before["active_notices"]] == ["N_JS_1667"]
    assert not after["active_notices"] and not after["superseded_notices"]
    return {"region": raw["region"], "scenario_id": raw["scenario_id"],
            "overlay": "retraction", "active_before": 1, "active_at": 0, "retract_at_utc": at}


def three_gorges_boundaries(source, cases):
    case = _case(cases, 8)
    at = case["public_task_card"]["as_of_utc"]
    corridor = case["public_task_card"]["corridor_id"]
    checks = [
        (at, "2019-06-30T15:59:59Z", []), (at, "2019-06-30T16:00:00Z", ["CN06"]),
        (at, "2024-06-30T15:59:59Z", ["CN06"]), (at, "2024-06-30T16:00:00Z", []),
        (at, "2025-05-12T03:59:59Z", []), (at, "2025-05-12T04:00:00Z", ["CN07"]),
        (at, "2030-05-12T03:59:59Z", ["CN07"]), (at, "2030-05-12T04:00:00Z", []),
        ("2019-06-28T15:59:58Z", "2019-06-30T16:00:00Z", []),
        ("2019-06-28T15:59:59Z", "2019-06-30T16:00:00Z", ["CN06"]),
        ("2025-03-20T15:59:58Z", "2025-05-12T04:00:00Z", []),
        ("2025-03-20T15:59:59Z", "2025-05-12T04:00:00Z", ["CN07"]),
    ]
    observed = []
    for index, (cutoff, target, expected) in enumerate(checks):
        rules = _query(_open(source, case, f"law-{index}", cutoff), "#12",
                       {"corridor_id": corridor, "target_utc": target})
        local = [row for row in rules["rules"] if row["precedence_rank"] == 2]
        assert [row["clause_id"] for row in local] == expected
        assert rules["regulatory_status"] == ("verified" if expected else "regulatory_version_unverified")
        assert all(row["signed_at_utc"] is None for row in local if row["clause_id"] == "CN07")
        observed.append({"as_of_utc": cutoff, "target_utc": target, "clauses": expected,
                         "status": rules["regulatory_status"]})
    return {"region": "三峡", "scenario_id": case["scenario_id"], "checks": observed}


def zero_budget_replay(source, cases):
    case = _case(cases, 3)
    raw = source.original(case["scenario_id"])
    session = _open(source, case, "zero-budget")
    args = {"vessel_id": raw["ais_tracks"]["vessels"][0]["vessel_id"]}
    for _ in range(session.card["budgets"]["max_tool_calls"] - 1):
        _query(session, "#1", args)
    submit = {"level": "L1", "payload": {"answers": {}, "abstain_reason": "回放测试"},
              "idempotency_key": "same-replay"}
    original = observe(session.call, "#14", submit)
    audit = session.audit()
    replay = observe(session.call, "#14", submit)
    assert original["budget_remaining"]["tool_call_budget"] == 0
    assert replay == {**original, "visible_outputs": {**original["visible_outputs"], "idempotent_replay": True}}
    assert session.audit() == audit
    return {"region": raw["region"], "scenario_id": raw["scenario_id"],
            "remaining_calls": 0, "retry_trace_rows": 0, "same_receipt": True}


TIME_CHECKS = (future_observation, delayed_publication, forecast_clocks, retracted_notice,
               three_gorges_boundaries, zero_budget_replay)


def split_audit(source, cases):
    """Keep true lineage and evaluate both the usable cohort and a forced split."""
    inputs = []
    for scenario_id in source.ids:
        scene = source.original(scenario_id)
        tasks = [{"task_id": case["public_task_card"]["task_id"], "split": "dev"}
                 for case in cases if case["scenario_id"] == scenario_id]
        inputs.append({"scenario_id": scenario_id, "utc_window": scene["window"],
                       "topology_ids": [r["reach_id"] for r in scene["waterway_topology"]["reaches"]],
                       "traffic_family_parameters": {"generator": FAMILY}, "tasks": tasks, "split": "dev"})
    check = check_splits(inputs)
    forced = [row if index < 8 else {**row, "split": "hidden_test",
              "tasks": [{**task, "split": "hidden_test"} for task in row["tasks"]]}
              for index, row in enumerate(inputs)]
    forced_check = check_splits(forced)
    largest = max(check.components, key=len)
    tasks_in_largest = sum(len(row["tasks"]) for row in inputs if row["scenario_id"] in largest)
    return {**asdict(check), "inputs": inputs, "max_component": len(largest), "scenario_count": len(inputs),
            "max_component_ratio": len(largest) / len(inputs), "task_ratio": tasks_in_largest / len(cases),
            "task_count": len(cases), "within_limit": len(largest) * 5 <= len(inputs) * 3,
            "edge_counts": dict(Counter(reason for _, _, reasons in check.edges for reason in reasons)),
            "forced_dev_eval_errors": forced_check.errors, "assignment": {"dev": len(cases), "hidden_test": 0}}
