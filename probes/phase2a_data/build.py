"""Build engineering fixtures from the sanitized server summary."""
from datetime import timedelta
import hashlib
import json
from math import cos, radians
from pathlib import Path
from random import Random

from fetch import write_json
from gate import checked, timestamp
from laws import GORGES, JIANGSU, clauses, jiangsu_notice

FIXTURES = "probes/phase2a_data/fixtures"
DOCS = "docs/data"
MODEL = "ECMWF IFS HRES 9 km Cycle 50R1"
TRACK_ORIGIN_DEG = 0.01
METRES_PER_LAT_DEG = 111_320
METRES_PER_LON_DEG = METRES_PER_LAT_DEG * cos(radians(TRACK_ORIGIN_DEG))
TRACK_STEP_S = 90
METRES_PER_NAUTICAL_MILE = 1_852


def shift(iso, *, minutes=0, seconds=0):
    return (timestamp(iso) + timedelta(minutes=minutes, seconds=seconds)).isoformat().replace("+00:00", "Z")


def frame(observed, available=None, source="synthetic_delay"):
    return dict(observed_at_utc=observed, available_at_utc=available or observed, clock_source=source)


def version(identifier, observed, available=None):
    return dict(version_id=identifier, version_seq=1, status="active", **frame(observed, available))


def water(station, reach, datum, **details):
    fields = dict(station_id=station, reach_id=reach, datum_name=datum, data_kind="measured",
                  gauge_zero_to_datum_m=None, water_level_datum_m=None, water_level_uncertainty_m=None,
                  flow_velocity_mps=None, cross_current_mps=None, visibility_m=None, visibility_source=None,
                  wind_speed_mps=None, data_quality_status="missing")
    fields.update(details)
    return fields


def observation_join(rows, *, as_of, start, end, reach):
    cutoff, begin, stop = map(timestamp, (as_of, start, end))
    return [row for row in rows if row["reach_id"] == reach
            and begin <= timestamp(row["observed_at_utc"]) < stop
            and timestamp(row["observed_at_utc"]) <= cutoff
            and timestamp(row["available_at_utc"]) <= cutoff]


def vessel(index, reach, cutoff, rng):
    identifier = f"VES_{rng.getrandbits(64):016x}"
    observed = shift(cutoff, minutes=-50)
    upstream = index == 1
    direction = -1 if upstream else 1
    sog_kn = 7.4 if upstream else 6.4
    start_km = reach["km_end"] - 0.08 if upstream else reach["km_start"] + 0.14
    cross_track_m = -8.0 if upstream else 8.0
    step_km = direction * sog_kn * METRES_PER_NAUTICAL_MILE / 1000 / 3600 * TRACK_STEP_S
    static = dict(**version(identifier + "_V1", observed), vessel_class="cargo",
                  loa_m=86, beam_m=9.5, draught_m=2.4, air_draught_m=6.2,
                  hazmat_declared="none", declared_direction="upstream" if upstream else "downstream",
                  declared_dest_node=reach["upstream_node_id"] if upstream else reach["downstream_node_id"],
                  static_eta_utc=None)
    records = []
    for step in range(3):
        at = shift(cutoff, minutes=-2, seconds=(step - 2) * TRACK_STEP_S)
        river_km = round(start_km + step * step_km, 6)
        # Easting counts from the same synthetic reach start for both vessels.
        easting_m = (river_km - reach["km_start"]) * 1000
        lat = TRACK_ORIGIN_DEG + cross_track_m / METRES_PER_LAT_DEG
        lon = TRACK_ORIGIN_DEG + easting_m / METRES_PER_LON_DEG
        records.append(dict(**frame(at, shift(at, minutes=1)), lat=round(lat, 9), lon=round(lon, 9),
                            sog_kn=sog_kn, speed_basis="sog", cog_deg=270 if upstream else 90,
                            nav_status="underway_using_engine", mapped_reach_id=reach["reach_id"],
                            river_km=river_km, cross_track_offset_m=cross_track_m))
    return dict(vessel_id=identifier, static_versions=[static], records=records)


def scenario(group, number, summary):
    region, corridor, reach, km, datum, ref = {
        "de": ("Bonn", "CORR_RHEIN", "DE_BONN", 654.8, "NHN", 45.2),
        "us": ("Markland", "CORR_OHIO", "US_MARKLAND", 855.0, "SIM_LOCAL", 100.0),
        "cn": (("江苏", JIANGSU, "CN_JS_DEMO", 1.0, "Wusong_1954", 8.0)
               if number <= 10 else ("三峡", GORGES, "CN_TG_DEMO", 2.0, "Wusong_1954", 8.0)),
    }[group]
    identifier = f"RB_SCN_{number:04d}"
    cutoff = shift("2026-12-19T01:45:00Z", minutes=number % 4)
    start, end = "2026-12-19T00:00:00Z", "2026-12-19T04:00:00Z"
    initial = shift(cutoff, minutes=-60)
    topo_id = "TOPO_" + identifier
    lock_id = "LOCK_" + reach
    topology = dict(**version(topo_id, initial), topology_version=topo_id, datum_name=datum,
                    effective_from_utc=initial, effective_to_utc=None,
                    nodes=[{"node_id": "N_UP"}, {"node_id": "N_DOWN"}],
                    reaches=[dict(reach_id=reach, km_start=round(km - 0.3, 3), km_end=round(km + 0.7, 3), upstream_node_id="N_UP",
                                  downstream_node_id="N_DOWN", maintained_depth_m=4.6,
                                  reference_zero_level_datum_m=ref, zone_type="traffic_lane")],
                    bridges=[dict(bridge_id="BRIDGE_" + reach, reach_id=reach, river_km=km + 0.12,
                                  deck_bottom_elev_m=ref + 10, required_safety_margin_m=0.5,
                                  navigable_span_width_m=45)],
                    locks=[] if group == "de" else [
                        dict(lock_id=lock_id, reach_id=reach, river_km=km + 0.38, length_m=180.0,
                             width_m=22.0, sill_elev_m=ref - 4, min_sill_ukc_m=0.5, cycle_duration_min=25,
                             clearance_buffer_min=5, max_vessels_per_lockage=2, allow_hazmat_mixing=False)],
                    anchorages=[dict(anchorage_id="ANC_" + reach, reach_id=reach,
                                     km_start=round(km - 0.22, 3), km_end=round(km - 0.08, 3),
                                     max_berths=3, hazmat_allowed=False)])
    rng = Random(f"riverbench-phase2a-public:{identifier}")
    vessels = [vessel(i, topology["reaches"][0], cutoff, rng) for i in range(2)]
    if group == "de":
        station = summary["bonn_station"]
        offset = station["gauge_zero_to_datum_m"]
        observations = [water(station["station_id"], reach, datum, gauge_zero_to_datum_m=offset,
                              water_level_datum_m=round(offset + row["gauge_reading_cm"] / 100, 3),
                              **frame(row["observed_at_utc"], row["available_at_utc"], "post_hoc_archived"),
                              data_quality_status="suspect")
                        for row in summary["bonn_observations"]]
    else:
        observations = [water("SIM_" + reach, reach, datum, gauge_zero_to_datum_m=ref,
                              water_level_datum_m=ref + 0.35, water_level_uncertainty_m=0.05,
                              flow_velocity_mps=0.85, cross_current_mps=0.12,
                              visibility_m=1700, visibility_source="synthetic", wind_speed_mps=2.1,
                              **frame(shift(cutoff, minutes=-10), shift(cutoff, minutes=-9)),
                              data_quality_status="good")]
    forecasts = []
    if group != "de":
        run_at = shift(cutoff, minutes=-30)
        forecasts.append(water("SIM_" + reach, reach, datum, data_kind="issued_forecast",
                               run_id="SIM_RUN_" + identifier, model_version="synthetic_constant_v1",
                               init_time_utc=run_at, issued_at_utc=shift(run_at, minutes=5),
                               available_at_utc=shift(run_at, minutes=6), target_utc=shift(cutoff, minutes=30),
                               water_level_datum_m=ref + 0.35, gauge_zero_to_datum_m=ref,
                               water_level_uncertainty_m=0.05, visibility_m=1700, visibility_source="synthetic",
                               clock_source="synthetic_delay", data_quality_status="good"))
    regulation_clauses = ([row for row in clauses() if row["corridor_id"] in {corridor, "CN_INLAND"}]
                          if group == "cn" else [])
    # Keep visible legal versions for downstream target-time queries, including
    # historical targets outside the operational observation window.
    notice = jiangsu_notice(reach) if corridor == JIANGSU else None
    visible_notices = ([notice] if notice and summary["source_markers"].get("cn_notice_js")
                       and all(summary["source_markers"]["cn_notice_js"].values())
                       and timestamp(notice["available_at_utc"]) <= timestamp(cutoff)
                       and timestamp(notice["valid_from_utc"]) < timestamp(end)
                       and timestamp(notice["valid_to_utc"]) > timestamp(start) else [])
    queue_snapshots = [] if group == "de" else [
        dict(**version("Q_" + identifier, shift(cutoff, minutes=-8), shift(cutoff, minutes=-7)),
             snapshot_id="Q_" + identifier, lock_id=lock_id, waiting_upstream_count=1,
             waiting_downstream_count=1, estimated_wait_min=25)]
    return dict(scenario_id=identifier, snapshot_version="phase2a-data-v1", as_of_utc=cutoff,
                region=region, corridor_id=corridor, reach_id=reach,
                window=dict(start_utc=start, end_utc=end),
                origins=dict(traffic="fully_synthetic", topology="synthetic_parameters",
                             queue="synthetic_parameters" if queue_snapshots else "missing",
                             forecast="synthetic_parameters" if forecasts else "missing",
                             hydrology="de_pegel" if group == "de" else "synthetic_parameters"),
                ais_tracks=dict(scenario_id=identifier, snapshot_version="phase2a-data-v1",
                                anonymization_policy=dict(vessel_id_mode="scenario_scoped_random_pseudonym",
                                                          data_origin="fully_synthetic", timestamp_shifted=False,
                                                          pii_stripped=True),
                                vessels=vessels, version_events=[]),
                waterway_topology=topology, version_events=[],
                lock_queue_snapshots=queue_snapshots,
                hydromet_timeseries=observation_join(observations, as_of=cutoff, start=start, end=end, reach=reach)
                + [row for row in forecasts if timestamp(row["available_at_utc"]) <= timestamp(cutoff)
                   and timestamp(start) <= timestamp(row["target_utc"]) < timestamp(end)],
                weather_alerts=[], regulation_clauses=regulation_clauses,
                navigation_notices=visible_notices, notice_events=[])


def build(summary, output):
    fixtures = output / FIXTURES
    fixtures.mkdir(parents=True, exist_ok=True)
    for index, group in enumerate(("de", "us", "cn")):
        write_json(fixtures / f"{group}.json", [
            scenario(group, number, summary) for number in range(index * 4 + 1, index * 4 + 5)
        ])
    osm = summary["osm_features"]
    if osm:
        write_json(fixtures / "de_osm_odbl.json", dict(
            attribution="© OpenStreetMap contributors", license="ODbL-1.0",
            license_url="https://opendatacommons.org/licenses/odbl/1-0/",
            attribution_url="https://www.openstreetmap.org/copyright",
            description="Bonn reach. Exact-name deduplication and feature categories only. Geometry omitted.",
            reach_id="DE_BONN", features=[dict(feature=kind, name=name, source_asset_id=source,
                                               available_at_utc=available)
                                         for kind, name, source, available in sorted({
                                             (row["feature"], row["name"], row["source_asset_id"], row["available_at_utc"])
                                             for row in osm})]))
    # Keep the actual archive out of the issued_forecast tool stream.
    forecast = [row for row in summary["forecast_archive"] if
                "2026-12-19T00:00:00Z" <= row["target_utc"] < "2026-12-19T04:00:00Z"]
    write_json(fixtures / "us_single_run_archive.json", dict(
        reach_id="US_MARKLAND", attribution="Open-Meteo and ECMWF",
        license="CC-BY-4.0", license_url="https://creativecommons.org/licenses/by/4.0/",
        attribution_url="https://open-meteo.com/en/docs/single-runs-api",
        modifications="UTC normalization, select four targets, strip geometry and response internals",
        model_version=MODEL, data_kind="archived_single_run", clock_source="post_hoc_archived",
        records=[dict(row, run_id="ECMWF_IFS_20261218T1800Z") for row in forecast]))


def repo_files(root):
    return [dict(path=path.relative_to(root).as_posix(), bytes=path.stat().st_size,
                 sha256=hashlib.sha256(path.read_bytes()).hexdigest(), outbound_scan=checked(path))
            for path in sorted((root / FIXTURES).iterdir()) if path.is_file()]


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    parser.add_argument("--output", type=Path, default=Path("."))
    args = parser.parse_args()
    build(json.loads(args.summary.read_bytes()), args.output)
