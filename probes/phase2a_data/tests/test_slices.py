"""Regression and release checks; run with Python's unittest discovery."""
import hashlib
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

from build import observation_join
from gate import checked, scan, timestamp
from laws import GORGES, JIANGSU, active_rules


def read(path):
    return json.loads(path.read_bytes())


class SliceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = read(ROOT / "docs/data/manifest_phase2a.json")
        cls.registry = read(ROOT / "docs/data/asset_license_registry.json")
        cls.groups = {group: read(HERE / "fixtures" / f"{group}.json") for group in ("de", "us", "cn")}

    def test_manifest_exact_hashes_and_sizes(self):
        recorded = {row["path"]: row for row in self.manifest["repository_files"]}
        actual = {path.relative_to(ROOT).as_posix(): path for path in (HERE / "fixtures").iterdir() if path.is_file()}
        self.assertEqual(recorded.keys(), actual.keys())
        for name, path in actual.items():
            data = path.read_bytes()
            self.assertEqual(len(data), recorded[name]["bytes"])
            self.assertLess(len(data), 5_000_000)
            self.assertEqual(hashlib.sha256(data).hexdigest(), recorded[name]["sha256"])
        self.assertLess(sum(e["bytes"] for e in recorded.values()), 2_000_000)

    def test_release_gate(self):
        for row in self.manifest["repository_files"]:
            self.assertEqual(checked(ROOT / row["path"]), row["outbound_scan"])
            self.assertFalse(any(row["outbound_scan"].values()))
        self.assertFalse(any(scan(self.manifest).values()))
        self.assertFalse(any(scan(self.registry).values()))
        self.assertGreater(scan({"detail": str(234 * 1_000_000 + 567_890)})["mmsi_patterns"], 0)
        self.assertGreater(scan({"detail": "C:" + r"\Users\example"})["local_paths"], 0)
        self.assertGreater(scan({"internal" + "_control_record": None})["confidential_markers_or_fields"], 0)
        self.assertGreater(scan({"detail": "31.123456, 123.123456"})["coordinate_risks"], 0)
        self.assertGreater(scan({"gold_value": True})["hidden_fields"], 0)
        self.assertGreater(scan({"source_utc": "2026-12-19T00:00:00+00:00"})["utc_errors"], 0)
        self.assertGreater(scan({"source_utc": "2026-02-30T00:00:00Z"})["utc_errors"], 0)

    def test_groups_load_and_align(self):
        identifiers = set()
        vessels = set()
        for group, scenarios in self.groups.items():
            self.assertEqual(len(scenarios), 4)
            for case in scenarios:
                self.assertNotIn(case["scenario_id"], identifiers)
                identifiers.add(case["scenario_id"])
                cutoff = timestamp(case["as_of_utc"])
                start = timestamp(case["window"]["start_utc"])
                stop = timestamp(case["window"]["end_utc"])
                self.assertTrue(start <= cutoff < stop)
                topology = case["waterway_topology"]
                self.assertEqual(topology["version_id"], topology["topology_version"])
                self.assertEqual(topology["reaches"][0]["reach_id"], case["reach_id"])
                self.assertEqual(case["ais_tracks"]["scenario_id"], case["scenario_id"])
                self.assertEqual(case["ais_tracks"]["snapshot_version"], case["snapshot_version"])
                for vessel in case["ais_tracks"]["vessels"]:
                    self.assertRegex(vessel["vessel_id"], r"^VES_[A-Za-z0-9_-]+$")
                    self.assertNotIn(vessel["vessel_id"], vessels)
                    vessels.add(vessel["vessel_id"])
                    for point in vessel["records"]:
                        self.assertEqual(point["mapped_reach_id"], case["reach_id"])
                    for row in vessel["records"] + vessel["static_versions"]:
                        self.assertLessEqual(timestamp(row["observed_at_utc"]), cutoff)
                        self.assertLessEqual(timestamp(row["available_at_utc"]), cutoff)
                self.assertTrue(case["hydromet_timeseries"])
                for row in case["hydromet_timeseries"]:
                    self.assertEqual(row["datum_name"], topology["datum_name"])
                    self.assertEqual(row["reach_id"], case["reach_id"])
                    self.assertLessEqual(timestamp(row["available_at_utc"]), cutoff)
                    if row["data_kind"] == "issued_forecast":
                        self.assertNotIn("observed_at_utc", row)
                        init, issued, seen, target = map(timestamp, (
                            row["init_time_utc"], row["issued_at_utc"], row["available_at_utc"], row["target_utc"]))
                        self.assertTrue(init <= issued <= seen <= cutoff < target < stop)
                    else:
                        self.assertTrue(start <= timestamp(row["observed_at_utc"]) <= cutoff)
                        if group == "de":
                            self.assertEqual(row["clock_source"], "post_hoc_archived")
                for queue in case["lock_queue_snapshots"]:
                    self.assertIn(queue["lock_id"], {lock["lock_id"] for lock in topology["locks"]})
                    self.assertLessEqual(timestamp(queue["observed_at_utc"]), cutoff)
                    self.assertLessEqual(timestamp(queue["available_at_utc"]), cutoff)

    def test_dual_cutoff_and_reach_match(self):
        start = "2026-12-19T00:00:00Z"
        end = "2026-12-19T02:00:00Z"
        cutoff = "2026-12-19T01:00:00Z"
        visible = dict(reach_id="R", observed_at_utc=cutoff, available_at_utc=cutoff)
        wrong_reach = dict(visible, reach_id="OTHER")
        unavailable = dict(visible, available_at_utc=end)
        future = dict(visible, observed_at_utc=end)
        future_in_window = dict(visible, observed_at_utc="2026-12-19T01:01:00Z")
        rows = [visible, wrong_reach, unavailable, future, future_in_window]
        self.assertEqual(observation_join(rows, as_of=cutoff, start=start, end=end, reach="R"), [visible])

    def test_archived_run_cannot_be_used_as_issued_forecast(self):
        archive = read(HERE / "fixtures/us_single_run_archive.json")
        self.assertEqual(archive["data_kind"], "archived_single_run")
        self.assertEqual(len(archive["records"]), 4)
        for row in archive["records"]:
            self.assertIsNone(row["issued_at_utc"])
            self.assertEqual(row["run_utc"], row["init_time_utc"])
            self.assertLess(timestamp(row["run_utc"]), timestamp(row["target_utc"]))
        self.assertFalse(any(row.get("run_id", "").startswith("ECMWF") for scenario in self.groups["us"]
                             for row in scenario["hydromet_timeseries"]))

    def test_china_target_boundaries_and_notice(self):
        js, *_, tg = self.groups["cn"]
        self.assertEqual(js["corridor_id"], JIANGSU)
        notice, = js["navigation_notices"]
        self.assertIn(js["reach_id"], notice["spatial_scope"]["reach_ids"])
        self.assertLessEqual(timestamp(notice["valid_from_utc"]), timestamp(js["as_of_utc"]))
        self.assertGreater(timestamp(notice["valid_to_utc"]), timestamp(js["as_of_utc"]))
        self.assertEqual(tg["corridor_id"], GORGES)
        expected = [
            ("2019-06-30T16:00:00Z", "CN06"),
            ("2024-06-30T15:59:59Z", "CN06"),
            ("2024-06-30T16:00:00Z", None),
            ("2025-05-12T03:59:59Z", None),
            ("2025-05-12T04:00:00Z", "CN07"),
            ("2030-05-12T04:00:00Z", None),
        ]
        for target, clause in expected:
            found, error = active_rules(tg["regulation_clauses"], GORGES, tg["as_of_utc"], target)
            self.assertEqual([entry["clause_id"] for entry in found if entry["corridor_id"] == GORGES],
                             [clause] if clause else [])
            self.assertEqual(error, None if clause else "regulatory_version_unverified")
        hidden = [dict(row, approved_by_authority=False) for row in tg["regulation_clauses"]]
        self.assertEqual(active_rules(hidden, GORGES, tg["as_of_utc"], tg["as_of_utc"])[0], [])
        self.assertEqual(active_rules(tg["regulation_clauses"], GORGES, "2025-03-19T00:00:00Z",
                                      "2025-05-12T04:00:00Z")[1], "regulatory_version_unverified")

    def test_actual_linkage_evidence_and_blocks(self):
        joins = self.manifest["join_checks"]
        self.assertIn("1W7RH650.000", joins["DE_BONN"]["chart_cells_covering_station_and_bridge"])
        self.assertEqual(joins["DE_BONN"]["osm_feature_categories"], ["bridge", "river"])
        self.assertGreater(joins["DE_BONN"]["observations_in_window"], 0)
        self.assertGreater(joins["US_MARKLAND"]["usgs_points_in_window"], 0)
        self.assertFalse(joins["US_MARKLAND"]["lpms_aggregate_acquired"])
        self.assertEqual(joins["US_MARKLAND"]["cwms_points_in_window"], 0)
        self.assertEqual(len(joins["CN_JS_DEMO"]["scenarios"]), 2)
        for row in joins["CN_JS_DEMO"]["scenarios"]:
            self.assertIn("CN03", row["applicable_clause_ids"])
            self.assertEqual(row["matching_notice_refs"], ["苏航通〔2026〕1667号"])
        for row in joins["CN_TG_DEMO"]["scenarios"]:
            self.assertIn("CN07", row["applicable_clause_ids"])
            self.assertIsNone(row["legal_window_status"])
        self.assertEqual(self.manifest["coverage"]["de_pegel_old"]["count"], 0)
        assets = {row["asset_id"]: row for row in self.registry["assets"]}
        for held in ("DE_ELWIS", "US_USGS", "US_CWMS", "US_LPMS"):
            self.assertFalse(assets[held]["redistributable_in_repo"])
            self.assertEqual(assets[held]["repository_slices"], [])
