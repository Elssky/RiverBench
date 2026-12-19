"""Architecture §2.5 temporal replay and public protocol regressions."""

from concurrent.futures import ThreadPoolExecutor
from io import StringIO
import json
import unittest

from benchmark.contracts import canonical, digest
from benchmark.sandbox import SandboxSession, serve_stdio
from benchmark.snapshot import MappingSource, archive_publication_utc
from fixtures import (CORRIDOR, REACH, VESSEL, card, event, forecast, golden,
                      hydro, notice, point, profile, regulation, scene, ts, win, witness)


def raw_session(data, task=None, run_id="run_sample"):
    return SandboxSession(MappingSource(data), data["scenario_id"], data["snapshot_version"], task or card(), run_id)


class ToolAssertions(SandboxSession):
    """Flatten fields for the original replay assertions while retaining the real payload."""

    def call(self, tool, arguments):
        result = super().call(tool, arguments)
        return {**result.get("visible_outputs", {}), **result}


def session(data, task=None, run_id="run_sample"):
    return ToolAssertions(MappingSource(data), data["scenario_id"], data["snapshot_version"], task or card(), run_id)


def queue(observed=None, available=None, **extra):
    return {"snapshot_id": "SNAP_01", "version_id": "QUEUE_01", "version_seq": 1, "status": "active",
            "lock_id": "LOCK_01", "observed_at_utc": observed or ts(7, 50), "available_at_utc": available or ts(7, 51),
            "clock_source": "synthetic_delay", "waiting_upstream_count": 4, "waiting_downstream_count": 0,
            "estimated_wait_min": 20, **extra}


class TemporalReplay(unittest.TestCase):
    def test_01_late_observation_and_noninterference(self):
        data = scene()
        records = data["ais_tracks"]["vessels"][0]["records"]
        records.extend([point(ts(7, 20), ts(7, 21)), point(ts(7, 50), ts(8, 5), sog=10)])
        data["hydromet_timeseries"] = [hydro(ts(7, 20), ts(7, 21)), hydro(ts(7, 55), ts(8, 6), 5.8)]
        args = {"vessel_id": VESSEL, "window": win(ts(7), ts(8))}
        first = session(data).call("#2", args)
        self.assertEqual(first["record_count"], 1)
        self.assertEqual(first["sog_stats"]["last"], 8)
        self.assertFalse(first["truncated_by_as_of"])
        records.extend([point(ts(7, 30), ts(8, 10)), point(ts(8, 50), ts(8, 20))])
        self.assertEqual(canonical(first), canonical(session(data).call("#2", args)))
        self.assertTrue(session(data).call("#2", {**args, "window": win(ts(7), ts(9))})["truncated_by_as_of"])
        records.append(point(ts(7, 59)))
        clearance = session(data).call("#9", {"vessel_id": VESSEL, "reach_id": REACH, "ts_utc": ts(8)})
        self.assertEqual(clearance["data_quality_status"], "stale")
        self.assertIsNone(clearance["air_clearance_margin_m"])

    def test_02_unpublished_future_observation_notice_and_run(self):
        data = scene()
        data["ais_tracks"]["vessels"][0]["records"] = [point(ts(8, 30), ts(7, 30))]
        data["navigation_notices"] = [notice("NTC_FUT", ts(8, 10), ts(7, 30), ts(12))]
        data["hydromet_timeseries"] = [forecast("RUN_F2", ts(6), ts(8), ts(8, 15), target=ts(9))]
        sess = session(data)
        self.assertEqual(sess.call("#2", {"vessel_id": VESSEL, "window": win(ts(7), ts(9))})["record_count"], 0)
        self.assertEqual(sess.call("#11", {"target_window": win(ts(7, 30), ts(9))})["active_notice_count"], 0)
        args = {"reach_id": REACH, "window": win(ts(8), ts(10))}
        self.assertEqual(sess.call("#8", args)["records"], [])
        hidden = session(data).call("#8", {**args, "run_id": "RUN_F2"})
        unknown = session(scene()).call("#8", {**args, "run_id": "RUN_OTHER"})
        self.assertEqual(hidden["error_code"], "RUN_NOT_VISIBLE_AT_AS_OF")
        self.assertEqual(hidden["budget_remaining"], unknown["budget_remaining"])

    def test_03_advanced_publication_and_forecast_target(self):
        data = scene()
        data["navigation_notices"] = [notice("NTC_PRE", ts(6, 5), ts(10), ts(14))]
        data["regulation_clauses"] = [regulation("REG_NEW", ts(6), ts(12))]
        data["hydromet_timeseries"] = [
            forecast("RUN_F1", ts(5), ts(6), ts(7), span=win(ts(8), ts(10))),
            forecast("RUN_F2", ts(6), ts(7), ts(8), span=win(ts(8), ts(10)), level=5.8),
        ]
        sess = session(data)
        response = sess.call("#11", {"target_window": win(ts(8), ts(9))})
        self.assertEqual({key: response[key] for key in (
            "active_notices", "active_notice_count", "truncated_by_pagination", "active_set_digest")},
            {"active_notices": [], "active_notice_count": 0, "truncated_by_pagination": False,
             "active_set_digest": digest([])})
        out = sess.call("#11", {"target_window": win(ts(9), ts(12))})
        self.assertEqual([(r["notice_id"], r["status"]) for r in out["active_notices"]], [("NTC_PRE", "active")])
        for query_arg in ({"target_utc": ts(8)}, {"target_window": win(ts(8), ts(10))}):
            self.assertEqual(sess.call("#12", {"corridor_id": CORRIDOR, **query_arg})["rules"], [])
        self.assertEqual(sess.call("#12", {"corridor_id": CORRIDOR, "target_utc": ts(12, 30)})["rules"][0]["doc_ref"], "REG_NEW")
        response = sess.call("#8", {"reach_id": REACH, "window": win(ts(8), ts(10))})
        self.assertEqual(response["forecast_run_meta"]["run_id"], "RUN_F2")
        self.assertEqual(response["forecast_run_meta"]["init_time_utc"], ts(6))
        self.assertEqual(response["forecast_run_meta"]["issued_at_utc"], ts(7))
        self.assertEqual(response["forecast_run_meta"]["available_at_utc"], ts(8))
        self.assertEqual(response["forecast_run_meta"]["target_window"], win(ts(8), ts(10)))
        self.assertEqual(response["extrema"]["max_cross_current_mps"], 0.2)

    def test_04_supersede_cancel_retract_chain(self):
        data = scene()
        data["navigation_notices"] = [
            notice("NTC_OLD", ts(5), ts(6), ts(18)), notice("NTC_NEW", ts(8, 30), ts(8, 30), ts(18)),
            notice("NTC_C", ts(5), ts(6), ts(18)), notice("NTC_R", ts(5), ts(6), ts(18))]
        data["notice_events"] = [
            event("EVT_0", 1, "retract", "NTC_R_V1", ts(7, 59)),
            event("EVT_1", 2, "supersede", "NTC_OLD_V1", ts(8, 30), "NTC_NEW_V1"),
            event("EVT_2", 3, "cancel", "NTC_C_V1", ts(8, 40)),
            event("EVT_3", 4, "create", "NTC_R_V1", ts(7, 59)),
        ]
        for at, expected in ((ts(8), ["NTC_C", "NTC_OLD"]), (ts(8, 35), ["NTC_C", "NTC_NEW"]),
                             (ts(8, 40), ["NTC_NEW"])):
            with self.subTest(at=at):
                out = session(data, card(as_of=at)).call("#11", {})
                self.assertEqual([r["notice_id"] for r in out["active_notices"]], expected)
                self.assertEqual(out["active_notice_count"], len(expected))
        explicit = session(data, card(as_of=ts(8, 40))).call("#11", {"include_superseded": True})
        self.assertEqual([r["notice_id"] for r in explicit["superseded_notices"]], ["NTC_OLD"])

    def test_05_equal_clock_profile_sort_and_half_open_point_queries(self):
        data = scene()
        vessel = data["ais_tracks"]["vessels"][0]
        vessel["records"] = [point(ts(8), ts(8))]
        vessel["static_versions"] = [
            profile("V1", observed_at_utc=ts(7, 50), available_at_utc=ts(7, 55)),
            profile("V2", observed_at_utc=ts(7, 40), available_at_utc=ts(7, 59)),
        ]
        self.assertEqual(session(data).call("#1", {"vessel_id": VESSEL})["version_id"], "V2")
        vessel["static_versions"].extend([profile("V3", available_at_utc=ts(8), version_seq=2),
                                           profile("V4", available_at_utc=ts(8), version_seq=1)])
        data["navigation_notices"] = [notice("NTC_E", ts(5), ts(6), ts(8)), notice("NTC_S", ts(5), ts(8), ts(10))]
        data["regulation_clauses"] = [regulation("REG_E", ts(5), ts(6), ts(8)), regulation("REG_S", ts(5), ts(8), None)]
        sess = session(data)
        self.assertEqual(sess.call("#1", {"vessel_id": VESSEL})["version_id"], "V3")
        self.assertEqual(sess.call("#2", {"vessel_id": VESSEL})["record_count"], 1)
        self.assertEqual([r["notice_id"] for r in sess.call("#11", {"ts_utc": ts(8)})["active_notices"]], ["NTC_S"])
        self.assertEqual([r["clause_id"] for r in sess.call("#12", {"corridor_id": CORRIDOR, "target_utc": ts(8)})["rules"]],
                         ["REG_S"])

    def test_06_post_hoc_revision_and_visible_reanalysis_excluded(self):
        data = scene()
        vessel = data["ais_tracks"]["vessels"][0]
        vessel["static_versions"].append(profile("V2", draught_m=3.8, observed_at_utc=ts(7, 45), available_at_utc=ts(8, 15)))
        vessel["records"].append(point(ts(7, 59)))
        data["hydromet_timeseries"] = [hydro(ts(7, 58)), hydro(ts(7), ts(12), data_kind="post_hoc_reanalysis"),
                                      hydro(ts(7), ts(7, 30), data_kind="post_hoc_reanalysis")]
        sess = session(data)
        self.assertEqual(sess.call("#1", {"vessel_id": VESSEL})["version_id"], "V1")
        self.assertAlmostEqual(sess.call("#9", {"vessel_id": VESSEL, "reach_id": REACH, "ts_utc": ts(8)})["ukc_m"], 1.2)
        args = {"reach_id": REACH, "window": win(ts(7), ts(8))}
        self.assertEqual([r["data_kind"] for r in sess.call("#8", args)["records"]], ["measured"])
        self.assertEqual(sess.call("#8", {**args, "include_kinds": ["post_hoc_reanalysis"]})["error_code"],
                         "FORBIDDEN_DATA_KIND_IN_REPLAY")

    def test_notice_pagination_digest_and_cursor_binding(self):
        data = scene()
        data["navigation_notices"] = [notice(name, ts(5), ts(6), ts(18)) for name in ("NTC_B", "NTC_C", "NTC_A")]
        sess = session(data)
        first = sess.call("#11", {"limit": 2})
        self.assertEqual([r["notice_id"] for r in first["active_notices"]], ["NTC_A", "NTC_B"])
        self.assertTrue(first["truncated_by_pagination"])
        second = sess.call("#11", {"limit": 2, "cursor": first["next_cursor"]})
        self.assertEqual([r["notice_id"] for r in second["active_notices"]], ["NTC_C"])
        self.assertFalse(second["truncated_by_pagination"])
        self.assertEqual(first["active_set_digest"], digest(first["active_notices"] + second["active_notices"]))
        self.assertEqual(first["active_set_digest"], second["active_set_digest"])
        self.assertEqual(second["active_notice_count"], 3)
        self.assertEqual(sess.call("#11", {"limit": 1, "cursor": first["next_cursor"]})["error_code"], "INVALID_CURSOR")
        self.assertEqual(session(data, card(as_of=ts(8, 1))).call("#11", {"limit": 2, "cursor": first["next_cursor"]})
                         ["error_code"], "INVALID_CURSOR")

    def test_publication_and_three_gorges_boundaries(self):
        data = scene()
        corridor = "CORR_CJ_THREE_GORGES"
        data["regulation_clauses"] = [
            regulation("REG_2019", "2019-06-01T15:59:59Z", "2019-06-30T16:00:00Z", "2024-06-30T16:00:00Z", corridor_id=corridor),
            regulation("REG_2025", "2025-03-01T15:59:59Z", "2025-05-12T04:00:00Z", "2030-05-12T04:00:00Z", corridor_id=corridor)]
        args = {"corridor_id": corridor}
        before = session(data, card(as_of="2025-03-01T15:59:58Z"))
        self.assertEqual(before.call("#12", {**args, "target_utc": "2025-05-12T04:00:00Z"})["rules"], [])
        sess = session(data, card(as_of="2025-05-11T12:00:00Z"))
        for target, expected in (("2024-06-30T15:59:59Z", "REG_2019"),
                                 ("2024-06-30T16:00:00Z", None), ("2025-05-12T03:59:59Z", None),
                                 ("2025-05-12T04:00:00Z", "REG_2025"), ("2030-05-12T04:00:00Z", None)):
            out = sess.call("#12", {**args, "target_utc": target})
            if expected is None:
                self.assertIn("regulatory_version_unverified", out["regulatory_issues"])
            else:
                self.assertEqual(out["rules"][0]["doc_ref"], expected)

    def test_causal_position_and_duplicate_anomaly_timestamps(self):
        data = scene()
        data["ais_tracks"]["vessels"][0]["records"] = [point(ts(7), km=100.6), point(ts(7), ts(7, 2), km=100.7),
                                                      point(ts(7, 45), km=100.8)]
        sess = session(data)
        args = {"vessel_id": VESSEL, "ts_utc": ts(7, 10), "interp_mode": "causal_extrapolation"}
        self.assertAlmostEqual(sess.call("#6", args)["river_km"], 100.7)
        stats = sess.call("#3", {"vessel_id": VESSEL, "gap_threshold_s": 2700, "jump_speed_kn": 30, "max_events": 1})
        self.assertEqual(stats["max_gap"]["dt_s"], 2700)
        self.assertEqual(stats["zero_dt_count"], 1)
        track_args = {"vessel_id": VESSEL, "window": win(ts(7, 10), ts(7, 46)), "sample_step_s": 60, "limit": 1}
        page = sess.call("#4", track_args)
        self.assertEqual(page["samples"][0]["lat"], 0)
        self.assertEqual(page["samples"][0]["staleness_s"], 600)
        page2 = sess.call("#4", {**track_args, "cursor": page["sampling_meta"]["next_cursor"]})
        self.assertEqual(page2["samples"][0]["staleness_s"], 660)

    def test_queue_causality_and_staleness(self):
        data = scene()
        data["lock_queue_snapshots"] = [queue(ts(7, 10)), queue(ts(7, 59), ts(8, 10), version_id="NEW")]
        result = session(data).call("#10", {"lock_id": "LOCK_01", "ts_utc": ts(8)})
        self.assertEqual(result["staleness_s"], 3000)
        self.assertEqual(result["data_quality_status"], "stale")

    def test_hydromet_station_grid_weather_and_forecast_coverage(self):
        data = scene()
        data["station_grids"] = [{"station_id": "STA_01", "reach_id": REACH, "start_utc": ts(7), "end_utc": ts(8),
                                  "step_s": 1800, "available_at_utc": ts(6)}]
        data["hydromet_timeseries"] = [hydro(ts(8)), hydro(ts(7)),
                                     forecast("RUN_OLD", ts(4), ts(5), ts(6), span=win(ts(8), ts(10))),
                                     forecast("RUN_SHORT", ts(6), ts(7), ts(8), target=ts(9))]
        data["weather_alerts"] = [{"alert_id": "ALERT_01", "alert_type": "fog", "severity": "moderate",
                                   "issued_at_utc": ts(7), "available_at_utc": ts(7, 1), "valid_from_utc": ts(7),
                                   "valid_to_utc": ts(9), "source": "synthetic", "clock_source": "synthetic_delay"}]
        sess = session(data)
        result = sess.call("#8", {"station_id": "STA_01", "window": win(ts(7), ts(8)),
                                  "include_kinds": ["measured"], "limit": 1})
        self.assertEqual(result["missing_count"], 1)
        self.assertEqual(result["records"][0]["ts_utc"], ts(7))
        self.assertEqual(result["weather_alerts"][0]["alert_type"], "fog")
        result = sess.call("#8", {"station_id": "STA_01", "window": win(ts(8), ts(10))})
        self.assertEqual(result["forecast_run_meta"]["run_id"], "RUN_OLD")

    def test_forecast_window_does_not_bridge_hidden_or_missing_target_intervals(self):
        data = scene()
        data["hydromet_timeseries"] = [
            forecast("RUN_FULL", ts(4), ts(5), ts(6), span=win(ts(8), ts(10))),
            forecast("RUN_GAP", ts(5), ts(6), ts(7), span=win(ts(8), ts(8, 30))),
            forecast("RUN_GAP", ts(5), ts(6), ts(7), span=win(ts(9, 30), ts(10))),
            forecast("RUN_GAP", ts(5), ts(6), ts(8, 10), span=win(ts(8, 30), ts(9, 30))),
        ]
        result = session(data).call("#8", {"reach_id": REACH, "window": win(ts(8), ts(10))})
        self.assertEqual(result["forecast_run_meta"]["run_id"], "RUN_FULL")
        self.assertEqual(archive_publication_utc("2025-03-01"), "2025-03-01T15:59:59Z")

    def test_future_clearance_uses_visible_forecast_and_quality_is_per_component(self):
        data = scene()
        data["ais_tracks"]["vessels"][0]["records"] = [point(ts(8))]
        data["hydromet_timeseries"] = [hydro(ts(8), level=4.5),
            forecast("RUN_VISIBLE", ts(5), ts(6), ts(7), target=ts(9), level=6.2)]
        del data["waterway_topology"][0]["bridges"][0]["deck_bottom_elev_m"]
        output = session(data).call("#9", {"vessel_id": VESSEL, "reach_id": REACH, "ts_utc": ts(9)})
        self.assertEqual(output["forecast_run_id"], "RUN_VISIBLE")
        self.assertEqual(output["data_quality_status"], "missing")
        self.assertAlmostEqual(output["ukc_m"], 2.2)
        self.assertIsNone(output["air_clearance_margin_m"])


class SandboxProtocol(unittest.TestCase):
    def test_zero_budget_replay_priority_and_isolation(self):
        data = scene()
        sess = session(data, card(fields=[]))
        args = {"level": "L1", "payload": {"answers": {}}, "idempotency_key": "request"}
        for _ in range(9):
            self.assertEqual(sess.call("#1", {"vessel_id": VESSEL})["status"], "ok")
        receipt = sess.call("#14", args)
        self.assertEqual(receipt["budget_remaining"]["tool_call_budget"], 0)
        self.assertEqual(sess.call("#14", args), {**receipt, "idempotent_replay": True,
                                                 "visible_outputs": {**receipt["visible_outputs"], "idempotent_replay": True}})
        self.assertEqual(sess.call("#14", {**args, "idempotency_key": "other"})["error_code"], "SUBMISSION_CONFLICT")
        self.assertEqual(sess.call("#13", {})["error_code"], "SESSION_LOCKED")
        separate = session(data, run_id="separate")
        self.assertEqual(separate.call("#1", {"vessel_id": VESSEL})["budget_remaining"]["tool_call_budget"], 9)

    def test_concurrent_replay_is_linearizable(self):
        sess = session(scene())
        args = {"level": "L1", "payload": {"answers": {}}}
        with ThreadPoolExecutor(4) as pool:
            responses = list(pool.map(lambda _: sess.call("#14", args), range(8)))
        self.assertEqual(sum(not r["idempotent_replay"] for r in responses), 1)
        self.assertEqual(len({r["submission_id"] for r in responses}), 1)

    def test_call_and_scan_budget_atomic_abort(self):
        data = scene()
        data["ais_tracks"]["vessels"][0]["records"] = [point(ts(7)) for _ in range(2001)]
        sess = session(data)
        result = sess.call("#2", {"vessel_id": VESSEL})
        self.assertEqual(result["error_code"], "RECORD_SCAN_BUDGET_EXHAUSTED")
        self.assertEqual(result["budget_remaining"], {"record_scan_budget": 2000, "tool_call_budget": 10, "validation_budget": 5})
        for _ in range(10):
            sess.call("#1", {"vessel_id": VESSEL})
        self.assertEqual(sess.call("#14", {"level": "L1", "payload": {"answers": {}}})["error_code"],
                         "TOOL_CALL_BUDGET_EXHAUSTED")

    def test_validation_budget_and_mode_priority(self):
        sess = session(scene(), card("L3", "with_preview"))
        for idx in range(5):
            tool, args = ("#14", {"level": "L1", "payload": {}}) if idx % 2 else ("#13", {"horizon_min": 361, "control_plan": []})
            result = sess.call(tool, args)
            self.assertEqual(result["error_code"], "LEVEL_MISMATCH" if idx % 2 else "INVALID_ARGUMENT")
            self.assertEqual(result["budget_remaining"]["validation_budget"], 4 - idx)
        self.assertEqual(sess.call("#14", {"level": "L3", "payload": {"actions": [], "schedule_status": "safe_hold_only"}})
                         ["error_code"], "VALIDATION_BUDGET_EXHAUSTED")
        self.assertEqual(session(scene(), card("L3")).call("#13", {})["error_code"], "TOOL_DISABLED_BY_MODE")

    def test_empty_and_vessel_containment(self):
        data = scene()
        sess = session(data)
        empty = sess.call("#2", {"vessel_id": VESSEL})
        self.assertEqual(empty["record_count"], 0)
        self.assertEqual(len(empty["nav_status_dist"]), 6)
        self.assertTrue(all(x == 0 for x in empty["nav_status_dist"].values()))
        self.assertIsNone(empty["sog_stats"])
        args = {"center_reach_id": REACH, "center_km": 100.8, "radius_km": 1, "ts_utc": ts(8),
                "reference_vessel_id": VESSEL}
        no_vessel = sess.call("#7", args)
        self.assertEqual(no_vessel["nearby_vessel_count"], 0)
        self.assertIsNone(no_vessel["min_separation_m"])
        data["ais_tracks"]["vessels"][0]["records"].append(point(ts(7, 59), km=101.2))
        data["ais_tracks"]["vessels"].append({"vessel_id": "VES_02", "records": [point(ts(8))]})
        result = session(data).call("#7", args)
        anchor = next(z for z in result["nearby_zones"] if z["zone_id"] == "ANC_UP")
        self.assertEqual(anchor["contained_vessel_ids"], ["VES_02"])
        self.assertFalse(anchor["reference_vessel_contained"])
        self.assertAlmostEqual(result["vessel_density_per_km"], 1/1.8)
        self.assertIsNone(session(data).call("#7", {**args, "radius_km": 0})["vessel_density_per_km"])

    def test_response_card_and_trace_label_leakage(self):
        data = scene()
        data["gold_delay"] = 23
        data["ais_tracks"]["vessels"][0]["static_versions"][0]["is_benign_control"] = True
        row = notice("NTC_SAMPLE", ts(5), ts(6), ts(10))
        row["parameters"].update(delay_ref=56, shortcut_hint="classification", max_speed_kn=8)
        data["navigation_notices"] = [row]
        task = {**card(), "subtype": "benign", "weights": [0.5]}
        sess = session(data, task)
        for num, args in (("#1", {"vessel_id": VESSEL}), ("#11", {}), ("#5", {"reach_ids": [REACH]})):
            self.assertEqual(sess.call(num, args)["status"], "ok")
        error = sess.call("#1", {"vessel_id": "gold_restricted_string"})
        self.assertEqual(error["error_code"], "PUBLIC_DATA_REJECTED")
        trace = canonical([sess.card, sess.audit()["trace"], error]).decode()
        for field in ("gold_", "is_benign_control", "shortcut_hint", "subtype", "delay_ref", "weights"):
            self.assertNotIn(field, trace)

    def test_parameter_boundaries_and_mcp_surface(self):
        sess = session(scene())
        self.assertEqual(sess.call("#1", {"vessel_id": VESSEL, "as_of_utc": ts(9)})["error_code"], "INVALID_ARGUMENT")
        self.assertEqual(sess.call("#6", {"lat": 0, "lon": 0, "ts_utc": "2026-06-15T08:00:00+00:00"})
                         ["error_code"], "INVALID_ARGUMENT")
        self.assertEqual(sess.call("#5", {"km_range": [1, 200]})["error_code"], "RANGE_LIMIT_EXCEEDED")
        requests = [{"jsonrpc": "2.0", "method": "initialize", "id": 1},
                    {"jsonrpc": "2.0", "method": "tools/list", "id": 2},
                    {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "query_vessel_profile",
                                                                     "arguments": {"vessel_id": VESSEL}}, "id": 3}]
        stdin = StringIO("\n".join(map(json.dumps, requests)))
        stdout = StringIO()
        serve_stdio(sess, stdin, stdout)
        _, listed, called = map(json.loads, stdout.getvalue().splitlines())
        self.assertEqual(len(listed["result"]["tools"]), 13)
        self.assertEqual(json.loads(called["result"]["content"][0]["text"])["status"], "ok")

    def test_preview_only_returns_visible_fields(self):
        data, _ = golden()
        task = card("L3", "with_preview", ts(6))
        result = session(data, task).call("#13", {"control_plan": witness(), "horizon_min": 120})
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual(result["visible_conflict_count"], 0)
        self.assertEqual(result["pinned_forecast_run_id"], "RUN_HYD_0600")
        self.assertGreater(result["sim_steps_used"], 0)
        self.assertNotIn("delay_ref", result)
        self.assertNotIn("utility_score", result)
