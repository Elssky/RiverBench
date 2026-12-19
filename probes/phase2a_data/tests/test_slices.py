"""Regression and release checks; run with Python's unittest discovery."""
import hashlib
from datetime import timedelta
from itertools import combinations, pairwise
import json
from math import cos, hypot, radians
from pathlib import Path
from runpy import run_path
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

    def test_gate_scans_markdown_documents(self):
        for path in [*sorted((ROOT / "docs/data").glob("*.md")), HERE / "README.md"]:
            with self.subTest(path=path.name):
                self.assertFalse(any(checked(path).values()))

    def test_gate_scans_dictionary_keys(self):
        keys = {
            "mmsi_patterns": str(234 * 1_000_000 + 567_890),
            "confidential_markers_or_fields": "INTERNAL_CONTROL_" + "RECORD",
            "local_paths": "E:" + r"\github\example",
            "coordinate_risks": "31.123456, 123.123456",
            "credentials": "ghp_" + "example",
        }
        for category, key in keys.items():
            with self.subTest(category=category):
                self.assertGreater(scan({"nested": [{key: None}]})[category], 0)

    def test_gate_detects_credentials_and_key_headers(self):
        for credential in ("ghp_" + "example", "github_pat_" + "example", "sk-" + "example",
                           "-----BEGIN RSA " + "PRIVATE KEY-----"):
            self.assertGreater(scan({"credential": credential})["credentials"], 0)

    def test_gate_covers_repository_prohibited_fields_and_identifier_aliases(self):
        repository_gate = run_path(str(ROOT / "scripts/check_compliance.py"))
        for category, fields in (("confidential_markers_or_fields", repository_gate["FORBIDDEN_FIELDS"]),
                                 ("mmsi_patterns", repository_gate["MMSI_FIELDS"])):
            for field in sorted(fields):
                with self.subTest(field=field):
                    self.assertGreater(scan({field: None})[category], 0)

    def test_gate_detects_integer_valued_floats(self):
        for value in (1e8, 2.3456789e8, 999_999_999.0, -2.3456789e8):
            self.assertGreater(scan({"nested": [{"value": value}]})["mmsi_patterns"], 0)
        for value in (99_999_999.0, 100_000_000.5, 1e9):
            self.assertEqual(scan({"value": value})["mmsi_patterns"], 0)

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

    def test_ais_direction_speed_and_shared_projection(self):
        metres_per_lat_degree = 111_320
        metres_per_lon_degree = metres_per_lat_degree * cos(radians(0.01))
        for scenarios in self.groups.values():
            for case in scenarios:
                reach, = case["waterway_topology"]["reaches"]
                vessels = case["ais_tracks"]["vessels"]
                self.assertEqual(len(vessels), 2)
                anchor = vessels[0]["records"][0]
                family = case["traffic_family_parameters"]
                for ship, expected, direction, cog, node in zip(
                    vessels, family["vessels"], (1, -1), (90, 270),
                    ("downstream_node_id", "upstream_node_id"), strict=True
                ):
                    with self.subTest(scenario=case["scenario_id"], vessel=ship["vessel_id"]):
                        profile, = ship["static_versions"]
                        self.assertEqual(profile["declared_direction"], "downstream" if direction > 0 else "upstream")
                        self.assertEqual(profile["declared_dest_node"], reach[node])
                        for key in ("vessel_class", "loa_m", "beam_m", "draught_m", "air_draught_m"):
                            self.assertEqual(profile[key], expected[key])
                        samples = ship["records"]
                        self.assertEqual(len(samples), 3)
                        for point in samples:
                            self.assertEqual(point["cog_deg"], cog)
                            self.assertEqual(point["sog_kn"], expected["sog_kn"])
                            self.assertEqual(point["cross_track_offset_m"], expected["cross_track_offset_m"])
                            self.assertTrue(reach["km_start"] <= point["river_km"] <= reach["km_end"])
                            self.assertAlmostEqual(
                                (point["lon"] - anchor["lon"]) * metres_per_lon_degree,
                                (point["river_km"] - anchor["river_km"]) * 1000, delta=0.002,
                            )
                            self.assertAlmostEqual(
                                (point["lat"] - anchor["lat"]) * metres_per_lat_degree,
                                point["cross_track_offset_m"] - anchor["cross_track_offset_m"], delta=0.002,
                            )
                        for first, last in pairwise(samples):
                            dt = (timestamp(last["observed_at_utc"]) - timestamp(first["observed_at_utc"])).total_seconds()
                            self.assertEqual(dt, family["sampling_interval_s"])
                            along_m = (last["river_km"] - first["river_km"]) * 1000
                            east_m = (last["lon"] - first["lon"]) * metres_per_lon_degree
                            north_m = (last["lat"] - first["lat"]) * metres_per_lat_degree
                            self.assertGreater(direction * along_m, 0)
                            self.assertGreater(direction * east_m, 0)
                            self.assertEqual(first["sog_kn"], last["sog_kn"])
                            expected_m = first["sog_kn"] * dt * 1852 / 3600
                            for distance in (abs(along_m), hypot(east_m, north_m)):
                                self.assertAlmostEqual(distance, expected_m, delta=expected_m * 0.01)

    def test_basin_windows_and_physical_families_are_independent(self):
        for group, rows in self.groups.items():
            windows = list(self.manifest["historical_windows"].items())
            documented = [bounds for key, bounds in windows if key == group or key.startswith(group + "_")]
            for row in rows:
                self.assertIn(row["window"], documented)
                self.assertEqual(row["traffic_family_parameters"], rows[0]["traffic_family_parameters"])
        for left, right in combinations(self.groups.values(), 2):
            a, b = [rows[0]["traffic_family_parameters"] for rows in (left, right)]
            self.assertNotEqual(a["sampling_interval_s"], b["sampling_interval_s"])
            for key in ("loa_m", "beam_m", "draught_m", "air_draught_m", "sog_kn", "cross_track_offset_m"):
                self.assertTrue({row[key] for row in a["vessels"]}.isdisjoint(row[key] for row in b["vessels"]))
            for first in left:
                for second in right:
                    earlier, later = sorted([first["window"], second["window"]], key=lambda row: row["start_utc"])
                    self.assertGreaterEqual(timestamp(later["start_utc"]) - timestamp(earlier["end_utc"]),
                                            timedelta(hours=72))

    def test_bonn_queue_missing_and_water_quality(self):
        for case in self.groups["de"]:
            self.assertEqual(case["lock_queue_snapshots"], [])
            self.assertEqual(case["origins"]["queue"], "missing")
            water = case["hydromet_timeseries"]
            self.assertTrue(all(row["data_quality_status"] == "suspect" for row in water))
            self.assertTrue(all(row["water_level_uncertainty_m"] is None for row in water))
            latest = max(timestamp(row["observed_at_utc"]) for row in water)
            self.assertGreater((timestamp(case["as_of_utc"]) - latest).total_seconds(), 1800)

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
        self.assertEqual(archive["license_url"], "https://creativecommons.org/licenses/by/4.0/")
        self.assertEqual(read(HERE / "fixtures/de_osm_odbl.json")["license_url"],
                         "https://opendatacommons.org/licenses/odbl/1-0/")
        self.assertEqual(len(archive["records"]), 4)
        us_window = self.manifest["historical_windows"]["us"]
        for row in archive["records"]:
            self.assertIsNone(row["issued_at_utc"])
            self.assertEqual(row["run_utc"], row["init_time_utc"])
            self.assertLess(timestamp(row["run_utc"]), timestamp(row["target_utc"]))
            self.assertTrue(us_window["start_utc"] <= row["target_utc"] < us_window["end_utc"])
            self.assertGreater(row["available_at_utc"], us_window["end_utc"])
        self.assertFalse(any(row.get("run_id", "").startswith("ECMWF") for scenario in self.groups["us"]
                             for row in scenario["hydromet_timeseries"]))

    def test_china_target_boundaries_and_notice(self):
        js, *_, tg = self.groups["cn"]
        self.assertEqual(js["corridor_id"], JIANGSU)
        notice, = js["navigation_notices"]
        self.assertEqual(set(notice), {
            "notice_id", "version_id", "version_seq", "status", "clock_source", "signed_at_utc",
            "observed_at_utc", "source_published_at_utc", "available_at_utc", "valid_from_utc",
            "valid_to_utc", "issuing_authority", "measure_type", "legal_basis", "spatial_scope",
            "superseded_by", "applies_to_vessel_classes", "parameters",
        })
        self.assertCountEqual(notice["applies_to_vessel_classes"], [
            "cargo", "container_feeder", "bulk_carrier", "tanker", "tanker_hazmat",
            "tug_barge_train", "passenger", "engineering", "unknown",
        ])
        self.assertEqual(notice["parameters"]["doc_ref"], "苏航通〔2026〕1667号")
        self.assertIsNone(notice["signed_at_utc"])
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
        self.assertEqual(active_rules(tg["regulation_clauses"], GORGES, "2025-03-19T00:00:00Z",
                                      "2025-05-12T04:00:00Z")[1], "regulatory_version_unverified")

    def test_local_rule_approval_is_distinct_from_version_gap(self):
        for case in self.groups["cn"]:
            corridor, cutoff = case["corridor_id"], case["as_of_utc"]
            with self.subTest(corridor=corridor, scenario=case["scenario_id"]):
                rows = case["regulation_clauses"]
                blocked = [dict(row, approved_by_authority=False) if row["corridor_id"] == corridor else row
                           for row in rows]
                result = active_rules(blocked, corridor, cutoff, cutoff)
                actual = active_rules(rows, corridor, cutoff, cutoff)
                if actual[1] == "regulatory_version_unverified":
                    self.assertEqual(result, actual)
                else:
                    self.assertEqual(result, ([], "regulatory_approval_unverified"))
                    self.assertIsNone(active_rules([*blocked, *rows], corridor, cutoff, cutoff)[1])
                unavailable = [dict(row, available_at_utc="2026-12-20T00:00:00Z") for row in blocked
                               if row["corridor_id"] == corridor]
                self.assertEqual(active_rules(unavailable, corridor, cutoff, cutoff)[1],
                                 "regulatory_version_unverified" if corridor == GORGES else None)

    def test_actual_linkage_evidence_and_blocks(self):
        joins = self.manifest["join_checks"]
        self.assertIn("1W7RH650.000", joins["DE_BONN"]["chart_cells_covering_station_and_bridge"])
        self.assertEqual(joins["DE_BONN"]["osm_feature_categories"], ["bridge", "river"])
        self.assertGreater(joins["DE_BONN"]["observations_in_window"], 0)
        self.assertGreater(joins["US_MARKLAND"]["usgs_points_in_window"], 0)
        self.assertFalse(joins["US_MARKLAND"]["lpms_aggregate_acquired"])
        self.assertEqual(joins["US_MARKLAND"]["original_cwms_points_in_window"], 0)
        self.assertEqual(len(joins["CN_JS_DEMO"]["scenarios"]), 2)
        for row in joins["CN_JS_DEMO"]["scenarios"]:
            self.assertIn("CN03", row["applicable_clause_ids"])
            self.assertEqual(row["matching_notice_refs"], ["苏航通〔2026〕1667号"])
        gap, active = joins["CN_TG_DEMO"]["scenarios"]
        self.assertEqual(gap["applicable_clause_ids"], ["CN01"])
        self.assertEqual(gap["legal_window_status"], "regulatory_version_unverified")
        self.assertEqual(active["applicable_clause_ids"], ["CN01", "CN07"])
        self.assertIsNone(active["legal_window_status"])
        for asset in ("de_pegel_historical", "us_usgs_historical", "us_forecast_historical"):
            self.assertGreater(self.manifest["coverage"][asset]["count"], 0)
            receipts = [row for entry in self.registry["assets"] for row in entry["fetch_attempts"]
                        if row["asset_id"] == asset and row["file"]]
            receipt, = receipts
            self.assertEqual(receipt["http_status"], 200)
            self.assertIn(receipt["file"], self.manifest["server_files"])
        self.assertEqual(self.manifest["coverage"]["de_pegel_old"]["count"], 0)
        assets = {row["asset_id"]: row for row in self.registry["assets"]}
        for held in ("DE_ELWIS", "US_USGS", "US_CWMS", "US_LPMS"):
            self.assertFalse(assets[held]["redistributable_in_repo"])
            self.assertEqual(assets[held]["repository_slices"], [])
