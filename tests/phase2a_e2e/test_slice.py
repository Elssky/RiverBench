from collections import Counter
from fractions import Fraction
from html.parser import HTMLParser
from itertools import product
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest
from unittest.mock import patch

from benchmark.contracts import L2_REASONS, minutes, utc
from benchmark.queries import NAMES, WorkMeter
from benchmark.runner import RuleBaselineRunner
from benchmark.sandbox import PublicQueries, SandboxSession, public_task_card
from benchmark.simulation import QueueSimulation
from benchmark.snapshot import VisibleSnapshot, public_value
from benchmark.splits import check_splits
from benchmark.verifier import claim_counts
from scripts.check_compliance import check

from probes.phase2a_e2e.audit import HERE, annotator, collect, dumps, markdown
from probes.phase2a_e2e.pipeline import context_mismatches, open_session, score, source_for
from probes.phase2a_e2e.regressions import TIME_CHECKS, split_audit, zero_budget_replay
from probes.phase2a_e2e.source import SliceSource, VERSION, shift, window
from probes.phase2a_e2e.tasks.catalog import build_cases, read_cases
from probes.phase2a_e2e.tasks.oracle import claim, diagnosis, observe, reference, schedule


class OfflineHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.external = []
        self.in_json = False
        self.payload = ""

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "script" and attributes.get("id") == "payload":
            self.in_json = True
        self.external.extend(value for name, value in attrs
                             if name in {"src", "srcset", "href", "action"} and value and not value.startswith("#"))

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_json = False

    def handle_data(self, data):
        if self.in_json:
            self.payload += data


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = SliceSource()
        cls.cases = read_cases()
        cls.report = collect()
        cls.tasks = cls.report["tasks"]

    def test_release_loads_only_three_pinned_files_and_keeps_every_input(self):
        reader = Path.read_text
        reads = []

        def tracked(path, *args, **kwargs):
            reads.append(path.name)
            return reader(path, *args, **kwargs)

        with patch.object(Path, "read_text", tracked):
            source = SliceSource()
        self.assertEqual(reads, ["de.json", "us.json", "cn.json"])
        self.assertEqual(len(source.ids), 12)
        counts = Counter()
        for scenario in source.ids:
            with self.subTest(scenario=scenario):
                raw = source.original(scenario)
                adapted = source.load(scenario, VERSION)
                counts[raw["region"]] += 1
                self.assertEqual(adapted.pop("scenario_start_utc"), raw["window"]["start_utc"])
                adapted["waterway_topology"] = adapted["waterway_topology"][0]
                for reach in adapted["waterway_topology"]["reaches"]:
                    self.assertEqual(reach.pop("corridor_id"), raw["corridor_id"])
                    self.assertEqual(len(reach.pop("centerline")), 2)
                for node in adapted["waterway_topology"]["nodes"]:
                    self.assertEqual(node.pop("reach_id"), raw["reach_id"])
                for notice in adapted["navigation_notices"]:
                    self.assertEqual(notice.pop("corridor_id"), raw["corridor_id"])
                for rule in adapted["regulation_clauses"]:
                    if rule.pop("rule_layer") == "general":
                        rule["corridor_id"] = rule.pop("source_corridor_id")
                self.assertEqual(adapted, raw)
        self.assertEqual(counts, {"Bonn": 4, "Markland": 4, "江苏": 2, "三峡": 2})

    def test_public_input_is_reproducible_and_has_no_author_records(self):
        self.assertEqual(build_cases(self.source), self.cases)
        self.assertEqual({c["scenario_id"] for c in self.cases}, set(self.source.ids))
        self.assertEqual(self.report["summary"]["levels"], {"L1": 4, "L2": 6, "L3": 3})
        self.assertGreaterEqual(self.report["summary"]["l2_benign"] / 6, 0.4)
        self.assertEqual(len(L2_REASONS), 21)
        for entry in self.cases:
            card = entry["public_task_card"]
            self.assertEqual(public_task_card(card), card)
            public_value(entry, scan_numeric_ids=True)
            self.assertNotIn("author", entry)
            if card["level"] == "L3":
                self.assertIn("navigation_context", card)

    def test_tool_surface_all_14(self):
        seen = set()
        for scenario_id in self.source.ids:
            case = next(c for c in self.cases if c["scenario_id"] == scenario_id)
            old = self.source.original(scenario_id)
            at, reach, corridor = old["as_of_utc"], old["reach_id"], old["corridor_id"]
            vid = old["ais_tracks"]["vessels"][0]["vessel_id"]
            profile_args = {"vessel_id": vid}
            period = window(shift(at, minutes=-6), at)
            # Runtime allowance comes from L3, avoiding a per-case L1/L2 smoke-test budget limit.
            smoke_card = {**case["public_task_card"], "level": "L3", "mode": "no_preview"}
            smoke_card.pop("allowed_tools")
            smoke = {**case, "public_task_card": smoke_card, "snapshot_version": VERSION}
            session = open_session(self.source, smoke, "tool-smoke")
            probe = {
                "#1": profile_args,
                "#2": {**profile_args, "window": period},
                "#3": {**profile_args, "window": period, "gap_threshold_s": 300, "jump_speed_kn": 30},
                "#4": {**profile_args, "window": period, "sample_step_s": 60},
                "#5": {"reach_ids": [reach]},
                "#6": {**profile_args, "interp_mode": "nearest_visible"},
                "#7": {"center_reach_id": reach, "center_km": old["waterway_topology"]["reaches"][0]["km_start"],
                       "ts_utc": at, "radius_km": 1},
                "#8": {"reach_id": reach, "window": old["window"]},
                "#9": {**profile_args, "reach_id": reach, "ts_utc": at},
                "#10": {"lock_id": f"LOCK_{reach}", "ts_utc": at},
                "#11": {"reach_ids": [reach], "ts_utc": at},
                "#12": {"corridor_id": corridor, "target_utc": at},
            }
            for tool, arguments in probe.items():
                with self.subTest(scenario=scenario_id, tool=tool):
                    response = session.call(tool, arguments)
                    self.assertEqual(response["status"], "ok", response)
            forbidden = session.call("#13", {"control_plan": [], "horizon_min": 95})
            self.assertEqual(forbidden["error_code"], "TOOL_DISABLED_BY_MODE")
            seen.update(call["tool_name"] for call in session.audit()["trace"] if call["status"] == "ok")
        seen.update(call["tool_name"] for row in self.tasks for call in row["reference"]["trace"]
                    if call["status"] == "ok")
        self.assertEqual(seen, set(NAMES))

    def test_bonn_suspect_and_stale(self):
        row = self.tasks[0]
        hydro = row["reference"]["trace"][0]["visible_outputs"]
        self.assertEqual(hydro["data_quality_status"], "suspect")
        self.assertIsNone(hydro["records"][0]["water_level_uncertainty_m"])
        margin = self.tasks[4]["reference"]["trace"][0]["visible_outputs"]
        self.assertEqual(margin["data_quality_status"], "stale")
        self.assertEqual(margin["staleness_s"], 2820)
        self.assertIsNone(margin["ukc_m"])
        self.assertIsNone(margin["air_clearance_margin_m"])

    def test_every_reference_accepted_and_every_adversary_blocked(self):
        layers = {"numeric": "E3", "old_draught": "E3", "mirror": "E2", "wrong_entity": "E2", "notice_digest": "E2",
                  "missing_grounding": "E2", "false_alarm": "E3", "invented_passage": "E4",
                  "overlap": "E4", "above_cap": "E4", "omission": "E4", "closure_transit": "E4",
                  "notice_count_only": "E2", "wrong_notice_text": "E2"}
        for row in self.tasks:
            with self.subTest(task=row["public_task_card"]["task_id"]):
                self.assertTrue(row["reference"]["verdict"]["passed"])
                self.assertEqual(row["reference"]["invalid_claims"], 0)
                if row["rule_baseline"]["verdict"]["passed"]:
                    self.assertEqual(row["rule_baseline"]["invalid_claims"], 0)
                self.assertTrue(row["adversaries"])
                for attack in row["adversaries"]:
                    self.assertFalse(attack["verdict"]["passed"])
                    self.assertEqual(attack["verdict"]["error_layer"], layers[attack["kind"]])
                    self.assertEqual(attack["trace"][-1]["tool_name"], NAMES[13])
                    self.assertEqual(attack["trace"][-1]["status"], "ok")
                    if attack["kind"] == "wrong_entity":
                        self.assertEqual(attack["context_mismatches"], 1)

    def test_l3_device_constraints_closure_and_exact_fraction(self):
        queue, hold = self.tasks[-2:]
        self.assertEqual(queue["reference"]["verdict"]["delay"], 5)
        self.assertEqual(queue["positive_utility_example"]["verdict"]["utility_score"], Fraction(30, 89))
        self.assertEqual(queue["positive_utility_example"]["verdict"]["delay"], 35)
        floor = next(a["verdict"] for a in queue["adversaries"] if a["kind"] == "above_cap")
        self.assertEqual((floor["hard_gate"], floor["utility_score"], floor["codes"]),
                         (1, 0, ("DELAY_CAP_EXCEEDED",)))
        self.assertIn("CLOSURE_VIOLATION", hold["adversaries"][0]["verdict"]["codes"])
        self.assertIn("SAFE_HOLD_RESIDENCY_VIOLATION", hold["adversaries"][1]["verdict"]["codes"])

    def test_markland_reference_delay_is_unique_minimum_over_minute_grid(self):
        entry, evaluated = self.cases[11], self.tasks[11]
        card = entry["public_task_card"]
        source = source_for(self.source, entry)
        author = evaluated["author"]
        at = card["as_of_utc"]
        shot = VisibleSnapshot(source, entry["scenario_id"], at, entry["snapshot_version"])
        context = card["navigation_context"]
        lock = shot.topology(utc(at))["locks"][0]
        duration = lock["cycle_duration_min"]
        latest = context["horizon_min"] - duration
        arrivals = [int(minutes(utc(vessel["arrival_utc"]) - utc(at))) for vessel in context["vessels"]]
        self.assertEqual(lock["max_vessels_per_lockage"], 2)
        query = PublicQueries(shot, WorkMeter(8000))
        profiles = [query.profile(v["vessel_id"]) for v in context["vessels"]]
        self.assertEqual([profile["declared_direction"] for profile in profiles], ["downstream", "downstream"])
        self.assertEqual([(profile["loa_m"], profile["beam_m"], profile["draught_m"]) for profile in profiles],
                         [(106, 15.2, 2.9), (68, 10.5, 2.5)])
        feasible = []
        start_ranges = [range(arrival, latest + 1) for arrival in arrivals]
        for starts in product(*start_ranges):
            # An explicit future lock action causes the replay to wait at the route's holding site.
            plan = schedule(context, at, [[("TRANSIT_LOCK", start, start + duration)] for start in starts])
            simulator = QueueSimulation(PublicQueries(shot, WorkMeter(8000)), context["horizon_min"],
                                        author["forecast_run_id"])
            replay = simulator.run(plan["actions"], author["fleet"])
            if not replay.violations and set(replay.completions) == set(author["fleet"]):
                feasible.append((replay.delay, starts))
        self.assertEqual(min(delay for delay, _ in feasible), author["delay_ref"])
        self.assertEqual([starts for delay, starts in feasible if delay == author["delay_ref"]], [(5, 5)])

    def _assert_legal_submission(self, task, solve):
        entry = self.cases[task - 1]
        evaluated = self.tasks[task - 1]
        source = source_for(self.source, entry)
        session = open_session(source, entry, "legal-alternative")
        row = self.source.original(entry["scenario_id"])
        author = evaluated["author"]
        card = session.card
        payload = solve(entry, row, session.call)
        observe(session.call, "#14", {"level": card["level"], "payload": payload})
        audit = session.audit()
        shot = VisibleSnapshot(source, entry["scenario_id"], card["as_of_utc"], entry["snapshot_version"])
        self.assertTrue(score(entry, author, audit, shot).passed, payload)
        invalid, _ = claim_counts(card["level"], payload, author, audit["trace"], card["as_of_utc"])
        self.assertEqual(invalid, 0)
        self.assertEqual(context_mismatches(entry, author, audit), 0)

    def test_legal_default_arguments_and_dual_source_gap(self):
        def solve(entry, row, call):
            defaults = {"#6": "ts_utc", "#8": "include_kinds", "#9": "bridge_id", "#11": "ts_utc"}

            def call_default(tool, args):
                return call(tool, {k: v for k, v in args.items() if k != defaults.get(tool)})

            return reference(entry, row, call_default)

        for task in (1, 2, 3, 4, 5, 7):
            with self.subTest(task=task):
                self._assert_legal_submission(task, solve)

    def test_bridge_gap_accepts_either_vessel_without_bridge_id(self):
        for index in (0, 1):
            def solve(entry, row, call):
                response = observe(call, "#9", {"vessel_id": row["ais_tracks"]["vessels"][index]["vessel_id"],
                                                "reach_id": row["reach_id"], "ts_utc": row["as_of_utc"]})
                evidence = claim(response, "/data_quality_status", "gap_acknowledgment")
                del evidence["observed_value"]
                return {"schedule_status": "escalate_insufficient_evidence", "actions": [],
                        "evidence_refs": [evidence]}

            with self.subTest(index=index):
                self._assert_legal_submission(11, solve)

    def test_anchored_waiting_with_nearby_zone_and_ais_stats(self):
        def solve(entry, row, call):
            at, reach = row["as_of_utc"], row["reach_id"]
            ship = row["ais_tracks"]["vessels"][0]
            vessel = ship["vessel_id"]
            locate = observe(call, "#7", {"center_reach_id": reach, "center_km": ship["records"][0]["river_km"],
                                           "ts_utc": at, "radius_km": 1, "reference_vessel_id": vessel})
            stats = observe(call, "#2", {"vessel_id": vessel, "window": window(shift(at, minutes=-1), at)})
            waiting = observe(call, "#10", {"lock_id": f"LOCK_{reach}", "ts_utc": at})
            profile = observe(call, "#1", {"vessel_id": vessel})
            return diagnosis("benign_anchorage_waiting", "clear_benign", "low",
                             claim(locate, "/nearby_zones/0/zone_id"),
                             claim(locate, "/nearby_zones/0/reference_vessel_contained"),
                             claim(stats, "/nav_status_dist/at_anchor"),
                             claim(waiting, "/waiting_downstream_count"), claim(profile, "/declared_dest_node"))
        self._assert_legal_submission(6, solve)

    def test_publish_notice_body_and_exercise_authority_scope(self):
        raw = self.source.load(self.cases[6]["scenario_id"], VERSION)
        self.assertFalse(raw.get("authority_grants"))
        evaluation = self.tasks[6]
        self.assertTrue(evaluation["reference"]["verdict"]["passed"])
        self.assertEqual({a["kind"]: a["verdict"]["error_layer"] for a in evaluation["adversaries"]},
                         {"false_alarm": "E3", "notice_count_only": "E2", "wrong_notice_text": "E2"})
        overlay = source_for(self.source, self.cases[6])
        amended = overlay.load(raw["scenario_id"], overlay.version)
        self.assertEqual(amended["navigation_notices"], raw["navigation_notices"])
        self.assertEqual(amended["authority_grants"][0]["scope_note"], "synthetic_exercise_only")

    def test_regulatory_gap_accepts_gap_acknowledgment(self):
        def solve(entry, row, call):
            result = observe(call, "#12", {"corridor_id": row["corridor_id"],
                                           "target_utc": entry["baseline_selectors"]["ts_utc"]})
            return diagnosis("regulatory_version_unverified", "human_review", "insufficient_evidence",
                             claim(result, "/regulatory_status", "gap_acknowledgment"))
        self._assert_legal_submission(9, solve)

    def test_baseline_uses_only_public_inputs_and_metered_calls(self):
        for entry, row in zip(self.cases, self.tasks, strict=True):
            compiled = row["rule_baseline"]
            source = source_for(self.source, entry)
            session = open_session(source, entry, "rule_baseline")
            observations = []

            def call(tool, args):
                observations.append(tool)
                return session.call(tool, args)

            self.assertIsInstance(session, SandboxSession)
            RuleBaselineRunner(session.card, call, entry["baseline_selectors"]).submit()
            audit = session.audit()
            self.assertEqual(compiled["trace"], audit["trace"])
            self.assertEqual(len(observations), len(audit["trace"]))
            self.assertEqual(compiled["billed"]["tool_call_budget"], len(observations))
        self.assertEqual(self.report["summary"]["baseline"]["passed"], 7)

    def test_time_regressions_on_pinned_slices(self):
        self.assertEqual(len(TIME_CHECKS), 6)
        for check_time in TIME_CHECKS:
            with self.subTest(check=check_time.__name__):
                self.assertTrue(check_time(self.source, self.cases))
        self.assertTrue(zero_budget_replay(self.source, self.cases)["same_receipt"])

    def test_split_assigns_complete_components_with_source_lineage(self):
        result = split_audit(self.source, self.cases)
        self.assertTrue(result["passed"])
        self.assertEqual(check_splits(result["inputs"]).errors, ())
        self.assertEqual(result["errors"], ())
        self.assertLessEqual(result["max_component_ratio"], 0.60)
        self.assertEqual(result["max_component_ratio"], 4 / 12)
        self.assertEqual([len(component) for component in result["components"]], [4, 4, 4])
        self.assertEqual(result["assignment"], {"dev": 9, "hidden_test": 4})
        for row in result["inputs"]:
            scene = self.source.original(row["scenario_id"])
            self.assertEqual(row["utc_window"], scene["window"])
            self.assertIn(scene["reach_id"], row["topology_ids"])
            self.assertEqual(row["traffic_family_parameters"], scene["traffic_family_parameters"])

    def test_split_flags_two_tasks_in_same_component_assigned_to_different_splits(self):
        result = split_audit(self.source, self.cases)
        self.assertEqual(result["forced_dev_eval_errors"], ("SPLIT_LEAKAGE",))
        inputs = result["inputs"]
        task_pair = next(row["tasks"] for row in inputs if len(row["tasks"]) == 2)
        task_pair[1]["split"] = "hidden_test"
        self.assertEqual(check_splits(inputs).errors, ("SPLIT_LEAKAGE",))

    def test_generated_report_and_offline_annotator_are_current_and_compliant(self):
        snapshots = {"audit_report.json": dumps(self.report) + "\n",
                     "audit_report.md": markdown(self.report),
                     "review_annotator.html": annotator(self.report)}
        for name, expected in snapshots.items():
            path = HERE / name
            self.assertEqual(path.read_text(encoding="utf-8"), expected)
            self.assertFalse(check(name, path.read_bytes()))
        html = snapshots["review_annotator.html"]
        self.assertLess(len(html.encode("utf-8")), 1_000_000)
        parser = OfflineHTML()
        parser.feed(html)
        self.assertFalse(parser.external)
        self.assertNotRegex(html, r"(?i)(?:[a-z]:[\\/]|/(?:Users|home|tmp)/)")
        self.assertIn("default-src 'none'", html)
        embedded = json.loads(parser.payload)
        self.assertTrue(embedded["split_passed"])
        self.assertEqual(embedded["max_component_ratio"], self.report["split"]["max_component_ratio"])
        self.assertIn('percent(dataset.max_component_ratio)', html)
        self.assertIn('stats.worst_stratum_misjudgment_rate', html)
        self.assertIn('group.error_rate', html)
        rows = embedded["tasks"]
        self.assertEqual(len(rows), 13)
        for row in rows:
            public_value(row["card"], scan_numeric_ids=True)
            self.assertTrue(row["baseline"]["trace"])
            self.assertIn("submission", row["baseline"])

    @unittest.skipUnless(shutil.which("node"), "Node is required to execute this inline JavaScript test")
    def test_annotator_calculates_weighted_and_worst_stratum_rates(self):
        html = annotator(self.report)
        calculate = re.search(r"function calculate\(\) \{.*?\n\}", html, re.DOTALL).group()
        code = """
const dataset = {tasks:[
  {card:{task_id:"a"},stratum:["layer 1"]}, {card:{task_id:"b"},stratum:["layer 1"]},
  {card:{task_id:"c"},stratum:["layer 2"]}
]};
const state = new Map(dataset.tasks.map(test => [test.card.task_id,{mark:{value:""}}]));
""" + calculate + """
const empty = calculate();
state.get("a").mark.value = "false_positive";
const partial = calculate();
state.get("b").mark.value = "accurate";
state.get("c").mark.value = "accurate";
console.log(JSON.stringify({empty, partial, complete:calculate()}));
"""
        computation = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, check=True)
        rates = json.loads(computation.stdout)
        self.assertIsNone(rates["empty"]["worst_stratum_misjudgment_rate"])
        self.assertIsNone(rates["partial"]["weighted"])
        self.assertEqual(rates["partial"]["worst_stratum_misjudgment_rate"], 1)
        self.assertEqual(rates["complete"]["worst_stratum_misjudgment_rate"], 0.5)
        self.assertAlmostEqual(rates["complete"]["weighted"], 1 / 3)
        self.assertEqual([group["error_rate"] for group in rates["complete"]["rows"]], [0.5, 0])
