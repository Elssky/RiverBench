"""Target the public alternatives used in the Phase 2a capture."""
import argparse
from concurrent.futures import ThreadPoolExecutor

from fetch import BASE, CWMS, ELWIS, PEGEL, fetch, query, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", choices=["20261219c", "20261219d", "20261219e", "20261219f", "20261219g"])
    args = parser.parse_args()
    raw = BASE / "public_raw" / "phase2a" / args.capture
    processed = BASE / "public_processed" / "phase2a" / args.capture
    raw.mkdir(parents=True)
    processed.mkdir(parents=True)
    chart = "WW31_2026-07-30_310_866"
    pegel = PEGEL + "/stations/593647aa-9fea-43ec-a7d6-6476a76ae868/W/measurements.json"
    if args.capture == "20261219c":
        sources = {
            "de_ienc_module": (ELWIS + "Download?file=" + chart, "html"),
            "de_ienc": (ELWIS + "File:" + chart + ":%20Rhein", "zip"),
            "de_osm_bbox": ("https://api.openstreetmap.org/api/0.6/map.json?bbox=7.105,50.735,7.115,50.741", "json"),
            "de_pegel": (query(pegel, start="2026-12-19T00:00:00Z", end="2026-12-19T23:59:59Z"), "json"),
            "de_pegel_window": (query(pegel, start="2026-11-01T00:00:00Z", end="2026-12-19T23:59:59Z"), "json"),
            "de_pegel_old": (query(pegel, start="2026-11-01T00:00:00Z", end="2026-11-02T00:00:00Z"), "json"),
            "us_lpms_catalog": ("https://catalog.data.gov/dataset/corps-locks", "html"),
            "us_lpms_queue": (query("https://corpslocks.usace.army.mil/lpwb/xml.lockqueue",
                                    in_river="OH", in_lock="41"), "HEAD"),
            "us_lpms_tonnage": (query("https://corpslocks.usace.army.mil/lpwb/xml.tonnage",
                                      in_river="OH", in_lock="41"), "xml"),
            "us_cwms_legacy": (query("https://cwms.sec.usace.army.mil/cwms-data/catalog/TIMESERIES",
                                     office="LRL", like=".*Markland.*", **{"page-size": 100}), "json"),
            "us_cwms_catalog": (query(CWMS + "/catalog/TIMESERIES", office="LRL",
                                      like=".*Markland.*", **{"page-size": 100}), "json"),
            "cn_2019_alt": ("https://xxgk.mot.gov.cn/2020/jigou/haishi/202006/t20200630_3319431.html", "html"),
            "cn_2019_pdf_alt": ("https://xxgk.mot.gov.cn/2020/jigou/haishi/202006/P020200630640907079563.pdf", "pdf"),
            "cn_notice_js": ("https://www.js.msa.gov.cn/art/2026/12/7/art_75_1622946.html", "html"),
        }
    elif args.capture == "20261219d":
        sources = {
            "de_osm_coffee": (query("https://overpass.private.coffee/api/interpreter",
                                    data='[out:json][timeout:20];(way["waterway"="river"]["name"="Rhein"]'
                                         '(50.735,7.105,50.741,7.115);way["bridge"]["name"~"Kennedy"]'
                                         '(50.735,7.105,50.741,7.115););out tags;'), "json"),
            "cn_2019_msa": ("https://www.msa.gov.cn/public/documents/document/mdqw/ntez/~edisp/20191118040513494.pdf", "pdf"),
            "de_osm_www": ("https://www.openstreetmap.org/api/0.6/map.json?bbox=7.105,50.735,7.115,50.741", "json"),
            "cn_2025_text": ("https://cj.msa.gov.cn/xxgk/zc/zcfg/202506/t20250605_3418563.shtml", "html"),
        }
    elif args.capture == "20261219e":
        sources = {"de_ienc": (ELWIS + "File:" + chart + ":%20Rhein", "zip")}
    elif args.capture == "20261219f":
        sources = {
            "de_osm_bbox": ("https://api.openstreetmap.org/api/0.6/map.json?bbox=7.105,50.735,7.115,50.741", "json"),
            "us_lpms": ("https://ndc.ops.usace.army.mil/ords/f?p=108:1", "html"),
            "us_lpms_queue": (query("https://corpslocks.usace.army.mil/lpwb/xml.lockqueue",
                                    in_river="OH", in_lock="41"), "HEAD"),
            "us_lpms_tonnage": (query("https://corpslocks.usace.army.mil/lpwb/xml.tonnage",
                                      in_river="OH", in_lock="41"), "xml"),
            "us_lpms_iwr": ("https://www.iwr.usace.army.mil/About/Technical-Centers/NDC-Navigation-and-Civil-Works-Decision-Support/NDC-Locks/", "html"),
            "us_markland": ("https://www.lrd.usace.army.mil/Missions/Projects/Article/3638563/markland-locks-and-dam/", "html"),
            "us_cwms_catalog": (query(CWMS + "/catalog/TIMESERIES", office="LRL",
                                      like=".*Markland.*", **{"page-size": 100}), "json"),
        }
    else:
        reports = "https://ndc.ops.usace.army.mil/ords/r/lpms/corps-locks/"
        sources = {
            "us_lpms_services": (reports + "data-web-services", "html"),
            "us_lpms_monthly": (reports + "monthly-tonnage-report", "html"),
            "us_cwms_location": (query(CWMS + "/locations/Markland", office="LRL", unit="m"), "json"),
            "us_cwms": (query(CWMS + "/timeseries", office="LRL", name="Markland.Stage.Inst.15Minutes.0.USGS-raw",
                              unit="m", begin="2026-12-19T00:00:00Z", end="2026-12-19T03:00:00Z"), "json"),
            "us_cwms_elevation": (query(CWMS + "/timeseries", office="LRL", name="Markland.Elev.Inst.0.0.NAVI-rev",
                                        unit="m", begin="2026-12-19T00:00:00Z", end="2026-12-19T03:00:00Z"), "json"),
        }
    with ThreadPoolExecutor(max_workers=7) as pool:
        receipts = list(pool.map(lambda item: fetch(raw, item), sources.items()))
    write_json(processed / "fetch_receipts.json", receipts)
    print(processed / "fetch_receipts.json")


if __name__ == "__main__":
    main()
