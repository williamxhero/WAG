"""Validate public SPEC103 summaries in offline SPEC82 scores."""
import math
import re

PROTECTION_DIGESTS = ("artifact_digest", "registry_digest", "config_digest")
ENGINE_OUTCOMES = {"ok", "empty", "captcha", "access_denied", "rate_limited", "challenge_unknown", "timeout", "error",
                   "parser_error", "response_limit", "redirect_refused", "protocol_retry_refused", "helper_refused",
                   "interrupted", "runtime_error", "request_refused", "cancelled", "not_sent", "unknown_terminated"}
PROTECTION_REASONS = {"engine_rate", "domestic_rate", "cooldown", "operator_hold", "lock_busy", "storage_error",
                      "clock_error", "unfinished_attempt", "identity_error", "schema_error", "import_error",
                      "provenance_error", "capability_refused", "route_unsupported", "deadline_exceeded",
                      "helper_refused", "redirect_refused", "protocol_retry_refused", "challenge_unknown",
                      "release_consumed", "evidence_unknown", "invalid_root", "invalid_release_id", "manifest_required",
                      "invalid_response", "output_too_large", "unsafe_interpreter", "cancelled"}


def protection_status(payload):
    """Validate the public protection summary and derive its status independently."""
    summary = payload.get("outbound_protection")
    if not isinstance(summary, dict):
        return None
    required = {"version", "enabled", "contract", "artifact_digest", "registry_digest", "config_digest",
                "status", "retryable", "engines"}
    if (set(summary) != required or type(summary["version"]) is not int or summary["version"] != 2
            or summary["enabled"] is not True
            or summary["contract"] != "wag.outbound.v2" or not isinstance(summary["engines"], list)
            or len(summary["engines"]) > 64 or not isinstance(summary["status"], str)
            or type(summary["retryable"]) is not bool):
        return None
    for key in PROTECTION_DIGESTS:
        value = summary[key]
        if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            return None
    engines = summary["engines"]
    for entry in engines:
        if not isinstance(entry, dict) or set(entry) != {
                "engine", "category", "status", "reason", "outcome", "reservations", "connection_attempts",
                "http_attempts", "result_count", "elapsed_s", "deadline_exceeded"}:
            return None
        label = r"(?:[^\W_]|[ .'()&+-]){1,64}"
        if (any(not isinstance(value, str) or not re.fullmatch(label, value) or value != value.strip()
                for value in (entry["engine"], entry["category"]))
                or entry["status"] not in ("admitted", "refused", "unfinished", "skipped")
                or entry["reason"] is not None and entry["reason"] not in PROTECTION_REASONS
                or type(entry["reservations"]) is not int or not 0 <= entry["reservations"] < 2**53
                or any(value is not None and (type(value) is not int or not 0 <= value < 2**53)
                       for value in (entry["connection_attempts"], entry["http_attempts"], entry["result_count"]))
                or entry["elapsed_s"] is not None and (type(entry["elapsed_s"]) not in (int, float)
                                                        or not math.isfinite(entry["elapsed_s"])
                                                        or entry["elapsed_s"] < 0)
                or type(entry["deadline_exceeded"]) is not bool):
            return None
        if (entry["status"] == "admitted" and (entry["outcome"] not in ENGINE_OUTCOMES or entry["reason"] is not None)
                or entry["status"] != "admitted" and entry["outcome"] is not None
                or entry["status"] == "skipped" and entry["reason"] is not None
                or entry["status"] in ("refused", "unfinished") and entry["reason"] is None):
            return None
    complete = all(entry["status"] == "skipped" or entry["status"] == "admitted"
                   and entry["outcome"] in ("ok", "empty") for entry in engines)
    derived = "complete" if complete else "unfinished" if any(e["status"] == "unfinished" for e in engines) \
        else "partial" if any(e["status"] == "admitted" for e in engines) else "refused"
    if summary["status"] != derived or summary["retryable"] is not (derived == "complete"):
        return None
    return derived


def bind_protection_identity(previous, payload):
    """Use only a validated summary. Never mix native builds or configurations."""
    current = {key: payload["outbound_protection"][key] for key in PROTECTION_DIGESTS}
    if previous is not None and previous != current:
        raise ValueError("mixed protection identities in captures")
    return current
