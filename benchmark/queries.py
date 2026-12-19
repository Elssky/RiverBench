"""Tools #1–#12 over a materialized public snapshot."""

from collections import Counter
from datetime import timedelta
import math

from .contracts import ContractError, bounded, closed, digest, enum, require, sequence, stamp, text, utc, window
from .snapshot import EFFECTIVE, VALID, applies, forecast_hits, forecast_key, hydro_time, latest, version_key

NAMES = (
    "query_vessel_profile", "get_ais_track_stats", "detect_ais_anomalies",
    "compute_trajectory_kinematics", "get_reach_topology", "map_position_to_reach",
    "find_nearby_vessels_and_zones", "get_hydromet_series",
    "compute_under_keel_and_air_clearance", "check_lock_queue_state",
    "query_active_notices", "lookup_navigation_rules", "simulate_lock_and_reach_queue",
    "submit_operational_decision",
)
NAV_STATES = ("underway_using_engine", "at_anchor", "moored", "restricted_maneuverability",
              "not_under_command", "unknown")
NAV_BUCKETS = {"constrained_by_draught": "restricted_maneuverability", "aground": "not_under_command"}
TOPOLOGY_IDS = {"nodes": "node_id", "reaches": "reach_id", "bridges": "bridge_id",
                "locks": "lock_id", "anchorages": "anchorage_id", "zones": "zone_id"}


def elapsed(end, start):
    return max(0, (end - start).total_seconds())


def km_span(row):
    return row.get("km_start", row.get("river_km")), row.get("km_end", row.get("river_km"))


def position_distance(a, b):
    phi1, phi2 = math.radians(a["lat"]), math.radians(b["lat"])
    dlambda = math.radians(b["lon"] - a["lon"])
    h = math.sin((phi2 - phi1) / 2)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2)**2
    return 12_742_000 * math.asin(math.sqrt(min(1, h)))


class WorkMeter:
    def __init__(self, remaining):
        self.remaining = remaining
        self.used = 0

    def add(self, units):
        require(self.used + units <= self.remaining, "RECORD_SCAN_BUDGET_EXHAUSTED")
        self.used += units


class Queries:
    def __init__(self, snapshot, work):
        self.snapshot = snapshot
        self.at = snapshot.as_of
        self.work = work

    def vessel(self, vessel_id):
        text(vessel_id)
        require(vessel_id in self.snapshot.tracks, "VESSEL_NOT_IN_SCENARIO")
        return self.snapshot.tracks[vessel_id]

    def _window(self, arg=None, max_hours=168):
        if arg is None:
            return max(self.snapshot.start, self.at - timedelta(hours=24)), self.at
        start, end = window(arg)
        require(end - start <= timedelta(hours=max_hours), "RANGE_LIMIT_EXCEEDED")
        return start, end

    def _target(self, args, point):
        require(not (point in args and "target_window" in args))
        if "target_window" in args:
            return window(args["target_window"])
        return utc(args[point]) if point in args else self.at, None

    def _page(self, name, args, limit, total):
        key = digest([name, self.snapshot.identity, {k: v for k, v in args.items() if k != "cursor"}])
        offset = 0
        if "cursor" in args:
            text(args["cursor"], 96)
            prefix, sep, suffix = args["cursor"].partition(":")
            require(sep and prefix == key and suffix.isascii() and suffix.isdecimal(), "INVALID_CURSOR")
            offset = int(suffix)
            require(0 < offset < total and offset % limit == 0, "INVALID_CURSOR")
        end = offset + limit
        return offset, end, f"{key}:{end}" if end < total else None

    def profile(self, vessel_id):
        self.vessel(vessel_id)
        rows = self.snapshot.profiles[vessel_id]
        self.work.add(len(rows))
        return max((row for row in rows if row["status"] == "active"), key=version_key, default=None)

    def query_vessel_profile(self, args):
        closed(args, ("vessel_id",))
        row = self.profile(args["vessel_id"])
        return {"data_quality_status": "missing"} if row is None else {
            **dict.fromkeys(("retracted_by_event_id", "declared_dest_node", "static_eta_utc")),
            **row, "data_quality_status": "good"}

    def _ais_window(self, args, max_hours=168):
        if "window" in args:
            require(args["window"] is not None)
        start, end = self._window(args.get("window"), max_hours)
        track = self.vessel(args["vessel_id"])
        lo, hi = track.bounds(start, min(end, self.at))
        require(hi - lo <= 5000, "RECORD_SCAN_BUDGET_EXHAUSTED")
        self.work.add(hi - lo)
        return track.records[lo:hi], start, end

    def get_ais_track_stats(self, args):
        closed(args, ("vessel_id",), ("window",))
        rows, _, end = self._ais_window(args)
        counts = Counter(NAV_BUCKETS.get(r["nav_status"], r["nav_status"]) for r in rows)
        n = len(rows)
        statuses = {key: counts[key] / n if n else 0.0 for key in NAV_STATES}
        if n:
            final = next(key for key in reversed(NAV_STATES) if counts[key])
            statuses[final] = 1.0 - sum(value for key, value in statuses.items() if key != final)
        speed = [row["sog_kn"] for row in rows]
        bases = {row["speed_basis"] for row in rows}
        return {"record_count": n, "nav_status_dist": statuses,
                "sog_stats": {"min": min(speed), "max": max(speed),
                              "mean": math.fsum(speed) / n, "last": speed[-1]} if n else None,
                "speed_basis": next(iter(bases)) if len(bases) == 1 else "unknown",
                "truncated_by_as_of": end > self.at, "data_quality_status": "good" if n else "missing"}

    def detect_ais_anomalies(self, args):
        closed(args, ("vessel_id", "gap_threshold_s", "jump_speed_kn"), ("window", "max_events"))
        bounded(args["gap_threshold_s"], 300, math.inf)
        bounded(args["jump_speed_kn"], 30, math.inf)
        limit = args.get("max_events", 20)
        bounded(limit, 1, 20, integer=True)
        rows, _, end = self._ais_window(args)
        gaps, jumps, zero_dt = [], [], 0
        for first, second in zip(rows, rows[1:]):
            span = elapsed(utc(second["observed_at_utc"]), utc(first["observed_at_utc"]))
            event = {"start_utc": first["observed_at_utc"], "end_utc": second["observed_at_utc"], "dt_s": span}
            if span >= args["gap_threshold_s"]:
                gaps.append(event)
            if not span:
                zero_dt += 1
                continue
            speed = position_distance(first, second) / span / 0.514444
            if speed >= args["jump_speed_kn"]:
                jumps.append({**event, "inferred_speed_kn": speed})
        return {"max_gap": max(gaps, key=lambda row: row["dt_s"], default=None),
                "candidate_gap_events": gaps[:limit], "candidate_jump_events": jumps[:limit],
                "zero_dt_count": zero_dt, "truncated_by_limit": len(gaps) > limit or len(jumps) > limit,
                "truncated_by_as_of": end > self.at,
                "data_quality_status": ("suspect" if jumps or zero_dt else "good") if rows else "missing"}

    def compute_trajectory_kinematics(self, args):
        closed(args, ("vessel_id", "window", "sample_step_s"), ("limit", "cursor"))
        step = args["sample_step_s"]
        bounded(step, 60, math.inf, integer=True)
        limit = args.get("limit", 50)
        bounded(limit, 1, 50, integer=True)
        rows, start, end = self._ais_window(args, 48)
        prior = self.vessel(args["vessel_id"]).tail(min(start - timedelta(microseconds=1), self.at), 2)
        self.work.add(len(prior))
        used = prior + rows
        require(len(used) <= 5000, "RECORD_SCAN_BUDGET_EXHAUSTED")
        total = int((end - start).total_seconds() // step) + 1
        offset, stop, cursor = self._page(NAMES[3], args, limit, total)
        samples, before = [], 0
        for index in range(offset, min(stop, total)):
            tick = start + timedelta(seconds=index * step)
            while before < len(used) and utc(used[before]["observed_at_utc"]) <= min(tick, self.at):
                before += 1
            last = used[before - 1] if before else None
            age = elapsed(tick, utc(last["observed_at_utc"])) if last else None
            metrics = ("sog_kn", "stw_kn", "lat", "lon", "cog_deg")
            row = {**dict.fromkeys(metrics), "sample_ts_utc": stamp(tick), "staleness_s": age,
                   "speed_basis": "unknown", "acceleration_mps2": None,
                   "data_quality_status": "missing" if last is None else ("stale" if age > 900 else "good")}
            if last and age <= 900:
                row.update({k: last.get(k) for k in (*metrics, "speed_basis")})
                if before >= 2:
                    prev = used[before - 2]
                    span = elapsed(utc(last["observed_at_utc"]), utc(prev["observed_at_utc"]))
                    if span:
                        row["acceleration_mps2"] = (last["sog_kn"] - prev["sog_kn"]) * 0.514444 / span
            samples.append(row)
        ages = [row["staleness_s"] for row in samples if row["staleness_s"] is not None]
        return {"samples": samples, "staleness_s": max(ages, default=None),
                "data_quality_status": ("missing" if not ages else ("stale" if max(ages) > 900 else "good")),
                "truncated_by_as_of": end > self.at,
                "sampling_meta": {"truncated": cursor is not None, "next_cursor": cursor,
                                  "total_raw_scanned": len(used)}}

    def topology(self, target):
        self.work.add(len(self.snapshot.topologies))
        return self.snapshot.topology(target)

    def get_reach_topology(self, args):
        closed(args, optional=("reach_ids", "km_range"))
        require(args)
        reach_ids, span = args.get("reach_ids"), args.get("km_range")
        if "reach_ids" in args:
            sequence(reach_ids, 1, 5)
            for value in reach_ids:
                text(value)
        if "km_range" in args:
            sequence(span, 2, 2)
            for value in span:
                bounded(value, 0, math.inf)
            require(0 <= span[1] - span[0] <= 100, "RANGE_LIMIT_EXCEEDED")
        top = self.topology(self.at)
        if top is None:
            return {"data_quality_status": "missing", "ambiguous_candidates": []}
        result = {key: value for key, value in top.items() if key not in TOPOLOGY_IDS}
        total = 0
        for table, id_key in TOPOLOGY_IDS.items():
            self.work.add(len(top[table]))
            rows = []
            for row in top[table]:
                low, high = km_span(row)
                if ((reach_ids is None or row["reach_id"] in reach_ids)
                        and (span is None or low is not None and high >= span[0] and low <= span[1])):
                    rows.append(row)
            total += len(rows)
            result[table] = sorted(rows, key=lambda row: row[id_key])
        require(total <= 50, "RANGE_LIMIT_EXCEEDED")
        return {**result, "ambiguous_candidates": [], "truncated_by_limit": False, "data_quality_status": "good"}

    def _coordinate(self, top, lat, lon):
        scale = 111_195 * math.cos(math.radians(lat))
        candidates = []
        for reach in top["reaches"] if top else []:
            line = reach["centerline"]
            self.work.add(1 + len(line))
            for a, b in zip(line, line[1:]):
                x1, y1 = (a["lon"] - lon) * scale, (a["lat"] - lat) * 111_195
                dx, dy = (b["lon"] - a["lon"]) * scale, (b["lat"] - a["lat"]) * 111_195
                square = dx * dx + dy * dy
                if square == 0:
                    continue
                f = min(1, max(0, -(x1 * dx + y1 * dy) / square))
                distance = math.hypot(x1 + f * dx, y1 + f * dy)
                km = a["river_km"] + f * (b["river_km"] - a["river_km"])
                candidates.append((distance, reach["reach_id"], km, math.copysign(distance, dy * x1 - dx * y1)))
        if not candidates:
            return None, None, None, []
        candidates.sort()
        distance, reach_id, km, offset = candidates[0]
        ambiguous = sorted({other for d, other, _, _ in candidates if other != reach_id and abs(d - distance) <= 1e-6})
        return reach_id, km, offset, ambiguous

    def _last(self, vessel_id, target, count=1):
        rows = self.vessel(vessel_id).tail(min(target, self.at), count)
        self.work.add(len(rows))
        return rows

    def map_position_to_reach(self, args):
        closed(args, optional=("lat", "lon", "vessel_id", "ts_utc", "interp_mode"))
        requested = utc(args["ts_utc"]) if "ts_utc" in args else self.at
        top = self.topology(min(requested, self.at))
        age, quality, reach, km, offset, ambiguous = None, "missing", None, None, None, []
        if "vessel_id" in args:
            require("lat" not in args and "lon" not in args and "interp_mode" in args)
            mode = args["interp_mode"]
            enum(mode, {"nearest_visible", "causal_extrapolation"})
            points = self._last(args["vessel_id"], requested, 2 if mode == "causal_extrapolation" else 1)
            if points:
                last = points[-1]
                age = elapsed(requested, utc(last["observed_at_utc"]))
                quality = "stale" if age > 900 else "good"
                reach, km, offset = (last.get(k) for k in ("mapped_reach_id", "river_km", "cross_track_offset_m"))
                lat, lon = last["lat"], last["lon"]
                if mode == "causal_extrapolation" and len(points) == 2 and quality == "good":
                    prev = points[0]
                    span = elapsed(utc(last["observed_at_utc"]), utc(prev["observed_at_utc"]))
                    if span:
                        lat += (lat - prev["lat"]) * age / span
                        lon += (lon - prev["lon"]) * age / span
                        if km is not None and prev.get("river_km") is not None and prev.get("mapped_reach_id") == reach:
                            km += (km - prev["river_km"]) * age / span
                        else:
                            reach = None
                if reach is None:
                    reach, km, offset, ambiguous = self._coordinate(top, lat, lon)
        else:
            require("lat" in args and "lon" in args and "interp_mode" not in args and requested <= self.at)
            bounded(args["lat"], -90, 90)
            bounded(args["lon"], -180, 180)
            reach, km, offset, ambiguous = self._coordinate(top, args["lat"], args["lon"])
            quality = "good" if reach is not None else "missing"
        anchorage = None
        if top and reach is not None and km is not None and quality == "good":
            self.work.add(len(top["anchorages"]))
            anchorage = min((row["anchorage_id"] for row in top["anchorages"]
                             if row["reach_id"] == reach and row["km_start"] <= km <= row["km_end"]),
                            default=None)
        if reach is None and quality == "good":
            quality = "missing"
        return {"inside_anchorage_id": anchorage, "matched_reach_id": reach, "river_km": km,
                "cross_track_offset_m": offset, "staleness_s": age, "max_staleness_s": 900,
                "data_quality_status": quality, "ambiguous_candidates": ambiguous,
                "truncated_by_as_of": requested > self.at}

    def find_nearby_vessels_and_zones(self, args):
        closed(args, ("center_reach_id", "center_km", "radius_km", "ts_utc"),
               ("reference_vessel_id", "limit"))
        reach_id, center, radius = (args[k] for k in ("center_reach_id", "center_km", "radius_km"))
        target = utc(args["ts_utc"])
        text(reach_id)
        bounded(center, 0, math.inf)
        bounded(radius, 0, 10)
        limit = args.get("limit", 30)
        bounded(limit, 1, 30, integer=True)
        reference = args.get("reference_vessel_id")
        if "reference_vessel_id" in args:
            self.vessel(reference)
        top = self.topology(min(target, self.at))
        reaches = top["reaches"] if top else []
        self.work.add(len(reaches))
        reach = next((row for row in reaches if row["reach_id"] == reach_id), None)
        positions = {}
        clipped = 0
        if reach is not None:
            low, high = km_span(reach)
            require(low <= center <= high)
            for vessel_id in sorted(self.snapshot.tracks):
                self.work.add(1)
                points = self._last(vessel_id, target)
                if not points or elapsed(target, utc(points[0]["observed_at_utc"])) > 900:
                    continue
                point = points[0]
                mapped, km = point.get("mapped_reach_id"), point.get("river_km")
                if mapped is None:
                    mapped, km, _, _ = self._coordinate(top, point["lat"], point["lon"])
                if mapped == reach_id and km is not None:
                    positions[vessel_id] = km
            clipped = min(high, center + radius) - max(low, center - radius)
        nearby = [{"vessel_id": vid, "longitudinal_sep_km": km - center}
                  for vid, km in positions.items() if vid != reference and abs(km - center) <= radius]
        nearby.sort(key=lambda row: (abs(row["longitudinal_sep_km"]), row["vessel_id"]))
        notices = self.active_notices(target, reach_ids=[reach_id])
        self.work.add(len(nearby) * len(notices))
        zones = []

        def add_zone(zone_id, zone_type, start, end, members):
            start, end = start if start is not None else low, end if end is not None else high
            distance = max(start - center, center - end, 0)
            if distance <= radius:
                contained = sorted(vid for vid in members if start <= positions[vid] <= end)
                zone = {"zone_id": zone_id, "zone_type": zone_type, "distance_m": distance * 1000,
                        "contained_vessel_ids": contained}
                if reference is not None:
                    zone["reference_vessel_contained"] = reference in contained
                zones.append(zone)

        if reach is not None:
            for table, zone_type in (("anchorages", "anchorage"), ("bridges", "bridge"),
                                     ("locks", "lock"), ("zones", None)):
                self.work.add(len(top[table]))
                for row in top[table]:
                    if row["reach_id"] == reach_id:
                        self.work.add(len(positions))
                        add_zone(row[TOPOLOGY_IDS[table]], zone_type or row["zone_type"], *km_span(row), positions)
            for notice in notices:
                self.work.add(len(self.snapshot.grants))
                if self.snapshot.authority_scope_valid(notice, reach_id):
                    classes = notice["applies_to_vessel_classes"]
                    self.work.add(len(positions) - len(nearby))
                    members = positions if not classes else [
                        vid for vid in positions if (self.profile(vid) or {}).get("vessel_class") in classes]
                    add_zone(notice["notice_id"], notice["measure_type"], *km_span(notice["spatial_scope"]), members)
        return {"nearby_vessels": nearby[:limit], "nearby_vessel_count": len(nearby),
                "truncated_by_limit": len(nearby) > limit,
                "min_separation_m": abs(nearby[0]["longitudinal_sep_km"]) * 1000 if nearby else None,
                "vessel_density_per_km": len(nearby) / clipped if clipped > 0 else None,
                "nearby_zones": sorted(zones, key=lambda row: (row["distance_m"], row["zone_id"])),
                "data_quality_status": "good" if reach is not None else "missing",
                "truncated_by_as_of": target > self.at}
