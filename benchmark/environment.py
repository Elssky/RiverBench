"""Hydrometeorology, clearance, queues, notices and rule queries."""

from datetime import timedelta

from .contracts import bounded, closed, digest, enum, require, sequence, stamp, text, utc
from .queries import NAMES, elapsed
from .snapshot import (EFFECTIVE, VALID, applies, forecast_hits, forecast_key, hydro_time,
                       latest, version_key, water_level_in_datum)


class EnvironmentQueries:
    def hydro_rows(self, station_id=None, reach_id=None):
        self.work.add(len(self.snapshot.hydro))
        return [row for row in self.snapshot.hydro
                if (station_id is None or row["station_id"] == station_id)
                and (reach_id is None or row["reach_id"] == reach_id)]

    def _missing_grid(self, rows, start, end, station_id, reach_id, kinds, selected):
        missing = 0
        actual = {(row["station_id"], row["data_kind"], hydro_time(row)) for row in rows
                  if row.get("data_quality_status") in {"good", "suspect"}}
        self.work.add(len(self.snapshot.grids))
        for grid in self.snapshot.grids:
            if ((station_id and grid["station_id"] != station_id)
                    or (reach_id and grid["reach_id"] != reach_id)):
                continue
            first = utc(grid["start_utc"])
            step = timedelta(seconds=grid["step_s"])
            offset, remainder = divmod(max(start - first, timedelta()), step)
            tick = first + (offset + bool(remainder)) * step
            last = min(end, utc(grid["end_utc"]))
            for kind in kinds:
                if kind == "issued_forecast" and selected is None and end <= self.at:
                    continue
                stop = min(last, self.at) if kind == "measured" else last
                count = max(0, (stop - tick) // step + 1)
                self.work.add(count)
                coverage = [row for row in rows if row["station_id"] == grid["station_id"]
                            and "target_window" in row and row.get("data_quality_status") in {"good", "suspect"}]
                self.work.add(count * len(coverage) if kind == "issued_forecast" else 0)
                missing += sum(
                    (grid["station_id"], kind, tick + i * step) not in actual
                    and not (kind == "issued_forecast" and any(forecast_hits(row, tick + i * step) for row in coverage))
                    for i in range(count))
        return missing

    def get_hydromet_series(self, args):
        closed(args, ("window",), ("station_id", "reach_id", "include_kinds", "run_id", "model_version", "limit", "cursor"))
        require(("station_id" in args) != ("reach_id" in args))
        for field in ("station_id", "reach_id", "run_id", "model_version"):
            if field in args:
                text(args[field])
        require(args["window"] is not None)
        start, end = self._window(args["window"])
        kinds = args.get("include_kinds", ["measured", "issued_forecast"])
        sequence(kinds, 1, 2)
        require("post_hoc_reanalysis" not in kinds, "FORBIDDEN_DATA_KIND_IN_REPLAY")
        for kind in kinds:
            enum(kind, {"measured", "issued_forecast"})
        limit = args.get("limit", 200)
        bounded(limit, 1, 200, integer=True)
        source = self.hydro_rows(args.get("station_id"), args.get("reach_id"))
        rows = [r for r in source if r["data_kind"] == "measured" or
                args.get("model_version", r.get("model_version")) == r.get("model_version")]
        forecast_start = max(start, self.at) if end > self.at else start
        run = self.snapshot.forecast_run(rows, forecast_start, end, args.get("run_id"))
        pinned = [row for row in rows if run is not None and row.get("run_id") == run]
        matching = [row for row in rows if "measured" in kinds and row["data_kind"] == "measured"
                    and start <= hydro_time(row) <= end]
        if "issued_forecast" in kinds:
            matching += [row for row in pinned if forecast_hits(row, start, end)]
        matching.sort(key=lambda row: (hydro_time(row), row["station_id"], row["data_kind"], digest(row)))
        lo, hi, cursor = self._page(NAMES[7], args, limit, len(matching))
        measurements = [hydro_time(row) for row in matching if row["data_kind"] == "measured"]
        age = elapsed(end, max(measurements)) if measurements else None
        last = max(pinned, key=forecast_key, default=None)
        usable = [row for row in matching if row.get("data_quality_status") in {"good", "suspect"}]
        extrema = {}
        for field in ("water_level_datum_m", "cross_current_mps", "flow_velocity_mps", "visibility_m", "wind_speed_mps"):
            values = [row[field] for row in usable if row.get(field) is not None]
            extrema[f"min_{field}"] = min(values, default=None)
            extrema[f"max_{field}"] = max(values, default=None)
        self.work.add(len(self.snapshot.alerts))
        alerts = [row for row in self.snapshot.alerts if applies(row, VALID, start, end)
                  and (args.get("station_id") is None or row.get("station_id") in (None, args["station_id"]))
                  and (args.get("reach_id") is None or row.get("reach_id") in (None, args["reach_id"]))]
        missing = self._missing_grid(matching, start, end, args.get("station_id"), args.get("reach_id"),
                                     sorted(set(kinds)), run)
        if not usable:
            quality = "stale" if any(r.get("data_quality_status") == "stale" for r in matching) else "missing"
        elif age is not None and age > 1800 and not any(r["data_kind"] == "issued_forecast" for r in usable):
            quality = "stale"
        else:
            quality = "suspect" if missing or any(r.get("data_quality_status") == "suspect" for r in usable) else "good"
        return {"records": [{**row, "ts_utc": stamp(hydro_time(row)),
                             "cross_current_mps": row.get("cross_current_mps"),
                             "flow_velocity_mps": row.get("flow_velocity_mps")} for row in matching[lo:hi]],
                "forecast_run_meta": None if last is None or "issued_forecast" not in kinds else
                {k: last[k] for k in ("run_id", "model_version", "init_time_utc", "issued_at_utc",
                                      "available_at_utc", "clock_source", "target_utc", "target_window") if k in last},
                "weather_alerts": sorted(alerts, key=lambda row: (utc(row["valid_from_utc"]), row["alert_id"])),
                "extrema": extrema, "missing_count": missing, "staleness_s": age,
                "data_quality_status": quality, "next_cursor": cursor, "truncated_by_pagination": cursor is not None,
                "truncated_by_as_of": end > self.at}

    def hydro_at(self, reach_id, target, run_id=None):
        rows = self.hydro_rows(reach_id=reach_id)
        if target > self.at or run_id is not None:
            run = self.snapshot.forecast_run(rows, target, run_id=run_id)
            selected = max((r for r in rows if run is not None and r.get("run_id") == run
                            and forecast_hits(r, target)), key=forecast_key, default=None)
            return selected, None
        selected = max((r for r in rows if r["data_kind"] == "measured" and hydro_time(r) <= target),
                       key=lambda r: (hydro_time(r), utc(r["available_at_utc"]), r["station_id"], digest(r)),
                       default=None)
        return selected, elapsed(target, hydro_time(selected)) if selected else None

    def compute_under_keel_and_air_clearance(self, args):
        closed(args, ("vessel_id", "reach_id", "ts_utc"), ("bridge_id", "forecast_run_id"))
        for field in ("reach_id", "bridge_id", "forecast_run_id"):
            if field in args:
                text(args[field])
        target = utc(args["ts_utc"])
        profile = self.profile(args["vessel_id"])
        position = self._last(args["vessel_id"], target)
        top = self.topology(target)
        reaches, bridges = (top["reaches"], top["bridges"]) if top else ([], [])
        self.work.add(len(reaches) + len(bridges))
        reach = next((r for r in reaches if r["reach_id"] == args["reach_id"]), {})
        matches = [b for b in bridges if b["reach_id"] == args["reach_id"]
                   and args.get("bridge_id", b["bridge_id"]) == b["bridge_id"]]
        require(len(matches) <= 1, "AMBIGUOUS_BRIDGE_ID")
        bridge = matches[0] if matches else {}
        hydro, age = self.hydro_at(args["reach_id"], target, args.get("forecast_run_id"))
        point = position[0] if position else {}
        pos_age = elapsed(min(target, self.at), utc(point["observed_at_utc"])) if point else None
        missing, stale = [], []
        if profile is None:
            missing.append("vessel_profile")
        if not point or (target <= self.at and point.get("mapped_reach_id") != args["reach_id"]):
            missing.append("vessel_position")
        elif pos_age > 900:
            stale.append("vessel_position")
        h = hydro or {}
        water = water_level_in_datum(h)
        if water is not None:
            water = float(water)
        if water is None or not top or h.get("datum_name") != top.get("datum_name") or h.get("data_quality_status") == "missing":
            missing.append("water_level")
        elif (age is not None and age > 1800) or h.get("data_quality_status") == "stale":
            stale.append("water_level")
        bridge_clearance = air = ukc = depth = None
        if not missing and not stale:
            if bridge:
                if (bridge.get("deck_bottom_elev_m") is not None and profile.get("air_draught_m") is not None
                        and h.get("water_level_uncertainty_m") is not None):
                    bridge_clearance = bridge["deck_bottom_elev_m"] - water
                    air = bridge_clearance - profile["air_draught_m"]
                else:
                    missing.append("bridge_clearance")
            if all(reach.get(key) is not None for key in ("maintained_depth_m", "reference_zero_level_datum_m",
                                                          "dynamic_squat_allowance_m")) and profile.get("draught_m") is not None:
                depth = reach["maintained_depth_m"] + water - reach["reference_zero_level_datum_m"]
                ukc = depth - profile["draught_m"] - reach["dynamic_squat_allowance_m"]
            else:
                missing.append("under_keel_clearance")
        if "bridge_id" in args and not bridge:
            missing.append("bridge")
        margin = bridge.get("required_safety_margin_m")
        uncertainty = h.get("water_level_uncertainty_m")
        return {"ukc_m": ukc, "air_clearance_margin_m": air, "bridge_available_clearance_m": bridge_clearance,
                "effective_depth_m": depth, "bridge_id": bridge.get("bridge_id"),
                "water_level_uncertainty_m": uncertainty, "required_safety_margin_m": margin,
                "air_clearance_feasible": air - uncertainty + 1e-6 >= margin if air is not None
                and uncertainty is not None and margin is not None else None,
                "forecast_run_id": h.get("run_id"), "vessel_profile_version_id": (profile or {}).get("version_id"),
                "missing_reasons": missing + stale, "staleness_s": max((x for x in (age, pos_age) if x is not None),
                                                                       default=None),
                "data_quality_status": "missing" if missing else "stale" if stale else
                "suspect" if h.get("data_quality_status") == "suspect" else "good"}

    def check_lock_queue_state(self, args):
        closed(args, ("lock_id", "ts_utc"))
        text(args["lock_id"])
        target = utc(args["ts_utc"])
        rows = self.snapshot.queues
        self.work.add(len(rows))
        row = max((r for r in rows if r["lock_id"] == args["lock_id"] and r["status"] == "active"
                   and utc(r["observed_at_utc"]) <= min(target, self.at)), key=version_key, default=None)
        result = {"truncated_by_as_of": target > self.at, "data_quality_status": "missing", "staleness_s": None}
        if row is not None:
            age = elapsed(target, utc(row["observed_at_utc"]))
            result.update(row, snapshot_ts_utc=row["observed_at_utc"], staleness_s=age,
                          data_quality_status="stale" if age > 1800 else "good")
        return result

    @staticmethod
    def notice_reaches(row):
        scope = row["spatial_scope"]
        return set(scope.get("reach_ids", [])) | ({scope["reach_id"]} if "reach_id" in scope else set())

    def active_notices(self, start, end=None, reach_ids=None, corridor=None, include_superseded=False):
        self.work.add(len(self.snapshot.notices))
        rows = [r for r in self.snapshot.notices if applies(r, VALID, start, end)
                and (corridor is None or r.get("corridor_id", r["spatial_scope"].get("corridor_id")) == corridor)
                and (not reach_ids or set(reach_ids) & self.notice_reaches(r))]
        active = latest((row for row in rows if row["status"] == "active"), "notice_id")
        if include_superseded:
            active += [row for row in rows if row["status"] == "superseded"]
        return sorted(active, key=lambda row: (utc(row["valid_from_utc"]), row["notice_id"], row["version_id"]))

    def query_active_notices(self, args):
        closed(args, optional=("reach_ids", "corridor_id", "target_window", "ts_utc", "include_superseded",
                               "limit", "cursor"))
        start, end = self._target(args, "ts_utc")
        limit = args.get("limit", 30)
        bounded(limit, 1, 30, integer=True)
        reaches = args.get("reach_ids")
        if "reach_ids" in args:
            sequence(reaches, 1, 5)
            for reach in reaches:
                text(reach)
        if "corridor_id" in args:
            text(args["corridor_id"])
        superseded = args.get("include_superseded", False)
        require(type(superseded) is bool)
        rows = self.active_notices(start, end, reaches, args.get("corridor_id"), superseded)
        active = [row for row in rows if row["status"] == "active"]
        lo, hi, cursor = self._page(NAMES[10], args, limit, len(rows))
        return {"active_notices": [r for r in rows[lo:hi] if r["status"] == "active"],
                **({"superseded_notices": [r for r in rows[lo:hi] if r["status"] == "superseded"]} if superseded else {}),
                "active_notice_count": len(active), "active_set_digest": digest(active),
                "next_cursor": cursor, "truncated_by_pagination": cursor is not None,
                "truncated_by_as_of": (end or start) > self.at}

    def applicable_rules(self, corridor, start, end=None, zone=None, vessel_class=None, topic=None):
        self.work.add(len(self.snapshot.rules))
        border = self.snapshot.border_waters
        found = []
        unapproved = False
        for row in self.snapshot.rules:
            layer = row.get("rule_layer", "local")
            if (row["status"] != "active" or not applies(row, EFFECTIVE, start, end)
                    or row["corridor_id"] not in {corridor, "*"}
                    or zone is not None and row["zone_types"] and zone not in row["zone_types"]
                    and not any(z in {"*", "all", "all_zones"} or z.startswith("all_") and z.endswith("_fairway")
                                for z in row["zone_types"])
                    or vessel_class is not None and row["vessel_classes"] and vessel_class not in row["vessel_classes"]
                    or topic is not None and row.get("topic") != topic):
                continue
            if border.get("corridor_id") == corridor and border.get("kind") == "sino_russian" and layer == "general":
                continue
            if layer == "local" and not (row.get("approved_by_authority") is True
                                        and row.get("approval_ref") and row.get("approval_authority")):
                unapproved = True
                continue
            rank = {"treaty": 0, "local": 2, "general": 3}.get(layer, 2)
            found.append({**row, "precedence_rank": rank, "inherited_exceptions": row["exempt_conditions"]})
        found = sorted(latest(found, "clause_id"), key=lambda r: (r["precedence_rank"], r["clause_id"]))
        return found, unapproved

    def lookup_navigation_rules(self, args):
        closed(args, ("corridor_id",), ("zone_type", "topic", "target_utc", "target_window", "vessel_class", "limit"))
        for field in ("corridor_id", "zone_type", "topic", "vessel_class"):
            if field in args:
                text(args[field])
        start, end = self._target(args, "target_utc")
        limit = args.get("limit", 20)
        bounded(limit, 1, 20, integer=True)
        corridor = args["corridor_id"]
        rules, unapproved = self.applicable_rules(corridor, start, end, args.get("zone_type"),
                                                  args.get("vessel_class"), args.get("topic"))
        three_gorges = corridor in self.snapshot.verified_rule_corridors or corridor == "CORR_CJ_THREE_GORGES"
        notices = self.active_notices(start, end, corridor=corridor)
        effective = []
        for row in notices:
            if (row["applies_to_vessel_classes"] and args.get("vessel_class") is not None
                    and args["vessel_class"] not in row["applies_to_vessel_classes"]):
                continue
            reaches = sorted(self.notice_reaches(row))
            self.work.add(len(reaches) * len(self.snapshot.grants))
            authorized = [reach for reach in reaches if self.snapshot.authority_scope_valid(row, reach)]
            if authorized:
                effective.append({**row, "authorized_reach_ids": authorized, "precedence_rank": 1})
        issues = []
        if unapproved:
            issues.append("regulatory_approval_unverified")
        if three_gorges:
            local = [row for row in rules if row["precedence_rank"] == 2]
            covered = bool(local)
            if end is not None:
                cursor = start
                for row in sorted(local, key=lambda r: utc(r["effective_from_utc"])):
                    left = utc(row["effective_from_utc"])
                    right = utc(row["effective_to_utc"]) if row.get("effective_to_utc") else end
                    if left <= cursor < right:
                        cursor = right
                covered = cursor >= end
            if not covered:
                issues.append("regulatory_version_unverified")
        direction_by_scope = {}
        for row in effective:
            if row["measure_type"] == "one_way":
                for reach in row["authorized_reach_ids"]:
                    direction_by_scope.setdefault(reach, set()).add(row["parameters"].get("direction"))
        if any(len(values) > 1 for values in direction_by_scope.values()):
            issues.append("REGULATORY_CONFLICT_HUMAN_REVIEW")
        return {"rules": rules[:limit], "effective_notices": effective, "regulatory_status": issues[0] if issues else "verified",
                "regulatory_issues": issues, "truncated_by_limit": len(rules) > limit,
                "data_quality_status": "suspect" if issues else "good" if rules else "missing"}
