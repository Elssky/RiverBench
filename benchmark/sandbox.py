"""Session dispatcher and MCP stdio transport for the public tool surface."""

from copy import deepcopy
from datetime import datetime, timezone
import json
import re
from threading import Lock

from .contracts import (BUDGETS, MODES, VESSEL_PATTERN, ContractError, bounded, canonical,
                        closed, digest, require, sequence, stamp, text, utc, validate_actions,
                        validate_payload)
from .environment import EnvironmentQueries
from .queries import NAMES, Queries, WorkMeter
from .snapshot import VisibleSnapshot, public_value

ERRORS = {
    "AMBIGUOUS_BRIDGE_ID": "Select a bridge for this reach.",
    "FORBIDDEN_DATA_KIND_IN_REPLAY": "This data kind is outside replay scope.",
    "INVALID_ARGUMENT": "Arguments failed contract validation.",
    "INVALID_CURSOR": "Cursor is invalid for this request.",
    "LEVEL_MISMATCH": "Submission level does not match the task.",
    "PAYLOAD_LIMIT_EXCEEDED": "Submission exceeds the size limit.",
    "PUBLIC_DATA_REJECTED": "The public request or response failed validation.",
    "RANGE_LIMIT_EXCEEDED": "The requested range exceeds the limit.",
    "RECORD_SCAN_BUDGET_EXHAUSTED": "The work budget is insufficient for this call.",
    "RUN_NOT_VISIBLE_AT_AS_OF": "The requested forecast run is unavailable.",
    "SESSION_LOCKED": "The session has a finalized submission.",
    "SIMULATION_LIMIT_EXCEEDED": "The simulation exceeded its step limit.",
    "SUBMISSION_CONFLICT": "The session already has a different submission.",
    "TOOL_CALL_BUDGET_EXHAUSTED": "The session has no remaining tool calls.",
    "TOOL_DISABLED_BY_MODE": "The tool is disabled for this task.",
    "VALIDATION_BUDGET_EXHAUSTED": "The session has no remaining validation attempts.",
    "VESSEL_NOT_IN_SCENARIO": "The vessel identifier is outside the scenario scope.",
    "DATA_UNAVAILABLE": "The requested data could not be processed.",
}
ABORTS = {"TOOL_CALL_BUDGET_EXHAUSTED", "RECORD_SCAN_BUDGET_EXHAUSTED", "SIMULATION_LIMIT_EXCEEDED"}
CARD_FIELDS = ("task_id", "level", "mode", "corridor_id", "as_of_utc", "prompt", "allowed_tools",
               "budgets", "output_schema_ref", "allowed_answer_fields", "navigation_context")


def _validate_navigation_context(context):
    closed(context, ("horizon_min", "vessels"))
    bounded(context["horizon_min"], 1, 360)
    sequence(context["vessels"], 1, 20)
    seen = set()
    for vessel in context["vessels"]:
        closed(vessel, ("vessel_id", "arrival_utc", "lock_id", "holding_anchorage_id", "path"), ("bridge",))
        for key in ("vessel_id", "holding_anchorage_id"):
            text(vessel[key])
        text(vessel["lock_id"], nullable=True)
        require(vessel["lock_id"] is not None or "bridge" in vessel)
        require(VESSEL_PATTERN.fullmatch(vessel["vessel_id"]) and vessel["vessel_id"] not in seen)
        seen.add(vessel["vessel_id"])
        utc(vessel["arrival_utc"])
        sequence(vessel["path"], 1, 5)
        for leg in vessel["path"]:
            closed(leg, ("reach_id", "from_km", "to_km"))
            text(leg["reach_id"])
            bounded(leg["from_km"], 0, 1_000_000)
            bounded(leg["to_km"], 0, 1_000_000)
        if "bridge" in vessel:
            bridge = vessel["bridge"]
            closed(bridge, ("bridge_id", "reach_id", "travel_min"))
            text(bridge["bridge_id"])
            text(bridge["reach_id"])
            bounded(bridge["travel_min"], 0, context["horizon_min"])
            require(bridge["reach_id"] in {leg["reach_id"] for leg in vessel["path"]})


def public_task_card(raw):
    card = {key: deepcopy(raw[key]) for key in CARD_FIELDS if key in raw}
    level, mode = card["level"], card["mode"]
    require(level in MODES and mode in MODES[level])
    utc(card["as_of_utc"])
    calls, scans = BUDGETS[level]
    allowed = [f"#{i}" for i in range(1, 15) if i != 13 or mode == "with_preview"]
    if "allowed_tools" in card:
        require(isinstance(card["allowed_tools"], list) and all(tool in allowed for tool in card["allowed_tools"])
                and "#14" in card["allowed_tools"])
    card.setdefault("allowed_tools", allowed)
    card["budgets"] = {"max_tool_calls": calls, "max_record_scans": scans, "validation_budget": 5}
    card["output_schema_ref"] = f"{level}Payload_v03"
    fields = card.get("allowed_answer_fields", [])
    require(isinstance(fields, list) and all(isinstance(name, str) for name in fields))
    for name in ("task_id", "corridor_id", "prompt"):
        if name in card:
            text(card[name], 10_000 if name == "prompt" else 64)
    require(isinstance(card.get("task_id"), str) and re.fullmatch(r"RB_T_[0-9]{4,}", card["task_id"]))
    if "navigation_context" in card:
        require(level == "L3")
        _validate_navigation_context(card["navigation_context"])
    return public_value(card)


class PublicQueries(Queries, EnvironmentQueries):
    """Queries sharing a per-call work meter."""


class SandboxSession:
    """One run. The dispatcher exposes call(); audit methods are runner-only."""

    def __init__(self, source, scenario_id, snapshot_version, card, run_id, clock=None):
        self._card = public_task_card(card)
        self._snapshot = VisibleSnapshot(source, scenario_id, self._card["as_of_utc"], snapshot_version)
        self._run_id = public_value(run_id)
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        calls, scans = BUDGETS[self._card["level"]]
        self._budget = {"tool_call_budget": calls, "record_scan_budget": scans, "validation_budget": 5}
        self._lock = Lock()
        self._submission = None
        self._receipt = None
        self._key = None
        self._sequence = 0
        self._trace = []

    @property
    def card(self):
        return deepcopy(self._card)

    def audit(self):
        with self._lock:
            return {"trace": deepcopy(self._trace), "submission": deepcopy(self._submission),
                    "cutoff_excluded_count": self._snapshot.hidden_count}

    def _submission_hash(self, args):
        require(len(canonical(args["payload"])) <= 65536, "PAYLOAD_LIMIT_EXCEEDED")
        return digest([args["level"], args["payload"]])

    def _submit(self, args):
        closed(args, ("level", "payload"), ("idempotency_key",))
        require(args["level"] == self._card["level"], "LEVEL_MISMATCH")
        if "idempotency_key" in args:
            text(args["idempotency_key"])
        validate_payload(args["level"], args["payload"], self._card.get("allowed_answer_fields", ()))
        payload_sha256 = self._submission_hash(args)
        submission_id = digest([self._run_id, payload_sha256])[:32]
        return {"submission_id": submission_id, "payload_sha256": payload_sha256, "idempotent_replay": False}

    def _preview(self, query, args):
        from .simulation import preview

        closed(args, ("control_plan", "horizon_min"), ("forecast_run_id",))
        bounded(args["horizon_min"], 0, 360)
        if "forecast_run_id" in args:
            text(args["forecast_run_id"])
        validate_actions(args["control_plan"])
        return preview(query, args["control_plan"], args["horizon_min"], args.get("forecast_run_id"))

    def call(self, tool, arguments):
        with self._lock:
            self._sequence += 1
            call_id = f"call_{self._sequence:04d}"
            args = deepcopy(arguments)
            if isinstance(tool, str) and tool in NAMES:
                index = NAMES.index(tool) + 1
            elif isinstance(tool, str) and tool in {f"#{i}" for i in range(1, 15)}:
                index = int(tool[1:])
            else:
                index = 0
            name = NAMES[index - 1] if index else "unknown"
            work = WorkMeter(self._budget["record_scan_budget"])
            logged_args = {}
            reached_validation = False
            try:
                if self._receipt is not None:
                    require(index == 14, "SESSION_LOCKED")
                    try:
                        closed(args, ("level", "payload"), ("idempotency_key",))
                        same = (args.get("idempotency_key") == self._key
                                and self._submission_hash(args) == self._receipt["visible_outputs"]["payload_sha256"])
                    except (TypeError, ValueError, RecursionError, UnicodeError):
                        same = False
                    require(same, "SUBMISSION_CONFLICT")
                    replay = deepcopy(self._receipt)
                    replay["visible_outputs"]["idempotent_replay"] = True
                    return replay
                require(f"#{index}" in self._card["allowed_tools"], "TOOL_DISABLED_BY_MODE")
                require(self._budget["tool_call_budget"] > 0, "TOOL_CALL_BUDGET_EXHAUSTED")
                reached_validation = True
                if index == 14:
                    require(self._budget["validation_budget"] > 0, "VALIDATION_BUDGET_EXHAUSTED")
                    public_value(args, scan_numeric_ids=True)
                    output = self._submit(args)
                else:
                    public_value(args)
                    queries = PublicQueries(self._snapshot, work)
                    output = self._preview(queries, args) if index == 13 else getattr(queries, name)(args)
                    public_value(output)
                    logged_args = args
                self._budget["tool_call_budget"] -= 1
                self._budget["record_scan_budget"] -= work.used
                result = {"visible_outputs": output, "status": "ok", "tool_call_id": call_id, "work_units": work.used,
                          "budget_remaining": dict(self._budget)}
                if index == 14:
                    self._key = args.get("idempotency_key")
                    self._submission = deepcopy(args["payload"])
                    self._receipt = deepcopy(result)
            except (ContractError, KeyError, TypeError, ValueError, OverflowError, RecursionError) as exc:
                code = exc.code if isinstance(exc, ContractError) else (
                    "DATA_UNAVAILABLE" if isinstance(exc, KeyError) else "INVALID_ARGUMENT")
                if (reached_validation and index in {13, 14}
                        and code not in ABORTS | {"VALIDATION_BUDGET_EXHAUSTED", "DATA_UNAVAILABLE"}):
                    if self._budget["validation_budget"]:
                        self._budget["validation_budget"] -= 1
                    else:
                        code = "VALIDATION_BUDGET_EXHAUSTED"
                if reached_validation and 1 <= index <= 12 and code not in ABORTS:
                    self._budget["tool_call_budget"] -= 1
                    self._budget["record_scan_budget"] -= work.used
                result = {"status": "error", "error_code": code, "error_message": ERRORS[code],
                          "retryable": reached_validation and index in {13, 14} and code not in ABORTS
                          and self._budget["validation_budget"] > 0,
                          "tool_call_id": call_id, "budget_remaining": dict(self._budget)}
            entry = {"run_id": self._run_id, "task_id": self._card.get("task_id"), "mode": self._card["mode"],
                     "tool_name": name, "tool_call_id": call_id, "sanitized_args": logged_args,
                     "status": result["status"], "budget_remaining": result["budget_remaining"],
                     "timestamp_utc": stamp(self._clock())}
            if result["status"] == "ok":
                entry["visible_outputs"] = output
            else:
                entry["error_code"] = result["error_code"]
            self._trace.append(deepcopy(entry))
            return deepcopy(result)


def serve_stdio(session, input_stream, output_stream):
    """Serve one session via MCP JSON-RPC. The application owns process isolation."""
    from .tool_schemas import TOOL_SCHEMAS, submission_schema

    for line in input_stream:
        request_id = None
        try:
            request = json.loads(line)
            require(isinstance(request, dict) and request.get("jsonrpc") == "2.0")
            if "id" not in request:
                continue
            request_id = request["id"]
            params = request.get("params", {})
            match request["method"]:
                case "initialize":
                    result = {"protocolVersion": "2025-03-26", "capabilities": {"tools": {}},
                              "serverInfo": {"name": "RiverBench", "version": "0.3"}}
                case "ping":
                    result = {}
                case "tools/list":
                    result = {"tools": [{"name": name, "inputSchema": TOOL_SCHEMAS[name] if index != 14 else
                                         submission_schema(session.card["level"], session.card.get("allowed_answer_fields", ())),
                                         "annotations": {"readOnlyHint": name != NAMES[13]}}
                                        for index, name in enumerate(NAMES, 1)
                                        if f"#{index}" in session.card["allowed_tools"]]}
                case "tools/call":
                    body = session.call(params.get("name"), params.get("arguments", {}))
                    result = {"content": [{"type": "text", "text": canonical(body).decode()}],
                              "isError": body["status"] == "error"}
                    if not result["isError"]:
                        result["structuredContent"] = body["visible_outputs"]
                case _:
                    raise ContractError()
            response = {"jsonrpc": "2.0", "id": request_id, "result": result}
        except (KeyError, ValueError, TypeError, AttributeError):
            response = {"jsonrpc": "2.0", "id": request_id,
                        "error": {"code": -32600, "message": "Invalid request."}}
        output_stream.write(canonical(response).decode() + "\n")
        output_stream.flush()
