"""Bounded, local evidence for specialized turns. Never retain tool arguments or model text."""
from collections import Counter
from contextlib import contextmanager
import json
import logging
import re
import sqlite3

PHASES = ("writing_outline", "writing_draft", "writing_revision", "writing_shorten")
OUTCOMES = ("structured", "invalid_output", "invalid_fields", "cancelled", "interrupted", "scope_changed", "evidence_changed", "authentication",
            "timeout", "network", "sleep", "service", "limit", "failed")


def _outcome(exc):
    from .analysis_runs import AnalysisCancelled
    from .model_auth import AuthenticationRefused
    from .model_errors import ModelOutputError, ModelServiceUnavailable
    from .outcomes import DecisionChanged
    from .session_authority import STALE

    if isinstance(exc, ModelOutputError):
        return "invalid_output"
    if isinstance(exc, DecisionChanged):
        return "evidence_changed"
    if isinstance(exc, AnalysisCancelled):
        return "cancelled"
    if isinstance(exc, AuthenticationRefused):
        return "authentication"
    if isinstance(exc, ValueError) and str(exc) == STALE:
        return "scope_changed"
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, ModelServiceUnavailable):
        reason = getattr(exc, "turn_exit_reason", None)
        if reason in ("max_iterations", "max_iterations_reached", "budget_exhausted"):
            return "limit"
        if reason in ("interrupted", "cancelled"):
            return "interrupted"
        return exc.kind if exc.kind in ("network", "timeout", "sleep") else "service"
    return "failed"


class Turn:
    def __init__(self, access, identity, day, lane):
        self.receipt = {"day": day, "run_id": access.store.current_run_id, "budget_id": identity,
                        "session": access.receipt_session, "role": access.role,
                        "lane": "vision" if lane == "vision" else "text", "outcome": "interrupted",
                        "tools": {}, "phase": None, "input_chars": None, "output_fields": None}

    def begin(self, names, message, data, tool_limit):
        self.receipt["input_chars"] = len(message)
        self.receipt["tool_limit"] = tool_limit
        self.receipt["tools"] = {name: {"calls": 0, "issues": 0} for name in names}
        if self.receipt["role"] == "content" and isinstance(data, dict) and data.get("writing_stage") in PHASES:
            self.receipt["phase"] = data["writing_stage"]

    def start(self, name):
        item = self.receipt["tools"].get(name)
        if item is not None:
            item["calls"] += 1
            # An interrupted or rejected dispatch must never look like a successful read.
            item["issues"] += 1
        return item


@contextmanager
def capture(access, identity, day, lane):
    if access is None or not access.store.current_run_id:
        yield None
        return
    turn = Turn(access, identity, day, lane)
    access.receipt = turn
    try:
        yield turn
    except Exception as exc:
        turn.receipt["outcome"] = _outcome(exc)
        raise
    else:
        turn.receipt["outcome"] = "structured"
    finally:
        access.receipt = None
        try:
            access.store.event("agent_turn", turn.receipt)
        except (sqlite3.Error, OSError):
            # The model reservation was already settled. Do not turn a missing
            # diagnostic into a reason to submit the same request again.
            logging.getLogger(__name__).warning("未能保存本轮运营会话回执")


def records(db, run):
    result = {}
    # Field validation follows JSON decoding. Never fetch diagnostic text or
    # associate a retry with a preceding request by its position in history.
    rows = db.execute("""SELECT kind,json_extract(data,'$.budget_id'),
                         CASE WHEN kind='agent_turn' THEN data ELSE json_extract(data,'$.stage') END
                      FROM events WHERE kind IN ('agent_turn','writing_output_error')
                      AND json_extract(data,'$.run_id')=? ORDER BY id""", (run,))
    for kind, key, value in rows:
        if not isinstance(key, str):
            continue
        if kind == "agent_turn":
            result[key] = json.loads(value) if key not in result else None
        elif result.get(key) and value in PHASES and result[key].get("phase") == value:
            result[key]["outcome"] = "invalid_fields"
    return result


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _tools(role, counts):
    from .agent_tools import ROLES

    allowed = ROLES[role]
    if role == "industry_public":
        allowed += ("ops_verify_public",)
    result = []
    if not isinstance(counts, dict):
        return result
    for name in allowed:
        item = counts.get(name)
        if not isinstance(item, dict):
            continue
        calls, issues = _count(item.get("calls")), _count(item.get("issues"))
        if calls is not None and issues is not None and issues <= calls:
            result.append({"name": name, "calls": calls, "issues": issues})
    return result


def project(receipts, meters):
    from .agent_tools import ROLES

    sessions, counts, turns = {}, Counter(), []
    missing = 0
    for key, (role, usage) in meters.items():
        if role not in ROLES:
            continue
        record = receipts.get(key)
        if not record or record.get("role") != role:
            missing += 1
            continue
        ref = record.get("session")
        if not isinstance(ref, str) or not re.fullmatch("[a-f0-9]{32}", ref):
            missing += 1
            continue
        number = sessions.setdefault((role, ref), len(sessions) + 1)
        counts[number] += 1
        outcome = record.get("outcome")
        phase = record.get("phase")
        turns.append({
            "session": number, "number": counts[number], "role": role,
            "phase": phase if role == "content" and phase in PHASES else None,
            "lane": "vision" if record.get("lane") == "vision" else "text",
            "outcome": outcome if outcome in OUTCOMES else "unknown",
            "input_chars": _count(record.get("input_chars")), "output_fields": _count(record.get("output_fields")),
            "tool_limit": _count(record.get("tool_limit")), "tools": _tools(role, record.get("tools")), "usage": usage,
        })
    return {"turns": turns, "missing_turns": missing}
