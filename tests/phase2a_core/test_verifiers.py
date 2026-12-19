"""Offline evidence, exact utility, whole-fleet replay and audit regressions."""

from datetime import timedelta
from fractions import Fraction as F
from itertools import product
import unittest

from benchmark.contracts import ContractError, L2ReasonEnum, stamp, utc, validate_payload
from benchmark.queries import WorkMeter
from benchmark.runner import evaluate_case, evaluate_slice, evidence, pass_at_k, risk_metrics
from benchmark.sandbox import PublicQueries
from benchmark.simulation import QueueSimulation, fcfs_plan
from benchmark.snapshot import MappingSource, VisibleSnapshot
from benchmark.splits import check_splits
from benchmark.verifier import (PointerError, resolve_pointer, tolerance_pass, utility,
                                verify_l1, verify_l2, verify_l3)
from fixtures import (CORRIDOR, REACH, VESSEL, action, card, golden, hydro, navigation_context, notice, point,
                      regulation, scene, ts, win, witness)
from test_tools import queue, session


def snapshot(data, as_of):
    return VisibleSnapshot(MappingSource(data), data["scenario_id"], as_of, data["snapshot_version"])


def assertion(tool, pointer, value, role="supporting", **args):
    return {"allowed_tools": [tool], "pointer": pointer, "value": value, "claim_role": role, **args}


def group(*variants):
    return {"variants": [{"assertions": items} for items in variants]}


def judgment(reason, escalation, groups, *, uncertainty="low", quality=("good",), required=(), allowed=(), forbidden=()):
    return {"primary_reason": reason, "escalation_level": escalation, "uncertainty_band": uncertainty,
            "required_secondary_reasons": required, "allowed_secondary_reasons": allowed,
            "forbidden_secondary_reasons": forbidden, "allowed_quality_states": quality,
            "evidence_assertion_groups": groups}


def l2(reason, escalation, refs, uncertainty="low", secondary=()):
    return {"reason_code": reason, "escalation_decision": escalation, "secondary_reason_codes": list(secondary),
            "uncertainty": uncertainty, "evidence_assertions": refs}


def l3(actions, status="passable_schedule_found"):
    return {"schedule_status": status, "actions": actions}


class JsonPointer(unittest.TestCase):
    def test_root_object_array_empty_key_and_escapes(self):
        document = {"": 8, "a/b": {"~key": [False, None]}, "~1": 2, "x": []}
        self.assertIs(resolve_pointer(document, ""), document)
        self.assertIs(resolve_pointer(document, "/a~1b/~0key/0"), False)
        self.assertIsNone(resolve_pointer(document, "/a~1b/~0key/1"))
        self.assertEqual(resolve_pointer(document, "/~01"), 2)
        self.assertEqual(resolve_pointer(document, "/"), 8)
        self.assertEqual(resolve_pointer(document, "/x"), [])

    def test_malformed_missing_empty_and_out_of_range(self):
        for path in ("#/x", "x", "/~", "/~2", "/x/*", "/x/0", "/y/01", "/y/-", "/y/1",
                     "/y/９", "/y/" + "9" * 5000, "/y/0/a", "/missing"):
            with self.subTest(path=path[:40]), self.assertRaises(PointerError):
                resolve_pointer({"x": [], "y": [7]}, path)


class L1Verifier(unittest.TestCase):
    def test_three_sides_and_relative_mirror_tolerance(self):
        self.assertTrue(tolerance_pass(1.85, 1.90, 1.85, 0.05, 0.02))
        self.assertFalse(tolerance_pass(1.89, 1.93, 1.85, 0.05, 0.02))
        self.assertFalse(tolerance_pass(1.81, 1.90, 1.85, 0.05, 0.02))
        self.assertFalse(tolerance_pass(1.901, 1.87, 1.85, 0.05, 0.02))
        self.assertTrue(tolerance_pass(100, 102, 100, 0.05, 0.02))
        self.assertFalse(tolerance_pass(98, 102, 100, 0.05, 0.02))
        for value in (None, False, float("inf"), float("nan")):
            self.assertFalse(tolerance_pass(value, 0, 0, 0.05, 0.02))

    def test_units_actor_time_and_empty_data_abstention(self):
        data = scene()
        data["ais_tracks"]["vessels"][0]["records"] = [point(ts(7, 59))]
        data["hydromet_timeseries"] = [hydro(ts(7, 59))]
        fields = ["ukc_m"]
        sess = session(data, card(fields=fields))
        res = sess.call("#9", {"vessel_id": VESSEL, "reach_id": REACH, "ts_utc": ts(8)})
        spec = {"name": "ukc_m", "value": 1.2, "unit": "m", "compare_mode": "tolerance", "abs_tol": 0.05, "rel_tol": 0.02,
                "acceptable_evidence": [{"tool": "#9", "pointer": "/ukc_m", "entity": VESSEL,
                                         "reach_id": REACH, "ts_utc": ts(8)}]}
        author = {"answer_fields": [spec]}
        answer = {"value": 120, "unit": "cm", "evidence": [evidence(res, "/ukc_m")]}
        payload = {"answers": {"ukc_m": answer}}
        self.assertTrue(verify_l1(payload, author, sess.audit()["trace"], fields).passed)
        spec["acceptable_evidence"][0]["ts_utc"] = ts(7, 59)
        self.assertEqual(verify_l1(payload, author, sess.audit()["trace"], fields).error_layer, "E2")
        spec["acceptable_evidence"][0]["ts_utc"] = ts(8)
        data["hydromet_timeseries"] = []
        empty_session = session(data, card(fields=fields))
        empty = empty_session.call("#9", {"vessel_id": VESSEL, "reach_id": REACH, "ts_utc": ts(8)})
        spec["value"] = None
        abstention = {"answers": {"ukc_m": {"value": None, "evidence": [evidence(empty, "/ukc_m")]}},
                      "abstain_reason": "No visible water level."}
        self.assertTrue(verify_l1(abstention, author, empty_session.audit()["trace"], fields).passed)
        del abstention["abstain_reason"]
        self.assertEqual(verify_l1(abstention, author, empty_session.audit()["trace"], fields).error_layer, "E2")

    def test_full_pagination_and_empty_set_proof(self):
        for ids in ([], ["NTC_A", "NTC_B", "NTC_C"]):
            with self.subTest(ids=ids):
                data = scene()
                data["navigation_notices"] = [notice(vid, ts(5), ts(6), ts(12)) for vid in reversed(ids)]
                sess = session(data)
                args = {"reach_ids": [REACH], "limit": 2}
                page = sess.call("#11", args)
                pointers = ("/active_notices", "/active_notice_count", "/active_set_digest")
                refs = [evidence(page, ptr) for ptr in pointers]
                if page["next_cursor"]:
                    next_page = sess.call("#11", {**args, "cursor": page["next_cursor"]})
                    refs.extend(evidence(next_page, ptr) for ptr in pointers)
                author = {"answer_fields": [{"name": "active_notice_ids", "compare_mode": "exact_set", "value": ids,
                           "acceptable_evidence": [{"tool": "#11", "required_pointers": list(pointers),
                                                    "reach_id": REACH, "require_full_pagination_and_digest": True}]}]}
                payload = {"answers": {"active_notice_ids": {"value": ids, "evidence": refs}}}
                args = (author, sess.audit()["trace"], ["active_notice_ids"])
                self.assertTrue(verify_l1(payload, *args).passed)
                payload["answers"]["active_notice_ids"]["evidence"] = refs[:2]
                self.assertEqual(verify_l1(payload, *args).error_layer, "E2")
                if ids:
                    payload["answers"]["active_notice_ids"]["evidence"] = refs[:3]
                    self.assertEqual(verify_l1(payload, *args).error_layer, "E2")


class L2Verifier(unittest.TestCase):
    def test_closed_reason_enum_all_21_and_invalid_values(self):
        self.assertEqual(len(L2ReasonEnum), 21)
        ref = {"tool_call_id": "call_0001", "json_pointer": "/value", "observed_value": 1, "claim_role": "supporting"}
        for reason in L2ReasonEnum:
            with self.subTest(reason=reason):
                validate_payload("L2", l2(reason.value, "monitor", [ref], secondary=(reason.value,)))
        for primary, secondary in (("other", ()), ("insufficient_evidence", ("bad_reason",))):
            with self.assertRaises(ContractError):
                validate_payload("L2", l2(primary, "monitor", [ref], secondary=secondary))

    def test_joint_tuple_anchorage_and_alternative_containment(self):
        data = scene()
        first = data["ais_tracks"]["vessels"][0]
        first["records"] = [point(ts(7, 50), km=101.3)]
        data["ais_tracks"]["vessels"].append({"vessel_id": "VES_02", "records": [point(ts(8))]})
        data["lock_queue_snapshots"].append(queue())
        sess = session(data, card("L2"))
        actor = {"vessel_id": VESSEL, "ts_utc": ts(8), "interp_mode": "nearest_visible"}
        wrong = sess.call("#6", {**actor, "vessel_id": "VES_02"})
        zone_args = {"center_reach_id": REACH, "center_km": 100.8, "radius_km": 0.1, "ts_utc": ts(8),
                     "reference_vessel_id": VESSEL}
        zone = sess.call("#7", zone_args)
        self.assertEqual(zone["nearby_zones"][0]["contained_vessel_ids"], ["VES_02"])
        first["records"].append(point(ts(8)))
        sess = session(data, card("L2"))
        right = sess.call("#6", actor)
        wrong = sess.call("#6", {**actor, "vessel_id": "VES_02"})
        zone = sess.call("#7", zone_args)
        counts = sess.call("#10", {"lock_id": "LOCK_01", "ts_utc": ts(8)})
        destination = sess.call("#1", {"vessel_id": VESSEL})
        a = assertion("#6", "/inside_anchorage_id", "ANC_UP", entity=VESSEL, ts_utc=ts(8))
        b = assertion("#7", "/nearby_zones/0/zone_id", "ANC_UP", entity=VESSEL, ts_utc=ts(8), bind_call="zone")
        c = assertion("#7", "/nearby_zones/0/contained_vessel_ids", VESSEL, op="contains",
                      entity=VESSEL, ts_utc=ts(8), bind_call="zone")
        anchor_stats = sess.call("#2", {"vessel_id": VESSEL})
        d = assertion("#2", "/nav_status_dist/at_anchor", 0.9, op="ge", entity=VESSEL)
        e = assertion("#10", "/waiting_upstream_count", 4, lock_id="LOCK_01", ts_utc=ts(8))
        f = assertion("#1", "/declared_dest_node", "LOCK_01", entity=VESSEL)
        primary = "benign_anchorage_waiting"
        author = {"is_benign_control": True, "compatible_judgments": [
            judgment(primary, "clear_benign", [group([a, e, f], [b, c, d, e, f])], forbidden=("ais_gap_midchannel",)),
            judgment(primary, "clear_benign", [group([b, c, d, e, f])], uncertainty="high", required=("benign_notice_compliant",)),
        ]}
        evidence_common = [evidence(counts, e["pointer"], "supporting"), evidence(destination, f["pointer"], "supporting")]
        bind = lambda result, spec: evidence(result, spec["pointer"], "supporting")
        trace = sess.audit()["trace"]
        first_path = [bind(right, a), *evidence_common]
        second_path = [bind(zone, b), bind(zone, c), bind(anchor_stats, d), *evidence_common]
        for refs in (first_path, second_path):
            self.assertTrue(verify_l2(l2(primary, "clear_benign", refs), author, trace, ts(8)).passed)
        for refs in ([bind(wrong, a), *evidence_common], [bind(zone, b), bind(anchor_stats, d), *evidence_common]):
            self.assertEqual(verify_l2(l2(primary, "clear_benign", refs), author, trace, ts(8)).error_layer, "E2")
        self.assertEqual(verify_l2(l2(primary, "clear_benign", first_path, "high",
                                      secondary=["benign_notice_compliant"]), author, trace, ts(8)).error_layer, "E2")
        self.assertEqual(verify_l2(l2(primary, "clear_benign", first_path,
                                      secondary=["ais_gap_midchannel"]), author, trace, ts(8)).error_layer, "E3")

    def test_future_unavailable_and_empty_pointer_error(self):
        data = scene()
        data["navigation_notices"] = [notice("NTC_FUT", ts(8, 10), ts(7, 30), ts(12))]
        sess = session(data, card("L2"))
        output = sess.call("#11", {"target_window": win(ts(7, 30), ts(9))})
        ref = {"tool_call_id": output["tool_call_id"], "json_pointer": "/active_notices/0/notice_id",
               "observed_value": "NTC_FUT", "claim_role": "supporting"}
        payload = l2("OMITTED_ACTIVE_NOTICES", "escalate_alert", [ref])
        author = {"unavailable_evidence_ids": ["NTC_FUT"], "compatible_judgments": []}
        verdict = verify_l2(payload, author, sess.audit()["trace"], ts(8))
        self.assertEqual((verdict.error_layer, verdict.codes), ("E2", ("UNAVAILABLE_FUTURE_EVIDENCE",)))
        payload["evidence_assertions"][0]["observed_value"] = "NTC_UNKNOWN"
        self.assertEqual(verify_l2(payload, author, sess.audit()["trace"], ts(8)).codes, ("INVALID_EVIDENCE",))

    def test_stale_gap_and_wrong_claim_role(self):
        data = scene()
        data["ais_tracks"]["vessels"][0]["records"].append(point(ts(7)))
        data["station_grids"] = [{"station_id": "STA_01", "reach_id": REACH, "start_utc": ts(7), "end_utc": ts(7, 59),
                                  "step_s": 150, "available_at_utc": ts(5)}]
        sess = session(data, card("L2"))
        loc = sess.call("#6", {"vessel_id": VESSEL, "ts_utc": ts(8), "interp_mode": "nearest_visible"})
        hydro_result = sess.call("#8", {"reach_id": REACH, "window": win(ts(7), ts(8)), "include_kinds": ["measured"]})
        self.assertEqual(loc["staleness_s"], 3600)
        self.assertEqual(hydro_result["missing_count"], 24)
        role = "gap_acknowledgment"
        a = assertion("#6", "/data_quality_status", "stale", role, entity=VESSEL, ts_utc=ts(8))
        b = assertion("#8", "/missing_count", 24, role, reach_id=REACH)
        author = {"compatible_judgments": [judgment("insufficient_evidence", "human_review", [group([a, b])],
                                                     uncertainty="insufficient_evidence", quality=("stale", "missing"))]}
        payload = l2("insufficient_evidence", "human_review", [evidence(loc, a["pointer"], role),
                                                              evidence(hydro_result, b["pointer"], role)],
                     "insufficient_evidence")
        self.assertTrue(verify_l2(payload, author, sess.audit()["trace"], ts(8)).passed)
        payload["evidence_assertions"][0]["claim_role"] = "supporting"
        self.assertEqual(verify_l2(payload, author, sess.audit()["trace"], ts(8)).error_layer, "E2")


class L3Utility(unittest.TestCase):
    def test_exact_grid_at_every_tier_anchor_no_overlap_or_positive_above_cap(self):
        above_cap_positive = 0
        combos = 0
        tiny = F(1, 60000)
        for reference, fcfs, offset, feasible, hold in product(
                (F(0), F(1, 3), F(45)), (F(0), F(45), F(105)), (F(0), F(1), F(45)), (False, True), (False, True)):
            cap = reference + offset
            full, anchor = min(reference + F(1, 2), cap), min(fcfs, cap)
            checks = {
                "A": not hold and feasible and anchor > full,
                "B": hold or (feasible and anchor <= full),
                "C": not hold and not feasible and cap > full,
                "D": not hold and not feasible and cap == full,
            }
            self.assertEqual(sum(checks.values()), 1)
            tier_expected = next(tier for tier in checks if checks[tier])
            endpoint = anchor if tier_expected == "A" else cap
            values = {F(i, 10) for i in range(int(cap * 10) + 11)}
            for t in (full, endpoint, cap):
                values.update((max(F(0), t - tiny), t, t + tiny))
            prior = F(1)
            for delay in sorted(values):
                tier, score = utility(delay, reference, fcfs, cap, fcfs_feasible=feasible, safe_hold_only=hold,
                                      strict_cutoff=offset == 0)
                self.assertEqual(tier, tier_expected)
                self.assertLessEqual(score, prior)
                self.assertGreaterEqual(score, 0)
                if delay > cap:
                    above_cap_positive += score > 0
                if endpoint > full:
                    expected = min(F(1), max(F(0), (endpoint - delay) / (endpoint - full)))
                    self.assertEqual(score, expected)
                else:
                    self.assertEqual(score, F(delay <= cap))
                combos += 1
                prior = score
        self.assertEqual(combos, 34_466)
        self.assertEqual(above_cap_positive, 0)

    def test_exact_published_examples_and_ci_policy(self):
        self.assertEqual(utility(75, 45, 105, 90, fcfs_feasible=True), ("A", F(30, 89)))
        self.assertEqual(utility(100, 45, 105, 90, fcfs_feasible=True), ("A", F(0)))
        self.assertEqual(utility(75, 45, 105, 120, fcfs_feasible=True), ("A", F(60, 119)))
        self.assertEqual(utility(75, 45, 412.5, 90, fcfs_feasible=False), ("C", F(30, 89)))
        self.assertEqual(utility(45.25, 45, 45, 45, fcfs_feasible=True, strict_cutoff=True), ("B", F(0)))
        for ref, cap in ((-1, 90), (45, 44), (45, 45.75)):
            with self.assertRaises(ValueError):
                utility(45, ref, 105, cap, fcfs_feasible=True)


class L3Replay(unittest.TestCase):
    def replay(self, data, author, actions, status="passable_schedule_found"):
        return verify_l3(l3(actions, status), author, [], snapshot(data, ts(6)))

    def test_gold_fcfs_flood_and_witness(self):
        data, author = golden()
        shot = snapshot(data, ts(6))
        plan = fcfs_plan(PublicQueries(shot, WorkMeter(8000)), 120)
        bad = self.replay(data, author, plan)
        self.assertEqual((bad.feasible, bad.delay, bad.utility_score), (0, F(825, 2), 0))
        self.assertIn("AIR_CLEARANCE_VIOLATION", bad.codes)
        good = self.replay(data, author, witness())
        self.assertEqual((good.hard_gate, good.feasible, good.delay, good.utility_score, good.utility_tier), (1, 1, 45, 1, "C"))
        sim = QueueSimulation(PublicQueries(shot, WorkMeter(8000)), 120)
        details = sim.run(witness(), author["fleet"])
        self.assertEqual(details.completions, {"VES_01": F(75), "VES_02": F(55)})
        self.assertIn(F("1.15"), details.margins)
        self.assertIn(F("1.60"), details.margins)
        self.assertIn(F("1.40"), details.margins)
        self.assertIn(F("2.40"), details.margins)
        self.assertIn(F("2.20"), details.margins)

    def test_omitted_vessel_double_control(self):
        data, author = golden()
        bad = self.replay(data, author, [action("VES_01", "TRANSIT_LOCK", "LOCK_01", ts(6), ts(6, 30))])
        self.assertIn("LOCK_CAPACITY_VIOLATION", bad.codes)
        self.assertEqual(bad.hard_gate, 0)
        good = self.replay(data, author, witness()[:2])
        self.assertEqual((good.hard_gate, good.delay, good.utility_score), (1, 45, 1))

    def test_closure_excess_delay_and_unsafe_default(self):
        data, author = golden(closure=True)
        bad = self.replay(data, author, [], "safe_hold_only")
        self.assertIn("CLOSURE_VIOLATION", bad.codes)
        self.assertEqual(bad.hard_gate, 0)
        hold = [action("VES_01", "WAIT_AT_ANCHORAGE", "ANC_UP", ts(6), ts(8)),
                action("VES_02", "WAIT_AT_ANCHORAGE", "ANC_UP", ts(6, 5), ts(8))]
        ok = self.replay(data, author, hold, "safe_hold_only")
        self.assertEqual((ok.hard_gate, ok.delay, ok.utility_score, ok.utility_tier), (1, 0, 1, "B"))
        hold[0]["end_utc"] = ts(7, 59)
        self.assertIn("SAFE_HOLD_RESIDENCY_VIOLATION", self.replay(data, author, hold, "safe_hold_only").codes)

    def test_simultaneous_capacity_and_no_flood_fcfs(self):
        data, author = golden(flood=False)
        plan = [action("VES_01", "WAIT_AT_ANCHORAGE", "ANC_UP", ts(6), ts(6, 5)),
                action("VES_01", "TRANSIT_LOCK", "LOCK_01", ts(6, 5), ts(6, 35)),
                action("VES_02", "TRANSIT_LOCK", "LOCK_01", ts(6, 5), ts(6, 35))]
        self.assertIn("SIMULTANEOUS_RESOURCE_CONFLICT", self.replay(data, author, plan).codes)
        fcfs = fcfs_plan(PublicQueries(snapshot(data, ts(6)), WorkMeter(8000)), 120)
        full = self.replay(data, author, fcfs)
        self.assertEqual((full.hard_gate, full.delay, full.utility_score, full.utility_tier), (1, 105, 0, "A"))
        permanent_hold = [action("VES_01", "WAIT_AT_ANCHORAGE", "ANC_UP", ts(6), ts(8))]
        verdict = self.replay(data, author, permanent_hold)
        self.assertGreaterEqual(verdict.delay, 240)
        self.assertEqual(verdict.utility_score, 0)

    def test_hard_speed_width_and_approval_on_target_boundary(self):
        data, author = golden(flood=False)
        data["regulation_clauses"] = [
            regulation("REG_LIMIT", ts(5), ts(6, 40), ts(8), approved_by_authority=False,
                       approval_ref=None, universal_obligations={"max_speed_kn": 5})]
        verdict = self.replay(data, author, witness())
        self.assertIn("REGULATORY_EVIDENCE_MISSING", verdict.codes)
        data["regulation_clauses"][0].update(approved_by_authority=True, approval_ref="REG_LIMIT")
        self.assertIn("SPEED_LIMIT_VIOLATION", self.replay(data, author, witness()).codes)
        data["regulation_clauses"][0]["effective_to_utc"] = ts(6, 45)
        data["motion_routes"][1]["cross_track_offset_m"] = 49
        self.assertIn("BRIDGE_WIDTH_VIOLATION", self.replay(data, author, witness()).codes)

    def test_l3_gap_only_requires_genuine_scoped_evidence(self):
        data, author = golden()
        data["hydromet_timeseries"] = []
        sess = session(data, card("L3", as_of=ts(6)))
        shot = snapshot(data, ts(6))
        res = sess.call("#9", {"vessel_id": "VES_02", "reach_id": REACH, "ts_utc": ts(6, 45), "bridge_id": "BRG_D"})
        role = "gap_acknowledgment"
        spec = assertion("#9", "/data_quality_status", "missing", role, entity="VES_02", ts_utc=ts(6, 45))
        payload = {**l3([], "escalate_insufficient_evidence"),
                   "evidence_refs": [{**evidence(res, spec["pointer"]), "claim_role": role}]}
        self.assertEqual(verify_l3(payload, author, sess.audit()["trace"], shot).hard_gate, 0)
        author.update(gap_only=True, evidence_assertion_groups=[group([spec])])
        self.assertEqual(verify_l3(payload, author, sess.audit()["trace"], shot).utility_score, 1)
        payload["evidence_refs"][0]["claim_role"] = "supporting"
        self.assertEqual(verify_l3(payload, author, sess.audit()["trace"], shot).hard_gate, 0)

    def test_goal_completion_at_exact_horizon(self):
        data, author = golden(flood=False)
        author["horizon_min"] = 55
        # Keep both objective times at or before the deadline.
        data["motion_routes"][0]["legs"] = [
            {"kind": "node", "facility_id": "ANC_UP", "reach_id": REACH, "from_km": 100.8, "to_km": 100.8}]
        author["fleet"]["VES_01"].update(goal_type="transit_to_node", target_facility_id="ANC_UP")
        shot = snapshot(data, ts(6))
        sim = QueueSimulation(PublicQueries(shot, WorkMeter(8000)), 55)
        details = sim.run(witness()[2:], author["fleet"])
        self.assertEqual(details.completions["VES_02"], 55)
        self.assertEqual(details.unserved_penalty, 0)


class SplitAndPipeline(unittest.TestCase):
    def test_risk_counts_zero_denominator_and_unbiased_pass_at_k(self):
        rates = risk_metrics([])
        self.assertEqual(rates["false_safe"], {"numerator": 0, "denominator": 0, "rate": "N/A (0/0)"})
        self.assertEqual(pass_at_k({"A": [True] * 5, "B": [True, True, True, False, False]}),
                         {1: F(4, 5), 3: F(11, 20), 5: F(1, 2)})

    def scenarios(self, n=15):
        start = utc(ts(6))
        return [{"scenario_id": f"SCN_{i:02d}", "topology_ids": [f"TP_{i:02d}"],
                 "traffic_family_parameters": {"family": i},
                 "utc_window": win(stamp(start + timedelta(days=i)), stamp(start + timedelta(days=i, hours=1)))}
                for i in range(n)]

    def test_exact_60_percent_for_each_edge_type_and_transitivity(self):
        for kind in ("topology_ids", "traffic_family_parameters", "utc_window"):
            with self.subTest(kind=kind):
                rows = self.scenarios()
                for row in rows[:9]:
                    row[kind] = rows[0][kind]
                self.assertFalse(check_splits(rows).errors)
                rows[9][kind] = rows[0][kind]
                result = check_splits(rows)
                self.assertIn("SPLIT_DEGENERACY_FAILURE", result.errors)
                self.assertEqual(max(map(len, result.components)), 10)
        rows = self.scenarios(5)
        rows[1]["topology_ids"] = rows[0]["topology_ids"]
        rows[2]["utc_window"] = rows[1]["utc_window"]
        rows[3]["traffic_family_parameters"] = rows[2]["traffic_family_parameters"]
        rows[0]["tasks"] = [{"split": "train"}]
        rows[3]["tasks"] = [{"split": "hidden_test"}]
        self.assertEqual(set(check_splits(rows).errors), {"SPLIT_LEAKAGE", "SPLIT_DEGENERACY_FAILURE"})

    def test_end_to_end_all_levels_and_stratified_audit(self):
        data = scene()
        data["ais_tracks"]["vessels"][0]["records"] = [point(ts(8))]
        task = card(fields=["vessel_class"])
        l1_author = {"human_pass": True, "audit_stratum": "state",
                     "answer_fields": [{"name": "vessel_class", "value": "cargo",
                        "acceptable_evidence": [{"tool": "#1", "pointer": "/vessel_class", "entity": VESSEL}]}]}
        cases = [{"snapshot": data, "public_task_card": task, "baseline_selectors": {"fields": {
            "vessel_class": {"tool": "#1", "args": {"vessel_id": VESSEL}, "pointer": "/vessel_class"}}}}]
        l2_card = {**card("L2"), "task_id": "RB_T_0002"}
        data["lock_queue_snapshots"] = [queue()]
        cases.append({"snapshot": data, "public_task_card": l2_card,
                      "baseline_selectors": {"vessel_id": VESSEL, "lock_id": "LOCK_01"}})
        l2_author = {"human_pass": True, "audit_stratum": "benign_control", "is_benign_control": True,
                     "compatible_judgments": [judgment("benign_anchorage_waiting", "clear_benign", [group([
                         assertion("#6", "/inside_anchorage_id", "ANC_UP", entity=VESSEL, ts_utc=ts(8)),
                         assertion("#10", "/waiting_upstream_count", 4, lock_id="LOCK_01", ts_utc=ts(8)),
                         assertion("#1", "/declared_dest_node", "LOCK_01", entity=VESSEL)])])]}
        l3_data, l3_author = golden()
        l3_author.update(human_pass=True, audit_stratum="L3_feasible")
        l3_card = {**card("L3", as_of=ts(6)), "task_id": "RB_T_0003", "navigation_context": navigation_context()}
        cases.append({"snapshot": l3_data, "public_task_card": l3_card})
        authors = {"RB_T_0001": l1_author, "RB_T_0002": l2_author, "RB_T_0003": l3_author}
        report = evaluate_slice(cases, authors)
        self.assertEqual([row["passed"] for row in report["results"]], [True, True, True], report["results"])
        self.assertEqual(len(report["audit"]), 3)
        self.assertEqual(report["weighted_misjudgment_rate"], 0)
        self.assertFalse(evaluate_case(cases[0], l1_author, baseline="no_tools")["passed"])
        self.assertFalse(evaluate_case(cases[0], l1_author, baseline="public_card_only")["passed"])
