"""Independent review regressions for the Phase 2a core."""

from copy import deepcopy
from io import StringIO
import json
import unittest

from benchmark.contracts import ContractError, minutes, utc
from benchmark.queries import WorkMeter
from benchmark.runner import RuleBaselineRunner, evaluate_case, evidence
from benchmark.sandbox import PublicQueries, serve_stdio
from benchmark.simulation import QueueSimulation
from benchmark.splits import check_splits
from benchmark.verifier import claim_counts, verify_l1, verify_l2, verify_l3
from fixtures import (CORRIDOR, REACH, VESSEL, action, card, forecast, golden, hydro,
                      navigation_context, notice, point, regulation, scene, ts, win, witness)
from test_tools import queue, raw_session
from test_verifiers import assertion, group, judgment, l2, l3, snapshot


class SandboxReview(unittest.TestCase):
    def test_a1_version_status_pointer_through_mcp_l1_and_l2(self):
        data = scene()
        data["lock_queue_snapshots"] = [queue()]
        calls = [
            ("query_vessel_profile", {"vessel_id": VESSEL}, {"entity": VESSEL}),
            ("get_reach_topology", {"reach_ids": [REACH]}, {"reach_id": REACH}),
            ("check_lock_queue_state", {"lock_id": "LOCK_01", "ts_utc": ts(8)},
             {"lock_id": "LOCK_01", "ts_utc": ts(8)}),
        ]
        sess = raw_session(data, card("L2"))
        stdin = StringIO("\n".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": "tools/call",
                                              "params": {"name": tool, "arguments": args}})
                                   for i, (tool, args, _) in enumerate(calls)))
        output = StringIO()
        serve_stdio(sess, stdin, output)
        trace = sess.audit()["trace"]
        for line, saved, (tool, _, scope) in zip(output.getvalue().splitlines(), trace, calls, strict=True):
            with self.subTest(tool=tool):
                result = json.loads(line)["result"]
                envelope = json.loads(result["content"][0]["text"])
                self.assertEqual(envelope["status"], "ok")
                self.assertEqual(result["structuredContent"], saved["visible_outputs"])
                self.assertEqual(envelope["visible_outputs"], saved["visible_outputs"])
                self.assertNotIn("version_status", envelope)
                self.assertNotIn("visible_outputs", envelope["visible_outputs"])
                self.assertEqual(envelope["visible_outputs"]["status"], "active")
                field = {"name": "version_state", "value": "active", "acceptable_evidence": [
                    {"pointer": "/status", "tool": tool, **scope}]}
                payload = {"answers": {"version_state": {"value": "active", "evidence": [evidence(envelope, "/status")]}}}
                self.assertTrue(verify_l1(payload, {"answer_fields": [field]}, trace, ["version_state"]).passed)
                spec = assertion(tool, "/status", "active", **scope)
                reason = "benign_regulatory_compliant"
                author = {"compatible_judgments": [judgment(reason, "clear_benign", [group([spec])])]}
                payload = l2(reason, "clear_benign", [evidence(envelope, "/status", "supporting")])
                self.assertTrue(verify_l2(payload, author, trace).passed)

    def test_a2_l3_baseline_uses_public_route_and_metered_observations(self):
        data, author = golden()
        task = {**card("L3", as_of=ts(6)), "navigation_context": navigation_context()}
        sess = raw_session(data, task)
        runner = RuleBaselineRunner(sess.card, lambda name, args: sess.call(name, args), {})
        response = runner.submit()
        audit = sess.audit()
        self.assertEqual(response["status"], "ok")
        trace = audit["trace"]
        self.assertEqual([row["tool_name"] for row in trace], [
            "get_reach_topology", "query_vessel_profile", "query_vessel_profile",
            "lookup_navigation_rules", "compute_under_keel_and_air_clearance", "submit_operational_decision"])
        self.assertEqual(trace[4]["sanitized_args"]["ts_utc"], ts(7, 20))
        self.assertEqual(trace[4]["visible_outputs"]["air_clearance_feasible"], False)
        self.assertEqual([row["budget_remaining"]["tool_call_budget"] for row in trace], list(range(19, 13, -1)))
        work_remaining = [row["budget_remaining"]["record_scan_budget"] for row in trace]
        self.assertEqual(work_remaining, [7994, 7993, 7992, 7992, 7985, 7985])
        self.assertTrue(verify_l3(audit["submission"], author, trace, snapshot(data, ts(6))).passed)
        no_context = raw_session(data, card("L3", as_of=ts(6)))
        self.assertIsNone(RuleBaselineRunner(no_context.card, no_context.call, {}).submit())
        self.assertEqual(no_context.audit()["trace"], [])
        data["waterway_topology"][0]["locks"][0]["cycle_duration_min"] = 20
        alternate = raw_session(data, task)
        RuleBaselineRunner(alternate.card, alternate.call, {}).submit()
        lock_actions = [a for a in alternate.audit()["submission"]["actions"] if a["action_type"] == "TRANSIT_LOCK"]
        self.assertEqual([minutes(utc(row["end_utc"]) - utc(row["start_utc"])) for row in lock_actions], [20, 20])

    def test_a3_authorized_single_multi_and_corridor_notices(self):
        data = scene()
        row = notice("NTC_AUTH", ts(5), ts(6), ts(12), max_speed_kn=8)
        row["spatial_scope"]["reach_ids"].append("RCH_02")
        data["navigation_notices"] = [row]
        reason = "EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT"
        pointer = "/active_notices/0/parameters/max_speed_kn"
        for scope in ({"reach_ids": [REACH]}, {"reach_ids": [REACH, "RCH_02"]}, {"corridor_id": CORRIDOR}):
            for authorized in (False, True):
                with self.subTest(scope=scope, authorized=authorized):
                    source = deepcopy(data)
                    if not authorized:
                        # Authorization on the other reach must not satisfy the required reach.
                        for grant in source["authority_grants"]:
                            grant["reach_id"] = "RCH_02"
                    sess = raw_session(source, card("L2"))
                    result = sess.call("#11", scope)
                    payload = l2(reason, "escalate_alert", [evidence(result, pointer, "supporting")])
                    spec = assertion("#11", pointer, 8, reach_id=REACH)
                    author = {"compatible_judgments": [judgment(reason, "escalate_alert", [group([spec])])]}
                    shot = snapshot(source, ts(8))
                    outcome = verify_l2(payload, author, sess.audit()["trace"], ts(8), shot.authority_scope_valid)
                    self.assertEqual(outcome.passed, authorized)
                    self.assertEqual(outcome.error_layer, None if authorized else "E2")

    def test_a4_polluted_submission_never_enters_audit_and_safe_replay_wins(self):
        values = [
            str(987_654_321), 987_654_321, "ghp" + "_synthetic_value", "BEGIN " + "PRIVATE KEY",
            "C:" + chr(92) + "private" + chr(92) + "value", "[" + "内部管制" + "原文]",
            "gold_" + "summary",
        ]
        for value in values:
            with self.subTest(kind=type(value).__name__, size=len(str(value))):
                sess = raw_session(scene(), card(fields=["state"]))
                before = sess.call("#1", {"vessel_id": VESSEL})
                payload = {"answers": {"state": {"value": value, "evidence": [evidence(before, "/vessel_class")]}}}
                rejected = sess.call("#14", {"level": "L1", "payload": payload, "idempotency_key": "clean-key"})
                self.assertEqual(rejected["error_code"], "PUBLIC_DATA_REJECTED")
                self.assertIsNone(sess.audit()["submission"])
                self.assertEqual(sess.audit()["trace"][-1]["sanitized_args"], {})
        sess = raw_session(scene())
        payload = {"level": "L1", "payload": {"answers": {}}, "idempotency_key": "sk" + "-synthetic"}
        self.assertEqual(sess.call("#14", payload)["error_code"], "PUBLIC_DATA_REJECTED")
        for _ in range(9):
            sess.call("#1", {"vessel_id": VESSEL})
        payload["idempotency_key"] = "approved-key"
        accepted = sess.call("#14", payload)
        self.assertEqual(accepted["budget_remaining"]["tool_call_budget"], 0)
        replay = sess.call("#14", payload)
        self.assertTrue(replay["visible_outputs"]["idempotent_replay"])
        self.assertEqual(replay["budget_remaining"], accepted["budget_remaining"])
        self.assertEqual(sess.call("#14", {**payload, "idempotency_key": "gold_" + "key"})["error_code"],
                         "SUBMISSION_CONFLICT")

    def test_b1_failed_business_calls_spend_budget_and_scans(self):
        sess = raw_session(scene())
        outside = {"center_reach_id": REACH, "center_km": 110, "radius_km": 1, "ts_utc": ts(8)}
        failed = sess.call("#7", outside)
        self.assertEqual(failed["error_code"], "INVALID_ARGUMENT")
        self.assertEqual(failed["budget_remaining"]["record_scan_budget"], 1998)
        self.assertEqual(failed["budget_remaining"]["tool_call_budget"], 9)
        for remaining in range(8, -1, -1):
            failed = sess.call("#1", {"vessel_id": "VES_UNKNOWN"})
            self.assertEqual(failed["error_code"], "VESSEL_NOT_IN_SCENARIO")
            self.assertEqual(failed["budget_remaining"]["tool_call_budget"], remaining)
        last = sess.call("#7", outside)
        self.assertEqual(last["error_code"], "TOOL_CALL_BUDGET_EXHAUSTED")
        self.assertEqual(last["budget_remaining"], failed["budget_remaining"])


class ReplayReview(unittest.TestCase):
    def test_a5_bidirectional_reach_versus_explicit_alternation(self):
        data, author = golden(flood=False)
        for i, route in enumerate(data["motion_routes"]):
            route["direction"] = ("upstream", "downstream")[i]
            route["initial_speed_kn"] = 6
            route["legs"] = [{"kind": "reach", "reach_id": REACH, "from_km": (102, 101)[i],
                              "to_km": (101, 102)[i]}]
            author["fleet"][route["vessel_id"]].update(goal_type="transit_to_node", target_facility_id=REACH)
        plan = [action("VES_01", "SPEED_ADJUST", REACH, ts(6), ts(6, 5, 24)) | {"speed_kn": 6}]
        good = verify_l3(l3(plan), author, [], snapshot(data, ts(6)))
        self.assertEqual(good.hard_gate, 1, good)
        for mode in ("alternating_direction", "one_way", "notice"):
            with self.subTest(mode=mode):
                changed = deepcopy(data)
                if mode == "notice":
                    changed["navigation_notices"].append(
                        notice("NTC_ONE", ts(5), ts(6), ts(8), "one_way", direction="downstream"))
                else:
                    changed["waterway_topology"][0]["reaches"][0][mode] = True
                bad = verify_l3(l3(plan), author, [], snapshot(changed, ts(6)))
                self.assertIn("REACH_DIRECTION_CONFLICT", bad.codes)

    def test_a5_safe_hold_stops_before_zero_duration_bridge_at_horizon(self):
        data, author = golden(closure=True)
        data["navigation_notices"][0]["valid_to_utc"] = ts(9)
        data["motion_routes"][1]["legs"] = [
            {"kind": "bridge", "facility_id": "BRG_D", "reach_id": REACH, "from_km": 103, "to_km": 103,
             "holding_anchorage_id": "ANC_UP"}]
        plan = [action("VES_01", "WAIT_AT_ANCHORAGE", "ANC_UP", ts(6), ts(8)),
                action("VES_02", "WAIT_AT_ANCHORAGE", "ANC_UP", ts(6, 5), ts(8))]
        outcome = verify_l3(l3(plan, "safe_hold_only"), author, [], snapshot(data, ts(6)))
        self.assertEqual((outcome.hard_gate, outcome.utility_score, outcome.delay), (1, 1, 0))

    def test_b2_mixed_window_keeps_measured_and_future_forecast(self):
        data = scene()
        data["hydromet_timeseries"] = [
            hydro(ts(7, 59)), forecast("RUN_FUT", ts(5), ts(6), ts(7), span=win(ts(8), ts(9)))]
        sess = raw_session(data)
        rows = sess.call("#8", {"reach_id": REACH, "window": win(ts(7, 30), ts(9))})["visible_outputs"]
        self.assertEqual([row["data_kind"] for row in rows["records"]], ["measured", "issued_forecast"])
        self.assertEqual(rows["forecast_run_meta"]["run_id"], "RUN_FUT")

    def test_b2_forecast_coverage_is_independent_per_route_reach(self):
        data, _ = golden()
        second = "RCH_02"
        downstream = data["motion_routes"][1]["legs"][2]
        downstream["reach_id"] = second
        reach = deepcopy(data["waterway_topology"][0]["reaches"][0])
        reach["reach_id"] = second
        data["waterway_topology"][0]["reaches"].append(reach)
        newer = [forecast("RUN_STITCH", ts(4), ts(5, 45), ts(5, 59), span=win(ts(6), ts(7))),
                 {**forecast("RUN_STITCH", ts(4), ts(5, 45), ts(5, 59), span=win(ts(7), ts(8))), "reach_id": second}]
        original = data["hydromet_timeseries"]
        data["hydromet_timeseries"] = newer
        sim = QueueSimulation(PublicQueries(snapshot(data, ts(6)), WorkMeter(8000)), 120)
        self.assertIsNone(sim.run_id)
        pinned = QueueSimulation(PublicQueries(snapshot(data, ts(6)), WorkMeter(8000)), 120, "RUN_STITCH")
        self.assertEqual(pinned.forecast, [])
        data["hydromet_timeseries"].extend(original + [{**row, "reach_id": second} for row in original])
        covered = QueueSimulation(PublicQueries(snapshot(data, ts(6)), WorkMeter(8000)), 120)
        self.assertEqual(covered.run_id, "RUN_HYD_0600")
        self.assertEqual({row["reach_id"] for row in covered.forecast}, {REACH, second})

    def test_b3_explicit_forecast_at_cutoff_and_future_downstream_bridge(self):
        data = scene()
        vessel = data["ais_tracks"]["vessels"][0]
        vessel["records"] = [point(ts(8))]
        reach2 = {**data["waterway_topology"][0]["reaches"][0], "reach_id": "RCH_02"}
        data["waterway_topology"][0]["reaches"].append(reach2)
        data["waterway_topology"][0]["bridges"][0]["reach_id"] = "RCH_02"
        rows = data["hydromet_timeseries"]
        rows.extend([
            {**forecast("RUN_VISIBLE", ts(5), ts(6), ts(7), span=win(ts(8), ts(10))), "reach_id": "RCH_02"},
            {**forecast("RUN_HIDDEN", ts(6), ts(7), ts(8, 1), target=ts(8)), "reach_id": "RCH_02"}])
        sess = raw_session(data)
        args = {"vessel_id": VESSEL, "reach_id": "RCH_02", "bridge_id": "BRG_D", "ts_utc": ts(8)}
        fail = sess.call("#9", {**args, "forecast_run_id": "RUN_HIDDEN"})
        self.assertEqual(fail["error_code"], "RUN_NOT_VISIBLE_AT_AS_OF")
        current = sess.call("#9", {**args, "forecast_run_id": "RUN_VISIBLE"})["visible_outputs"]
        self.assertIn("vessel_position", current["missing_reasons"])
        future = sess.call("#9", {**args, "ts_utc": ts(9), "forecast_run_id": "RUN_VISIBLE"})["visible_outputs"]
        self.assertEqual(future["data_quality_status"], "good")
        self.assertEqual(future["forecast_run_id"], "RUN_VISIBLE")
        self.assertTrue(future["air_clearance_feasible"])
        vessel["records"] = [point(ts(7, 40))]
        stale = raw_session(data).call("#9", {**args, "ts_utc": ts(9), "forecast_run_id": "RUN_VISIBLE"})["visible_outputs"]
        self.assertEqual(stale["data_quality_status"], "stale")

    def test_b4_partial_topology_overlap_connects_and_flags_leak(self):
        fields = [
            {"scenario_id": "A", "topology_ids": ["RCH_01", "RCH_02"], "utc_window": win(ts(5), ts(6)), "split": "train"},
            {"scenario_id": "B", "topology_ids": ["RCH_02", "RCH_03"], "utc_window": win(ts(6), ts(7)), "split": "dev"},
            {"scenario_id": "C", "topology_ids": ["RCH_03", "RCH_04"], "utc_window": win(ts(7), ts(8)), "split": "dev"},
        ]
        result = check_splits(fields)
        self.assertEqual(result.components, (("A", "B", "C"),))
        self.assertEqual(result.edges, (("A", "B", ("shared_topology",)), ("B", "C", ("shared_topology",))))
        self.assertEqual(set(result.errors), {"SPLIT_DEGENERACY_FAILURE", "SPLIT_LEAKAGE"})

    def test_b5_rounded_movement_and_branch_actions_chain_on_submitted_clock(self):
        for kind, extras in (("SPEED_ADJUST", {"speed_kn": 6}), ("REROUTE_BRANCH", {"target_branch_id": "BRANCH_A"})):
            with self.subTest(kind=kind):
                data, author = golden(flood=False)
                data["ais_tracks"]["vessels"].pop()
                data["motion_routes"].pop()
                del author["fleet"]["VES_02"]
                first = {"kind": "reach", "reach_id": REACH, "from_km": 100.8, "to_km": 100.9851}
                second = {"kind": "lock", "reach_id": REACH, "facility_id": "LOCK_01", "from_km": 101, "to_km": 101}
                route = data["motion_routes"][0]
                route.update(initial_speed_kn=6, legs=[first, second], branches={"BRANCH_A": [first, second]})
                plan = [action("VES_01", kind, REACH, ts(6), ts(6, 1)) | extras,
                        action("VES_01", "TRANSIT_LOCK", "LOCK_01", ts(6, 1), ts(6, 31))]
                shot = snapshot(data, ts(6))
                verdict = verify_l3(l3(plan), author, [], shot)
                self.assertEqual(verdict.hard_gate, 1, verdict)
                plan[0]["end_utc"] = ts(6, 1, 2)
                self.assertIn("ACTION_TIME_OR_ROUTE_VIOLATION", verify_l3(l3(plan), author, [], shot).codes)

    def test_b6_local_speed_limit_is_detected_by_l2_baseline(self):
        data = scene()
        data["ais_tracks"]["vessels"][0]["records"] = [point(ts(8), sog=16, km=102, nav="underway_using_engine")]
        data["regulation_clauses"] = [
            regulation("LOCAL_SPEED", ts(5), ts(6), universal_obligations={"max_speed_kn": 15})]
        sess = raw_session(data, card("L2"))
        RuleBaselineRunner(sess.card, sess.call, {"vessel_id": VESSEL, "rules": {"corridor_id": CORRIDOR}}).submit()
        audit = sess.audit()
        payload = audit["submission"]
        self.assertEqual(payload["reason_code"], "speed_limit_violation")
        spec = assertion("#12", "/rules/0/universal_obligations/max_speed_kn", 15, corridor_id=CORRIDOR)
        self.assertEqual(audit["trace"][1]["visible_outputs"]["rules"][0]["precedence_rank"], 2)
        author = {"compatible_judgments": [judgment("speed_limit_violation", "escalate_alert", [group([spec])])]}
        self.assertTrue(verify_l2(payload, author, audit["trace"]).passed)

    def test_c1_wide_exemptions_survive_specific_zone_filter(self):
        data = scene()
        data["regulation_clauses"] = [
            regulation("REG_ALL", ts(5), ts(6), zone_types=["all_jiangsu_fairway"],
                       exempt_conditions=["official_duty_vessel"]),
            regulation("REG_EMPTY", ts(5), ts(6), zone_types=[]),
            regulation("REG_TRAFFIC", ts(5), ts(6), zone_types=["traffic_lane"]),
            regulation("REG_OUTER", ts(5), ts(6), zone_types=["traffic_lane_adjacent_outer"]),
        ]
        result = raw_session(data).call("#12", {"corridor_id": CORRIDOR, "zone_type": "traffic_lane"})
        rows = result["visible_outputs"]["rules"]
        self.assertEqual([row["clause_id"] for row in rows], ["REG_ALL", "REG_EMPTY", "REG_TRAFFIC"])
        self.assertEqual(rows[0]["inherited_exceptions"], ["official_duty_vessel"])

    def test_c2_station_zero_conversion_matches_clearance_and_replay(self):
        data, author = golden()
        for row in data["hydromet_timeseries"]:
            level = row.pop("water_level_datum_m")
            row.update(gauge_reading_m=level - 1, gauge_zero_to_datum_m=1)
        task = card("L3", as_of=ts(6))
        result = raw_session(data, task).call("#9", {"vessel_id": "VES_02", "reach_id": REACH,
                                                     "bridge_id": "BRG_D", "ts_utc": ts(6, 45)})
        self.assertAlmostEqual(result["visible_outputs"]["air_clearance_margin_m"], 1.2)
        outcome = verify_l3(l3(witness()), author, [], snapshot(data, ts(6)))
        self.assertEqual((outcome.hard_gate, outcome.utility_score, outcome.delay), (1, 1, 45))

    def test_c3_nearby_unmapped_position_uses_geometry(self):
        data = scene()
        position = point(ts(8), km=101)
        position.update(mapped_reach_id=None, river_km=None)
        data["ais_tracks"]["vessels"][0]["records"] = [position]
        sess = raw_session(data)
        mapped = sess.call("#6", {"vessel_id": VESSEL, "interp_mode": "nearest_visible"})["visible_outputs"]
        nearby = sess.call("#7", {"center_reach_id": REACH, "center_km": 101, "radius_km": 1,
                                  "ts_utc": ts(8)})["visible_outputs"]
        self.assertEqual(mapped["matched_reach_id"], REACH)
        self.assertEqual(nearby["nearby_vessels"][0]["vessel_id"], VESSEL)
        self.assertAlmostEqual(101 + nearby["nearby_vessels"][0]["longitudinal_sep_km"], mapped["river_km"])
        zone = next(row for row in nearby["nearby_zones"] if row["zone_id"] == "LOCK_01")
        self.assertEqual(zone["contained_vessel_ids"], [VESSEL])

    def test_c4_fractional_utc_normalization_and_cutoff(self):
        for digits in range(1, 7):
            with self.subTest(digits=digits):
                prefix = "123456"[:digits]
                value = utc(ts(8)[:-1] + "." + prefix + "Z")
                self.assertEqual(value.microsecond, int(prefix.ljust(6, "0")))
        with self.assertRaises(ContractError):
            utc(ts(8)[:-1] + ".1234567Z")
        data = scene()
        data["ais_tracks"]["vessels"][0]["records"] = [
            point(ts(8)[:-1] + ".1Z", ts(8)[:-1] + ".100000Z"),
            point(ts(8)[:-1] + ".100001Z", ts(8)[:-1] + ".100001Z")]
        result = raw_session(data, card(as_of=ts(8)[:-1] + ".100Z")).call("#2", {"vessel_id": VESSEL})
        self.assertEqual(result["visible_outputs"]["record_count"], 1)

    def test_c5_l1_wrong_answer_is_e3_but_wrong_context_stays_e2(self):
        data = scene()
        data["ais_tracks"]["vessels"].append({"vessel_id": "VES_OTHER", "static_versions": [
            {**data["ais_tracks"]["vessels"][0]["static_versions"][0], "version_id": "V_OTHER"}], "records": []})
        sess = raw_session(data)
        own = sess.call("#1", {"vessel_id": VESSEL})
        other = sess.call("#1", {"vessel_id": "VES_OTHER"})
        author = {"answer_fields": [{"name": "class", "value": "cargo", "acceptable_evidence": [
            {"tool": "#1", "pointer": "/vessel_class", "entity": VESSEL}]}]}
        trace = sess.audit()["trace"]
        payload = {"answers": {"class": {"value": "tanker", "evidence": [evidence(own, "/vessel_class")]}}}
        self.assertEqual(verify_l1(payload, author, trace, ["class"]).error_layer, "E3")
        self.assertEqual(claim_counts("L1", payload, author, trace, ts(8)), (0, 1))
        payload["answers"]["class"]["evidence"] = [evidence(other, "/vessel_class")]
        self.assertEqual(verify_l1(payload, author, trace, ["class"]).error_layer, "E2")
        self.assertEqual(claim_counts("L1", payload, author, trace, ts(8)), (1, 1))

    def test_c5_l3_gap_audit_counts_context_mismatch(self):
        data, _ = golden()
        data["hydromet_timeseries"] = []
        sess = raw_session(data, card("L3", as_of=ts(6)))
        args = {"vessel_id": "VES_02", "reach_id": REACH, "bridge_id": "BRG_D", "ts_utc": ts(6, 40)}
        wrong, right = sess.call("#9", args), sess.call("#9", {**args, "ts_utc": ts(6, 45)})
        role, pointer = "gap_acknowledgment", "/data_quality_status"
        author = {"gap_only": True, "evidence_assertion_groups": [group([
            assertion("#9", pointer, "missing", role, entity="VES_02", ts_utc=ts(6, 45))])]}
        trace, shot = sess.audit()["trace"], snapshot(data, ts(6))
        for result, expected in ((right, 0), (wrong, 1)):
            payload = l3([], "escalate_insufficient_evidence") | {
                "evidence_refs": [{**evidence(result, pointer), "claim_role": role}]}
            self.assertEqual(claim_counts("L3", payload, author, trace, ts(6)), (expected, 1))
            self.assertEqual(verify_l3(payload, author, trace, shot).passed, expected == 0)
        baseline_task = {**card("L3", as_of=ts(6)), "navigation_context": navigation_context()}
        case = {"public_task_card": baseline_task, "snapshot": data}
        result = evaluate_case(case, author)
        self.assertEqual(result["error_layer"], "E2")
        self.assertEqual(result["risk_counts"]["unvalidated_claim"], (1, 1))
