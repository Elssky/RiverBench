"""Closed public contracts shared by submission and offline verification."""

import hashlib
import json
import math
import re
from datetime import datetime
from enum import Enum
from fractions import Fraction

UTC_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z")
VESSEL_PATTERN = re.compile(r"(?:VES|ANON)_[A-Za-z0-9_-]+")
QUALITY = {"good", "suspect", "stale", "missing"}
CLAIM_ROLES = {"supporting", "refuting", "gap_acknowledgment"}
MODES = {"L1": {"standard"}, "L2": {"standard"}, "L3": {"with_preview", "no_preview"}}
BUDGETS = {"L1": (10, 2000), "L2": (15, 4000), "L3": (20, 8000)}
ACTIONS = {"TRANSIT_LOCK", "WAIT_AT_ANCHORAGE", "SPEED_ADJUST", "HOLD_BEFORE_BRIDGE", "REROUTE_BRANCH"}


class ContractError(ValueError):
    """A closed public error code with no request or source data."""

    def __init__(self, code="INVALID_ARGUMENT"):
        super().__init__(code)
        self.code = code


class L2ReasonEnum(str, Enum):
    EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT = "EXOGENOUS_TRAFFIC_RESTRICTION_CONFLICT"
    OMITTED_ACTIVE_NOTICES = "OMITTED_ACTIVE_NOTICES"
    REGULATORY_CONFLICT_HUMAN_REVIEW = "REGULATORY_CONFLICT_HUMAN_REVIEW"
    regulatory_version_unverified = "regulatory_version_unverified"
    SPEED_BASIS_UNKNOWN = "SPEED_BASIS_UNKNOWN"
    SPEED_BASIS_CONFLICT = "SPEED_BASIS_CONFLICT"
    ais_gap_midchannel = "ais_gap_midchannel"
    clearance_insufficient = "clearance_insufficient"
    ukc_insufficient = "ukc_insufficient"
    hazmat_restriction_violation = "hazmat_restriction_violation"
    routing_scheme_violation = "routing_scheme_violation"
    speed_limit_violation = "speed_limit_violation"
    unexplained_midchannel_stop = "unexplained_midchannel_stop"
    benign_anchorage_waiting = "benign_anchorage_waiting"
    benign_bridge_slowdown = "benign_bridge_slowdown"
    benign_regulatory_compliant = "benign_regulatory_compliant"
    benign_notice_compliant = "benign_notice_compliant"
    benign_channel_reroute_compliant = "benign_channel_reroute_compliant"
    benign_routing_scheme_compliant = "benign_routing_scheme_compliant"
    benign_fog_anchorage_shelter = "benign_fog_anchorage_shelter"
    insufficient_evidence = "insufficient_evidence"


L2_REASONS = {item.value for item in L2ReasonEnum}


def require(condition, code="INVALID_ARGUMENT"):
    if not condition:
        raise ContractError(code)


def utc(value):
    require(isinstance(value, str) and UTC_PATTERN.fullmatch(value))
    try:
        whole, separator, fraction = value[:-1].partition(".")
        normalized = whole + (separator + fraction.ljust(6, "0") if separator else "")
        return datetime.fromisoformat(normalized + "+00:00")
    except ValueError:
        raise ContractError() from None


def stamp(value):
    return value.isoformat().replace("+00:00", "Z")


def minutes(delta):
    return Fraction((delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds, 60_000_000)


def canonical(value):
    return json.dumps(value, allow_nan=False, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def closed(value, required=(), optional=()):
    require(isinstance(value, dict) and set(required) <= value.keys() <= set(required) | set(optional))


def text(value, limit=64, nullable=False):
    require((nullable and value is None) or (isinstance(value, str) and len(value) <= limit))


def enum(value, choices):
    require(isinstance(value, str) and value in choices)


def sequence(value, minimum, maximum):
    require(isinstance(value, list) and minimum <= len(value) <= maximum)


def bounded(value, lower, upper, *, integer=False):
    require((type(value) is int if integer else number(value)) and lower <= value <= upper)


def window(value):
    closed(value, ("start_utc", "end_utc"))
    start, end = utc(value["start_utc"]), utc(value["end_utc"])
    require(start < end)
    return start, end


def validate_clocks(value):
    """Validate nested clock values, including optional interval ends."""
    if isinstance(value, dict):
        for name, item in value.items():
            if name.endswith("_utc") and item is not None:
                utc(item)
            else:
                validate_clocks(item)
    elif isinstance(value, list):
        for item in value:
            validate_clocks(item)


def validate_actions(actions):
    sequence(actions, 0, 40)
    for action in actions:
        closed(action, ("vessel_id", "action_type", "target_facility_id", "start_utc", "end_utc"),
               ("speed_kn", "anchorage_id", "target_branch_id"))
        vessel_id = action["vessel_id"]
        require(isinstance(vessel_id, str) and VESSEL_PATTERN.fullmatch(vessel_id))
        enum(action["action_type"], ACTIONS)
        require(utc(action["start_utc"]) < utc(action["end_utc"]))
        for field in ("target_facility_id", "anchorage_id", "target_branch_id"):
            text(action.get(field), nullable=True)
        if action.get("speed_kn") is not None:
            bounded(action["speed_kn"], 0, 30)


def scalar(value):
    return value is None or isinstance(value, (str, bool)) or number(value)


def evidence_ref(ref, required=(), optional=()):
    closed(ref, ("tool_call_id", "json_pointer", *required), optional)
    text(ref["tool_call_id"])
    text(ref["json_pointer"], 256)
    if "claim_role" in ref:
        enum(ref["claim_role"], CLAIM_ROLES)


def validate_payload(level, payload, allowed_fields=()):
    try:
        require(len(canonical(payload)) <= 65536, "PAYLOAD_LIMIT_EXCEEDED")
    except (TypeError, ValueError, RecursionError, UnicodeError) as exc:
        if isinstance(exc, ContractError):
            raise
        raise ContractError() from None
    if level == "L1":
        closed(payload, ("answers",), ("abstain_reason",))
        closed(payload["answers"], optional=allowed_fields)
        text(payload.get("abstain_reason"), 512, nullable=True)
        for answer in payload["answers"].values():
            closed(answer, ("value", "evidence"), ("unit",))
            value = answer["value"]
            require(scalar(value) or (isinstance(value, list) and all(isinstance(x, str) for x in value)))
            if "unit" in answer:
                text(answer["unit"], 32)
            sequence(answer["evidence"], 1, 16)
            for ref in answer["evidence"]:
                evidence_ref(ref)
    elif level == "L2":
        closed(payload, ("reason_code", "secondary_reason_codes", "escalation_decision",
                         "uncertainty", "evidence_assertions"))
        enum(payload["reason_code"], L2_REASONS)
        sequence(payload["secondary_reason_codes"], 0, 8)
        for reason in payload["secondary_reason_codes"]:
            enum(reason, L2_REASONS)
        enum(payload["escalation_decision"], {"clear_benign", "monitor", "human_review", "escalate_alert"})
        enum(payload["uncertainty"], {"low", "medium", "high", "insufficient_evidence"})
        sequence(payload["evidence_assertions"], 1, 32)
        for ref in payload["evidence_assertions"]:
            evidence_ref(ref, ("observed_value", "claim_role"))
            value = ref["observed_value"]
            require(scalar(value) or (isinstance(value, list) and all(map(scalar, value))))
    elif level == "L3":
        closed(payload, ("schedule_status", "actions"), ("evidence_refs",))
        enum(payload["schedule_status"], {"passable_schedule_found", "safe_hold_only",
                                          "escalate_insufficient_evidence"})
        validate_actions(payload["actions"])
        gap = payload["schedule_status"] == "escalate_insufficient_evidence"
        require(not gap or not payload["actions"])
        refs = payload.get("evidence_refs", [])
        sequence(refs, int(gap), 32)
        for ref in refs:
            evidence_ref(ref, ("claim_role",) if gap else (), () if gap else ("claim_role",))
            require(not gap or ref["claim_role"] == "gap_acknowledgment")
    else:
        raise ContractError("LEVEL_MISMATCH")
