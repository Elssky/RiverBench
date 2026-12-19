"""Generate the repository and server manifest plus asset release ledger."""
import argparse
import json
from pathlib import Path

from build import DOCS, FIXTURES, VERSION, repo_files
from fetch import write_json
from gate import scan, timestamp
from laws import active_rules

COPYRIGHT_CN = "https://wb.flk.npc.gov.cn/flfg/PDF/3d00c03d87cf4863878081a3e1b54638.pdf"
USGS_LICENSE = "https://www.usgs.gov/data-management/data-licensing"
USGS_SITE = "https://waterdata.usgs.gov/nwis/uv/?referred_module=sw&site_no=03277200"
WINDOW_SOURCES = {
    "de": ("de_pegel",),
    "de_additional_archive": ("de_pegel_historical",),
    "us": ("us_usgs_historical", "us_forecast_historical"),
    "cn_js": ("cn_jiangsu", "cn_notice_js"),
    "cn_tg_2019_and_gap": ("cn_2019_msa", "cn_2025", "cn_2025_text"),
    "cn_tg_2025": ("cn_2025", "cn_2025_text"),
}

# (asset family, endpoint receipt IDs, license, permission for this specific
# release, permitted transformations, official sources, covered fixture files)
ASSETS = [
    ("DE_ELWIS", "de_ienc de_ienc_index de_ienc_module", "GeoNutzV §§ 2–3",
     False, "WSV Rhein package and target-cell edition recorded. No chart values or geometry copied; chart-level third-party rights remain unresolved.",
     ["https://www.elwis.de/DE/dynamisch/IENC/", "https://www.gesetze-im-internet.de/geonutzv/__2.html",
      "https://www.gesetze-im-internet.de/geonutzv/__3.html"], []),
    ("DE_PEGEL", "de_station de_datum de_pegel de_pegel_window de_pegel_old de_pegel_historical", "DL-DE->Zero-2.0",
     True, "WSV Bonn W, keep timestamps and water level; cm to m and +42.713 m NHN, discard contact and station geometry. December 16 samples arrived after their target window and remain server-only.",
     ["https://www.wasserstaende.de/webservice/dokuRestapi", "https://www.wasserstaende.de/webservice/guideRestapi",
      "https://www.govdata.de/dl-de/zero-2-0"], ["de.json"]),
    ("DE_OSM", "de_osm de_osm_alt de_osm_bbox de_osm_www de_osm_coffee", "ODbL 1.0",
     True, "Separate attributed ODbL file with deduplicated names and categories. Discard IDs, editors, tags and geometry.",
     ["https://www.openstreetmap.org/copyright", "https://opendatacommons.org/licenses/odbl/1-0/"], ["de_osm_odbl.json"]),
    ("US_LPMS", "us_lpms us_lpms_queue us_lpms_tonnage us_lpms_catalog us_lpms_iwr us_markland us_lpms_services us_lpms_monthly",
     "US federal official-work rule subject to provenance and third-party rights", False,
     "Only public pages and potential aggregate data fetched. Queue endpoint used HEAD only. No landed aggregates or vessel records admitted.",
     ["https://data.defense.gov/Featured-API/",
      "https://www.iwr.usace.army.mil/About/Technical-Centers/NDC-Navigation-and-Civil-Works-Decision-Support/NDC-Locks/",
      "https://www.govinfo.gov/link/uscode/17/105"], []),
    ("US_USGS", "us_usgs us_usgs_site us_usgs_metadata us_usgs_historical", "U.S. public domain for USGS-produced data, with third-party exceptions",
     False, "03277200 downstream lock-side stage converted from ft to m for server verification. USACE and Duke cooperation noted; record rights and gage-to-NAVD88 offset unresolved.",
     [USGS_LICENSE, "https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits", USGS_SITE], []),
    ("US_CWMS", "us_cwms us_cwms_legacy us_cwms_catalog us_cwms_location us_cwms_elevation",
     "CDA public access; provenance-dependent reuse", False,
     "Record public LRL series identity and requested interval. Both time-series payloads returned empty; no assumption about third-party redistribution.",
     ["https://water.usace.army.mil/data", "https://github.com/USACE/cwms-data-api/wiki"], []),
    ("US_SINGLE_RUN", "us_forecast us_forecast_historical", "CC BY 4.0 data; free API non-commercial access terms",
     True, "Open-Meteo and ECMWF attribution, date normalization and four time targets. Official issuance and historical first access could not be established.",
     ["https://open-meteo.com/en/docs/single-runs-api", "https://open-meteo.com/en/terms",
      "https://creativecommons.org/licenses/by/4.0/"], ["us_single_run_archive.json"]),
    ("CN_INLAND_RULE", "cn_inland", "中华人民共和国著作权法第五条第一项",
     True, "Articles 2–4 summarized as structured predicates; source consolidated through 2003.",
     [COPYRIGHT_CN, "https://xxgk.mot.gov.cn/2020/gz/202112/t20211227_3633536.html"], ["cn.json"]),
    ("CN_JIANGSU_RULE", "cn_jiangsu", "中华人民共和国著作权法第五条第一项",
     True, "Articles 2, 10, 14 and 24 structured. Scope and clause-specific exceptions preserved.",
     [COPYRIGHT_CN, "https://xxgk.mot.gov.cn/jigou/haishi/202104/t20210413_3565858.html"], ["cn.json"]),
    ("CN_2019_RULE", "cn_2019 cn_2019_text cn_2019_alt cn_2019_pdf_alt cn_2019_msa", "中华人民共和国著作权法第五条第一项",
     True, "Extract articles 2, 3 and 36. Keep textual kilometre boundaries and expiry, omit PDF and attachments.",
     [COPYRIGHT_CN, "https://xxgk.mot.gov.cn/jigou/haishi/202006/t20200630_3319431.html",
      "https://www.msa.gov.cn/public/documents/document/mdqw/ntez/~edisp/20191118040513494.pdf"], ["cn.json"]),
    ("CN_2025_RULE", "cn_2025 cn_2025_text cn_2025_text_mirror", "中华人民共和国著作权法第五条第一项",
     True, "Structure articles 2, 7, 19 and 21. Keep textual boundaries and effective interval.",
     [COPYRIGHT_CN, "https://www.sh.msa.gov.cn/hsfg/content.jspx?cid=352AADCC028F1D22E06309580AC692E5",
      "https://cj.msa.gov.cn/xxgk/zc/zcfg/202506/t20250605_3418563.shtml",
      "https://www.peopleapp.com/newspaper?date=2025.05.15"], ["cn.json"]),
    ("CN_PUBLIC_NOTICES", "cn_notice cn_notice_js", "Public factual metadata and official legal/administrative predicates",
     True, "Release only provenance, author, coarse area, date interval and caution flag for Jiangsu 1667. Omit full text, names, contacts, markers and geometry; no blanket webpage license.",
     [COPYRIGHT_CN, "https://www.js.msa.gov.cn/art/2026/12/7/art_75_1622946.html",
      "https://cj.msa.gov.cn/xxgk/xxgkml/hxtg/202610/t20261022_3614040_slhxq.shtml"], ["cn.json"]),
    ("RB_SYNTHETIC", "", "RiverBench original generated fixture material", True,
     "Engineered parameters. Fully synthetic local track plane and scenario-scoped pseudonyms. No calibrated private input or identity crosswalk.",
     [], ["de.json", "us.json", "cn.json"]),
]


def generate(inventory, summary, root):
    fixtures = repo_files(root)
    by_name = {Path(row["path"]).name: row for row in fixtures}
    available = set(by_name)
    receipts = inventory["fetch_receipts"]
    covered = {source for asset in ASSETS for source in asset[1].split()}
    if unknown := {row["asset_id"] for row in receipts} - covered:
        raise ValueError(f"unclassified source receipt: {sorted(unknown)}")
    assets = []
    for asset_id, names, license_name, permission, transform, sources, files in ASSETS:
        matching = [row for row in receipts if row["asset_id"] in names.split()]
        paths = [by_name[name] for name in files if name in available]
        assets.append(dict(asset_id=asset_id, license=license_name, official_basis_urls=sources,
                           redistributable_in_repo=permission, transformation=transform,
                           outbound_scan_status="passed_for_listed_repo_files" if paths else "server_only_no_payload_release",
                           repository_slices=paths, fetch_attempts=matching))
    files = {entry["path"]: entry for entry in inventory["server_files"]}
    files.update({row["file"]["path"]: row["file"] for row in receipts if row["file"]})
    successful = {row["asset_id"]: row for row in receipts if row["file"]}
    window_evidence = {
        name: [{key: successful[asset][key] for key in ("asset_id", "capture", "fetched_at_utc")}
               for asset in WINDOW_SOURCES[name]]
        for name in summary["historical_windows"]
    }
    joins = dict(summary["join_checks"])
    for case in json.loads((root / FIXTURES / "cn.json").read_bytes()):
        reach, cutoff = case["reach_id"], case["as_of_utc"]
        found, status = active_rules(case["regulation_clauses"], case["corridor_id"], cutoff, cutoff)
        at = timestamp(cutoff)
        notices = [row["parameters"]["doc_ref"] for row in case["navigation_notices"]
                   if timestamp(row["available_at_utc"]) <= at
                   and timestamp(row["valid_from_utc"]) <= at < timestamp(row["valid_to_utc"])
                   and reach in row["spatial_scope"]["reach_ids"]]
        item = joins.setdefault(reach, {"corridor_id": case["corridor_id"], "scenarios": []})
        item["scenarios"].append(dict(scenario_id=case["scenario_id"], as_of_utc=cutoff,
                                      applicable_clause_ids=[row["clause_id"] for row in found],
                                      legal_window_status=status, matching_notice_refs=notices))
    manifest = dict(version=VERSION, host="root_seetacloud",
                    repository_files=fixtures, server_files=sorted(files.values(), key=lambda row: row["path"]),
                    coverage=summary["coverage"], historical_windows=summary["historical_windows"],
                    historical_window_evidence=window_evidence, join_checks=joins,
                    chart_cell_evidence=[row for row in summary["chart_cells"] if row.get("contains_bonn")])
    for data in (assets, manifest):
        findings = scan(data)
        if any(findings.values()):
            raise ValueError(f"metadata outbound scan: {findings}")
    docs = root / DOCS
    docs.mkdir(parents=True, exist_ok=True)
    write_json(docs / "asset_license_registry.json", {"version": manifest["version"], "assets": assets})
    write_json(docs / "manifest_phase2a.json", manifest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("summary", type=Path)
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args()
    generate(json.loads(args.inventory.read_bytes()), json.loads(args.summary.read_bytes()), args.root)
