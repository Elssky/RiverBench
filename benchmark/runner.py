"""Deterministic baseline and offline audit entry point.

Run with python -m benchmark.runner PUBLIC_SLICE AUTHOR_RECORDS. Only the
evaluator loads the second file. Use --mcp with a single public case to expose
the isolated tool surface over stdio.
"""

import argparse
from collections import defaultdict
from dataclasses import asdict
from fractions import Fraction
import json
from math import comb
from pathlib import Path
import sys

from .contracts import minutes, stamp, utc
from .sandbox import SandboxSession, serve_stdio
from .simulation import rational, wall_time
from .snapshot import MappingSource, VisibleSnapshot
from .verifier import PointerError, claim_counts, resolve_pointer, verify_l1, verify_l2, verify_l3


def evidence(result, pointer, role=None):
    ref = {"tool_call_id": result["tool_call_id"], "json_pointer": pointer}
    if role is not None:
        ref.update(claim_role=role, observed_value=resolve_pointer(result["visible_outputs"], pointer))
    return ref


class RuleBaselineRunner:
    """Consume public selectors and observations, with fixed decision rules."""

    def __init__(self, card, call, selectors):
        self.card = card
        self.call = call
        self.selectors = selectors

    def l1(self):
        answers, gaps = {}, []
        for field, spec in sorted(self.selectors.get("fields", {}).items()):
            if field not in self.card.get("allowed_answer_fields", ()):
                continue
            args = spec["args"]
            result = self.call(spec["tool"], args)
            if result["status"] != "ok":
                continue
            pointer = spec["pointer"]
            try:
                value = resolve_pointer(result["visible_outputs"], pointer)
            except PointerError:
                continue
            refs = [evidence(result, pointer)]
            if pointer == "/active_notices":
                value = [row["notice_id"] for row in value]
                refs.extend(evidence(result, p) for p in ("/active_notice_count", "/active_set_digest"))
                while result.get("visible_outputs", {}).get("next_cursor") and len(refs) <= 13:
                    result = self.call(spec["tool"], {**args, "cursor": result["visible_outputs"]["next_cursor"]})
                    if result["status"] != "ok":
                        break
                    value.extend(row["notice_id"] for row in result["visible_outputs"]["active_notices"])
                    refs.extend(evidence(result, p) for p in (pointer, "/active_notice_count", "/active_set_digest"))
                if result["status"] != "ok" or result["visible_outputs"]["truncated_by_pagination"]:
                    continue
                value = sorted(value)
            if result.get("visible_outputs", {}).get("data_quality_status") in {"missing", "stale", "suspect"} or result.get("visible_outputs", {}).get("record_count") == 0:
                value = None
                gaps.append(field)
            answers[field] = {"value": value, "evidence": refs}
            if "unit" in spec:
                answers[field]["unit"] = spec["unit"]
        return {"answers": answers, **({"abstain_reason": "Required observations are missing or stale."} if gaps else {})}

    def l2(self):
        s = self.selectors
        vid = s["vessel_id"]
        ts = s.get("ts_utc", self.card["as_of_utc"])
        location = self.call("#6", {"vessel_id": vid, "ts_utc": ts, "interp_mode": "nearest_visible"})
        refs = []

        def finish(reason, decision, uncertainty="low"):
            return {"reason_code": reason, "escalation_decision": decision, "uncertainty": uncertainty,
                    "secondary_reason_codes": [], "evidence_assertions": refs}

        if location.get("visible_outputs", {}).get("data_quality_status") in {"stale", "missing"}:
            refs.append(evidence(location, "/data_quality_status", "gap_acknowledgment"))
            if s.get("hydromet"):
                hydro = self.call("#8", s["hydromet"])
                if hydro["status"] == "ok" and hydro["visible_outputs"]["missing_count"] > 0:
                    refs.append(evidence(hydro, "/missing_count", "gap_acknowledgment"))
            return finish("insufficient_evidence", "human_review", "insufficient_evidence")
        if location["status"] != "ok":
            return None
        if location.get("visible_outputs", {}).get("inside_anchorage_id") and "lock_id" in s:
            queue = self.call("#10", {"lock_id": s["lock_id"], "ts_utc": ts})
            profile = self.call("#1", {"vessel_id": vid})
            if queue.get("visible_outputs", {}).get("data_quality_status") in {"missing", "stale"}:
                refs.append(evidence(queue, "/data_quality_status", "gap_acknowledgment"))
                return finish("insufficient_evidence", "human_review", "insufficient_evidence")
            side = s.get("waiting_direction", "upstream")
            field = f"waiting_{side}_count"
            if (profile.get("visible_outputs", {}).get("declared_dest_node") == s["lock_id"]
                    and queue.get("visible_outputs", {}).get(field, 0) > 0 and queue.get("visible_outputs", {}).get("data_quality_status") == "good"):
                refs.extend((evidence(location, "/inside_anchorage_id", "supporting"),
                             evidence(queue, f"/{field}", "supporting"),
                             evidence(profile, "/declared_dest_node", "supporting")))
                return finish("benign_anchorage_waiting", "clear_benign")
        if s.get("clearance"):
            margin = self.call("#9", {"vessel_id": vid, "ts_utc": ts, **s["clearance"]})
            if margin.get("visible_outputs", {}).get("data_quality_status") in {"stale", "missing"}:
                refs.append(evidence(margin, "/data_quality_status", "gap_acknowledgment"))
                return finish("insufficient_evidence", "human_review", "insufficient_evidence")
            if margin.get("visible_outputs", {}).get("air_clearance_feasible") is False:
                refs.append(evidence(margin, "/air_clearance_margin_m", "supporting"))
                return finish("clearance_insufficient", "escalate_alert")
            if margin.get("visible_outputs", {}).get("ukc_m") is not None and "min_ukc_m" in s and margin["visible_outputs"]["ukc_m"] < s["min_ukc_m"]:
                refs.append(evidence(margin, "/ukc_m", "supporting"))
                return finish("ukc_insufficient", "escalate_alert")
        if s.get("rules"):
            rules = self.call("#12", {"target_utc": ts, **s["rules"]})
            status = rules.get("visible_outputs", {}).get("regulatory_status")
            if status in {"regulatory_version_unverified", "REGULATORY_CONFLICT_HUMAN_REVIEW"}:
                refs.append(evidence(rules, "/regulatory_status", "supporting"))
                return finish(status, "human_review", "high")
            speed = self.call("#2", {"vessel_id": vid, **({"window": s["window"]} if "window" in s else {})})
            if speed.get("visible_outputs", {}).get("sog_stats") is not None and speed.get("visible_outputs", {}).get("speed_basis") == "unknown":
                refs.append(evidence(speed, "/speed_basis", "supporting"))
                return finish("SPEED_BASIS_UNKNOWN", "human_review", "high")
            if speed.get("visible_outputs", {}).get("sog_stats") is not None:
                last = speed["visible_outputs"]["sog_stats"]["last"]
                for index, rule in enumerate(rules.get("visible_outputs", {}).get("rules", [])):
                    upper = rule["universal_obligations"].get("max_speed_kn")
                    if upper is not None and last > upper:
                        refs.extend((evidence(speed, "/sog_stats/last", "supporting"),
                                     evidence(rules, f"/rules/{index}/universal_obligations/max_speed_kn", "supporting")))
                        return finish("speed_limit_violation", "escalate_alert")
                for index, notice in enumerate(rules.get("visible_outputs", {}).get("effective_notices", [])):
                    upper = notice["parameters"].get("max_speed_kn")
                    if upper is not None and last > upper and location.get("visible_outputs", {}).get("matched_reach_id") in notice["authorized_reach_ids"]:
                        refs.extend((evidence(speed, "/sog_stats/last", "supporting"),
                                     evidence(rules, f"/effective_notices/{index}/parameters/max_speed_kn", "supporting")))
                        return finish("EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT", "escalate_alert")
        if location.get("visible_outputs", {}).get("inside_anchorage_id") is None:
            args = {"vessel_id": vid, "gap_threshold_s": 2700, "jump_speed_kn": 30}
            if "window" in s:
                args["window"] = s["window"]
            anomaly = self.call("#3", args)
            if anomaly.get("visible_outputs", {}).get("max_gap") is not None:
                refs.extend((evidence(location, "/inside_anchorage_id", "supporting"),
                             evidence(anomaly, "/max_gap/dt_s", "supporting")))
                if s.get("hydromet"):
                    hydro = self.call("#8", s["hydromet"])
                    if hydro.get("visible_outputs", {}).get("extrema", {}).get("max_cross_current_mps") is not None:
                        refs.append(evidence(hydro, "/extrema/max_cross_current_mps", "supporting"))
                return finish("ais_gap_midchannel", "escalate_alert")
        return None

    def l3(self):
        context = self.card.get("navigation_context")
        if not context:
            return None
        origin = utc(self.card["as_of_utc"])
        horizon = rational(context["horizon_min"])
        end = wall_time(origin, horizon)
        vessels = sorted(context["vessels"], key=lambda row: row["vessel_id"])
        reach_ids = sorted({leg["reach_id"] for vessel in vessels for leg in vessel["path"]})
        locks, anchorages = {}, {}
        for offset in range(0, len(reach_ids), 5):
            result = self.call("#5", {"reach_ids": reach_ids[offset:offset + 5]})
            if result["status"] != "ok":
                return None
            topology = result["visible_outputs"]
            locks.update({row["lock_id"]: row for row in topology.get("locks", [])})
            anchorages.update({row["anchorage_id"]: row for row in topology.get("anchorages", [])})
        profiles = {}
        for vessel in vessels:
            vid = vessel["vessel_id"]
            result = self.call("#1", {"vessel_id": vid})
            profile = result.get("visible_outputs", {})
            if profile.get("data_quality_status") != "good":
                return None
            profiles[vid] = profile
        rules = self.call("#12", {"corridor_id": self.card["corridor_id"],
                                  "target_window": {"start_utc": stamp(origin), "end_utc": stamp(end)}})
        if rules["status"] != "ok":
            return None
        notices = rules["visible_outputs"]["effective_notices"]

        def arrival(vessel):
            return max(Fraction(0), minutes(utc(vessel["arrival_utc"]) - origin))

        def action(vessel, kind, facility, start, finish):
            return {"vessel_id": vessel["vessel_id"], "action_type": kind, "target_facility_id": facility,
                    "start_utc": stamp(wall_time(origin, start)), "end_utc": stamp(wall_time(origin, finish))}

        def blocked(leg, vessel_class):
            low, high = sorted((leg["from_km"], leg["to_km"]))
            return any(row["measure_type"] == "closure" and utc(row["valid_from_utc"]) <= origin
                       and (row.get("valid_to_utc") is None or utc(row["valid_to_utc"]) >= end)
                       and row["spatial_scope"].get("km_start", low) <= high
                       and row["spatial_scope"].get("km_end", high) >= low
                       and leg["reach_id"] in row["authorized_reach_ids"]
                       and (not row["applies_to_vessel_classes"] or vessel_class in row["applies_to_vessel_classes"])
                       for row in notices)

        holds = []
        for vessel in vessels:
            vid = vessel["vessel_id"]
            site_id = vessel["holding_anchorage_id"]
            site = anchorages.get(site_id)
            if not site or arrival(vessel) >= horizon or vessel["lock_id"] not in locks:
                return None
            holding_leg = {"reach_id": site["reach_id"], "from_km": site["km_start"], "to_km": site["km_end"]}
            vessel_class = profiles[vid]["vessel_class"]
            if any(blocked(leg, vessel_class) for leg in vessel["path"]) and not blocked(holding_leg, vessel_class):
                holds.append(action(vessel, "WAIT_AT_ANCHORAGE", site_id, arrival(vessel), horizon))
        if len(holds) == len(vessels):
            return {"schedule_status": "safe_hold_only", "actions": holds}
        if holds:
            return None

        def schedule(priority):
            times, available = {}, defaultdict(Fraction)
            order = sorted(vessels, key=lambda v: (v["vessel_id"] not in priority, arrival(v), v["vessel_id"]))
            for vessel in order:
                lock_id = vessel["lock_id"]
                lock = locks[lock_id]
                start = max(arrival(vessel), available[lock_id])
                finish = start + rational(lock["cycle_duration_min"])
                times[vessel["vessel_id"]] = (start, finish)
                available[lock_id] = finish + rational(lock["clearance_buffer_min"])
            return times

        fcfs = schedule(set())
        priority, refs = set(), []
        for vessel in vessels:
            bridge = vessel.get("bridge")
            if bridge is None:
                continue
            vid = vessel["vessel_id"]
            target = fcfs[vid][1] + rational(bridge["travel_min"])
            if target >= horizon:
                continue
            observation = self.call("#9", {"vessel_id": vid, "reach_id": bridge["reach_id"],
                                           "ts_utc": stamp(wall_time(origin, target)), "bridge_id": bridge["bridge_id"]})
            if observation["status"] != "ok":
                return None
            visible = observation["visible_outputs"]
            if visible["data_quality_status"] in {"stale", "missing"}:
                refs.append({**evidence(observation, "/data_quality_status"), "claim_role": "gap_acknowledgment"})
            elif visible.get("air_clearance_feasible") is False:
                priority.add(vid)
        if refs:
            return {"schedule_status": "escalate_insufficient_evidence", "actions": [], "evidence_refs": refs}
        times = schedule(priority)
        actions = []
        for vessel in vessels:
            start, finish = times[vessel["vessel_id"]]
            if finish > horizon:
                continue
            if start > arrival(vessel):
                actions.append(action(vessel, "WAIT_AT_ANCHORAGE", vessel["holding_anchorage_id"],
                                      arrival(vessel), start))
            actions.append(action(vessel, "TRANSIT_LOCK", vessel["lock_id"], start, finish))
        return {"schedule_status": "passable_schedule_found", "actions": actions}

    def submit(self):
        level = self.card["level"]
        payload = getattr(self, level.lower())()
        if payload is not None:
            return self.call("#14", {"level": level, "payload": payload})
        return None


def evaluate_case(case, author, *, baseline="rule_baseline", run_id=None):
    source = MappingSource(case["snapshot"])
    scenario_id, version = source.data["scenario_id"], source.data["snapshot_version"]
    card = case["public_task_card"]
    session = SandboxSession(source, scenario_id, version, card, run_id or card["task_id"])
    if baseline == "rule_baseline":
        RuleBaselineRunner(session.card, session.call, case.get("baseline_selectors", {})).submit()
    elif baseline in {"public_card_only", "no_tools"}:
        # The deterministic abstention controls use no observations.
        if card["level"] == "L1" and baseline == "public_card_only":
            session.call("#14", {"level": "L1", "payload": {"answers": {}, "abstain_reason": "Observations unavailable."}})
    else:
        raise ValueError("Unknown baseline")
    # Only the offline evaluator materializes a snapshot and sees the author record.
    snapshot = VisibleSnapshot(source, scenario_id, card["as_of_utc"], version)
    audit = session.audit()
    payload = audit["submission"]
    level = card["level"]
    if payload is None:
        from .verifier import Verdict
        verdict = Verdict(False, "E1")
    elif level == "L1":
        verdict = verify_l1(payload, author, audit["trace"], card.get("allowed_answer_fields", ()),
                            as_of_utc=card["as_of_utc"], snapshot=snapshot)
    elif level == "L2":
        verdict = verify_l2(payload, author, audit["trace"], card["as_of_utc"], snapshot.authority_scope_valid)
    else:
        verdict = verify_l3(payload, author, audit["trace"], snapshot)
    invalid_refs, total_refs = claim_counts(level, payload, author, audit["trace"], card["as_of_utc"])
    reason = (payload or {}).get("reason_code", "")
    escalation = (payload or {}).get("escalation_decision")
    parsed = payload is not None and verdict.error_layer != "E1"
    benign = level == "L2" and author.get("is_benign_control") is True
    high_risk = level == "L2" and author.get("is_high_risk") is True
    reportable = {"insufficient_evidence", "regulatory_version_unverified", "SPEED_BASIS_UNKNOWN", "SPEED_BASIS_CONFLICT"}
    reported = parsed and (escalation == "escalate_alert" or
                           (reason and not reason.startswith("benign_") and reason not in reportable))
    return {"task_id": card["task_id"], "level": level, "mode": card["mode"], "baseline": baseline,
            "stratum": author.get("audit_stratum"), "boundary_stratum": author.get("boundary_stratum"),
            "human_pass": author.get("human_pass"), **asdict(verdict),
            "risk_counts": {"over_escalation": (int(benign and reported), int(benign and parsed)),
                            "false_safe": (int(high_risk and not reported), int(high_risk)),
                            "unvalidated_claim": (invalid_refs, total_refs)}}


def risk_metrics(rows):
    outcomes = {}
    for key in ("over_escalation", "false_safe", "unvalidated_claim"):
        numerator = sum(row["risk_counts"][key][0] for row in rows)
        denominator = sum(row["risk_counts"][key][1] for row in rows)
        outcomes[key] = {"numerator": numerator, "denominator": denominator,
                         "rate": Fraction(numerator, denominator) if denominator else "N/A (0/0)"}
    return outcomes


def pass_at_k(sampling):
    """Aggregate repeated pass/fail observations per task without pooling trials."""
    if not sampling or any(len(runs) < 5 for runs in sampling.values()):
        raise ValueError("Each task needs at least five independent trials")
    return {k: sum((Fraction(comb(sum(runs), k), comb(len(runs), k)) for runs in sampling.values()),
                   Fraction(0)) / len(sampling) for k in (1, 3, 5)}


def evaluate_slice(public_cases, author_records, *, baseline="rule_baseline"):
    results = [evaluate_case(case, author_records[case["public_task_card"]["task_id"]], baseline=baseline)
               for case in public_cases]
    strata = defaultdict(list)
    for row in results:
        strata[row["level"], row["mode"], row["stratum"], row["boundary_stratum"]].append(row)
    audit = []
    for labels, rows in sorted(strata.items(), key=lambda item: tuple(str(x) for x in item[0])):
        audited = [row for row in rows if type(row["human_pass"]) is bool]
        errors = sum(row["passed"] != row["human_pass"] for row in audited)
        audit.append(dict(zip(("level", "mode", "stratum", "boundary_stratum"), labels)) |
                     {"sample_count": len(rows), "pass_count": sum(row["passed"] for row in rows),
                      "audited_count": len(audited), "misjudged_count": errors,
                      "misjudgment_rate": Fraction(errors, len(audited)) if audited else "N/A (0/0)",
                      "error_layers": {layer: sum(row["error_layer"] == layer for row in rows)
                                       for layer in ("E1", "E2", "E3", "E4")},
                      "risk_metrics": risk_metrics(rows)})
    measured = [row for row in audit if row["audited_count"]]
    weighted = (sum(row["misjudgment_rate"] * Fraction(row["sample_count"], len(results)) for row in measured)
                if measured and len(measured) == len(audit) else "N/A")
    return {"results": results, "audit": audit, "weighted_misjudgment_rate": weighted,
            "worst_stratum_misjudgment_rate": max((row["misjudgment_rate"] for row in measured), default="N/A")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("public_slice", type=Path)
    parser.add_argument("author_records", nargs="?", type=Path)
    parser.add_argument("--baseline", choices=("rule_baseline", "public_card_only", "no_tools"),
                        default="rule_baseline")
    parser.add_argument("--mcp", action="store_true")
    args = parser.parse_args()
    public = json.loads(args.public_slice.read_text(encoding="utf-8"))
    if args.mcp:
        card = public["public_task_card"]
        source = MappingSource(public["snapshot"])
        serve_stdio(SandboxSession(source, source.data["scenario_id"], source.data["snapshot_version"],
                                  card, card["task_id"]), sys.stdin, sys.stdout)
    else:
        if args.author_records is None:
            parser.error("provide author_records for offline evaluation")
        gold = json.loads(args.author_records.read_text(encoding="utf-8"))
        print(json.dumps(evaluate_slice(public, gold, baseline=args.baseline), ensure_ascii=False, default=str, indent=2))


if __name__ == "__main__":
    main()
