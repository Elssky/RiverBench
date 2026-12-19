"""Load the pinned release and add explicitly scoped synthetic replay inputs."""

from copy import deepcopy
from datetime import timedelta
import json
from math import cos, radians
from pathlib import Path

from benchmark.contracts import require, stamp, utc

FIXTURES = Path(__file__).resolve().parents[1] / "phase2a_data" / "fixtures"
REGIONS = ("de", "us", "cn")
VERSION = "phase2a-data-v2"


def shift(value, *, minutes=0, seconds=0):
    return stamp(utc(value) + timedelta(minutes=minutes, seconds=seconds))


def window(start, end):
    return {"start_utc": start, "end_utc": end}


def local_coordinate(km, origin):
    return {"lat": 0.01, "lon": round(0.01 + (km - origin) * 1000 /
                                     (111_320 * cos(radians(0.01))), 9), "river_km": km}


class SliceSource:
    """SnapshotSource for the 12 released scenarios. Each load returns a fresh copy."""

    def __init__(self):
        self._rows = {}
        for region in REGIONS:
            rows = json.loads((FIXTURES / f"{region}.json").read_text(encoding="utf-8"))
            identifiers = {row["scenario_id"] for row in rows}
            require(len(rows) == len(identifiers) == 4 and not self._rows.keys() & identifiers)
            for row in rows:
                require(row["snapshot_version"] == VERSION)
                require(all(h["clock_source"] == "synthetic_delay" and region != "de"
                            for h in row["hydromet_timeseries"] if h["data_kind"] == "issued_forecast"))
                self._rows[row["scenario_id"]] = row

    @property
    def ids(self):
        return tuple(sorted(self._rows))

    def original(self, scenario_id):
        return deepcopy(self._rows[scenario_id])

    def load(self, scenario_id, snapshot_version):
        row = self.original(scenario_id)
        require(snapshot_version == row["snapshot_version"])
        row["scenario_start_utc"] = row["window"]["start_utc"]
        top = row["waterway_topology"]
        row["waterway_topology"] = [top]
        for node in top["nodes"]:
            node["reach_id"] = row["reach_id"]
        for reach in top["reaches"]:
            reach["corridor_id"] = row["corridor_id"]
            low, high = reach["km_start"], reach["km_end"]
            reach["centerline"] = [local_coordinate(km, low) for km in (low, high)]
        for notice in row["navigation_notices"]:
            notice["corridor_id"] = row["corridor_id"]
        for rule in row["regulation_clauses"]:
            general = rule["corridor_id"] == "CN_INLAND"
            rule["rule_layer"] = "general" if general else "local"
            if general:
                rule["source_corridor_id"] = rule["corridor_id"]
                rule["corridor_id"] = "*"
        return row


OVERLAY_NAMES = {"queue", "closure", "waiting", "construction", "retraction", "clock"}


class ReplaySource:
    """Explicitly versioned synthetic overlays. Original source rows are retained."""

    def __init__(self, source, overlay):
        require(overlay in OVERLAY_NAMES)
        self.source = source
        self.overlay = overlay
        self.version = f"{VERSION}-{overlay}"

    def load(self, scenario_id, snapshot_version):
        require(snapshot_version == self.version)
        row = self.source.load(scenario_id, VERSION)
        row["snapshot_version"] = self.version
        row["ais_tracks"]["snapshot_version"] = self.version
        row["replay_overlay"] = self.overlay
        at = row["as_of_utc"]
        top = row["waterway_topology"][0]
        vessels = row["ais_tracks"]["vessels"]
        if self.overlay == "waiting":
            # Added dispatch destination and an anchored position on the abstract plane.
            vessel = vessels[0]
            profile = vessel["static_versions"][0]
            point = vessel["records"][0]
            time = shift(at, minutes=-1)
            vessel["static_versions"].append({**profile, "version_id": profile["version_id"] + "_DISPATCH",
                "version_seq": 2, "observed_at_utc": time, "available_at_utc": time,
                "declared_dest_node": top["locks"][0]["lock_id"]})
            vessel["records"].append({**point, "observed_at_utc": time, "available_at_utc": time,
                                       "sog_kn": 0, "nav_status": "at_anchor"})
        elif self.overlay == "construction":
            notice = row["navigation_notices"][0]
            require(notice["notice_id"] == "N_JS_1667")
            # Exercise-only scope binding for the published advisory. The
            # underlying release leaves the real authorization chain unresolved.
            row["authority_grants"] = [{
                **{k: notice[k] for k in ("issuing_authority", "legal_basis", "measure_type")},
                "reach_id": row["reach_id"], "available_at_utc": notice["available_at_utc"],
                "scope_note": "synthetic_exercise_only",
            }]
        elif self.overlay == "retraction":
            notice = row["navigation_notices"][0]
            row["notice_events"].append({
                "event_id": "SIM_WITHDRAWAL", "event_seq": 1, "target_version_id": notice["version_id"],
                "op": "retract", "observed_at_utc": at, "available_at_utc": at,
                "clock_source": "synthetic_delay",
            })
        elif self.overlay == "clock":
            point = vessels[0]["records"][-1]
            vessels[0]["records"].append({**point, "observed_at_utc": shift(at, seconds=1),
                                         "available_at_utc": at, "sog_kn": 23})
        else:
            reach = top["reaches"][0]
            lock = top["locks"][0]
            site = top["anchorages"][0]
            if self.overlay == "queue":
                for vessel in vessels:
                    profile = vessel["static_versions"][0]
                    if profile["declared_direction"] != "downstream":
                        vessel["static_versions"].append({
                            **profile, "version_id": profile["version_id"] + "_DISPATCH", "version_seq": 2,
                            "observed_at_utc": at, "available_at_utc": at, "declared_direction": "downstream",
                            "declared_dest_node": lock["lock_id"],
                        })
            row["motion_routes"] = [
                {"vessel_id": vessel["vessel_id"], "arrival_utc": shift(at, minutes=5 * i),
                 "available_at_utc": at, "direction": "downstream",
                 "initial_speed_kn": vessel["records"][-1]["sog_kn"],
                 "initial_anchorage_id": site["anchorage_id"], "speed_basis": "sog",
                 "engine_running": True, "safe_speed_evidence_present": True,
                 "legs": [{"kind": "lock", "facility_id": lock["lock_id"], "reach_id": reach["reach_id"],
                           "from_km": lock["river_km"], "to_km": lock["river_km"],
                           "holding_anchorage_id": site["anchorage_id"]}]}
                for i, vessel in enumerate(vessels)
            ]
            point = next(h for h in row["hydromet_timeseries"] if h["data_kind"] == "issued_forecast")
            interval = {k: v for k, v in point.items() if k != "target_utc"}
            row["hydromet_timeseries"].append({**interval, "run_id": "SIM_PLANNING_WINDOW",
                                             "target_window": window(at, shift(at, minutes=96))})
            if self.overlay == "closure":
                self._closure(row, at, lock)
        return row

    @staticmethod
    def _closure(row, at, lock):
        scope = {"issuing_authority": "SIM_DISPATCH", "legal_basis": "SIM_EXERCISE_ORDER",
                 "measure_type": "closure"}
        reach, km = lock["reach_id"], lock["river_km"]
        row["authority_grants"] = [{**scope, "reach_id": reach, "available_at_utc": at}]
        row["navigation_notices"].append({
            **scope, "notice_id": "SIM_CLOSURE", "version_id": "SIM_CLOSURE_V1", "version_seq": 1,
            "status": "active", "clock_source": "synthetic_delay", "corridor_id": row["corridor_id"],
            "observed_at_utc": at, "available_at_utc": at, "signed_at_utc": at,
            "source_published_at_utc": at, "valid_from_utc": at, "valid_to_utc": shift(at, minutes=95),
            "spatial_scope": {"reach_ids": [reach], "km_start": km, "km_end": km},
            "parameters": {}, "applies_to_vessel_classes": [],
        })
