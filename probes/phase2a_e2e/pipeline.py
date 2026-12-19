"""Offline runner for the official sandbox and verifiers."""

from collections import Counter
from dataclasses import asdict

from benchmark.contracts import utc
from benchmark.runner import RuleBaselineRunner
from benchmark.sandbox import SandboxSession
from benchmark.snapshot import MappingSource, VisibleSnapshot, public_value
from benchmark.verifier import (Verdict, claim_counts, evidence_context_matches,
                                verify_l1, verify_l2, verify_l3)

from .source import ReplaySource, VERSION
from .tasks.author import record
from .tasks.oracle import adversary, adversary_kinds, reference, schedule


def open_session(source, entry, variant, *, cutoff=None):
    card = dict(entry["public_task_card"])
    if cutoff is not None:
        card["as_of_utc"] = cutoff
    return SandboxSession(source, entry["scenario_id"], entry["snapshot_version"], card,
                          f"{card['task_id']}-{variant}", clock=lambda: utc(card["as_of_utc"]))


def score(entry, author, audit, snapshot):
    card = entry["public_task_card"]
    level, at = card["level"], card["as_of_utc"]
    payload, trace = audit["submission"], audit["trace"]
    if payload is None:
        return Verdict(False, "E1")
    if level == "L1":
        return verify_l1(payload, author, trace, card["allowed_answer_fields"], as_of_utc=at)
    if level == "L2":
        return verify_l2(payload, author, trace, at, snapshot.authority_scope_valid)
    return verify_l3(payload, author, trace, snapshot)


def source_for(base, entry):
    version = entry["snapshot_version"]
    return base if version == VERSION else ReplaySource(base, version.removeprefix(VERSION + "-"))


def _baseline(source, entry, name):
    session = open_session(source, entry, name)
    card = session.card
    if name == "rule_baseline":
        selectors = public_value(entry["baseline_selectors"])
        RuleBaselineRunner(card, session.call, selectors).submit()
    elif name == "public_card_only" and card["level"] == "L1":
        session.call("#14", {"level": "L1", "payload": {"answers": {}, "abstain_reason": "无工具观测。"}})
    return session.audit()


def _reference_run(source, entry, row, kind):
    if kind == "mirror":
        # Offline fault injection substitutes a neighboring observed sample value.
        # The target timestamp and the underlying pinned reference stay fixed.
        scene = source.load(entry["scenario_id"], entry["snapshot_version"])
        first, *_, last = scene["hydromet_timeseries"]
        last["water_level_datum_m"] = first["water_level_datum_m"]
        source = MappingSource(scene)
    session = open_session(source, entry, kind)
    payload = reference(entry, row, session.call)
    if kind == "partial":
        payload = schedule(session.card["navigation_context"], session.card["as_of_utc"],
                           [[("TRANSIT_LOCK", 35, 60)], [("TRANSIT_LOCK", 5, 30)]])
    elif kind != "oracle":
        payload = adversary(kind, payload, entry, row, session.call)
    receipt = session.call("#14", {"level": session.card["level"], "payload": payload})
    if receipt["status"] != "ok":
        raise ValueError((entry["public_task_card"]["task_id"], kind, receipt["error_code"]))
    return session.audit()


def budget(card, audit):
    remaining = audit["trace"][-1]["budget_remaining"] if audit["trace"] else {}
    return {key: card["budgets"][limit] - remaining.get(key, card["budgets"][limit])
            for key, limit in (("tool_call_budget", "max_tool_calls"),
                               ("record_scan_budget", "max_record_scans"),
                               ("validation_budget", "validation_budget"))}


def context_mismatches(entry, author, audit):
    """Count selected citations whose expected query context differs from the trace."""
    from benchmark.queries import NAMES

    payload = audit["submission"] or {}
    card = entry["public_task_card"]
    level = card["level"]
    if level == "L1":
        fields = {item["name"]: item["acceptable_evidence"] for item in author["answer_fields"]}
        pairs = [(ref, fields[field]) for field, answer in payload.get("answers", {}).items()
                 for ref in answer["evidence"]]
    elif level == "L2":
        specs = [spec for item in author["compatible_judgments"] for group in item["evidence_assertion_groups"]
                 for variant in group["variants"] for spec in variant["assertions"]]
        pairs = [(ref, specs) for ref in payload.get("evidence_assertions", [])]
    else:
        specs = [spec for group in author.get("evidence_assertion_groups", [])
                 for variant in group["variants"] for spec in variant["assertions"]]
        pairs = [(ref, specs) for ref in payload.get("evidence_refs", [])]
    calls = {call["tool_call_id"]: call for call in audit["trace"]}
    mismatches = 0
    for ref, specs in pairs:
        call = calls.get(ref["tool_call_id"])
        if call is None or call["status"] != "ok":
            continue
        name = call["tool_name"]
        tool = f"#{NAMES.index(name) + 1}"
        matching = [spec for spec in specs if tool in spec.get("allowed_tools", [spec.get("tool")])
                    and ref["json_pointer"] in spec.get("required_pointers", [spec["pointer"]])]
        if matching and not any(evidence_context_matches(call, spec, card["as_of_utc"], ref["json_pointer"])
                                for spec in matching):
            mismatches += 1
    return mismatches


def evaluate(base, entry):
    source = source_for(base, entry)
    card = entry["public_task_card"]
    row = base.original(entry["scenario_id"])
    author = record(entry, row)
    task = int(card["task_id"][-4:])
    baselines = {name: _baseline(source, entry, name)
                 for name in ("rule_baseline", "no_tools", "public_card_only")}
    snapshot = VisibleSnapshot(source, entry["scenario_id"], card["as_of_utc"], entry["snapshot_version"])
    baseline = baselines["rule_baseline"]
    reference_audit = _reference_run(source, entry, row, "oracle")

    def audited(run):
        invalid, claims = claim_counts(card["level"], run["submission"], author, run["trace"], card["as_of_utc"])
        return {"verdict": asdict(score(entry, author, run, snapshot)), **run,
                "invalid_claims": invalid, "claims": claims,
                "context_mismatches": context_mismatches(entry, author, run)}

    result = {
        "public_task_card": card, "scenario_id": entry["scenario_id"], "snapshot_version": entry["snapshot_version"],
        "region": row["region"], "origins": row["origins"], "author": author,
        "rule_baseline": {**audited(baseline), "billed": budget(card, baseline)},
        "controls": {name: asdict(score(entry, author, audits, snapshot))
                     for name, audits in baselines.items() if name != "rule_baseline"},
        "reference": audited(reference_audit),
        "adversaries": [],
    }
    for kind in adversary_kinds(task) + (("partial",) if task == 12 else ()):
        audit = _reference_run(source, entry, row, kind)
        outcome = {"kind": kind, **audited(audit)}
        if kind == "partial":
            result["positive_utility_example"] = outcome
        else:
            result["adversaries"].append(outcome)
    public_value(card)
    return result


def summarize(rows):
    baseline = [row["rule_baseline"] for row in rows]
    return {
        "count": len(rows),
        "levels": dict(Counter(row["public_task_card"]["level"] for row in rows)),
        "regions": dict(Counter(row["region"] for row in rows)),
        "l2_benign": sum(row["author"].get("is_benign_control", False) for row in rows),
        "baseline": {
            "passed": sum(run["verdict"]["passed"] for run in baseline),
            "error_layers": {layer: sum(run["verdict"]["error_layer"] == layer for run in baseline)
                             for layer in ("E1", "E2", "E3", "E4")},
            "trace_calls": sum(len(run["trace"]) for run in baseline),
            "billed": {key: sum(run["billed"][key] for run in baseline) for key in baseline[0]["billed"]},
            "invalid_claims": sum(run["invalid_claims"] for run in baseline),
            "passed_invalid_claims": sum(run["invalid_claims"] for run in baseline if run["verdict"]["passed"]),
            "claims": sum(run["claims"] for run in baseline),
            "context_mismatches": sum(run["context_mismatches"] for run in baseline),
        },
        "oracle": {"total": len(rows), "false_negatives": sum(not row["reference"]["verdict"]["passed"] for row in rows),
                   "invalid_claims": sum(row["reference"]["invalid_claims"] for row in rows)},
        "adversaries": {"total": sum(len(row["adversaries"]) for row in rows),
                        "false_positives": sum(a["verdict"]["passed"] for row in rows for a in row["adversaries"])},
    }
