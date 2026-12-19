"""Release validation for fixture values and context."""
from datetime import datetime
import json
from pathlib import Path
import re

MAX_BYTES = 5_000_000
UTC = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z\Z")
MMSI = re.compile(r"(?<![A-Za-z0-9])\d{9}(?![A-Za-z0-9])")
LOCAL = re.compile(r"(?:(?<![a-z])[a-z]:[\\/]|file:/+|/(?:Users|home|mnt)/)", re.I)
CONFIDENTIAL = re.compile(r"保密通航管控|内部管制原文|INTERNAL_CONTROL_RECORD|VTS_INTERNAL_" r"ONLY", re.I)
COORDINATES = re.compile(r"(?<!\d)-?\d{1,3}\.\d{5,}(?:\s*[,;/]\s*|\s+)-?\d{1,3}\.\d{5,}(?!\d)")
CREDENTIAL = re.compile(
    r"(?<![\w-])(?:ghp_|github_pat_|sk-)[A-Za-z0-9_-]+"
    r"|BEGIN (?:[A-Z0-9]+ )*PRIVATE " r"KEY"
)
# Keep the prohibited names and identifier aliases aligned with check_compliance.py.
# Phase 2a fixtures represent anonymous ships using vessel_id.
FORBIDDEN = {
    "rawmmsi", "originalmmsi", "mmsimapping", "mmsilookup",
    "vesselname", "shipname", "callsign", "vesselcallsign",
    "vtsorderraw", "rawvtsorder", "internalvtsorder", "internalcontrolrecord",
    "controlrecordraw", "rawcontrolrecord", "confidentialtranscript",
    "coordinates", "restrictedcoordinates", "surveylat", "surveylon", "surveylatitude",
    "surveylongitude", "preciselatitude", "preciselongitude",
    "原始mmsi", "船名", "船舶呼号", "管制原文", "保密管控记录", "航道测绘坐标", "涉密坐标",
}
MMSI_FIELDS = {
    "mmsi", "shipmmsi", "vesselmmsi", "targetmmsi", "sourcemmsi",
    "sendermmsi", "receivermmsi", "destinationmmsi", "maritimemobileserviceidentity",
}
HIDDEN_FIELDS = {"isbenigncontrol", "subtype", "delayfcfs", "delayref", "utilityscore"}
CATEGORIES = ("mmsi_patterns", "confidential_markers_or_fields", "local_paths",
              "coordinate_risks", "hidden_fields", "utc_errors", "credentials")
TEXT_CHECKS = (
    (MMSI, "mmsi_patterns"), (CONFIDENTIAL, "confidential_markers_or_fields"),
    (LOCAL, "local_paths"), (COORDINATES, "coordinate_risks"), (CREDENTIAL, "credentials"),
)


def timestamp(value):
    if not isinstance(value, str) or not UTC.fullmatch(value):
        raise ValueError("expected ISO-8601 UTC with Z")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def scan(value):
    counts = dict.fromkeys(CATEGORIES, 0)

    def visit_text(item):
        for pattern, category in TEXT_CHECKS:
            if pattern.search(item):
                counts[category] += 1

    def visit(item, path=()):
        if isinstance(item, dict):
            for key, child in item.items():
                visit_text(key)
                normalized = re.sub(r"[\W_]+", "", key.casefold())
                if normalized in FORBIDDEN:
                    counts["confidential_markers_or_fields"] += 1
                if normalized in MMSI_FIELDS:
                    counts["mmsi_patterns"] += 1
                if normalized in HIDDEN_FIELDS or key.casefold().startswith(("gold_", "witness_")):
                    counts["hidden_fields"] += 1
                if key.endswith("_utc") and child is not None:
                    try:
                        timestamp(child)
                    except ValueError:
                        counts["utc_errors"] += 1
                if key.casefold() in {"lat", "lon", "latitude", "longitude"}:
                    # This repository fixture format permits only synthetic AIS
                    # points within one degree of the coordinate origin.
                    if (key not in {"lat", "lon"} or "ais_tracks" not in path or "records" not in path
                            or type(child) not in (float, int) or not -1 <= child <= 1):
                        counts["coordinate_risks"] += 1
                visit(child, path + (key,))
        elif isinstance(item, list):
            for child in item:
                visit(child, path)
        elif isinstance(item, str):
            visit_text(item)
        elif type(item) is int or isinstance(item, float) and item.is_integer():
            if 100_000_000 <= abs(item) < 1_000_000_000:
                counts["mmsi_patterns"] += 1

    visit(value)
    return counts


def checked(path):
    path = Path(path)
    raw = path.read_bytes()
    if len(raw) >= MAX_BYTES:
        raise ValueError(f"{path.name}: reaches 5 MB release cap")
    content = raw.decode("utf-8")
    if path.suffix == ".json":
        records = json.loads(content)
    elif path.suffix == ".jsonl":
        records = [json.loads(line) for line in content.splitlines() if line.strip()]
    elif path.suffix == ".md":
        records = content
    else:
        raise ValueError(f"unexpected fixture format: {path.suffix}")
    findings = scan(records)
    if any(findings.values()):
        raise ValueError(f"{path.name}: {findings}")
    return findings
