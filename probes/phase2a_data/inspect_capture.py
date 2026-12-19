"""Read public captures on the server and export only selected evidence."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import html
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

from fetch import BASE, describe, write_json


def utc(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("source UTC offset required")
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def read(receipt):
    return json.loads(Path(receipt["file"]["path"]).read_bytes())


def chart_cells(receipt):
    # DSID is the S-57 dataset identification record. Parse only identifiers,
    # edition/update, dates and producer agency. Geometry stays in the ZIP.
    cells = []
    with ZipFile(receipt["file"]["path"]) as archive:
        catalog_name = next(name for name in archive.namelist() if name.endswith("/CATALOG.031"))
        catalog = archive.read(catalog_name)
        for name in archive.namelist():
            if not name.upper().endswith(".000"):
                continue
            with archive.open(name) as cell:
                for _ in range(6):
                    leader = cell.read(24)
                    if not leader:
                        break
                    size, base = int(leader[:5]), int(leader[12:17])
                    record = leader + cell.read(size - 24)
                    length, position, tag = [int(leader[i:i+1]) for i in (20, 21, 23)]
                    width = length + position + tag
                    for offset in range(24, base - 1, width):
                        field = record[offset:offset + width]
                        if field[:tag] != b"DSID" or leader[6:7] == b"L":
                            continue
                        start = base + int(field[tag + length:])
                        data = record[start:start + int(field[tag:tag + length])]
                        identifier, edition, update, tail = data[7:].split(b"\x1f", 3)
                        # DSNM begins after RCNM/RCID/EXPP/INTU (7 bytes).
                        dates = [tail[:8].decode("ascii"), tail[8:16].decode("ascii")]
                        cells.append({"cell_id": identifier.decode("ascii"),
                                      "edition": edition.decode("ascii"), "update": update.decode("ascii"),
                                      "update_application_date": dates[0], "issue_date": dates[1]})
    for cell in cells:
        match = re.search(re.escape(cell["cell_id"].encode("ascii"))
                          + rb"\x1f\x1f[^\x1f]*\x1fBIN(-?[\d.]+)\x1f(-?[\d.]+)\x1f(-?[\d.]+)\x1f(-?[\d.]+)\x1f", catalog)
        if match:
            south, west, north, east = map(float, match.groups())
            # Bonn gauge and Kennedy Bridge inside the catalog envelope.
            cell["contains_bonn"] = all(south <= lat <= north and west <= lon <= east
                                        for lat, lon in ((50.7364, 7.108), (50.7382, 7.1103)))
    return cells


def coverage(rows, clock):
    times = [row[clock] for row in rows]
    return dict(count=len(times), first_utc=min(times, default=None), last_utc=max(times, default=None))


def build(captures, output):
    receipts = []
    receipt_files = []
    for label in captures:
        path = BASE / "public_processed" / "phase2a" / label / "fetch_receipts.json"
        receipt_files.append(describe(path))
        receipts.extend(dict(row, capture=label) for row in json.loads(path.read_bytes()))
    successful = {row["asset_id"]: row for row in receipts if row["file"]}
    summary = {"coverage": {}, "source_markers": {}, "chart_cells": [], "osm_features": []}
    station = successful.get("de_station")
    if station:
        doc = read(station)
        series = next(row for row in doc["timeseries"] if row["shortname"] == "W")
        summary["bonn_station"] = {"station_id": doc["uuid"], "river_km": doc["km"],
                                   "gauge_zero_to_datum_m": series["gaugeZero"]["value"],
                                   "unit": series["unit"], "datum_name": "NHN"}
    curves = {}
    for asset in ("de_pegel", "de_pegel_window", "de_pegel_old"):
        if asset in successful:
            receipt = successful[asset]
            rows = [{"observed_at_utc": utc(row["timestamp"]), "gauge_reading_cm": row["value"],
                     "available_at_utc": receipt["fetched_at_utc"]} for row in read(receipt)]
            curves[asset] = rows
            summary["coverage"][asset] = coverage(rows, "observed_at_utc")
    summary["bonn_observations"] = curves.get("de_pegel", [])
    if "de_ienc" in successful:
        summary["chart_cells"] = chart_cells(successful["de_ienc"])
    for endpoint in ("de_osm_bbox", "de_osm_www", "de_osm_alt", "de_osm", "de_osm_coffee"):
        if endpoint not in successful:
            continue
        receipt = successful[endpoint]
        for entry in read(receipt)["elements"]:
            tags = entry.get("tags", {})
            name = tags.get("name")
            if entry["type"] == "way" and ((name == "Rhein" and tags.get("waterway") == "river")
                                          or (name and "Kennedy" in name and tags.get("bridge"))):
                summary["osm_features"].append({"feature": "river" if name == "Rhein" else "bridge",
                                                "name": name, "source_asset_id": endpoint,
                                                "available_at_utc": receipt["fetched_at_utc"]})
        if summary["osm_features"]:
            break
    if "us_usgs" in successful:
        receipt = successful["us_usgs"]
        rows = []
        for feature in read(receipt)["features"]:
            prop = feature["properties"]
            if (prop["monitoring_location_id"], prop["parameter_code"]) != ("USGS-03277200", "00065"):
                raise ValueError("USGS station/parameter mismatch")
            if prop["unit_of_measure"] != "ft":
                raise ValueError("unexpected gage-height unit")
            rows.append(dict(observed_at_utc=utc(prop["time"]), gauge_reading_m=round(float(prop["value"]) * 0.3048, 4),
                             available_at_utc=receipt["fetched_at_utc"], approval_status=prop["approval_status"]))
        summary["coverage"]["us_usgs"] = coverage(rows, "observed_at_utc")
        write_json(output / "markland_gage_server_only.json", rows)
    if "us_forecast" in successful:
        receipt = successful["us_forecast"]
        data = read(receipt)
        if data["utc_offset_seconds"] != 0 or data["hourly_units"]["visibility"] != "m" or data["hourly_units"]["wind_speed_10m"] != "m/s":
            raise ValueError("unexpected forecast timezone or units")
        run = parse_qs(urlsplit(receipt["url"]).query)["run"][0] + ":00Z"
        hourly = data["hourly"]
        forecast = [dict(run_utc=run, init_time_utc=run, target_utc=t + ":00Z",
                         issued_at_utc=None, available_at_utc=receipt["fetched_at_utc"],
                         visibility_m=v, wind_speed_mps=w) for t, v, w in zip(
                             hourly["time"], hourly["visibility"], hourly["wind_speed_10m"], strict=True)]
        summary["forecast_archive"] = forecast
        summary["coverage"]["us_forecast"] = coverage(forecast, "target_utc")
    for asset in ("us_cwms", "us_cwms_elevation"):
        if asset in successful:
            report = read(successful[asset])
            summary["coverage"][asset] = coverage(
                [{"time_utc": utc(datetime.fromtimestamp(row[0] / 1000, timezone.utc).isoformat())}
                 for row in report["values"]], "time_utc")
    for asset in ("us_lpms_services", "us_lpms_monthly"):
        if asset in successful:
            source = Path(successful[asset]["file"]["path"])
            summary["source_markers"][asset] = {"resolved_to_home": "Corps Locks - Home" in source.read_text(encoding="utf-8")}
    summary["join_checks"] = {
        "DE_BONN": {"chart_cells_covering_station_and_bridge": [
                        row["cell_id"] for row in summary["chart_cells"] if row.get("contains_bonn")],
                    "osm_feature_categories": sorted({row["feature"] for row in summary["osm_features"]}),
                    "observations_in_window": len(summary["bonn_observations"])},
        "US_MARKLAND": {"usgs_points_in_window": summary["coverage"].get("us_usgs", {}).get("count", 0),
                        "single_run_targets_in_window": sum(
                            "2026-12-19T00:00:00Z" <= row["target_utc"] < "2026-12-19T04:00:00Z"
                            for row in summary.get("forecast_archive", [])),
                        "cwms_points_in_window": summary["coverage"].get("us_cwms", {}).get("count", 0),
                        "lpms_aggregate_acquired": "us_lpms_tonnage" in successful},
    }
    markers = {
        "cn_inland": ("交通部令1991年第30号", "中俄国境", "紧迫危险", "报交通部批准"),
        "cn_jiangsu": ("交海规〔2021〕1号", "第二十四条", "第十四条", "第十条"),
        "cn_2025_text": ("第7号", "慈湖河口", "成贵高铁宜宾金沙江大桥", "第二十一条", "有效期5年"),
        "cn_notice_js": ("苏航通〔2026〕1667号", "2026年12月8日", "2027年1月25日"),
    }
    for source, terms in markers.items():
        if source in successful:
            content = Path(successful[source]["file"]["path"]).read_text(encoding="utf-8", errors="replace")
            plain = re.sub(r"\s+", "", html.unescape(re.sub("<[^>]+>", "", content)))
            summary["source_markers"][source] = {term: term in plain for term in terms}
    write_json(output / "source_summary.json", summary)
    derived = [describe(path) for path in sorted(output.glob("*.json")) if path.name != "server_inventory.json"]
    write_json(output / "server_inventory.json", {
        "fetch_receipts": receipts, "server_files": receipt_files + derived,
    })
    print(json.dumps({"coverage": summary["coverage"], "chart_cells": len(summary["chart_cells"]),
                      "osm": dict(Counter(row["feature"] for row in summary["osm_features"])),
                      "source_markers": summary["source_markers"]}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", nargs="+")
    args = parser.parse_args()
    if any(not re.fullmatch(r"[a-zA-Z0-9_-]+", label) for label in args.captures):
        parser.error("invalid capture label")
    output = BASE / "public_processed" / "phase2a" / "release"
    output.mkdir(parents=True, exist_ok=True)
    build(args.captures, output)


if __name__ == "__main__":
    main()
