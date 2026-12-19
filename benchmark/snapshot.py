"""Materialize a public replay snapshot before processing any tool calls."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
import math
import re
from typing import Mapping, Protocol

from .contracts import VESSEL_PATTERN, require, utc, validate_clocks, window

VERSION = "version_id version_seq observed_at_utc available_at_utc clock_source status"
FIELDS = {
    "profile": VERSION + " vessel_class loa_m beam_m draught_m air_draught_m hazmat_declared "
                         "declared_direction declared_dest_node static_eta_utc retracted_by_event_id",
    "ais": "observed_at_utc available_at_utc clock_source lat lon sog_kn stw_kn speed_basis cog_deg "
           "heading_deg rot_deg_per_min nav_status mapped_reach_id river_km cross_track_offset_m",
    "topology": VERSION + " topology_version effective_from_utc effective_to_utc datum_name",
    "nodes": "node_id reach_id river_km lat lon",
    "reaches": "reach_id km_start km_end maintained_depth_m reference_zero_level_datum_m "
               "min_reach_ukc_m dynamic_squat_allowance_m corridor_id zone_type max_occupancy "
               "max_speed_kn min_speed_kn branch_id one_way alternating_direction",
    "bridges": "bridge_id reach_id river_km deck_bottom_elev_m required_safety_margin_m "
               "navigable_span_width_m lateral_safety_margin_m",
    "locks": "lock_id reach_id river_km length_m width_m sill_elev_m min_sill_ukc_m cycle_duration_min "
             "clearance_buffer_min max_vessels_per_lockage allow_hazmat_mixing longitudinal_safety_gap_m "
             "lateral_margin_m",
    "anchorages": "anchorage_id reach_id km_start km_end max_berths hazmat_allowed",
    "zones": "zone_id zone_type reach_id km_start km_end",
    "queue": VERSION + " snapshot_id lock_id waiting_upstream_count waiting_downstream_count estimated_wait_min",
    "hydro": "station_id reach_id data_kind observed_at_utc available_at_utc clock_source datum_name "
             "gauge_zero_to_datum_m gauge_reading_m water_level_datum_m water_level_uncertainty_m "
             "flow_velocity_mps cross_current_mps visibility_m visibility_source wind_speed_mps "
             "data_quality_status run_id model_version init_time_utc issued_at_utc target_utc",
    "alert": "alert_id alert_type severity issued_at_utc available_at_utc valid_from_utc valid_to_utc "
             "source clock_source station_id reach_id",
    "notice": VERSION + " notice_id corridor_id signed_at_utc source_published_at_utc valid_from_utc "
               "valid_to_utc issuing_authority measure_type legal_basis superseded_by",
    "rule": VERSION + " clause_id corridor_id doc_ref source_doc article_ref signed_at_utc "
            "source_published_at_utc effective_from_utc effective_to_utc approved_by_authority "
            "approval_authority approval_ref topic summary_text rule_strength rule_layer "
            "applies_to_all_non_exempt_vessels speed_basis_policy sog_stw_conflict_policy "
            "missing_safe_speed_evidence_policy overlapping_zones_rule flow_eps_mps near_slack_water_rule "
            "current_direction_predicate sino_russian_border_waters_excluded border_waters_treaty_override "
            "imminent_danger_departure_allowed",
    "zone_rule": "zone_type max_speed_kn against_current_min_speed_kn with_current_min_speed_kn "
                 "drifting_with_stopped_engine_banned unknown_propulsion_policy note",
    "event": "event_id event_seq target_version_id op superseding_version_id observed_at_utc available_at_utc clock_source",
}
NOTICE_PARAMETERS = ("max_speed_kn min_speed_kn max_draught_m direction branch_id "
                     "visibility_threshold_m affected_clause_ids max_cross_current_mps "
                     "doc_ref public_area requires_caution")
AUXILIARY_FIELDS = {
    "universal_obligations": "max_speed_kn drifting_with_stopped_engine_banned inherited_by_all_zone_types",
    "predicates": "small_vessel_default adjacent_outer_allowed_iff "
                  "faster_hazmat_small_sea_ship_lane_right_edge_allowed_iff lane_center_permitted_by_art14",
    "spatial_scope": "reach_ids reach_id corridor_id km_start km_end",
}
SAFE_STRING = re.compile(
    r"gold[_ -]|witness[_ -]|is_benign_control|benign[_ -]control|"
    r"delay_fcfs|delay_ref|utility_score|scoring_weight|shortcut_hint|raw_mmsi|author_eval_record|"
    r"(?:[A-Za-z]:[\\/]|\\\\|/(?:home|Users|tmp|var|mnt)/)|"
    r"(?<![A-Za-z0-9])[0-9]{9}(?![A-Za-z0-9])|(?:ghp_|github_pat_|sk-)[A-Za-z0-9_-]+|"
    r"BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY|\[(?:内部管制|保密通航管控)原文\]",
    re.IGNORECASE,
)
STATES = {"active", "superseded", "cancelled", "retracted", "expired"}
TERMINAL = {"supersede": "superseded", "cancel": "cancelled", "retract": "retracted"}
OP_RANK = {"create": 0, "amend": 1, "supersede": 2, "cancel": 2, "retract": 2}


def archive_publication_utc(day):
    """Normalize an official date-only publication at 23:59:59 UTC+8."""
    require(isinstance(day, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day))
    return f"{date.fromisoformat(day).isoformat()}T15:59:59Z"


def public_value(value, *, scan_numeric_ids=False):
    """Reject marked private values and accept JSON values on projected fields."""
    if isinstance(value, str):
        require(not SAFE_STRING.search(value), "PUBLIC_DATA_REJECTED")
    elif isinstance(value, list):
        for item in value:
            public_value(item, scan_numeric_ids=scan_numeric_ids)
    elif isinstance(value, dict):
        for key, item in value.items():
            require(key not in {"ground_truth", "truth", "private_gold", "subtype"}, "PUBLIC_DATA_REJECTED")
            public_value(key)
            public_value(item, scan_numeric_ids=scan_numeric_ids)
    else:
        require(value is None or type(value) in (bool, int) or
                (type(value) is float and math.isfinite(value)), "PUBLIC_DATA_REJECTED")
        if scan_numeric_ids and type(value) in (int, float):
            require(not (100_000_000 <= value <= 999_999_999 and value == int(value)), "PUBLIC_DATA_REJECTED")
    return value


def fields(row, names):
    return {name: row[name] for name in names.split() if name in row}


def project(row, names):
    # Scalar fields never forward nested objects from source rows.
    return {name: value for name, value in fields(row, names).items()
            if not isinstance(value, (dict, list))}


def strings(row, name):
    value = row.get(name, [])
    require(isinstance(value, list) and all(isinstance(item, str) for item in value))
    return list(value)


def nested(row, name, names, list_fields=()):
    obj = row.get(name, {})
    return project(obj, names) | {key: strings(obj, key) for key in list_fields if key in obj}


def interval(start, end, target, until=None):
    """Point membership or nonempty half-open interval overlap."""
    return ((start <= target if until is None else start < until)
            and (end is None or target < end))


def applies(row, prefix, target, until=None):
    end = row.get(f"{prefix[1]}_utc")
    return interval(utc(row[f"{prefix[0]}_utc"]), utc(end) if end else None, target, until)


VALID = ("valid_from", "valid_to")
EFFECTIVE = ("effective_from", "effective_to")


def version_key(row):
    return (utc(row["available_at_utc"]), utc(row["observed_at_utc"]),
            utc(row.get("effective_from_utc") or row["observed_at_utc"]),
            row.get("version_seq", 0), row.get("version_id", ""))


def latest(rows, identity):
    selected = {}
    for row in rows:
        key = row[identity]
        if key not in selected or version_key(row) > version_key(selected[key]):
            selected[key] = row
    return list(selected.values())


def forecast_key(row):
    return (utc(row["available_at_utc"]), utc(row["issued_at_utc"]),
            utc(row["init_time_utc"]), row["run_id"])


def target_bounds(row):
    if "target_utc" in row:
        return utc(row["target_utc"]), None
    return window(row["target_window"])


def hydro_time(row):
    if row["data_kind"] == "issued_forecast":
        return target_bounds(row)[0]
    return utc(row["observed_at_utc"])


def water_level_in_datum(row):
    level = row.get("water_level_datum_m")
    if level is not None:
        return Fraction(str(level))
    gauge, offset = row.get("gauge_reading_m"), row.get("gauge_zero_to_datum_m")
    if gauge is not None and offset is not None:
        return Fraction(str(gauge)) + Fraction(str(offset))
    return None


def forecast_hits(row, start, end=None):
    target, until = target_bounds(row)
    if until is None:
        return target == start if end is None else start <= target <= end
    return interval(target, until, start, end)


def forecast_covers(records, start, end):
    if not any(forecast_hits(row, start, end) for row in records):
        return False
    targets = [target_bounds(row) for row in records]
    segments = sorted((left, right) for left, right in targets if right is not None)
    if not segments:
        return min(t for t, _ in targets) <= start and max(t for t, _ in targets) >= end
    reached = start
    for left, right in segments:
        if left <= reached < right:
            reached = right
    return reached >= end


class SnapshotSource(Protocol):
    """Trusted adapter returning normalized public-only data for one version.

    Rows follow §2. Adapter extensions supply station grids, reach geometry and
    authority grants. The offline evaluator loads author records independently.
    """

    def load(self, scenario_id: str, snapshot_version: str) -> Mapping:
        ...


@dataclass(frozen=True)
class MappingSource:
    data: Mapping

    def load(self, scenario_id, snapshot_version):
        require(self.data["scenario_id"] == scenario_id
                and self.data["snapshot_version"] == snapshot_version)
        return self.data


class Timeline:
    def __init__(self, records):
        self.records = tuple(sorted(records, key=lambda row: (
            utc(row["observed_at_utc"]), utc(row["available_at_utc"]),
            row.get("version_seq", 0), row.get("version_id", ""))))
        self.times = tuple(utc(row["observed_at_utc"]) for row in self.records)

    def bounds(self, start, end):
        lo, hi = bisect_left(self.times, start), bisect_right(self.times, end)
        return lo, max(lo, hi)

    def tail(self, end, count=1):
        stop = bisect_right(self.times, end)
        return self.records[max(0, stop - count):stop]


class VisibleSnapshot:
    def __init__(self, source: SnapshotSource, scenario_id, as_of_utc, snapshot_version):
        self.as_of = utc(as_of_utc)
        self.identity = (scenario_id, as_of_utc, snapshot_version)
        public_value(list(self.identity))
        data = source.load(scenario_id, snapshot_version)
        self.start = utc(data["scenario_start_utc"])
        self.hidden_count = 0
        ais = data.get("ais_tracks", {})
        self.profiles, self.tracks = {}, {}
        versions = []
        for vessel in ais.get("vessels", []):
            vid = vessel["vessel_id"]
            require(VESSEL_PATTERN.fullmatch(vid) and len(vid) <= 64)
            self.profiles[vid] = self._rows(vessel.get("static_versions", []), "profile")
            self.tracks[vid] = Timeline(self._rows(vessel.get("records", []), "ais"))
            versions.extend(self.profiles[vid])
        self.topologies = self._rows(data.get("waterway_topology", []), "topology")
        self.queues = self._rows(data.get("lock_queue_snapshots", []), "queue")
        legal = data.get("regulations_and_notices", data)
        self.notices = self._rows(legal.get("navigation_notices", []), "notice")
        self.rules = self._rows(legal.get("regulation_clauses", []), "rule")
        versions.extend(self.topologies + self.queues + self.rules)
        self._replay(versions, [*ais.get("version_events", []), *data.get("version_events", []),
                                *legal.get("version_events", [])] if legal is not data else
                               [*ais.get("version_events", []), *data.get("version_events", [])])
        self._replay(self.notices, legal.get("notice_events", []))
        self.hydro = self._rows(data.get("hydromet_timeseries", []), "hydro")
        self.alerts = self._rows(data.get("weather_alerts", []), "alert")
        self.grids = []
        for row in data.get("station_grids", []):
            if not self._visible(row, "grid"):
                continue
            grid = project(row, "station_id reach_id start_utc end_utc step_s")
            validate_clocks(grid)
            require(type(grid["step_s"]) is int and grid["step_s"] > 0)
            self.grids.append(public_value(grid))
        self.grants = []
        for row in legal.get("authority_grants", []):
            if not self._visible(row, "grant"):
                continue
            grant = project(row, "issuing_authority legal_basis measure_type reach_id")
            self.grants.append(public_value(grant))
        self.verified_rule_corridors = frozenset(strings(legal, "verified_rule_corridors"))
        self.border_waters = nested(legal, "border_waters", "corridor_id kind")
        self.routes = {}
        for row in data.get("motion_routes", []):
            if not self._visible(row, "route"):
                continue
            route = project(row, "vessel_id direction initial_speed_kn initial_anchorage_id "
                                 "arrival_utc speed_basis stw_kn cross_track_offset_m dynamic_squat_allowance_m "
                                 "safe_speed_evidence_present engine_running selected_track small_vessel "
                                 "faster_hazmat_small_sea_ship reported_to_msa_or_vts safety_assured "
                                 "consistent_with_mainstream_flow safe_distance_from_wharf_front "
                                 "recommended_route_exists night_navigation night_navigation_necessary "
                                 "necessary_safety_measures_taken cautious_navigation")
            for key in ("exempt_conditions", "cargo_categories", "item_exemptions"):
                route[key] = strings(row, key)
            route["legs"] = [project(leg, "kind facility_id reach_id from_km to_km duration_min "
                                          "holding_anchorage_id branch_id zone_type")
                             for leg in row["legs"]]
            route["branches"] = {
                branch: [project(leg, "kind facility_id reach_id from_km to_km duration_min "
                                      "holding_anchorage_id branch_id zone_type") for leg in legs]
                for branch, legs in row.get("branches", {}).items()
            }
            validate_clocks(route)
            require(route["vessel_id"] in self.tracks and route["vessel_id"] not in self.routes)
            self.routes[route["vessel_id"]] = public_value(route)

    def _visible(self, row, kind):
        if utc(row["available_at_utc"]) > self.as_of:
            self.hidden_count += 1
            return False
        if row.get("status") == "retracted" or row.get("data_kind") == "post_hoc_reanalysis":
            return False
        if kind in {"notice", "rule"}:
            published = utc(row["source_published_at_utc"])
            require(published <= utc(row["available_at_utc"]))
            signed = row["signed_at_utc"]
            require(signed is None or utc(signed) <= published)
        if kind in {"ais", "profile", "topology", "queue", "hydro", "event"} and "observed_at_utc" in row:
            return utc(row["observed_at_utc"]) <= self.as_of
        return True

    def _rows(self, rows, kind):
        payloads = []
        for row in rows:
            if not self._visible(row, kind):
                continue
            value = project(row, FIELDS[kind])
            if kind == "topology":
                require(value["topology_version"] == value["version_id"])
                for key in ("nodes", "reaches", "bridges", "locks", "anchorages", "zones"):
                    value[key] = [project(item, FIELDS[key]) for item in row.get(key, [])]
                for reach, original in zip(value["reaches"], row.get("reaches", [])):
                    reach["centerline"] = [project(point, "lat lon river_km")
                                           for point in original.get("centerline", [])]
            elif kind == "notice":
                value["spatial_scope"] = nested(row, "spatial_scope", AUXILIARY_FIELDS["spatial_scope"],
                                                ("reach_ids",))
                value["parameters"] = nested(row, "parameters", NOTICE_PARAMETERS, ("affected_clause_ids",))
                value["applies_to_vessel_classes"] = strings(row, "applies_to_vessel_classes")
            elif kind == "rule":
                for key in ("exempt_conditions", "zone_types", "exempt_nav_statuses", "preconditions",
                            "vessel_classes", "if_night_navigation_necessary"):
                    value[key] = strings(row, key)
                value["zone_rules"] = [project(item, FIELDS["zone_rule"]) for item in row.get("zone_rules", [])]
                value["covered_items"] = [
                    project(item, "item_id category") | {"item_exemptions": strings(item, "item_exemptions")}
                    for item in row.get("covered_items", [])]
                for key in ("universal_obligations", "predicates"):
                    value[key] = nested(row, key, AUXILIARY_FIELDS[key], (
                        "adjacent_outer_allowed_iff", "faster_hazmat_small_sea_ship_lane_right_edge_allowed_iff"))
            elif kind == "hydro" and row["data_kind"] == "issued_forecast":
                require("observed_at_utc" not in row and ("target_utc" in row) != ("target_window" in row))
                require(utc(row["init_time_utc"]) <= utc(row["issued_at_utc"]) <= utc(row["available_at_utc"]))
                if "target_window" in row:
                    window(row["target_window"])
                    value["target_window"] = fields(row["target_window"], "start_utc end_utc")
            validate_clocks(value)
            if kind in {"notice", "rule", "topology", "alert"}:
                prefix = VALID if kind in {"notice", "alert"} else EFFECTIVE
                start, end = value.get(f"{prefix[0]}_utc"), value.get(f"{prefix[1]}_utc")
                if end is not None:
                    require(start is not None and utc(start) < utc(end))
            if "status" in value:
                require(value["status"] in STATES)
            if "version_seq" in value:
                require(type(value["version_seq"]) is int and value["version_seq"] > 0)
            payloads.append(public_value(value))
        return payloads

    def _replay(self, rows, events):
        by_id = {row["version_id"]: row for row in rows}
        contenders = self._rows(events, "event")
        def order(event):
            require(event["op"] in OP_RANK and type(event["event_seq"]) is int and event["event_seq"] > 0)
            return (utc(event["available_at_utc"]), OP_RANK[event["op"]], event["event_seq"], event["event_id"])
        for event in sorted(contenders, key=order):
            row = by_id.get(event["target_version_id"])
            op = event["op"]
            if row is None or row["status"] == "retracted":
                continue
            successor = event.get("superseding_version_id")
            if op == "supersede" and successor is not None and successor not in by_id:
                continue
            if op in TERMINAL:
                row["status"] = TERMINAL[op]
                if op == "supersede" and "notice_id" in row:
                    row["superseded_by"] = successor

    def topology(self, target):
        return max((row for row in self.topologies if row["status"] == "active"
                    and applies(row, EFFECTIVE, target)), key=version_key, default=None)

    def authority_scope_valid(self, notice, reach_id):
        return any(all(notice.get(key) == grant.get(key)
                       for key in ("issuing_authority", "legal_basis", "measure_type"))
                   and bool(grant.get("legal_basis")) and grant.get("reach_id") == reach_id
                   for grant in self.grants)

    def forecast_run(self, rows, start, end=None, run_id=None, *, require_coverage=True, reach_ids=()):
        candidates = [row for row in rows if row["data_kind"] == "issued_forecast"]
        if run_id is not None:
            require(any(row["run_id"] == run_id for row in candidates), "RUN_NOT_VISIBLE_AT_AS_OF")
            return run_id
        covering = defaultdict(list)
        for row in candidates:
            covering[row["run_id"]].append(row)
        eligible = []
        for records in covering.values():
            if not any(forecast_hits(row, start, end) for row in records):
                continue
            if end is not None and require_coverage:
                by_reach = defaultdict(list)
                for row in records:
                    by_reach[row["reach_id"]].append(row)
                coverage = (by_reach[reach] for reach in sorted(reach_ids)) if reach_ids else (records,)
                if not all(forecast_covers(part, start, end) for part in coverage):
                    continue
            eligible.append(max(records, key=forecast_key))
        return max(eligible, key=forecast_key)["run_id"] if eligible else None
