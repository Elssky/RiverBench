"""Scenario-level connected components and split leakage detection."""

from dataclasses import dataclass
from itertools import combinations

from .contracts import canonical, window


@dataclass(frozen=True)
class SplitCheck:
    components: tuple
    edges: tuple
    errors: tuple


def check_splits(scenarios):
    rows = sorted(scenarios, key=lambda row: row["scenario_id"])
    ids = [row["scenario_id"] for row in rows]
    if len(set(ids)) != len(ids):
        raise ValueError("Scenario IDs must be unique")
    parents = {vid: vid for vid in ids}

    def root(key):
        while key != parents[key]:
            parents[key] = parents[parents[key]]
            key = parents[key]
        return key

    facts = [(row, window(row["utc_window"]), frozenset(row["topology_ids"]),
              canonical(row["traffic_family_parameters"]) if row.get("traffic_family_parameters") is not None else None)
             for row in rows]
    edges = []
    for (a, (ab, ae), atop, afam), (b, (bb, be), btop, bfam) in combinations(facts, 2):
        reasons = []
        if atop and atop == btop:
            reasons.append("shared_topology")
        if ab < be and bb < ae:
            reasons.append("overlapping_utc_window")
        if afam is not None and afam == bfam:
            reasons.append("shared_traffic_family")
        if reasons:
            left, right = a["scenario_id"], b["scenario_id"]
            parents[root(right)] = root(left)
            edges.append((left, right, tuple(reasons)))
    groups = {}
    for vid in ids:
        groups.setdefault(root(vid), []).append(vid)
    components = tuple(sorted(tuple(members) for members in groups.values()))
    errors = set()
    if components and max(map(len, components)) * 5 > len(rows) * 3:
        errors.add("SPLIT_DEGENERACY_FAILURE")
    split_sets = {}
    for row in rows:
        vid = row["scenario_id"]
        values = {task.get("split", row.get("split")) for task in row.get("tasks", [])}
        if row.get("split") is not None:
            values.add(row["split"])
        if values - {"train", "dev", "hidden_test", None}:
            errors.add("INVALID_SPLIT")
        split_sets[vid] = values - {None}
    for group in components:
        if len(set.union(*(split_sets[vid] for vid in group))) > 1:
            errors.add("SPLIT_LEAKAGE")
    return SplitCheck(components, tuple(edges), tuple(sorted(errors)))
