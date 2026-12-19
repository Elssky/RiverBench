"""Offline deterministic scoring. Author records stay on the evaluator side."""

from dataclasses import dataclass
from fractions import Fraction
import re

from .contracts import ContractError, digest, number, utc, validate_payload
from .queries import NAMES, WorkMeter
from .simulation import QueueSimulation, rational

BAD_ESCAPE = re.compile(r"~(?![01])")
INDEX = re.compile(r"0|[1-9][0-9]*")
ABSENT = object()
TOL_TIME = Fraction(1, 2)


class PointerError(ValueError):
    pass


def resolve_pointer(document, pointer):
    """Resolve an RFC 6901 JSON string pointer (no URI fragments or wildcards)."""
    if not isinstance(pointer, str) or (pointer and not pointer.startswith("/")) or "*" in pointer:
        raise PointerError("Invalid JSON Pointer")
    if pointer == "":
        return document
    for token in pointer[1:].split("/"):
        if BAD_ESCAPE.search(token):
            raise PointerError("Invalid JSON Pointer escape")
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(document, dict) and token in document:
            document = document[token]
        elif isinstance(document, list) and INDEX.fullmatch(token):
            # Compare length first, so arbitrarily long invalid indices never raise.
            if len(token) > len(str(len(document))) or int(token) >= len(document):
                raise PointerError("Array index is out of range")
            document = document[int(token)]
        else:
            raise PointerError("JSON Pointer did not resolve")
    return document


def _resolve(document, pointer):
    try:
        return resolve_pointer(document, pointer)
    except PointerError:
        return ABSENT


def _same(a, b):
    if number(a) and number(b):
        return rational(a) == rational(b)
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    return a == b


@dataclass(frozen=True)
class Verdict:
    passed: bool
    error_layer: str | None = None
    codes: tuple = ()
    hard_gate: int | None = None
    feasible: int | None = None
    utility_score: Fraction | None = None
    delay: Fraction | None = None
    utility_tier: str | None = None


def _tool_allowed(name, choices):
    return name in choices or (name in NAMES and f"#{NAMES.index(name) + 1}" in choices)


def _notice_reaches(row):
    scope = row.get("spatial_scope", {})
    return set(scope.get("reach_ids", [])) | ({scope["reach_id"]} if "reach_id" in scope else set())


def evidence_context_matches(call, requirement, as_of, pointer=""):
    """Match evidence against the effective query context."""
    args = call["sanitized_args"]
    for key, target in requirement.get("arguments", {}).items():
        actual = args.get(key, ABSENT)
        if actual is ABSENT or not _same(actual, target):
            return False
    if "entity" in requirement:
        actual = args.get("vessel_id", args.get("reference_vessel_id"))
        if actual != requirement["entity"]:
            return False
    if "reach_id" in requirement:
        reach = requirement["reach_id"]
        requested = args.get("reach_ids", [args.get("reach_id", args.get("center_reach_id"))])
        if call["tool_name"] == NAMES[10] and pointer.startswith("/active_notices/"):
            row = _resolve(call["visible_outputs"], "/".join(pointer.split("/")[:3]))
            if not isinstance(row, dict) or reach not in _notice_reaches(row):
                return False
            requested = args.get("reach_ids", _notice_reaches(row))
        if reach not in requested:
            return False
    for key in ("lock_id", "corridor_id"):
        if key in requirement and args.get(key) != requirement[key]:
            return False
    if "bridge_id" in requirement:
        selected = args.get("bridge_id", call.get("visible_outputs", {}).get("bridge_id"))
        if selected != requirement["bridge_id"]:
            return False
    if "ts_utc" in requirement:
        actual = args.get("ts_utc", args.get("target_utc"))
        if actual is None and not {"window", "target_window"} & args.keys():
            actual = as_of
        if actual is None or utc(actual) != utc(requirement["ts_utc"]):
            return False
    if "window" in requirement:
        actual = args.get("window", args.get("target_window"))
        if not actual or any(utc(actual[k]) != utc(requirement["window"][k]) for k in ("start_utc", "end_utc")):
            return False
    return True


def _legal_evidence(call, pointer, as_of, authority_scope_valid=None, requirement=None):
    document = call["visible_outputs"]
    parts = pointer.split("/")
    if len(parts) < 3 or parts[1] not in {"active_notices", "effective_notices", "rules"}:
        return True
    row = _resolve(document, "/".join(parts[:3]))
    if not isinstance(row, dict) or row.get("status") != "active":
        return False
    if as_of and utc(row["available_at_utc"]) > utc(as_of):
        return False
    if parts[1] == "rules":
        return row.get("precedence_rank") != 2 or (
            row.get("approved_by_authority") is True and bool(row.get("approval_ref")) and bool(row.get("approval_authority")))
    if parts[1] == "effective_notices":
        reach = (requirement or {}).get("reach_id")
        return bool(row.get("authorized_reach_ids")) and (reach is None or reach in row["authorized_reach_ids"])
    if authority_scope_valid is None:
        return False
    req = requirement or {}
    args = call["sanitized_args"]
    reaches = _notice_reaches(row)
    if "reach_ids" in args:
        reaches &= set(args["reach_ids"])
    if "reach_id" in req:
        reaches &= {req["reach_id"]}
    return any(authority_scope_valid(row, reach) for reach in sorted(reaches))


def _group_specs(groups):
    return [spec for group in groups for variant in group["variants"]
            for spec in variant.get("assertions", [variant])]


def _claim_specs(claim, specs):
    ref, call, _ = claim
    return [spec for spec in specs if _tool_allowed(call["tool_name"], spec["allowed_tools"])
            and ref["json_pointer"] == spec["pointer"]]


def _legal_claim(claim, specs, as_of, authority_scope_valid):
    ref, call, _ = claim
    candidates = _claim_specs(claim, specs)
    if candidates:
        return any(evidence_context_matches(call, spec, as_of, ref["json_pointer"])
                   and _legal_evidence(call, ref["json_pointer"], as_of, authority_scope_valid, spec)
                   for spec in candidates)
    return _legal_evidence(call, ref["json_pointer"], as_of, authority_scope_valid)


def _claims(refs, calls, *, authority_scope_valid=None, as_of=None, verify_legal=False):
    claims = []
    for ref in refs:
        call = calls.get(ref["tool_call_id"])
        if call is None or call.get("status") != "ok" or call["tool_name"] == NAMES[13]:
            return None
        pointer = ref["json_pointer"]
        value = _resolve(call["visible_outputs"], pointer)
        if value is ABSENT or ("observed_value" in ref and not _same(value, ref["observed_value"])):
            return None
        if verify_legal and not _legal_evidence(call, pointer, as_of, authority_scope_valid):
            return None
        claims.append((ref, call, value))
    return claims


def _trace_index(trace):
    return {call["tool_call_id"]: call for call in trace}


def claim_counts(level, payload, author, trace, as_of):
    """Count invalid and total references for auditing, independent of verdict."""
    if payload is None:
        return 0, 0
    groups = []
    if level == "L1":
        definitions = {field["name"]: field for field in author["answer_fields"]}
        for name, answer in payload["answers"].items():
            field = definitions.get(name, {})
            extra = ("/data_quality_status",) if field.get("allow_suspect") else ()
            normalized = [{**spec, "allowed_tools": [spec["tool"]], "pointer": pointer}
                          for spec in field.get("acceptable_evidence", [])
                          for pointer in (*spec.get("required_pointers", [spec.get("pointer")]), *extra)]
            groups.append((answer["evidence"], normalized))
    elif level == "L2":
        specs = [spec for item in author["compatible_judgments"]
                 for spec in _group_specs(item["evidence_assertion_groups"])]
        groups.append((payload["evidence_assertions"], specs))
    else:
        groups.append((payload.get("evidence_refs", []), _group_specs(author.get("evidence_assertion_groups", []))))
    index = _trace_index(trace)
    invalid, total = 0, 0
    for refs, specs in groups:
        for ref in refs:
            total += 1
            claims = _claims([ref], index)
            if claims is None:
                invalid += 1
                continue
            claim = claims[0]
            candidates = _claim_specs(claim, specs)
            if specs and not any(evidence_context_matches(claim[1], spec, as_of, ref["json_pointer"])
                                 for spec in candidates):
                invalid += 1
    return invalid, total


def _predicate(value, spec):
    operation = spec.get("op", "eq")
    if "value" not in spec:
        return True
    expected = spec["value"]
    if operation == "eq":
        return _same(value, expected)
    if operation == "contains":
        return isinstance(value, list) and any(_same(item, expected) for item in value)
    if not number(value) or not number(expected):
        return False
    a, b = rational(value), rational(expected)
    return {"ge": a >= b, "gt": a > b, "le": a <= b, "lt": a < b}.get(operation, False)


def _quality(call, pointer):
    output = call["visible_outputs"]
    quality = output.get("data_quality_status", "good")
    # Prefer quality of a cited row when its container exposes one.
    path = pointer.split("/")
    for i in range(2, len(path) + 1):
        parent = _resolve(output, "/".join(path[:i]))
        if isinstance(parent, dict) and "data_quality_status" in parent:
            quality = parent["data_quality_status"]
    return quality


def _matches(claim, spec, allowed_quality, as_of, authority_scope_valid):
    ref, call, value = claim
    pointer = ref["json_pointer"]
    return (_tool_allowed(call["tool_name"], spec["allowed_tools"])
            and pointer == spec["pointer"]
            and evidence_context_matches(call, spec, as_of, pointer)
            and _quality(call, pointer) in allowed_quality
            and ref.get("claim_role") == spec.get("claim_role", "supporting")
            and _legal_evidence(call, pointer, as_of, authority_scope_valid, spec)
            and _predicate(value, spec))


def _match_groups(groups, claims, quality, as_of, authority_scope_valid, *, gap_only=False):
    """Each group contains alternatives, each alternative binds a conjunction."""

    def bindings(variant):
        specs = variant.get("assertions")
        if specs is None:
            specs = [variant]
        selections = [{}]
        for spec in specs:
            matches = [claim for claim in claims if (not gap_only or
                        claim[0].get("claim_role") == "gap_acknowledgment")
                       and _matches(claim, spec, quality, as_of, authority_scope_valid)]
            # Assertions with the same bind group must cite the same call.
            label = spec.get("bind_call")
            if label is None:
                if not matches:
                    return []
            else:
                selections = [current | {label: ref["tool_call_id"]}
                              for current in selections for ref, _, _ in matches
                              if current.get(label, ref["tool_call_id"]) == ref["tool_call_id"]]
        return selections

    if not groups:
        return False
    if gap_only:
        specs = _group_specs(groups)
        if any(not any(_matches(claim, spec, quality, as_of, authority_scope_valid) for spec in specs)
               for claim in claims):
            return False
    return all(any(bindings(variant) for variant in group["variants"]) for group in groups)


def _future_claim(payload, author):
    hidden = set(author.get("unavailable_evidence_ids", ()))
    for ref in payload.get("evidence_assertions", []):
        value = ref.get("observed_value")
        if isinstance(value, str) and value in hidden:
            return True
        if isinstance(value, list) and any(isinstance(x, str) and x in hidden for x in value):
            return True
    return False


def verify_l2(payload, author, trace, as_of_utc=None, authority_scope_valid=None):
    try:
        validate_payload("L2", payload)
    except ContractError:
        return Verdict(False, "E1")
    claims = _claims(payload["evidence_assertions"], _trace_index(trace))
    if claims is None:
        code = "UNAVAILABLE_FUTURE_EVIDENCE" if _future_claim(payload, author) else "INVALID_EVIDENCE"
        return Verdict(False, "E2", (code,))
    secondary = set(payload["secondary_reason_codes"])
    clear = payload["escalation_decision"] == "clear_benign"
    states = {_quality(call, ref["json_pointer"]) for ref, call, _ in claims}
    if clear and (states & {"missing", "stale"} or states == {"suspect"} and not secondary):
        return Verdict(False, "E3")
    if author.get("is_benign_control") and not clear:
        if not (payload["uncertainty"] == "insufficient_evidence"
                and payload["escalation_decision"] == "human_review"):
            return Verdict(False, "E3")
    matched_judgment = False
    for item in author["compatible_judgments"]:
        required = set(item["required_secondary_reasons"])
        if ((payload["reason_code"], payload["escalation_decision"], payload["uncertainty"]) !=
                (item["primary_reason"], item["escalation_level"], item["uncertainty_band"])
                or not required <= secondary <= required | set(item["allowed_secondary_reasons"])
                or secondary & set(item["forbidden_secondary_reasons"])):
            continue
        matched_judgment = True
        gap = item["uncertainty_band"] == "insufficient_evidence"
        if gap and item["escalation_level"] != "human_review":
            continue
        groups, quality = item["evidence_assertion_groups"], set(item["allowed_quality_states"])
        evidence_ok = _match_groups(groups, claims, quality, as_of_utc,
                                     authority_scope_valid, gap_only=gap)
        specs = _group_specs(groups)
        if evidence_ok and all(_legal_claim(claim, specs, as_of_utc, authority_scope_valid) for claim in claims):
            return Verdict(True)
    if _future_claim(payload, author):
        return Verdict(False, "E2", ("UNAVAILABLE_FUTURE_EVIDENCE",))
    return Verdict(False, "E2" if matched_judgment else "E3")


UNIT_SCALE = {"m": ("length", 1), "cm": ("length", Fraction(1, 100)), "km": ("length", 1000),
              "s": ("time", 1), "min": ("time", 60), "h": ("time", 3600),
              "m/s": ("speed", 1), "kn": ("speed", Fraction("0.514444"))}


def _normalize(value, actual_unit, gold_unit):
    if not number(value):
        return None
    if actual_unit == gold_unit or actual_unit is None:
        return rational(value)
    actual, gold = UNIT_SCALE.get(actual_unit), UNIT_SCALE.get(gold_unit)
    if actual is None or gold is None or actual[0] != gold[0]:
        return None
    return rational(value) * actual[1] / gold[1]


def tolerance_pass(pred, evidence, gold, abs_tol, rel_tol):
    if not all(number(value) or isinstance(value, Fraction) for value in (pred, evidence, gold)):
        return False
    pred, evidence, gold, absolute, relative = map(rational, (pred, evidence, gold, abs_tol, rel_tol))
    gold_tol = max(absolute, relative * abs(gold))
    evidence_tol = max(absolute, relative * abs(evidence))
    return (abs(pred - gold) <= gold_tol and abs(pred - evidence) <= evidence_tol
            and abs(evidence - gold) <= gold_tol)


def _notice_set(claims):
    required = {"/active_notices", "/active_notice_count", "/active_set_digest"}
    grouped = {}
    for ref, call, _ in claims:
        if ref["json_pointer"] in required:
            pointers, _ = grouped.setdefault(ref["tool_call_id"], (set(), call))
            pointers.add(ref["json_pointer"])
    pages = {call["sanitized_args"].get("cursor"): call
             for pointers, call in grouped.values() if pointers == required}
    if None not in pages or len(pages) != len(grouped):
        return ABSENT
    seen, rows, cursor = set(), [], None
    query = {key: value for key, value in pages[None]["sanitized_args"].items() if key != "cursor"}
    first = pages[None]["visible_outputs"]
    while cursor in pages and cursor not in seen:
        seen.add(cursor)
        page = pages[cursor]
        output = page["visible_outputs"]
        if (query != {key: value for key, value in page["sanitized_args"].items() if key != "cursor"}
                or output["active_notice_count"] != first["active_notice_count"]
                or output["active_set_digest"] != first["active_set_digest"]
                or output["truncated_by_pagination"] != (output["next_cursor"] is not None)):
            return ABSENT
        rows.extend(output["active_notices"])
        cursor = output["next_cursor"]
        if cursor is None:
            break
    if cursor is not None or len(seen) != len(pages) or len(rows) != first["active_notice_count"]:
        return ABSENT
    ordered = sorted(rows, key=lambda r: (utc(r["valid_from_utc"]), r["notice_id"]))
    if rows != ordered or digest(ordered) != first["active_set_digest"]:
        return ABSENT
    return sorted(row["notice_id"] for row in rows)


def verify_l1(payload, author, trace, allowed_fields, *, as_of_utc=None, snapshot=None, derivations=None):
    try:
        validate_payload("L1", payload, allowed_fields)
    except ContractError:
        return Verdict(False, "E1")
    fields = author["answer_fields"]
    if set(payload["answers"]) != {item["name"] for item in fields}:
        return Verdict(False, "E3")
    calls = _trace_index(trace)
    wrong_answer = False
    for item in fields:
        answer = payload["answers"][item["name"]]
        claims = _claims(answer["evidence"], calls)
        if claims is None:
            return Verdict(False, "E2")
        grounding_ok = False
        valid_evidence = False
        for spec in item["acceptable_evidence"]:
            selected = [claim for claim in claims if _tool_allowed(claim[1]["tool_name"], {spec["tool"]})
                        and evidence_context_matches(claim[1], spec, as_of_utc, claim[0]["json_pointer"])]
            if len(selected) != len(claims):
                continue
            gold = item["value"]
            if spec.get("require_full_pagination_and_digest"):
                observed = _notice_set(selected)
            else:
                evidence = next((claim for claim in selected if claim[0]["json_pointer"] == spec["pointer"]), None)
                if evidence is None:
                    continue
                ref, call, observed = evidence
                if "derivation_ref" in spec or "derivation_ref" in item:
                    function = (derivations or {}).get(spec.get("derivation_ref", item.get("derivation_ref")))
                    if function is None or snapshot is None:
                        continue
                    gold = observed = function(snapshot, spec, item)
                quality = _quality(call, ref["json_pointer"])
                if quality == "missing" or call["visible_outputs"].get("record_count") == 0 or (
                        quality == "stale" and item.get("safety_critical", item["name"] in {"ukc_m", "air_clearance_margin_m"})):
                    if answer["value"] is None and payload.get("abstain_reason") and gold is None:
                        grounding_ok = True
                        break
                    continue
                if quality == "suspect" and not (item.get("allow_suspect") and any(
                        r["json_pointer"] == "/data_quality_status" and c is call for r, c, _ in selected)):
                    if answer["value"] is None and payload.get("abstain_reason") and gold is None:
                        grounding_ok = True
                        break
                    continue
            if observed is ABSENT:
                continue
            mode = item.get("compare_mode", "exact")
            pred = answer["value"]
            if mode == "exact_set":
                corroborates = isinstance(observed, list) and set(observed) == set(gold)
                grounding_ok = corroborates and isinstance(pred, list) and set(pred) == set(gold)
            elif mode == "tolerance":
                norm = _normalize(pred, answer.get("unit"), item.get("unit"))
                corroborates = tolerance_pass(observed, observed, gold, item["abs_tol"], item["rel_tol"])
                grounding_ok = tolerance_pass(norm, observed, gold, item["abs_tol"], item["rel_tol"])
            else:
                corroborates = _same(observed, gold)
                grounding_ok = corroborates and _same(pred, gold)
            valid_evidence |= corroborates
            if grounding_ok:
                break
        if not grounding_ok:
            if not valid_evidence:
                return Verdict(False, "E2")
            wrong_answer = True
    return Verdict(False, "E3") if wrong_answer else Verdict(True)


def utility(delay_agent, delay_ref, delay_fcfs, max_acceptable_delay_min, *, fcfs_feasible,
            safe_hold_only=False, strict_cutoff=False):
    """Return the unique tier and exact score for a feasible replay."""
    d, ref, fcfs, cap = map(rational, (delay_agent, delay_ref, delay_fcfs, max_acceptable_delay_min))
    if (min(d, ref, fcfs) < 0 or cap < ref
            or (strict_cutoff and cap > ref + TOL_TIME)
            or (not strict_cutoff and cap < ref + 2 * TOL_TIME)):
        raise ValueError("Invalid L3 delay policy")
    full, endpoint = min(ref + TOL_TIME, cap), min(fcfs, cap)
    if safe_hold_only:
        tier, stop = "B", cap
    elif fcfs_feasible and endpoint > full:
        tier, stop = "A", endpoint
    elif fcfs_feasible:
        tier, stop = "B", cap
    else:
        tier, stop = ("C" if cap > full else "D"), cap
    if d > cap:
        return tier, Fraction(0)
    if d <= full:
        return tier, Fraction(1)
    if d >= stop:
        return tier, Fraction(0)
    return tier, (stop - d) / (stop - full)


def verify_l3(payload, author, trace, snapshot):
    rejected = Verdict(False, "E4", hard_gate=0, feasible=0, utility_score=Fraction(0))
    try:
        validate_payload("L3", payload)
    except ContractError:
        return Verdict(False, "E1", hard_gate=0, feasible=0, utility_score=Fraction(0))
    status = payload["schedule_status"]
    if status == "escalate_insufficient_evidence":
        if not author.get("gap_only"):
            return rejected
        claims = _claims(payload["evidence_refs"], _trace_index(trace))
        if claims is None or not _match_groups(author["evidence_assertion_groups"], claims, {"missing", "stale"},
                                               snapshot.identity[1], snapshot.authority_scope_valid,
                                               gap_only=True):
            return Verdict(False, "E2", hard_gate=0, feasible=0, utility_score=Fraction(0))
        if any(_quality(call, ref["json_pointer"]) not in {"missing", "stale"} for ref, call, _ in claims):
            return Verdict(False, "E2", hard_gate=0, feasible=0, utility_score=Fraction(0))
        return Verdict(True, hard_gate=1, feasible=1, utility_score=Fraction(1), delay=Fraction(0))
    safe_hold = author.get("safe_hold_only", False)
    if (author.get("gap_only") or (not safe_hold and not payload["actions"])
            or (safe_hold and status != "safe_hold_only") or (not safe_hold and status != "passable_schedule_found")):
        return rejected
    from .sandbox import PublicQueries

    try:
        simulator = QueueSimulation(PublicQueries(snapshot, WorkMeter(10**9)), author["horizon_min"],
                                    author.get("forecast_run_id"))
        replay = simulator.run(payload["actions"], author["fleet"], safe_hold)
    except ContractError as exc:
        return Verdict(False, "E4", (exc.code,), hard_gate=0, feasible=0, utility_score=Fraction(0))
    delay = replay.excess_delay if safe_hold else replay.delay
    if replay.violations:
        return Verdict(False, "E4", tuple(sorted(replay.violations)), 0, 0, Fraction(0), delay)
    tier, score = utility(delay, author["delay_ref"], author["delay_fcfs"], author["max_acceptable_delay_min"],
                          fcfs_feasible=author["fcfs_feasible"], safe_hold_only=safe_hold,
                          strict_cutoff=author.get("strict_cutoff", False))
    if delay > rational(author["max_acceptable_delay_min"]):
        return Verdict(False, "E4", ("DELAY_CAP_EXCEEDED",), 1, 1, score, delay, tier)
    better = delay < rational(author["delay_ref"]) - TOL_TIME
    codes = ("SOLVER_AUDIT_FLAG",) if better and author.get("ref_kind") == "certified_milp_optimal" else ()
    return Verdict(True, codes=codes, hard_gate=1, feasible=1, utility_score=score, delay=delay, utility_tier=tier)
