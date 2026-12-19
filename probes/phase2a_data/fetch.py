"""Fetch only listed public endpoints. Run on root_seetacloud with Python 3.10+."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import urlencode, urljoin
from zipfile import is_zipfile

BASE = Path("/root/autodl-tmp/riverbench_data")
PEGEL = "https://pegelonline.wsv.de/webservices/rest-api/v2"
USGS = "https://api.waterdata.usgs.gov/ogcapi/v1/collections"
ELWIS = "https://www.elwis.de/DE/dynamisch/IENC/"
LPMS = "https://corpslocks.usace.army.mil/lpwb"
CWMS = "https://cwms-data.usace.army.mil/cwms-data"
OSM_QUERY = ('[out:json][timeout:25];(way["waterway"="river"]["name"="Rhein"]'
             '(50.729,7.098,50.744,7.121);way["bridge"]["name"~"Kennedy"]'
             '(50.729,7.098,50.744,7.121););out tags;')


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def query(url, **params):
    return url + "?" + urlencode(params)


def write_json(path, data):
    path.write_bytes((json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
                      + "\n").encode("utf-8"))


def endpoints(day, run, pegel_station):
    start = day + "T00:00:00Z"
    end = day + "T23:59:59Z"
    pegel = PEGEL + "/stations/" + pegel_station + "/W/measurements.json"
    usgs_station = "USGS-03277200"
    return {
        "de_ienc_index": (ELWIS, "html"),
        "de_ienc_module": (ELWIS + "Download?file=WW31_2026-06-14_310_866", "html"),
        "de_station": (PEGEL + "/stations/" + pegel_station + ".json?includeTimeseries=true", "json"),
        "de_datum": ("https://pegelonline.wsv.de/gast/stammdaten?pegelnr=2710080", "html"),
        "de_pegel": (query(pegel, start=start, end=end), "json"),
        "de_pegel_window": (query(pegel, start="2026-11-01T00:00:00Z", end=end), "json"),
        "de_pegel_old": (query(pegel, start="2026-11-01T00:00:00Z", end="2026-11-02T00:00:00Z"), "json"),
        "de_osm": (query("https://overpass.kumi.systems/api/interpreter", data=OSM_QUERY), "json"),
        "de_osm_alt": (query("https://overpass-api.de/api/interpreter", data=OSM_QUERY), "json"),
        "us_lpms": ("https://ndc.ops.usace.army.mil/ords/f?p=108:1", "html"),
        "us_lpms_queue": (query(LPMS + "/xml.lockqueue", in_river="OH", in_lock="41"), "HEAD"),
        "us_lpms_tonnage": (query(LPMS + "/xml.tonnage", in_river="OH", in_lock="41"), "xml"),
        "us_markland": ("https://www.lrd.usace.army.mil/Missions/Projects/Article/3638563/markland-locks-and-dam/", "html"),
        "us_usgs_site": ("https://waterdata.usgs.gov/nwis/uv/?referred_module=sw&site_no=03277200", "html"),
        "us_usgs_metadata": (query(USGS + "/time-series-metadata/items",
                                   monitoring_location_id=usgs_station, f="json", limit=100), "json"),
        "us_usgs": (query(USGS + "/continuous/items", monitoring_location_id=usgs_station,
                          parameter_code="00065", time=f"{start}/{end}", f="json", limit=200), "json"),
        "us_cwms_catalog": (query(CWMS + "/catalog/TIMESERIES", office="LRL",
                                  like=".*[Mm][Aa][Rr][Kk][Ll][Aa][Nn][Dd].*",
                                  **{"page-size": 100}), "json"),
        "us_forecast": (query("https://single-runs-api.open-meteo.com/v1/forecast", latitude=38.77,
                              longitude=-84.96, run=run, models="ecmwf_ifs", timezone="GMT",
                              hourly="visibility,wind_speed_10m", wind_speed_unit="ms", forecast_days=2), "json"),
        "cn_inland": ("https://xxgk.mot.gov.cn/2020/gz/202112/t20211227_3633536.html", "html"),
        "cn_jiangsu": ("https://xxgk.mot.gov.cn/jigou/haishi/202104/t20210413_3565858.html", "html"),
        "cn_2019": ("https://xxgk.mot.gov.cn/jigou/haishi/202006/t20200630_3319431.html", "html"),
        "cn_2019_text": ("https://xxgk.mot.gov.cn/jigou/haishi/202006/P020200630640907079563.pdf", "pdf"),
        "cn_2025": ("https://www.sh.msa.gov.cn/hsfg/content.jspx?cid=352AADCC028F1D22E06309580AC692E5", "html"),
        "cn_2025_text_mirror": ("https://legis.maritime-insight.cn/d/hsfj-2b7f5e", "html"),
        "cn_notice": ("https://cj.msa.gov.cn/xxgk/xxgkml/hxtg/202610/t20261022_3614040_slhxq.shtml", "html"),
    }


def payload_matches(path, kind):
    if kind == "json":
        try:
            json.loads(path.read_bytes())
            return True
        except (UnicodeError, ValueError):
            return False
    if kind == "zip":
        return is_zipfile(path)
    with path.open("rb") as stream:
        prefix = stream.read(2048).lstrip().lower()
    signatures = {"html": (b"<!doctype html", b"<html"), "xml": (b"<?xml",), "pdf": (b"%pdf-",)}
    return any(signature in prefix for signature in signatures[kind])


def fetch(raw, item):
    asset, (url, kind) = item
    destination = raw / f"{asset}.{kind}"
    partial = destination.with_suffix(".partial")
    started = now()
    result = subprocess.run(
        ["curl", "--silent", "--show-error", "--location", "--max-redirs", "4",
         "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "8",
         "--max-time", "240" if kind == "zip" else "40", "--max-filesize", "100000000",
         "--user-agent", "RiverBench/phase2a-data-probe",
         "--write-out", "%{http_code}\t%{url_effective}\t%{content_type}",
         "--output", str(partial), *(["--head"] if kind == "HEAD" else []), url],
        capture_output=True, text=True, check=False,
    )
    finished = now()
    status, final_url, content_type = (result.stdout.split("\t", 2) + ["", "", ""])[:3]
    receipt = dict(asset_id=asset, url=url, final_url=final_url, method="HEAD" if kind == "HEAD" else "GET",
                   started_at_utc=started, fetched_at_utc=finished, http_status=int(status or 0) or None,
                   curl_exit=result.returncode, content_type=content_type or None, error=None, file=None)
    if result.returncode:
        receipt["error"] = result.stderr.strip()
    elif not 200 <= int(status) < 300:
        receipt["error"] = f"HTTP {status}"
    elif kind == "HEAD":
        receipt["error"] = "Headers only; per-vessel payload excluded."
    elif not payload_matches(partial, kind):
        receipt["error"] = "Response did not match expected content type or signature."
    else:
        partial.replace(destination)
        receipt["file"] = describe(destination)
    partial.unlink(missing_ok=True)
    return receipt


def describe(path):
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": digest.hexdigest()}


def chart_request(receipts):
    for receipt in receipts:
        if receipt["asset_id"] != "de_ienc_module" or not receipt["file"]:
            continue
        html = Path(receipt["file"]["path"]).read_text(encoding="utf-8")
        match = re.search(r'href="([^"]+(?:\.zip|DownloadFile[^"]*))"', html, re.I)
        if match:
            return urljoin(receipt["url"], match[1].replace("&amp;", "&")), "zip"
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", help="New archive label, e.g. 20261219a")
    parser.add_argument("--day", required=True)
    parser.add_argument("--run", required=True, help="Single Runs UTC initialization, YYYY-MM-DDTHH:MM")
    parser.add_argument("--pegel-station", default="BONN")
    parser.add_argument("--chart-url", help="Exact official ZIP URL if the module changes")
    parser.add_argument("--cwms-series", help="Public series identifier from the CWMS catalog")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", args.capture):
        parser.error("invalid capture label")
    raw = BASE / "public_raw" / "phase2a" / args.capture
    processed = BASE / "public_processed" / "phase2a" / args.capture
    raw.mkdir(parents=True)
    processed.mkdir(parents=True)
    sources = endpoints(args.day, args.run, args.pegel_station)
    if args.cwms_series:
        sources["us_cwms"] = (query(CWMS + "/timeseries", name=args.cwms_series, office="LRL",
                                    unit="m", begin=args.day + "T00:00:00Z",
                                    end=args.day + "T23:59:59Z"), "json")
    with ThreadPoolExecutor(max_workers=8) as pool:
        receipts = list(pool.map(lambda item: fetch(raw, item), sources.items()))
    chart = (args.chart_url, "zip") if args.chart_url else chart_request(receipts)
    if chart:
        receipts.append(fetch(raw, ("de_ienc", chart)))
    write_json(processed / "fetch_receipts.json", receipts)
    print(processed / "fetch_receipts.json")


if __name__ == "__main__":
    main()
