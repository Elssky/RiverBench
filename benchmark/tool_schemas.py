"""Machine-readable MCP input schemas for the v0.3 tools."""

from .contracts import ACTIONS, L2_REASONS
from .queries import NAMES


def obj(fields, required=()):
    return {"type": "object", "properties": fields, "required": list(required), "additionalProperties": False}


def array(items, high, low=0):
    return {"type": "array", "items": items, "minItems": low, "maxItems": high}


def string(length=64):
    return {"type": "string", "maxLength": length}


def numeric(low, high=None, integer=False):
    return {"type": "integer" if integer else "number", "minimum": low,
            **({"maximum": high} if high is not None else {})}


def choices(*values):
    return {"enum": list(values)}


def nullable(schema):
    return {"anyOf": [schema, {"type": "null"}]}


S = string()
UTC = {"type": "string", "format": "date-time", "pattern": "Z$"}
WINDOW = obj({"start_utc": UTC, "end_utc": UTC}, ("start_utc", "end_utc"))
VESSEL = {**S, "pattern": "^(?:VES|ANON)_[A-Za-z0-9_-]+$"}
ACTION = obj({"vessel_id": VESSEL, "action_type": choices(*sorted(ACTIONS)),
              "target_facility_id": nullable(S), "start_utc": UTC, "end_utc": UTC,
              "speed_kn": nullable(numeric(0, 30)), "anchorage_id": nullable(S),
              "target_branch_id": nullable(S)},
             ("vessel_id", "action_type", "target_facility_id", "start_utc", "end_utc"))
REF_FIELDS = {"tool_call_id": S, "json_pointer": string(256)}
REF = obj(REF_FIELDS, REF_FIELDS)
ROLE = choices("supporting", "refuting", "gap_acknowledgment")
SCALAR = {"type": ["number", "string", "boolean", "null"]}
L1_VALUE = {"anyOf": [SCALAR, {"type": "array", "items": {"type": "string"}}]}
ANSWER = obj({"value": L1_VALUE, "unit": string(32), "evidence": array(REF, 16, 1)},
             ("value", "evidence"))
L2_FIELDS = {
    "reason_code": choices(*sorted(L2_REASONS)),
    "secondary_reason_codes": array(choices(*sorted(L2_REASONS)), 8),
    "escalation_decision": choices("clear_benign", "monitor", "human_review", "escalate_alert"),
    "uncertainty": choices("low", "medium", "high", "insufficient_evidence"),
    "evidence_assertions": array(obj({**REF_FIELDS, "claim_role": ROLE,
                                     "observed_value": {"anyOf": [SCALAR, {"type": "array", "items": SCALAR}]}},
                                    (*REF_FIELDS, "claim_role", "observed_value")), 32, 1),
}
L3 = obj({"schedule_status": choices("passable_schedule_found", "safe_hold_only", "escalate_insufficient_evidence"),
          "actions": array(ACTION, 40), "evidence_refs": array(obj({**REF_FIELDS, "claim_role": ROLE}, REF_FIELDS), 32)},
         ("schedule_status", "actions"))
L3["if"] = {"properties": {"schedule_status": {"const": "escalate_insufficient_evidence"}}}
L3["then"] = {"properties": {"actions": {"maxItems": 0},
                             "evidence_refs": array(obj({**REF_FIELDS, "claim_role": {"const": "gap_acknowledgment"}},
                                                       (*REF_FIELDS, "claim_role")), 32, 1)},
              "required": ["evidence_refs"]}


def submission_schema(level, fields=()):
    payloads = {
        "L1": obj({"answers": obj({field: ANSWER for field in fields}),
                   "abstain_reason": nullable(string(512))}, ("answers",)),
        "L2": obj(L2_FIELDS, L2_FIELDS),
        "L3": L3,
    }
    return obj({"level": {"const": level}, "idempotency_key": S, "payload": payloads[level]}, ("level", "payload"))


TOOL_SCHEMAS = dict(zip(NAMES, [
    obj({"vessel_id": VESSEL}, ("vessel_id",)),
    obj({"vessel_id": VESSEL, "window": WINDOW}, ("vessel_id",)),
    obj({"vessel_id": VESSEL, "window": WINDOW, "gap_threshold_s": numeric(300),
         "jump_speed_kn": numeric(30), "max_events": numeric(1, 20, True)},
        ("vessel_id", "gap_threshold_s", "jump_speed_kn")),
    obj({"vessel_id": VESSEL, "window": WINDOW, "sample_step_s": numeric(60, integer=True),
         "limit": numeric(1, 50, True), "cursor": string(96)}, ("vessel_id", "window", "sample_step_s")),
    {**obj({"reach_ids": array(S, 5, 1), "km_range": array(numeric(0), 2, 2)}),
     "anyOf": [{"required": ["reach_ids"]}, {"required": ["km_range"]}]},
    {"type": "object", "oneOf": [
        obj({"lat": numeric(-90, 90), "lon": numeric(-180, 180), "ts_utc": UTC}, ("lat", "lon")),
        obj({"vessel_id": VESSEL, "ts_utc": UTC, "interp_mode": choices("nearest_visible", "causal_extrapolation")},
            ("vessel_id", "interp_mode"))]},
    obj({"center_reach_id": S, "center_km": numeric(0), "radius_km": numeric(0, 10), "ts_utc": UTC,
         "reference_vessel_id": VESSEL, "limit": numeric(1, 30, True)},
        ("center_reach_id", "center_km", "radius_km", "ts_utc")),
    {**obj({"station_id": S, "reach_id": S, "window": WINDOW,
            "include_kinds": array(choices("measured", "issued_forecast"), 2, 1),
            "run_id": S, "model_version": S, "limit": numeric(1, 200, True), "cursor": string(96)}, ("window",)),
     "oneOf": [{"required": ["station_id"]}, {"required": ["reach_id"]}]},
    obj({"vessel_id": VESSEL, "reach_id": S, "ts_utc": UTC, "bridge_id": S, "forecast_run_id": S},
        ("vessel_id", "reach_id", "ts_utc")),
    obj({"lock_id": S, "ts_utc": UTC}, ("lock_id", "ts_utc")),
    {**obj({"reach_ids": array(S, 5, 1), "corridor_id": S, "target_window": WINDOW, "ts_utc": UTC,
            "include_superseded": {"type": "boolean"}, "limit": numeric(1, 30, True), "cursor": string(96)}),
     "not": {"required": ["ts_utc", "target_window"]}},
    {**obj({"corridor_id": S, "zone_type": S, "topic": S, "target_utc": UTC, "target_window": WINDOW,
            "vessel_class": S, "limit": numeric(1, 20, True)}, ("corridor_id",)),
     "not": {"required": ["target_utc", "target_window"]}},
    obj({"control_plan": array(ACTION, 40), "horizon_min": numeric(0, 360), "forecast_run_id": S},
        ("control_plan", "horizon_min")),
]))
