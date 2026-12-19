"""Capture additional Phase 2a public evidence without changing Wave-1 files."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json

from fetch import BASE, PEGEL, USGS, describe, endpoints, fetch, query, write_json
from inspect_capture import coverage, read, utc

BONN_STATION = "593647aa-9fea-43ec-a7d6-6476a76ae868"
WINDOWS = {
    "de": ("2026-12-19T00:00:00Z", "2026-12-19T04:00:00Z"),
    "us": ("2026-11-24T00:00:00Z", "2026-11-24T04:00:00Z"),
    "cn_js": ("2026-12-12T00:00:00Z", "2026-12-12T04:00:00Z"),
    "cn_tg_2019_and_gap": ("2024-06-30T14:00:00Z", "2024-06-30T18:00:00Z"),
    "cn_tg_2025": ("2025-05-12T02:00:00Z", "2025-05-12T06:00:00Z"),
}
BONN_ARCHIVE = ("2026-12-16T00:00:00Z", "2026-12-16T04:00:00Z")
US_RUN = "2026-11-23T18:00"
PROCESSED = BASE / "public_processed" / "phase2a"


def capture(label):
    raw = BASE / "public_raw" / "phase2a" / label
    output = PROCESSED / label
    previous = json.loads((PROCESSED / "release/source_summary.json").read_bytes())
    raw.mkdir()
    output.mkdir()
    start, stop = WINDOWS["us"]
    pegel = f"{PEGEL}/stations/{BONN_STATION}/W/measurements.json"
    sources = endpoints(start[:10], US_RUN, BONN_STATION)
    requests = {
        "de_pegel_historical": (query(pegel, start=BONN_ARCHIVE[0], end=BONN_ARCHIVE[1]), "json"),
        "us_usgs_historical": (query(USGS + "/continuous/items", monitoring_location_id="USGS-03277200",
                                     parameter_code="00065", time=f"{start}/{stop}", f="json", limit=200), "json"),
        "us_forecast_historical": sources["us_forecast"],
    }
    with ThreadPoolExecutor(max_workers=len(requests)) as pool:
        receipts = list(pool.map(lambda item: fetch(raw, item), requests.items()))
    write_json(output / "fetch_receipts.json", receipts)
    if failed := [(row["asset_id"], row["error"]) for row in receipts if not row["file"]]:
        raise ValueError(f"historical requests failed: {failed}")
    bonn_receipt, usgs_receipt, run_receipt = receipts
    bonn = sorted(
        [dict(observed_at_utc=utc(row["timestamp"]), gauge_reading_cm=row["value"],
              available_at_utc=bonn_receipt["fetched_at_utc"]) for row in read(bonn_receipt)
         if BONN_ARCHIVE[0] <= utc(row["timestamp"]) < BONN_ARCHIVE[1]],
        key=lambda row: row["observed_at_utc"],
    )
    usgs = []
    for feature in read(usgs_receipt)["features"]:
        prop = feature["properties"]
        if (prop["monitoring_location_id"], prop["parameter_code"], prop["unit_of_measure"]) != (
            "USGS-03277200", "00065", "ft"
        ):
            raise ValueError("USGS station, parameter or unit mismatch")
        observed = utc(prop["time"])
        if start <= observed < stop:
            usgs.append(dict(observed_at_utc=observed, gauge_reading_m=round(float(prop["value"]) * 0.3048, 4),
                             available_at_utc=usgs_receipt["fetched_at_utc"], approval_status=prop["approval_status"]))
    usgs.sort(key=lambda row: row["observed_at_utc"])
    data = read(run_receipt)
    if data["utc_offset_seconds"] != 0 or data["hourly_units"]["visibility"] != "m" or data["hourly_units"]["wind_speed_10m"] != "m/s":
        raise ValueError("unexpected Single Runs timezone or units")
    hourly = data["hourly"]
    run = US_RUN + ":00Z"
    forecast = [
        dict(run_utc=run, init_time_utc=run, target_utc=t + ":00Z", issued_at_utc=None,
             available_at_utc=run_receipt["fetched_at_utc"], visibility_m=v, wind_speed_mps=w)
        for t, v, w in zip(hourly["time"], hourly["visibility"], hourly["wind_speed_10m"], strict=True)
        if start <= t + ":00Z" < stop
    ]
    if not bonn or not usgs or len(forecast) != 4 or any(
        row["visibility_m"] is None or row["wind_speed_mps"] is None for row in forecast
    ):
        raise ValueError("incomplete historical source evidence")
    previous["coverage"].update(
        de_pegel_historical=coverage(bonn, "observed_at_utc"),
        us_usgs_historical=coverage(usgs, "observed_at_utc"),
        us_forecast_historical=coverage(forecast, "target_utc"),
    )
    previous["forecast_archive"] = forecast
    previous["join_checks"]["US_MARKLAND"].update(
        usgs_points_in_window=len(usgs), single_run_targets_in_window=len(forecast),
        original_cwms_points_in_window=previous["join_checks"]["US_MARKLAND"].pop("cwms_points_in_window"),
    )
    previous["historical_windows"] = {
        key: {"start_utc": bounds[0], "end_utc": bounds[1]} for key, bounds in WINDOWS.items()
    }
    previous["historical_windows"]["de_additional_archive"] = {
        "start_utc": BONN_ARCHIVE[0], "end_utc": BONN_ARCHIVE[1],
    }
    write_json(output / "bonn_gage_post_hoc.json", bonn)
    write_json(output / "markland_gage_server_only.json", usgs)
    write_json(output / "source_summary.json", previous)
    print(json.dumps({asset: previous["coverage"][asset] for asset in requests}))


def inventory(labels):
    original = json.loads((PROCESSED / "release/server_inventory.json").read_bytes())
    for label in labels:
        folder = PROCESSED / label
        receipt = folder / "fetch_receipts.json"
        original["fetch_receipts"].extend(
            dict(row, capture=label) for row in json.loads(receipt.read_bytes())
        )
        original["server_files"].extend(describe(path) for path in sorted(folder.glob("*.json")))
    print(json.dumps(original, allow_nan=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", nargs="+")
    parser.add_argument("--inventory", action="store_true")
    args = parser.parse_args()
    if any(not label.isascii() or not label.replace("-", "").isalnum() for label in args.labels):
        parser.error("invalid capture label")
    if args.inventory:
        inventory(args.labels)
    elif len(args.labels) == 1:
        capture(args.labels[0])
    else:
        parser.error("provide one new capture label")
