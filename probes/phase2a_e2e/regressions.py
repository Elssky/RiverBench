"""Temporal replay and split diagnostics over the pinned release."""

from collections import Counter
from dataclasses import asdict
from math import isclose

from benchmark.contracts import canonical, digest
from benchmark.snapshot import MappingSource
from benchmark.splits import check_splits
from benchmark.verifier import verify_l2

from .pipeline import open_session
from .source import ReplaySource, shift, window
from .tasks.oracle import diagnosis, observe


def _case(cases, number):
    return next(case for case in cases if case["public_task_card"]["task_id"] == f"RB_T_{number:04d}")


def _open(source, case, variant, cutoff=None, overlay=None):
    if overlay:
        source = ReplaySource(source, overlay)
        case = {**case, "snapshot_version": source.version}
    return open_session(source, case, variant, cutoff=cutoff)


def _query(session, tool, args):
    return observe(session.call, tool, args)["visible_outputs"]


def late_observation_noninterference(source, cases):
    case = _case(cases, 2)
    raw = source.original(case["scenario_id"])
    at = raw["as_of_utc"]
    vessel = raw["ais_tracks"]["vessels"][0]
    overlay = ReplaySource(source, "clock")
    case = {**case, "snapshot_version": overlay.version}
    original = overlay.load(case["scenario_id"], overlay.version)
    amended = overlay.load(case["scenario_id"], overlay.version)
    tracks = amended["ais_tracks"]["vessels"][0]["records"]
    tracks.append({**tracks[0], "observed_at_utc": shift(at, seconds=-1),
                   "available_at_utc": shift(at, seconds=1), "sog_kn": 24})
    latest = amended["hydromet_timeseries"][-1]
    amended["hydromet_timeseries"].append({**latest, "observed_at_utc": shift(at, seconds=-1),
                                           "available_at_utc": shift(at, seconds=1),
                                           "water_level_datum_m": 50})
    reference = _open(MappingSource(original), case, "noninterference")
    session = _open(MappingSource(amended), case, "noninterference")
    vid = vessel["vessel_id"]
    at_cutoff = {"vessel_id": vid, "window": window(vessel["records"][0]["observed_at_utc"], at)}
    measured = {"reach_id": raw["reach_id"], "window": window(latest["observed_at_utc"], at)}
    for tool, arguments in (("#2", at_cutoff), ("#8", measured),
                            ("#9", {"reach_id": raw["reach_id"], "vessel_id": vid, "ts_utc": at})):
        baseline = observe(reference.call, tool, arguments)
        augmented = observe(session.call, tool, arguments)
        assert canonical(baseline) == canonical(augmented)
        if tool == "#2":
            assert not augmented["visible_outputs"]["truncated_by_as_of"]
        if tool == "#9":
            assert augmented["visible_outputs"]["data_quality_status"] == "stale"
            assert augmented["visible_outputs"]["air_clearance_margin_m"] is None
    assert session.audit()["cutoff_excluded_count"] - reference.audit()["cutoff_excluded_count"] == 2
    period = window(vessel["records"][0]["observed_at_utc"], shift(at, minutes=2))
    args = {"vessel_id": vessel["vessel_id"], "window": period}
    stats = _query(session, "#2", args)
    kinetics = _query(session, "#4", {**args, "sample_step_s": 60})
    samples = [row for row in kinetics["samples"] if row["sample_ts_utc"] > at]
    assert stats["record_count"] == 3 and stats["sog_stats"]["max"] == 6.8
    assert stats["truncated_by_as_of"] and kinetics["truncated_by_as_of"]
    assert samples and all(sample["sog_kn"] == 6.8 for sample in samples)
    return {"region": raw["region"], "scenario_id": raw["scenario_id"],
            "overlay": "clock", "visible_track_rows": stats["record_count"],
            "excluded_counterfactual_sog_kn": 23, "truncated_by_as_of": True,
            "hidden_rows_added": 2, "bit_identical_responses": ["#2", "#8", "#9"]}


def archived_measurement_boundary(source, cases):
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


def unpublished_information(source, cases):
    case = _case(cases, 3)
    raw = source.original(case["scenario_id"])
    run = next(h for h in raw["hydromet_timeseries"] if h["data_kind"] == "issued_forecast")
    target, clock = run["target_utc"], run["available_at_utc"]
    args = {"reach_id": raw["reach_id"], "window": window(target, shift(target, seconds=1)),
            "include_kinds": ["issued_forecast"], "run_id": run["run_id"]}
    assert run["init_time_utc"] < run["issued_at_utc"] < clock < target
    early = _open(source, case, "issued-unavailable", run["issued_at_utc"])
    assert not _query(early, "#8", {k: v for k, v in args.items() if k != "run_id"})["records"]
    before = early.call("#8", args)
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
    js = _case(cases, 7)
    js = {**js, "snapshot_version": _case(cases, 4)["snapshot_version"]}
    scene = source.load(js["scenario_id"], js["snapshot_version"])
    at = scene["as_of_utc"]
    late = shift(at, seconds=1)
    pending = "SIM_UNPUBLISHED"
    prior = scene["navigation_notices"][0]
    scene["navigation_notices"].append({**prior, "notice_id": pending, "version_id": pending + "_V1",
                                         "source_published_at_utc": late, "available_at_utc": late})
    session = _open(MappingSource(scene), js, "unpublished-notice")
    result = observe(session.call, "#11", {"reach_ids": [scene["reach_id"]],
                                            "target_window": window(at, shift(at, minutes=1))})
    assert [n["notice_id"] for n in result["visible_outputs"]["active_notices"]] == [prior["notice_id"]]
    assert result["visible_outputs"]["active_notice_count"] == 1
    payload = diagnosis("OMITTED_ACTIVE_NOTICES", "human_review", "high",
                        {"tool_call_id": result["tool_call_id"], "json_pointer": "/active_notices/0/notice_id",
                         "claim_role": "supporting", "observed_value": pending})
    author = {"unavailable_evidence_ids": [pending], "compatible_judgments": []}
    verdict = verify_l2(payload, author, session.audit()["trace"], at)
    assert not verdict.passed and verdict.error_layer == "E2" and verdict.codes == ("UNAVAILABLE_FUTURE_EVIDENCE",)
    return {"region": raw["region"], "scenario_id": raw["scenario_id"], "issued_but_hidden": before["error_code"],
            **after["forecast_run_meta"], "future_clearance_air_feasible": True,
            "hidden_notice_excluded": pending, "hidden_notice_claim": verdict.codes}


def published_not_effective(source, cases):
    js = _case(cases, 4)
    scene = source.original(js["scenario_id"])
    notice = scene["navigation_notices"][0]
    publication, start = notice["available_at_utc"], notice["valid_from_utc"]
    session = _open(source, js, "published-future-notice", publication)
    args = {"reach_ids": [scene["reach_id"]]}
    before = _query(session, "#11", {**args, "target_window": window(publication, start)})
    assert before["active_notices"] == [] and before["active_notice_count"] == 0
    assert before["active_set_digest"] == digest([]) and not before["truncated_by_pagination"]
    later = _query(session, "#11", {**args, "target_window": window(publication, shift(start, seconds=1))})
    assert [(n["notice_id"], n["status"]) for n in later["active_notices"]] == [("N_JS_1667", "active")]
    tg = _case(cases, 10)
    publication = "2025-03-20T15:59:59Z"
    effective = "2025-05-12T04:00:00Z"
    laws = _open(source, tg, "published-future-law", publication)
    args = {"corridor_id": tg["public_task_card"]["corridor_id"]}
    queries = [{"target_utc": publication}, {"target_window": window(publication, effective)},
               {"target_utc": effective}]
    visible = [[n["clause_id"] for n in _query(laws, "#12", args | query)["rules"] if n["precedence_rank"] == 2]
               for query in queries]
    assert visible == [[], [], ["CN07"]]
    return {"notices_before": before["active_notice_count"], "notices_overlapping": later["active_notice_count"],
            "local_rule_matches": visible, "archived_measurements": archived_measurement_boundary(source, cases)}


def notice_version_chain(source, cases):
    case = _case(cases, 4)
    raw = source.original(case["scenario_id"])
    at = raw["as_of_utc"]
    overlay = ReplaySource(source, "retraction")
    case = {**case, "snapshot_version": overlay.version}
    scene = overlay.load(case["scenario_id"], overlay.version)
    notice = scene["navigation_notices"][0]
    supersede_at, cancel_at = shift(at, seconds=1), shift(at, seconds=2)
    extra = {"SIM_OLD": notice["available_at_utc"], "SIM_CANCEL": notice["available_at_utc"],
             "SIM_NEW": supersede_at}
    for name, clock in extra.items():
        scene["navigation_notices"].append({**notice, "notice_id": name, "version_id": name + "_V1",
                                             "available_at_utc": clock})
    for seq, (op, target, clock, replacement) in enumerate(
            (("supersede", "SIM_OLD", supersede_at, "SIM_NEW_V1"),
             ("cancel", "SIM_CANCEL", cancel_at, None)), 2):
        scene["notice_events"].append({"event_id": f"SIM_EVT_{seq}", "event_seq": seq, "op": op,
            "target_version_id": target + "_V1", "superseding_version_id": replacement,
            "observed_at_utc": clock, "available_at_utc": clock, "clock_source": "synthetic_delay"})
    source = MappingSource(scene)
    observed = []
    for cutoff, active, old in ((shift(at, seconds=-1), ["N_JS_1667", "SIM_CANCEL", "SIM_OLD"], []),
                                (at, ["SIM_CANCEL", "SIM_OLD"], []),
                                (supersede_at, ["SIM_CANCEL", "SIM_NEW"], ["SIM_OLD"]),
                                (cancel_at, ["SIM_NEW"], ["SIM_OLD"])):
        session = _open(source, case, "notice-chain", cutoff)
        args = {"reach_ids": [raw["reach_id"]], "ts_utc": cutoff}
        result = _query(session, "#11", args)
        extended = _query(session, "#11", {**args, "include_superseded": True})
        assert [r["notice_id"] for r in result["active_notices"]] == active
        assert [r["notice_id"] for r in extended["superseded_notices"]] == old
        assert "superseded_notices" not in result
        observed.append({"as_of_utc": cutoff, "active": active, "superseded": old})
    return {"scenario_id": raw["scenario_id"], "overlay": "retraction", "checks": observed}


def three_gorges_boundaries(source, cases):
    case = _case(cases, 8)
    at = _case(cases, 10)["public_task_card"]["as_of_utc"]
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


def equal_clock_boundaries(source, cases):
    case = _case(cases, 4)
    scene = source.load(case["scenario_id"], case["snapshot_version"])
    at = scene["as_of_utc"]
    ship = scene["ais_tracks"]["vessels"][0]
    point = ship["records"][-1]
    ship["records"].append({**point, "observed_at_utc": at, "available_at_utc": at, "sog_kn": 9})
    profile = ship["static_versions"][0]
    later = shift(at, seconds=-5)
    ship["static_versions"].extend([
        {**profile, "version_id": "SIM_RECENT_OBS", "observed_at_utc": shift(at, seconds=-15),
         "available_at_utc": shift(at, seconds=-10)},
        {**profile, "version_id": "SIM_RECENT_AVAIL", "observed_at_utc": shift(at, seconds=-20),
         "available_at_utc": later},
        {**profile, "version_id": "SIM_SEQ_LO", "observed_at_utc": later, "available_at_utc": at},
        {**profile, "version_id": "SIM_SEQ_HI", "version_seq": 2, "observed_at_utc": later,
         "available_at_utc": at},
    ])
    old = scene["navigation_notices"][0]
    old["valid_to_utc"] = at
    scene["navigation_notices"].append({**old, "notice_id": "SIM_NEXT", "version_id": "SIM_NEXT_V1",
                                         "valid_from_utc": at, "valid_to_utc": shift(at, minutes=2)})
    replay = MappingSource(scene)
    who = {"vessel_id": ship["vessel_id"]}
    before = _open(replay, case, "before-tie", later)
    session = _open(replay, case, "tie")
    assert _query(before, "#1", who)["version_id"] == "SIM_RECENT_AVAIL"
    assert _query(session, "#1", who)["version_id"] == "SIM_SEQ_HI"
    assert _query(session, "#2", {**who, "window": window(later, at)})["sog_stats"]["last"] == 9
    args = {"reach_ids": [scene["reach_id"]]}
    point_ids = [n["notice_id"] for n in _query(session, "#11", {**args, "ts_utc": at})["active_notices"]]
    window_ids = [n["notice_id"] for n in _query(session, "#11", {**args, "target_window":
                  window(later, at)})["active_notices"]]
    assert point_ids == ["SIM_NEXT"] and window_ids == ["N_JS_1667"]
    return {"ais_at_cutoff_included": True, "notice_point": point_ids, "notice_previous_window": window_ids,
            "version_order": ["SIM_RECENT_AVAIL", "SIM_SEQ_HI"], "rules": three_gorges_boundaries(source, cases)}


def late_revision_and_reanalysis(source, cases):
    case = _case(cases, 3)
    scene = source.load(case["scenario_id"], case["snapshot_version"])
    at, reach = scene["as_of_utc"], scene["reach_id"]
    scene["waterway_topology"][0]["reaches"][0]["dynamic_squat_allowance_m"] = 0.3
    ship = scene["ais_tracks"]["vessels"][0]
    initial = ship["static_versions"][0]
    later = shift(at, seconds=1)
    ship["static_versions"].append({**initial, "version_id": "SIM_DELAYED_REVISION", "version_seq": 2,
                                     "observed_at_utc": shift(at, seconds=-30), "available_at_utc": later,
                                     "draught_m": 3.1})
    hydro = scene["hydromet_timeseries"][0]
    for clock in (shift(at, seconds=-1), later):
        scene["hydromet_timeseries"].append({**hydro, "data_kind": "post_hoc_reanalysis",
                                             "observed_at_utc": shift(at, seconds=-2), "available_at_utc": clock,
                                             "water_level_datum_m": 105})
    replay = MappingSource(scene)
    who = {"vessel_id": ship["vessel_id"]}
    for cutoff, profile, ukc in ((at, initial["version_id"], 1.75), (later, "SIM_DELAYED_REVISION", 1.55)):
        session = _open(replay, case, "revision", cutoff)
        assert _query(session, "#1", who)["version_id"] == profile
        margin = _query(session, "#9", {**who, "reach_id": reach, "ts_utc": cutoff})
        assert margin["vessel_profile_version_id"] == profile and isclose(margin["ukc_m"], ukc)
        args = {"reach_id": reach, "window": window(hydro["observed_at_utc"], cutoff)}
        rows = _query(session, "#8", args)["records"]
        assert len(rows) == 1 and rows[0]["data_kind"] == "measured"
        forbidden = session.call("#8", {**args, "include_kinds": ["post_hoc_reanalysis"]})
        assert forbidden["error_code"] == "FORBIDDEN_DATA_KIND_IN_REPLAY"
    return {"scenario_id": scene["scenario_id"], "ukc_m": [1.75, 1.55], "visible_reanalysis_excluded": True,
            "explicit_reanalysis_query": forbidden["error_code"]}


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


TIME_CHECKS = (late_observation_noninterference, unpublished_information, published_not_effective,
               notice_version_chain, equal_clock_boundaries, late_revision_and_reanalysis)


def split_audit(source, cases):
    """Hold out the complete Ohio cohort and check a deliberate split within it."""
    inputs = []
    for scenario_id in source.ids:
        scene = source.original(scenario_id)
        split = "hidden_test" if scene["corridor_id"] == "CORR_OHIO" else "dev"
        tasks = [{"task_id": case["public_task_card"]["task_id"], "split": split}
                 for case in cases if case["scenario_id"] == scenario_id]
        topology = scene["waterway_topology"]
        topology_ids = sorted({topology["topology_version"],
                               *(r["reach_id"] for r in topology["reaches"]),
                               *(r["bridge_id"] for r in topology["bridges"]),
                               *(r["lock_id"] for r in topology["locks"]),
                               *(r["anchorage_id"] for r in topology["anchorages"])})
        inputs.append({"scenario_id": scenario_id, "utc_window": scene["window"],
                       "topology_ids": topology_ids, "traffic_family_parameters": scene["traffic_family_parameters"],
                       "tasks": tasks, "split": split})
    check = check_splits(inputs)
    moved = next(row for row in inputs if row["split"] == "hidden_test")
    forced = [row if row is not moved else {**row, "split": "dev",
              "tasks": [{**task, "split": "dev"} for task in row["tasks"]]} for row in inputs]
    forced_check = check_splits(forced)
    components = []
    for ids in check.components:
        members = [row for row in inputs if row["scenario_id"] in ids]
        components.append({"scenario_ids": ids, "splits": sorted({row["split"] for row in members}),
                           "task_ids": [task["task_id"] for row in members for task in row["tasks"]]})
    largest = max(map(len, check.components))
    max_tasks = max(len(group["task_ids"]) for group in components)
    return {**asdict(check), "inputs": inputs, "component_details": components, "max_component": largest,
            "scenario_count": len(inputs), "max_component_ratio": largest / len(inputs),
            "task_ratio": max_tasks / len(cases), "task_count": len(cases),
            "within_limit": largest * 5 <= len(inputs) * 3, "passed": not check.errors,
            "edge_counts": dict(Counter(reason for _, _, reasons in check.edges for reason in reasons)),
            "forced_dev_eval_errors": forced_check.errors, "forced_move_to_dev": moved["scenario_id"],
            "assignment": dict(Counter(task["split"] for row in inputs for task in row["tasks"]))}
