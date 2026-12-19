"""Deterministic one-dimensional movement and facility occupancy ledger."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from fractions import Fraction

from .contracts import ContractError, minutes, require, stamp, utc, validate_actions
from .snapshot import forecast_covers, forecast_hits, forecast_key, target_bounds, water_level_in_datum

TOL = Fraction(1, 1_000_000)
ACTION_TIME_TOL = Fraction(1, 60)
HAZMAT = {"flammable", "toxic", "explosive"}


def rational(value):
    return Fraction(str(value))


def wall_time(origin, minute):
    return origin + timedelta(microseconds=round(minute * 60_000_000))


def has_hazmat(profile):
    return profile.get("vessel_class") == "tanker_hazmat" or profile.get("hazmat_declared") in HAZMAT


@dataclass(frozen=True)
class Occupation:
    vid: str
    kind: str
    facility: str
    start: Fraction
    end: Fraction
    direction: str


@dataclass
class Replay:
    violations: set = field(default_factory=set)
    delay: Fraction = Fraction(0)
    excess_delay: Fraction = Fraction(0)
    unserved_penalty: Fraction = Fraction(0)
    steps: int = 0
    max_queue: int = 0
    margins: list = field(default_factory=list)
    completions: dict = field(default_factory=dict)


class QueueSimulation:
    """The same physical replay can run with or without offline objectives."""

    def __init__(self, query, horizon, forecast_run_id=None, max_steps=5000):
        self.query = query
        self.snapshot = query.snapshot
        self.origin = query.at
        self.horizon = rational(horizon)
        self.max_steps = max_steps
        self.result = Replay()
        self.occupancy = defaultdict(list)
        self.profiles = {}
        top = query.topology(query.at)
        self.datum = top["datum_name"] if top else None
        self.facilities = {}
        for kind, table, key in (("reach", "reaches", "reach_id"), ("lock", "locks", "lock_id"),
                                  ("bridge", "bridges", "bridge_id"), ("hold", "anchorages", "anchorage_id")):
            rows = top[table] if top else []
            query.work.add(len(rows))
            self.facilities[kind] = {r[key]: r for r in rows}
        hydro = query.hydro_rows()
        self.available_runs = sorted({row["run_id"] for row in hydro if "run_id" in row})
        end = wall_time(self.origin, self.horizon)
        required_reaches = set()
        for route in self.snapshot.routes.values():
            for path in (route["legs"], *route["branches"].values()):
                query.work.add(len(path))
                for leg in path:
                    reach = self.facilities["reach"].get(leg["reach_id"], {})
                    if leg["kind"] in {"lock", "bridge"} or reach.get("min_reach_ukc_m") is not None:
                        required_reaches.add(leg["reach_id"])
        self.run_id = self.snapshot.forecast_run(hydro, self.origin, end, forecast_run_id,
                                                reach_ids=required_reaches)
        by_reach = defaultdict(list)
        for row in hydro:
            if self.run_id is not None and row.get("run_id") == self.run_id:
                by_reach[row["reach_id"]].append(row)
        self.forecast = [row for records in by_reach.values() if forecast_covers(records, self.origin, end)
                         for row in records]
        self._hydro_cache = {}
        self._legal_cache = {}

    def step(self, count=1):
        require(self.result.steps + count <= self.max_steps, "SIMULATION_LIMIT_EXCEEDED")
        self.result.steps += count
        self.query.work.add(count)

    def _record(self, vid, kind, facility, start, end, direction):
        if start < end:
            self.occupancy[kind, facility].append(Occupation(vid, kind, facility, start, end, direction))

    def _hydro(self, reach_id, target):
        cache_key = (reach_id, target)
        if cache_key not in self._hydro_cache:
            age = None
            if self.run_id:
                candidates = [r for r in self.forecast if r["reach_id"] == reach_id]
                self.query.work.add(len(self.forecast))
                row = max((r for r in candidates if forecast_hits(r, target)), key=forecast_key, default=None)
                if row is None and target == self.origin:
                    row, age = self.query.hydro_at(reach_id, target)
            else:
                row, age = self.query.hydro_at(reach_id, target) if target == self.origin else (None, None)
            self._hydro_cache[cache_key] = {**row, "data_quality_status": "stale"} if row and age is not None and age > 1800 else row or {}
        return self._hydro_cache[cache_key]

    def _point_checks(self, leg, start, end, *, transit_end=None):
        """Visit arrival and every visible legal or forecast change in occupancy."""
        start_time, end_time = wall_time(self.origin, start), wall_time(self.origin, end)
        yield start_time
        if start_time >= end_time:
            return
        clocks = set()
        reach_id = leg["reach_id"]
        rows = self.snapshot.notices + self.snapshot.rules
        self.query.work.add(len(rows) + len(self.forecast))
        for row in rows:
            for key in ("valid_from_utc", "valid_to_utc", "effective_from_utc", "effective_to_utc"):
                if row.get(key):
                    clocks.add(utc(row[key]))
        if transit_end is not None and leg["from_km"] != leg["to_km"]:
            first, last = map(rational, (leg["from_km"], leg["to_km"]))
            scopes = [row["spatial_scope"] for row in self.snapshot.notices] + self.zones
            self.query.work.add(len(scopes))
            for scope in scopes:
                for key in ("km_start", "km_end"):
                    if scope.get(key) is not None:
                        fraction = (rational(scope[key]) - first) / (last - first)
                        if 0 < fraction < 1:
                            clocks.add(wall_time(self.origin, start + (transit_end - start) * fraction))
        for row in self.forecast:
            if row["reach_id"] == reach_id:
                clocks.update(t for t in target_bounds(row) if t is not None)
        yield from sorted(t for t in clocks if start_time < t < end_time)

    def _legal(self, reach, target, profile, route, leg):
        reach_id = reach["reach_id"]
        corridor = reach.get("corridor_id")
        zone = leg.get("zone_type", reach.get("zone_type"))
        cached = (reach_id, corridor, zone, target, profile.get("vessel_class"))
        if cached in self._legal_cache:
            return self._legal_cache[cached]
        notices = self.query.active_notices(target, reach_ids=[reach_id])
        self.query.work.add(len(notices) * len(self.snapshot.grants))
        notices = [row for row in notices if self.snapshot.authority_scope_valid(row, reach_id)
                   and (not row["applies_to_vessel_classes"] or profile["vessel_class"] in row["applies_to_vessel_classes"])]
        rules, unavailable = self.query.applicable_rules(corridor, target, zone=None,
                                                         vessel_class=profile.get("vessel_class"))
        if unavailable or ((corridor == "CORR_CJ_THREE_GORGES" or corridor in self.snapshot.verified_rule_corridors)
                           and not any(r["precedence_rank"] == 2 for r in rules)):
            self.result.violations.add("REGULATORY_EVIDENCE_MISSING")
        self._legal_cache[cached] = notices, rules
        return notices, rules

    def _restrictions(self, reach, leg, route, profile, target, speed, *, holding=False, position=None):
        notices, rules = self._legal(reach, target, profile, route, leg)
        low_km, high_km = sorted((leg["from_km"], leg["to_km"])) if position is None else (position, position)
        applicable = []
        for notice in notices:
            low = notice["spatial_scope"].get("km_start", low_km)
            high = notice["spatial_scope"].get("km_end", high_km)
            if low <= high_km + 1e-9 and low_km <= high + 1e-9:
                applicable.append(notice)
        overridden = set()
        directions = set()
        for notice in applicable:
            p = notice["parameters"]
            measure = notice["measure_type"]
            overridden.update(p.get("affected_clause_ids", []))
            if measure == "closure":
                self.result.violations.add("CLOSURE_VIOLATION")
            if measure == "one_way" and not holding:
                directions.add(p.get("direction"))
            if measure == "speed_limit" and not holding:
                if speed > p.get("max_speed_kn", speed) or speed < p.get("min_speed_kn", speed):
                    self.result.violations.add("SPEED_LIMIT_VIOLATION")
            if measure == "draught_limit":
                if profile["draught_m"] > p.get("max_draught_m", profile["draught_m"]):
                    self.result.violations.add("DRAUGHT_LIMIT_VIOLATION")
            if measure == "construction" and not holding and p.get("branch_id") not in (None, leg.get("branch_id")):
                self.result.violations.add("ROUTING_SCHEME_VIOLATION")
        if directions and directions != {route["direction"]}:
            self.result.violations.add("REGULATORY_CONFLICT_HUMAN_REVIEW" if len(directions) > 1 else "ONE_WAY_VIOLATION")
        if holding:
            return
        lower, upper = reach.get("min_speed_kn", 0), reach.get("max_speed_kn", 30)
        zone = leg.get("zone_type", reach.get("zone_type"))
        zones = {zone} | {r["zone_type"] for r in getattr(self, "zones", [])
                         if r["reach_id"] == reach["reach_id"] and r["km_start"] <= high_km + 1e-9
                         and low_km <= r["km_end"] + 1e-9}
        exemptions = set(route["exempt_conditions"])
        exempt = False
        for rule in rules:
            if rule["clause_id"] not in overridden and set(rule["exempt_conditions"]) & exemptions:
                # Construction exemption is tied to the approved site and activity.
                allowed = set(rule["exempt_conditions"]) & exemptions
                if (allowed - {"approved_construction_in_assigned_zone"}
                        or ("approved_construction_zone" in zones and profile["vessel_class"] == "engineering")):
                    exempt = True
        for rule in rules:
            if rule["clause_id"] in overridden and not rule.get("imminent_danger_departure_allowed"):
                continue
            self.step()
            universal = rule["universal_obligations"]
            if not exempt and universal:
                upper = min(upper, universal.get("max_speed_kn", upper))
                if route.get("safe_speed_evidence_present") is not True or route.get("speed_basis") == "unknown":
                    self.result.violations.add("REGULATORY_EVIDENCE_MISSING")
                if universal.get("drifting_with_stopped_engine_banned"):
                    if route.get("engine_running") is False:
                        self.result.violations.add("ENGINE_STOPPED_DRIFT_VIOLATION")
                    elif route.get("engine_running") is not True:
                        self.result.violations.add("REGULATORY_EVIDENCE_MISSING")
                for z in rule["zone_rules"]:
                    if z["zone_type"] not in zones:
                        continue
                    upper = min(upper, z.get("max_speed_kn", upper))
                    if z.get("against_current_min_speed_kn") is None and z.get("with_current_min_speed_kn") is None:
                        continue
                    flow = self._hydro(reach["reach_id"], target).get("flow_velocity_mps")
                    if flow is None or route["direction"] not in {"upstream", "downstream"}:
                        self.result.violations.add("REGULATORY_EVIDENCE_MISSING")
                        continue
                    if abs(flow) > rule.get("flow_eps_mps", 0.05):
                        sign = 1 if route["direction"] == "downstream" else -1
                        key = "with_current_min_speed_kn" if sign * flow > 0 else "against_current_min_speed_kn"
                        if z.get(key) is not None:
                            lower = max(lower, z[key])
            predicates = rule["predicates"]
            if not exempt and predicates and route.get("small_vessel"):
                lane = route.get("selected_track")
                default = "recommended_route" if route.get("recommended_route_exists") else "lane_right_edge"
                allowed = lane == default or (lane == "traffic_lane_adjacent_outer" and all(
                    route.get(key) is True for key in ("safety_assured", "consistent_with_mainstream_flow",
                                                      "safe_distance_from_wharf_front")))
                if route.get("faster_hazmat_small_sea_ship") and lane == "lane_right_edge":
                    allowed = route.get("reported_to_msa_or_vts") is True
                if not allowed:
                    self.result.violations.add("ROUTING_SCHEME_VIOLATION")
            if not exempt and rule["covered_items"] and route.get("night_navigation"):
                covered = any(item["category"] in route["cargo_categories"]
                              and not set(item["item_exemptions"]) & set(route["item_exemptions"])
                              for item in rule["covered_items"])
                if covered and not all(route.get(key) is True for key in (
                        "night_navigation_necessary", "necessary_safety_measures_taken", "cautious_navigation")):
                    self.result.violations.add("NIGHT_NAVIGATION_VIOLATION")
        stw = route.get("stw_kn")
        if stw is not None and (lower <= speed <= upper) != (lower <= stw <= upper):
            self.result.violations.add("SPEED_BASIS_CONFLICT")
        if not lower <= speed <= upper:
            self.result.violations.add("SPEED_LIMIT_VIOLATION")

    def _movement(self, vid, leg, route, profile, start, end, speed):
        kind = leg["kind"]
        reach = self.facilities["reach"].get(leg["reach_id"])
        if not reach:
            self.result.violations.add("REACH_UNAVAILABLE")
            return False
        facility_id = leg.get("facility_id", leg["reach_id"])
        facility = self.facilities.get(kind, {}).get(facility_id)
        if kind in {"lock", "bridge"} and facility is None:
            self.result.violations.add("FACILITY_UNAVAILABLE")
            return False
        good = True
        for target in self._point_checks(leg, start, min(end, self.horizon), transit_end=end):
            self.step()
            progress = min(1, max(0, (minutes(target - self.origin) - start) / (end - start))) if end > start else 0
            position = leg["from_km"] + progress * (leg["to_km"] - leg["from_km"])
            self._restrictions(reach, leg, route, profile, target, speed, position=position)
            constraints = kind in {"lock", "bridge"} or reach.get("min_reach_ukc_m") is not None
            hydro = self._hydro(leg["reach_id"], target) if constraints else {}
            water = water_level_in_datum(hydro)
            if constraints and (water is None or hydro.get("datum_name") != self.datum
                                or hydro.get("data_quality_status") != "good"):
                self.result.violations.add("PHYSICAL_EVIDENCE_MISSING")
                good = False
                continue
            if reach.get("min_reach_ukc_m") is not None:
                squat = route.get("dynamic_squat_allowance_m", reach.get("dynamic_squat_allowance_m"))
                if squat is None or reach.get("maintained_depth_m") is None or reach.get("reference_zero_level_datum_m") is None:
                    self.result.violations.add("PHYSICAL_EVIDENCE_MISSING")
                    good = False
                else:
                    depth = rational(reach["maintained_depth_m"]) + water - rational(reach["reference_zero_level_datum_m"])
                    ukc = depth - rational(profile["draught_m"]) - rational(squat)
                    self.result.margins.append(ukc)
                    if ukc + TOL < rational(reach["min_reach_ukc_m"]):
                        self.result.violations.add("UKC_VIOLATION")
                        good = False
            if kind == "lock":
                ukc = water - rational(facility["sill_elev_m"]) - rational(profile["draught_m"])
                self.result.margins.append(ukc)
                if ukc + TOL < rational(facility["min_sill_ukc_m"]):
                    self.result.violations.add("LOCK_SILL_UKC_VIOLATION")
                    good = False
            if kind == "bridge":
                uncertainty = hydro.get("water_level_uncertainty_m")
                if uncertainty is None or route.get("cross_track_offset_m") is None:
                    self.result.violations.add("PHYSICAL_EVIDENCE_MISSING")
                    good = False
                    continue
                clearance = (rational(facility["deck_bottom_elev_m"]) - water
                             - rational(profile["air_draught_m"]) - rational(uncertainty))
                self.result.margins.append(clearance)
                if clearance + TOL < rational(facility["required_safety_margin_m"]):
                    self.result.violations.add("AIR_CLEARANCE_VIOLATION")
                    good = False
                occupied = rational(profile["beam_m"]) / 2 + abs(rational(route["cross_track_offset_m"]))
                half_width = rational(facility["navigable_span_width_m"]) / 2 - rational(facility.get("lateral_safety_margin_m", 0))
                if occupied > half_width + TOL:
                    self.result.violations.add("BRIDGE_WIDTH_VIOLATION")
                    good = False
        self._record(vid, kind, facility_id, start, min(end, self.horizon), route["direction"])
        return good

    def _mandatory_hold(self, route, profile, start, end):
        """Measure the union of closure intervals that block the remaining route."""
        ranges = []
        for leg in route["legs"]:
            reach = self.facilities["reach"].get(leg["reach_id"])
            if reach is None:
                continue
            left, right = sorted((leg["from_km"], leg["to_km"]))
            notices = self.query.active_notices(wall_time(self.origin, start), wall_time(self.origin, end),
                                                reach_ids=[reach["reach_id"]])
            self.query.work.add(len(notices) * len(self.snapshot.grants))
            for row in notices:
                scope = row["spatial_scope"]
                if (row["measure_type"] != "closure" or scope.get("km_start", left) > right
                        or scope.get("km_end", right) < left
                        or not self.snapshot.authority_scope_valid(row, reach["reach_id"])
                        or row["applies_to_vessel_classes"] and profile["vessel_class"] not in row["applies_to_vessel_classes"]):
                    continue
                lo = max(start, minutes(utc(row["valid_from_utc"]) - self.origin))
                hi = min(end, minutes(utc(row["valid_to_utc"]) - self.origin)) if row.get("valid_to_utc") else end
                ranges.append((lo, hi))
        total, cursor = Fraction(0), start
        for lo, hi in sorted(ranges):
            total += max(0, hi - max(lo, cursor))
            cursor = max(hi, cursor)
        return total

    def _hold(self, vid, facility_id, route, profile, start, end):
        holding = self.facilities["hold"].get(facility_id)
        if holding is None:
            self.result.violations.add("ANCHORAGE_UNAVAILABLE")
            return
        if not holding["hazmat_allowed"]:
            if has_hazmat(profile):
                self.result.violations.add("ANCHORAGE_HAZMAT_VIOLATION")
            elif profile.get("hazmat_declared") == "unknown":
                self.result.violations.add("PHYSICAL_EVIDENCE_MISSING")
        leg = {"reach_id": holding["reach_id"], "from_km": holding["km_start"], "to_km": holding["km_end"]}
        reach = self.facilities["reach"].get(leg["reach_id"])
        if reach:
            for target in self._point_checks(leg, start, end):
                self.step()
                self._restrictions(reach, leg, route, profile, target, 0, holding=True)
        else:
            self.result.violations.add("REACH_UNAVAILABLE")
        self._record(vid, "hold", facility_id, start, end, route["direction"])

    def _replay_vessel(self, vid, route, profile, actions, goal, safe_hold_only):
        arrival = max(Fraction(0), minutes(utc(route["arrival_utc"]) - self.origin))
        now, wait, excess = arrival, Fraction(0), Fraction(0)
        target_id, goal_type = goal.get("target_facility_id"), goal.get("goal_type")
        deadline = min(self.horizon, minutes(utc(goal["deadline_utc"]) - self.origin)) if "deadline_utc" in goal else self.horizon
        holding_goal = safe_hold_only or goal_type == "safe_hold"
        occupied_until_end = False
        complete = None
        initial_speed = route.get("initial_speed_kn")
        legs = list(route["legs"])
        cursor, action_index = 0, 0
        speed = None
        while now <= self.horizon and cursor < len(legs):
            self.step()
            leg = legs[cursor]
            leg_kind = leg["kind"]
            facility_id = leg.get("facility_id", leg["reach_id"])
            action = actions[action_index] if action_index < len(actions) else None
            action_start = minutes(utc(action["start_utc"]) - self.origin) if action else None
            if action and action_start < now:
                self.result.violations.add("ACTION_TIME_OR_ROUTE_VIOLATION")
                action_index += 1
                continue
            explicit_lock = bool(action and action["action_type"] == "TRANSIT_LOCK"
                                 and leg_kind == "lock" and action["target_facility_id"] == facility_id)
            explicit_reroute = False
            hold_site = leg.get("holding_anchorage_id", route.get("initial_anchorage_id") if cursor == 0 else None)
            if explicit_lock and action_start > now:
                if hold_site:
                    self._hold(vid, hold_site, route, profile, now, action_start)
                else:
                    self.result.violations.add("WAIT_LOCATION_UNVERIFIED")
                wait += action_start - now
                now = action_start
            if action and action_start == now:
                action_end = minutes(utc(action["end_utc"]) - self.origin)
                action_type = action["action_type"]
                if action_end > self.horizon:
                    self.result.violations.add("ACTION_TIME_OR_ROUTE_VIOLATION")
                    break
                if explicit_lock:
                    duration = rational(self.facilities["lock"].get(facility_id, {}).get("cycle_duration_min", -1))
                    if action_end - now != duration:
                        self.result.violations.add("LOCK_CYCLE_VIOLATION")
                    action_index += 1
                elif action_type in {"WAIT_AT_ANCHORAGE", "HOLD_BEFORE_BRIDGE"}:
                    site = action.get("anchorage_id") or action["target_facility_id"]
                    allowed = (site == hold_site and site is not None
                               and (action_type == "WAIT_AT_ANCHORAGE" or leg_kind == "bridge"))
                    if not allowed:
                        self.result.violations.add("WAIT_LOCATION_UNVERIFIED")
                    else:
                        self._hold(vid, site, route, profile, now, action_end)
                        occupied_until_end = action_end == self.horizon and (safe_hold_only or target_id in {None, site})
                    duration = action_end - now
                    wait += duration
                    if safe_hold_only:
                        excess += duration - self._mandatory_hold({**route, "legs": legs[cursor:]},
                                                                  profile, now, action_end)
                    now = action_end
                    action_index += 1
                    if now == self.horizon:
                        break
                    continue
                elif action_type == "REROUTE_BRANCH":
                    branch = route["branches"].get(action.get("target_branch_id"))
                    if (not branch or branch[0]["reach_id"] != leg["reach_id"]
                            or branch[0]["from_km"] != leg["from_km"]
                            or action["target_facility_id"] not in {None, facility_id, leg["reach_id"]}):
                        self.result.violations.add("ROUTING_SCHEME_VIOLATION")
                        action_index += 1
                        continue
                    else:
                        legs[cursor:] = branch
                        leg = legs[cursor]
                        leg_kind = leg["kind"]
                        facility_id = leg.get("facility_id", leg["reach_id"])
                        explicit_reroute = True
                    action_index += 1
                elif action_type == "SPEED_ADJUST":
                    speed = action.get("speed_kn")
                    if speed is None or speed <= 0 or (action["target_facility_id"] not in
                                                       {None, facility_id, leg["reach_id"]}):
                        self.result.violations.add("SPEED_LIMIT_VIOLATION")
                        action_index += 1
                        speed = None
                        continue
                    action_index += 1
                else:
                    self.result.violations.add("ACTION_TIME_OR_ROUTE_VIOLATION")
                    action_index += 1
                    continue
            else:
                action_end = None
            velocity = speed if speed is not None else initial_speed
            if velocity is None or velocity <= 0 or route["direction"] not in {"upstream", "downstream"}:
                self.result.violations.add("PHYSICAL_EVIDENCE_MISSING")
                break
            if leg_kind == "lock":
                duration = rational(self.facilities["lock"].get(facility_id, {}).get("cycle_duration_min", 0))
            elif speed is not None or "duration_min" not in leg:
                duration = abs(rational(leg["from_km"]) - rational(leg["to_km"])) / (rational(velocity) * rational("1.852")) * 60
            else:
                duration = rational(leg["duration_min"])
            end = now + duration
            if duration > 0 and now == self.horizon:
                break
            if speed is not None or explicit_reroute:
                if abs(action_end - end) > ACTION_TIME_TOL:
                    self.result.violations.add("ACTION_TIME_OR_ROUTE_VIOLATION")
                else:
                    # Snap accepted movements to the submitted clock for chained actions.
                    end = action_end
                if initial_speed and "duration_min" in leg:
                    wait += max(Fraction(0), duration - rational(leg["duration_min"]))
            if not self._movement(vid, leg, route, profile, now, end, velocity):
                break
            now, cursor, speed = end, cursor + 1, None
            if not holding_goal and (facility_id == target_id or (target_id is None and cursor == len(legs))):
                complete = now
                if goal_type == "pass_lock" and leg_kind != "lock":
                    complete = None
                if complete is not None:
                    break
        if action_index < len(actions):
            self.result.violations.add("ACTION_TIME_OR_ROUTE_VIOLATION")
        if holding_goal and occupied_until_end:
            complete = self.horizon
        if holding_goal and not occupied_until_end:
            self.result.violations.add("SAFE_HOLD_RESIDENCY_VIOLATION")
        weight = rational(goal.get("priority_weight", 1))
        self.result.delay += weight * wait
        self.result.excess_delay += weight * excess
        if complete is not None and complete <= deadline:
            self.result.completions[vid] = complete
        elif goal:
            self.result.unserved_penalty += weight * (self.horizon + 120)

    def _resource_checks(self):
        for (kind, facility_id), intervals in sorted(self.occupancy.items()):
            if kind not in {"lock", "hold", "reach"}:
                continue
            facility = self.facilities[kind][facility_id]
            if kind == "lock":
                groups = defaultdict(list)
                for use in intervals:
                    groups[use.start, use.end].append(use)
                ends = Fraction(-1)
                for (start, end), group in sorted(groups.items()):
                    self.step(1 + len(group))
                    if start < ends:
                        self.result.violations.add("LOCK_CAPACITY_VIOLATION")
                    ends = max(ends, end + rational(facility["clearance_buffer_min"]))
                    profiles = [self.profiles[use.vid] for use in group]
                    if len(group) > facility["max_vessels_per_lockage"]:
                        self.result.violations.update({"LOCK_CAPACITY_VIOLATION", "SIMULTANEOUS_RESOURCE_CONFLICT"})
                    length = sum(rational(p["loa_m"]) + rational(facility.get("longitudinal_safety_gap_m", 0)) for p in profiles)
                    width = rational(facility["width_m"]) - rational(facility.get("lateral_margin_m", 0))
                    if length > rational(facility["length_m"]) + TOL or any(rational(p["beam_m"]) > width + TOL for p in profiles):
                        self.result.violations.add("LOCK_DIMENSION_VIOLATION")
                    if len({use.direction for use in group}) > 1:
                        self.result.violations.add("LOCK_DIRECTION_VIOLATION")
                    if not facility["allow_hazmat_mixing"] and len(group) > 1:
                        if any(p.get("hazmat_declared") == "unknown" for p in profiles):
                            self.result.violations.add("PHYSICAL_EVIDENCE_MISSING")
                        if any(has_hazmat(p) for p in profiles):
                            self.result.violations.add("LOCK_HAZMAT_MIXING_VIOLATION")
            else:
                capacity = facility.get("max_berths") if kind == "hold" else facility.get("max_occupancy")
                active = set()
                events = sorted((t, phase, i) for i, use in enumerate(intervals)
                                for t, phase in ((use.end, 0), (use.start, 1)))
                for time, phase, i in events:
                    self.step()
                    if not phase:
                        active.remove(i)
                        continue
                    active.add(i)
                    if kind == "hold":
                        self.result.max_queue = max(self.result.max_queue, len(active))
                    if capacity is not None and len(active) > capacity:
                        self.result.violations.add("ANCHORAGE_CAPACITY_VIOLATION" if kind == "hold" else "REACH_CAPACITY_VIOLATION")
                        if capacity == 1 and any(j != i and intervals[j].start == time for j in active):
                            self.result.violations.add("SIMULTANEOUS_RESOURCE_CONFLICT")
                    if kind == "reach" and len({intervals[j].direction for j in active}) > 1:
                        target = wall_time(self.origin, time)
                        notices = self.query.active_notices(target, reach_ids=[facility_id])
                        self.query.work.add(len(notices) * len(self.snapshot.grants))
                        one_way = any(row["measure_type"] == "one_way" and not row["applies_to_vessel_classes"]
                                      and row["spatial_scope"].get("km_start", facility["km_start"]) <= facility["km_start"]
                                      and row["spatial_scope"].get("km_end", facility["km_end"]) >= facility["km_end"]
                                      and self.snapshot.authority_scope_valid(row, facility_id) for row in notices)
                        # Spatially narrower notices are checked at each vessel's actual position.
                        if facility.get("one_way") or facility.get("alternating_direction") or one_way:
                            self.result.violations.add("REACH_DIRECTION_CONFLICT")

    def run(self, actions, goals=None, safe_hold_only=False):
        actions_by_vessel = defaultdict(list)
        for action in actions:
            actions_by_vessel[action["vessel_id"]].append(action)
        fleet = set(self.snapshot.tracks)
        if not actions_by_vessel.keys() <= fleet:
            self.result.violations.add("VESSEL_NOT_IN_SCENARIO")
        if goals is not None and set(goals) != fleet:
            self.result.violations.add("FLEET_OBJECTIVES_INVALID")
        top = self.query.topology(self.origin)
        self.zones = top["zones"] if top else []
        self.query.work.add(len(self.zones))
        for vid in sorted(fleet):
            self.step()
            profile = self.query.profile(vid)
            route = self.snapshot.routes.get(vid)
            if (profile is None or route is None or any(profile.get(key) is None for key in
                   ("loa_m", "beam_m", "draught_m", "air_draught_m", "hazmat_declared"))):
                self.result.violations.add("PHYSICAL_EVIDENCE_MISSING")
                continue
            self.profiles[vid] = profile
            self._replay_vessel(vid, route, profile,
                                sorted(actions_by_vessel[vid], key=lambda a: utc(a["start_utc"])),
                                (goals or {}).get(vid, {}), safe_hold_only)
        self._resource_checks()
        self.result.delay += self.result.unserved_penalty
        self.result.excess_delay += self.result.unserved_penalty
        return self.result


def preview(query, actions, horizon, forecast_run_id):
    for action in actions:
        query.vessel(action["vessel_id"])
        require(query.at <= utc(action["start_utc"]) < utc(action["end_utc"])
                <= wall_time(query.at, rational(horizon)))
    sim = QueueSimulation(query, horizon, forecast_run_id)
    replay = sim.run(actions)
    return {"visible_conflict_count": len(replay.violations), "estimated_max_queue_len": replay.max_queue,
            "min_observed_margin_m": float(min(replay.margins)) if replay.margins else None,
            "sim_steps_used": replay.steps, "pinned_forecast_run_id": sim.run_id,
            "available_forecast_runs": sim.available_runs}


def fcfs_plan(query, horizon, *, prioritize_clearance=False):
    """Generate public arrival-order or limited clearance-priority lock actions."""
    simulation = QueueSimulation(query, horizon)
    queues = defaultdict(list)
    for vid, route in query.snapshot.routes.items():
        if route["legs"] and route["legs"][0]["kind"] == "lock":
            legs = route["legs"]
            arrival = max(Fraction(0), minutes(utc(route["arrival_utc"]) - query.at))
            profile = query.profile(vid)
            if profile:
                bridge = any(leg["kind"] == "bridge" for leg in legs)
                queues[legs[0]["facility_id"]].append((arrival, vid, profile["air_draught_m"] if bridge else 0))
    actions = []

    def append(vid, kind, facility, start, end):
        actions.append({"vessel_id": vid, "action_type": kind, "target_facility_id": facility,
                        "start_utc": stamp(wall_time(query.at, start)), "end_utc": stamp(wall_time(query.at, end))})

    for lock_id, arrivals in sorted(queues.items()):
        lock = simulation.facilities["lock"][lock_id]
        next_available = Fraction(0)
        for arrival, vid, air_draught in sorted(arrivals, key=lambda r: (-r[2], r[0], r[1]) if prioritize_clearance else r[:2]):
            start = max(next_available, arrival)
            end = start + rational(lock["cycle_duration_min"])
            if end > rational(horizon):
                continue
            hold = query.snapshot.routes[vid]["legs"][0].get("holding_anchorage_id")
            if start > arrival and hold:
                append(vid, "WAIT_AT_ANCHORAGE", hold, arrival, start)
            append(vid, "TRANSIT_LOCK", lock_id, start, end)
            next_available = end + rational(lock["clearance_buffer_min"])
    validate_actions(actions)
    return actions
