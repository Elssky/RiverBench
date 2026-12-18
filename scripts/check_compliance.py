#!/usr/bin/env python3
"""Check explicitly named files, the repository worktree, or Git index contents."""

import argparse
import codecs
import csv
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys


MAX_BYTES = 5_000_000
SECRET = re.compile(
    r"(?<![\w-])(?:ghp_|github_pat_|sk-)[A-Za-z0-9_-]+"
    r"|BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY"
)
CONFIDENTIAL = re.compile(
    r"\[(?:内部管制|保密通航管控)原文\]"
    r"|未(?:经)?授权(?:的)?内部管制原文"
    r"|\b(?:INTERNAL_CONTROL_RECORD_" r"RAW|VTS_INTERNAL_" r"ONLY)\b",
    re.IGNORECASE,
)
RULE_DOC = "docs/DATA_COMPLIANCE.md"
RULE_EXAMPLE = (
    "<!-- riverbench-compliance: example --> "
    + chr(96) + "[内部管制" + "原文]" + chr(96)
)
FORBIDDEN_FIELDS = {
    "rawmmsi", "originalmmsi", "mmsimapping", "mmsilookup",
    "vesselname", "shipname", "callsign", "vesselcallsign",
    "vtsorderraw", "rawvtsorder", "internalvtsorder", "internalcontrolrecord",
    "controlrecordraw", "rawcontrolrecord", "confidentialtranscript",
    "restrictedcoordinates", "surveylat", "surveylon", "surveylatitude",
    "surveylongitude", "preciselatitude", "preciselongitude",
    "原始mmsi", "船名", "船舶呼号", "管制原文", "保密管控记录", "航道测绘坐标", "涉密坐标",
}
MMSI_FIELDS = {
    "mmsi", "shipmmsi", "vesselmmsi", "targetmmsi", "sourcemmsi",
    "sendermmsi", "receivermmsi", "destinationmmsi", "maritimemobileserviceidentity",
}
ANONYMOUS = re.compile(r"(?:ANON|VES)_[A-Za-z0-9_-]+")
NINE_DIGITS = re.compile(r"[0-9]{9}")
JSON_SUFFIXES = {".json", ".geojson", ".jsonl", ".ndjson"}
TABLE_SUFFIXES = {".csv", ".tsv"}


def git(*args, cwd=None):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ).stdout


def git_paths(*args, root):
    return [os.fsdecode(path) for path in git(*args, cwd=root).split(b"\0") if path]


def in_worktree(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected a regular file")
    with path.open("rb") as stream:
        return stream.read(MAX_BYTES + 1)


def in_index(root, name):
    object_name = ":" + name
    size = int(git("cat-file", "-s", object_name, cwd=root))
    if size > MAX_BYTES:
        return None
    return git("cat-file", "blob", object_name, cwd=root)


def decode(data):
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        return data.decode("utf-32")
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("gb18030")


def scan_text(value, findings):
    if SECRET.search(value):
        findings.add("suspected credential or private key")
    if CONFIDENTIAL.search(value):
        findings.add("confidential record marker")


def present(value):
    return value is not None and str(value).strip() != ""


def check_field(name, values, findings):
    field = re.sub(r"[\W_]+", "", name.casefold())
    if field in FORBIDDEN_FIELDS:
        findings.add("high-risk data field")

    populated = 0
    nine_digit_values = 0
    for value in values:
        if not present(value):
            continue
        populated += 1
        text = str(value).strip()
        if field in MMSI_FIELDS and not ANONYMOUS.fullmatch(text):
            findings.add("MMSI value lacks a valid ANON_ or VES_ identifier")
        if NINE_DIGITS.fullmatch(text):
            nine_digit_values += 1

    if nine_digit_values >= 3 and nine_digit_values * 5 >= populated * 4:
        findings.add("high-density nine-digit identifier column")


def check_table(data, suffix, findings):
    csv.field_size_limit(MAX_BYTES)
    delimiters = ("\t",) if suffix == ".tsv" else (",", ";", "\t", "|")
    widest_header = valid_width = 0
    for delimiter in delimiters:
        reader = csv.reader(io.StringIO(data, newline=""), delimiter=delimiter, strict=True)
        try:
            header = next((row for row in reader if row), [])
            widest_header = max(widest_header, len(header))
            columns = [list() for _ in header]
            for row in reader:
                if not row:
                    continue
                if len(row) != len(header):
                    raise csv.Error("inconsistent row width")
                for column, value in zip(columns, row):
                    column.append(value)
        except csv.Error:
            continue
        valid_width = max(valid_width, len(header))
        for name, values in zip(header, columns):
            check_field(name, values, findings)
    if (not valid_width and data.strip()) or (widest_header > 1 and valid_width < 2):
        raise csv.Error("no consistent table dialect")


def unique_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("duplicate JSON field")
        result[name] = value
    return result


def check_json(data, suffix, findings):
    if suffix in {".jsonl", ".ndjson"}:
        documents = [line for line in data.split("\n") if line.strip()]
        pending = [[json.loads(line, object_pairs_hook=unique_object) for line in documents]]
    else:
        pending = [json.loads(data, object_pairs_hook=unique_object)]

    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            for name, item in value.items():
                scan_text(name, findings)
                check_field(name, item if isinstance(item, list) else [item], findings)
            pending.extend(value.values())
        elif isinstance(value, list):
            columns = {}
            for item in value:
                if isinstance(item, dict):
                    for name, field_value in item.items():
                        columns.setdefault(name, []).append(field_value)
            for name, values in columns.items():
                check_field(name, values, findings)
            check_field("", value, findings)
            pending.extend(value)
        elif isinstance(value, str):
            scan_text(value, findings)


def check(name, data, rule_doc=False):
    if data is None or len(data) > MAX_BYTES:
        return {"file exceeds 5 MB (5,000,000 bytes)"}

    findings = set()
    suffix = Path(name).suffix.lower()
    try:
        content = decode(data)
    except UnicodeError:
        if suffix in TABLE_SUFFIXES | JSON_SUFFIXES:
            findings.add("cannot decode structured data")
        # Keep scanning arbitrary binary content for embedded credential strings.
        content = data.decode("utf-8", errors="replace")

    if "\x00" in content and suffix in TABLE_SUFFIXES | JSON_SUFFIXES:
        findings.add("structured data contains null bytes")

    if rule_doc:
        content = "\n".join(line for line in content.splitlines() if line != RULE_EXAMPLE)
    scan_text(content, findings)

    try:
        if suffix in TABLE_SUFFIXES:
            check_table(content, suffix, findings)
        elif suffix in JSON_SUFFIXES:
            check_json(content, suffix, findings)
    except (csv.Error, ValueError, RecursionError):
        findings.add("cannot parse structured data consistently")

    return findings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--all", action="store_true", help="scan tracked and non-ignored files")
    mode.add_argument("--staged", action="store_true", help="scan staged Git blobs (default)")
    parser.add_argument("files", nargs="*", help="scan these paths instead of Git's file list")
    args = parser.parse_args()
    if args.files and (args.all or args.staged):
        parser.error("explicit paths cannot be combined with --all or --staged")

    root = None
    try:
        root = Path(os.fsdecode(git("rev-parse", "--show-toplevel")).rstrip("\r\n"))
    except (OSError, subprocess.CalledProcessError):
        if not args.files:
            print("Compliance check could not locate the Git worktree.", file=sys.stderr)
            return 2

    staged = not args.files and not args.all
    try:
        if args.files:
            names = args.files
        elif args.all:
            names = git_paths("ls-files", "-z", "--cached", "--others", "--exclude-standard",
                              root=root)
            names = [name for name in names if os.path.lexists(root / name)]
        else:
            names = git_paths("diff", "--cached", "--name-only", "-z", "--no-renames",
                              "--diff-filter=AMT", root=root)
    except (OSError, subprocess.CalledProcessError):
        print("Compliance check could not list repository files.", file=sys.stderr)
        return 2

    names = list(dict.fromkeys(names))
    blocked = 0
    for name in names:
        path = Path(name) if args.files else root / name
        rule_doc = root is not None and path.absolute() == root / RULE_DOC
        try:
            data = in_index(root, name) if staged else in_worktree(path)
            findings = check(name, data, rule_doc=rule_doc)
        except (OSError, ValueError, subprocess.CalledProcessError):
            findings = {"cannot read file as a regular file"}

        if findings:
            blocked += 1
            for reason in sorted(findings):
                print(f"BLOCK {name}: {reason}")

    if blocked:
        print(f"Compliance check failed: {blocked}/{len(names)} file(s) blocked.")
        return 1
    print(f"Compliance check passed: {len(names)} file(s) scanned.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
