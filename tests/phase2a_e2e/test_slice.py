from collections import Counter
from fractions import Fraction
from html.parser import HTMLParser
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from benchmark.contracts import L2_REASONS
from benchmark.queries import NAMES
from benchmark.runner import RuleBaselineRunner
from benchmark.sandbox import SandboxSession, public_task_card
from benchmark.snapshot import public_value
from scripts.check_compliance import check

from probes.phase2a_e2e.audit import HERE, annotator, collect, dumps, markdown
from probes.phase2a_e2e.pipeline import open_session, source_for
from probes.phase2a_e2e.regressions import TIME_CHECKS, split_audit
from probes.phase2a_e2e.source import SliceSource, VERSION, shift, window
from probes.phase2a_e2e.tasks.catalog import build_cases, read_cases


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
        layers = {"numeric": "E3", "mirror": "E2", "wrong_entity": "E2", "notice_digest": "E2",
                  "missing_grounding": "E2", "false_alarm": "E3", "invented_passage": "E4",
                  "overlap": "E4", "above_cap": "E4", "omission": "E4", "closure_transit": "E4"}
        for row in self.tasks:
            with self.subTest(task=row["public_task_card"]["task_id"]):
                self.assertTrue(row["reference"]["verdict"]["passed"])
                self.assertTrue(row["adversaries"])
                for attack in row["adversaries"]:
                    self.assertFalse(attack["verdict"]["passed"])
                    self.assertEqual(attack["verdict"]["error_layer"], layers[attack["kind"]])
                    self.assertEqual(attack["trace"][-1]["tool_name"], NAMES[13])
                    self.assertEqual(attack["trace"][-1]["status"], "ok")

    def test_l3_device_constraints_closure_and_exact_fraction(self):
        queue, hold = self.tasks[-2:]
        self.assertEqual(queue["reference"]["verdict"]["delay"], 35)
        self.assertEqual(queue["positive_utility_example"]["verdict"]["utility_score"], Fraction(20, 29))
        self.assertEqual(queue["positive_utility_example"]["verdict"]["delay"], 40)
        floor = next(a["verdict"] for a in queue["adversaries"] if a["kind"] == "above_cap")
        self.assertEqual((floor["hard_gate"], floor["utility_score"], floor["codes"]),
                         (1, 0, ("DELAY_CAP_EXCEEDED",)))
        self.assertIn("CLOSURE_VIOLATION", hold["adversaries"][0]["verdict"]["codes"])
        self.assertIn("SAFE_HOLD_RESIDENCY_VIOLATION", hold["adversaries"][1]["verdict"]["codes"])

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

    def test_split_fails_closed_with_original_lineage(self):
        result = split_audit(self.source, self.cases)
        self.assertFalse(result["within_limit"])
        self.assertEqual((result["max_component_ratio"], result["task_ratio"]), (1, 1))
        self.assertEqual(result["errors"], ("SPLIT_DEGENERACY_FAILURE",))
        self.assertEqual(result["forced_dev_eval_errors"], ("SPLIT_DEGENERACY_FAILURE", "SPLIT_LEAKAGE"))
        self.assertEqual(result["edge_counts"]["overlapping_utc_window"], 66)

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
        rows = json.loads(parser.payload)["tasks"]
        self.assertEqual(len(rows), 13)
        for row in rows:
            public_value(row["card"], scan_numeric_ids=True)
            self.assertTrue(row["baseline"]["trace"])
            self.assertIn("submission", row["baseline"])
