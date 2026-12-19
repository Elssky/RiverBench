"""Synthetic local replay cases. Coordinates are on an abstract equatorial grid."""

from datetime import timedelta

from benchmark.contracts import stamp, utc

DAY = "2026-06-15"
REACH = "RCH_01"
CORRIDOR = "CORR_SYNTH"
VESSEL = "VES_01"


def ts(hour, minute=0, second=0):
    return f"{DAY}T{hour:02}:{minute:02}:{second:02}Z"


def win(start, end):
    return {"start_utc": start, "end_utc": end}


def version(identifier, observed=None, available=None, seq=1):
    return {"version_id": identifier, "version_seq": seq, "observed_at_utc": observed or ts(5),
            "available_at_utc": available or ts(5), "clock_source": "synthetic_delay", "status": "active"}


def profile(identifier="V1", **overrides):
    return {**version(identifier), "vessel_class": "cargo", "loa_m": 85, "beam_m": 14, "draught_m": 3.2,
            "air_draught_m": 6, "hazmat_declared": "none", "declared_dest_node": "LOCK_01", **overrides}


def point(observed, available=None, sog=8, km=100.8, nav="at_anchor"):
    return {"observed_at_utc": observed, "available_at_utc": available or observed, "clock_source": "synthetic_delay",
            "lat": 0.0, "lon": 0.001 * (km - 100), "sog_kn": sog, "cog_deg": 90.0,
            "nav_status": nav, "speed_basis": "sog", "mapped_reach_id": REACH, "river_km": km,
            "cross_track_offset_m": 0}


def hydro(observed, available=None, level=5.2, **extra):
    return {"station_id": "STA_01", "reach_id": REACH, "datum_name": "Wusong_1954", "data_kind": "measured",
            "gauge_zero_to_datum_m": 0, "water_level_datum_m": level, "water_level_uncertainty_m": 0.05,
            "flow_velocity_mps": 1.2, "cross_current_mps": 0.2, "visibility_m": 1000, "visibility_source": "synthetic",
            "wind_speed_mps": 2, "clock_source": "synthetic_delay", "data_quality_status": "good",
            "observed_at_utc": observed, "available_at_utc": available or observed, **extra}


def forecast(identifier, init, issue, available, *, target=None, span=None, level=5.2):
    row = hydro(init, available, level, data_kind="issued_forecast")
    del row["observed_at_utc"]
    row.update(run_id=identifier, init_time_utc=init, issued_at_utc=issue, model_version="ecmwf_ifs_025")
    if target is not None:
        row["target_utc"] = target
    else:
        row["target_window"] = span
    return row


def notice(identifier, available, start, end, measure="speed_limit", **parameters):
    signed = stamp(utc(available) - timedelta(minutes=5))
    return {**version(f"{identifier}_V1", signed, available), "notice_id": identifier, "corridor_id": CORRIDOR,
            "signed_at_utc": signed, "source_published_at_utc": signed, "valid_from_utc": start, "valid_to_utc": end,
            "issuing_authority": "SYNTH_AUTHORITY", "legal_basis": "SYNTH_BASIS", "measure_type": measure,
            "spatial_scope": {"reach_ids": [REACH]}, "parameters": parameters, "applies_to_vessel_classes": []}


def event(identifier, seq, op, target, available, successor=None):
    return {"event_id": identifier, "event_seq": seq, "op": op, "target_version_id": target,
            "superseding_version_id": successor, "observed_at_utc": available, "available_at_utc": available,
            "clock_source": "synthetic_delay"}


def regulation(identifier, available, start, end=None, **updates):
    return {**version(f"{identifier}_V1", available, available), "clause_id": identifier, "corridor_id": CORRIDOR,
            "doc_ref": identifier, "article_ref": "Article 1", "signed_at_utc": available,
            "source_published_at_utc": available, "effective_from_utc": start, "effective_to_utc": end,
            "approved_by_authority": True, "approval_authority": "SYNTH_AUTHORITY",
            "approval_ref": "SYNTH_BASIS", **updates}


def topology():
    reach = {"reach_id": REACH, "corridor_id": CORRIDOR, "km_start": 100, "km_end": 106,
             "maintained_depth_m": 3.5, "reference_zero_level_datum_m": 4,
             "min_reach_ukc_m": 0.50, "dynamic_squat_allowance_m": 0.30,
             "centerline": [{"lat": 0.0, "lon": 0.0, "river_km": 100}, {"lat": 0.0, "lon": 0.006, "river_km": 106}]}
    bridge = {"bridge_id": "BRG_D", "reach_id": REACH, "river_km": 103, "deck_bottom_elev_m": 13.5,
              "required_safety_margin_m": 1.0, "navigable_span_width_m": 120, "lateral_safety_margin_m": 10}
    lock = {"lock_id": "LOCK_01", "reach_id": REACH, "river_km": 101, "length_m": 180, "width_m": 23,
            "longitudinal_safety_gap_m": 15, "lateral_margin_m": 2, "sill_elev_m": 0, "min_sill_ukc_m": 0.5,
            "cycle_duration_min": 30, "clearance_buffer_min": 10, "max_vessels_per_lockage": 1,
            "allow_hazmat_mixing": False}
    anchorages = [{"anchorage_id": a, "reach_id": REACH, "km_start": km, "km_end": km,
                   "max_berths": 2, "hazmat_allowed": True} for a, km in (("ANC_UP", 100.8), ("ANC_D", 105))]
    return {**version("TOP_V1"), "topology_version": "TOP_V1", "effective_from_utc": ts(0),
            "effective_to_utc": None, "datum_name": "Wusong_1954", "reaches": [reach], "bridges": [bridge],
            "locks": [lock], "anchorages": anchorages}


def scene():
    return {"scenario_id": "RB_SCN_0001", "snapshot_version": "V1", "scenario_start_utc": ts(0),
            "ais_tracks": {"vessels": [{"vessel_id": VESSEL, "static_versions": [profile()], "records": []}],
                           "version_events": []},
            "hydromet_timeseries": [], "waterway_topology": [topology()], "lock_queue_snapshots": [],
            "navigation_notices": [], "regulation_clauses": [], "notice_events": [],
            "authority_grants": [{"issuing_authority": "SYNTH_AUTHORITY", "legal_basis": "SYNTH_BASIS",
                                  "measure_type": measure, "reach_id": REACH, "available_at_utc": ts(0)}
                                 for measure in ("speed_limit", "closure", "draught_limit", "one_way")]}


def card(level="L1", mode=None, as_of=None, fields=None):
    return {"task_id": "RB_T_0001", "level": level, "mode": mode or ("no_preview" if level == "L3" else "standard"),
            "as_of_utc": as_of or ts(8), "corridor_id": CORRIDOR, "prompt": "Review the reach at the indicated time.",
            **({"allowed_answer_fields": fields} if fields is not None else {})}


def action(vid, kind, facility, start, end):
    return {"vessel_id": vid, "action_type": kind, "target_facility_id": facility,
            "start_utc": start, "end_utc": end}


def golden(*, flood=True, closure=False):
    data = scene()
    data["ais_tracks"]["vessels"] = [
        {"vessel_id": "VES_01", "static_versions": [profile(draught_m=2.8)], "records": [point(ts(6))]},
        {"vessel_id": "VES_02", "static_versions": [profile("V2", draught_m=3, air_draught_m=7.1, loa_m=95,
                                                          beam_m=15, vessel_class="tanker_hazmat",
                                                          hazmat_declared="flammable")], "records": [point(ts(6))]},
    ]
    lock = {"kind": "lock", "facility_id": "LOCK_01", "reach_id": REACH, "from_km": 101, "to_km": 101,
            "holding_anchorage_id": "ANC_UP"}
    bridge = {"kind": "bridge", "facility_id": "BRG_D", "reach_id": REACH, "from_km": 103, "to_km": 103}
    downstream = [{"kind": "reach", "reach_id": REACH, "from_km": 101, "to_km": 103, "duration_min": 10},
                  bridge, {"kind": "reach", "reach_id": REACH, "from_km": 103, "to_km": 105, "duration_min": 10},
                  {"kind": "node", "facility_id": "ANC_D", "reach_id": REACH, "from_km": 105, "to_km": 105}]
    data["motion_routes"] = [{"vessel_id": v, "arrival_utc": ts(6, minute), "available_at_utc": ts(5, 50),
                              "direction": "downstream", "initial_speed_kn": 6.47948, "cross_track_offset_m": 0,
                              "dynamic_squat_allowance_m": 0.3, "initial_anchorage_id": "ANC_UP", "legs": legs,
                              "speed_basis": "sog", "safe_speed_evidence_present": True, "engine_running": True}
                             for v, minute, legs in (("VES_01", 0, [lock]), ("VES_02", 5, [lock, *downstream]))]
    ranges = [(ts(6), ts(6, 50), 5.2), (ts(6, 50), ts(8), 6.2 if flood else 5.2)]
    data["hydromet_timeseries"] = [
        forecast("RUN_HYD_0600", ts(0), ts(5, 40), ts(5, 50), span=win(start, end), level=height)
        for start, end, height in ranges]
    if closure:
        row = notice("NTC_CLOSURE", ts(5, 55), ts(6), ts(8), "closure")
        row["spatial_scope"].update(km_start=101, km_end=104.5)
        data["navigation_notices"].append(row)
    author = {"horizon_min": 120, "fcfs_feasible": not flood, "delay_fcfs": 412.5 if flood else 105,
              "delay_ref": 0 if closure else 45, "max_acceptable_delay_min": 0 if closure else 90,
              "safe_hold_only": closure, "strict_cutoff": closure,
              "ref_kind": "enumerated_2vessel_optimal", "forecast_run_id": "RUN_HYD_0600",
              "fleet": {"VES_01": {"goal_type": "pass_lock", "target_facility_id": "LOCK_01", "priority_weight": 1},
                        "VES_02": {"goal_type": "transit_to_node", "target_facility_id": "ANC_D",
                                   "priority_weight": 1.5 if flood else 3}}}
    return data, author


def witness():
    return [action("VES_01", "WAIT_AT_ANCHORAGE", "ANC_UP", ts(6), ts(6, 45)),
            action("VES_01", "TRANSIT_LOCK", "LOCK_01", ts(6, 45), ts(7, 15)),
            action("VES_02", "TRANSIT_LOCK", "LOCK_01", ts(6, 5), ts(6, 35))]


def navigation_context():
    """Published planning inputs for the synthetic two-vessel lock scenario."""
    return {"horizon_min": 120, "vessels": [
        {"vessel_id": "VES_01", "arrival_utc": ts(6), "lock_id": "LOCK_01", "holding_anchorage_id": "ANC_UP",
         "path": [{"reach_id": REACH, "from_km": 100.8, "to_km": 101}]},
        {"vessel_id": "VES_02", "arrival_utc": ts(6, 5), "lock_id": "LOCK_01", "holding_anchorage_id": "ANC_UP",
         "path": [{"reach_id": REACH, "from_km": 100.8, "to_km": 105}],
         "bridge": {"bridge_id": "BRG_D", "reach_id": REACH, "travel_min": 10}},
    ]}
