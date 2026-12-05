"""Score SPEC82 page dates and strict day MCP results from saved evidence."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys


BRIDGE = Path(__file__).resolve().parents[1] / "gateway/spec82-subscription-evidence.mjs"
MAX_HTML_BYTES = 1048576
DATE_FIELDS = ("published_on", "published_at", "precision")
STATUSES = {"verified", "claimed", "unknown", "out_of_window"}
FAIL_CLOSED_REASONS = {"conflicting_evidence", "mismatched_evidence_url"}
WINDOWS = {"calendar_today", "rolling_24h"}
PRECISIONS = {"day", "instant", "month", "unknown-timezone"}
CAPTURE_FAILURES = {"connection", "timeout", "refused", "upstream_error", "invalid_response"}


def read_snapshot(directory, sample):
    path = (directory / sample["snapshot"]).resolve()
    if not path.is_relative_to(directory):
        raise ValueError("snapshot path outside manifest directory")
    with path.open("rb") as stream:
        body = stream.read(MAX_HTML_BYTES + 1)
    if len(body) > MAX_HTML_BYTES or hashlib.sha256(body).hexdigest() != sample["sha256"]:
        raise ValueError("snapshot size or digest mismatch")
    return body.decode("utf-8-sig")


def evaluate(node, sample, html):
    request = {
        "operation": "evaluate",
        "html": html,
        "page_url": sample["url"],
        "validated_url": sample["url"],
        "retrieved_at": sample["retrieved_at"],
        "now": sample["now"],
        "window": sample["window"],
    }
    result = subprocess.run(
        [node, str(BRIDGE)], input=json.dumps(request, ensure_ascii=False).encode(),
        capture_output=True, timeout=20, check=True,
    )
    return json.loads(result.stdout)["evidence"]


def validate_label(sample):
    expected = sample["expected"]
    if expected["status"] not in STATUSES or sample["window"] not in WINDOWS:
        raise ValueError("invalid window or expected status")
    reason = expected.get("reason")
    if reason is not None and (reason not in FAIL_CLOSED_REASONS or expected["status"] != "unknown"):
        raise ValueError("invalid expected fail-closed reason")
    publication = expected["publication"]
    if publication is not None and (
        set(publication) != set(DATE_FIELDS)
        or publication["precision"] not in PRECISIONS
        or not isinstance(publication["published_on"], str)
        or (publication["precision"] == "instant") != isinstance(publication["published_at"], str)
        or (publication["precision"] != "instant" and publication["published_at"] is not None)
    ):
        raise ValueError("invalid expected publication date")
    if expected["status"] == "verified" and publication is None:
        raise ValueError("verified label requires a publication date")
    return expected


def score(manifest, node):
    manifest_bytes = manifest.read_bytes()
    samples = json.loads(manifest_bytes)["samples"]
    ids = [row["id"] for row in samples]
    urls = [row["url"] for row in samples]
    if not samples or len(ids) != len(set(ids)) or len(urls) != len(set(urls)):
        raise ValueError("manifest needs unique sample IDs and page URLs")

    outcomes = []
    evidence_urls = set()
    for sample in samples:
        expected = validate_label(sample)
        result = evaluate(node, sample, read_snapshot(manifest.parent, sample))
        if result["evidence_url"] in evidence_urls:
            raise ValueError("duplicate normalized page URL")
        evidence_urls.add(result["evidence_url"])
        actual = {key: result[key] for key in DATE_FIELDS}
        publication = expected["publication"]
        reason = result.get("reason")
        date_match = (
            actual == publication and reason not in FAIL_CLOSED_REASONS
            if publication is not None else None
        )
        outcomes.append({
            "id": sample["id"], "date_match": date_match,
            "expected_status": expected["status"], "status": result["status"],
            "reason": reason, "publication": actual,
            **({"expected_reason": expected["reason"], "reason_match": reason == expected["reason"]}
               if "reason" in expected else {}),
        })

    date_samples = [row for row in outcomes if row["date_match"] is not None]
    dates_correct = sum(row["date_match"] for row in date_samples)
    return {
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "page_count": len(outcomes),
        "date_denominator": len(date_samples),
        "dates_correct": dates_correct,
        "date_accuracy": dates_correct / len(date_samples) if date_samples else None,
        "status_correct": sum(row["status"] == row["expected_status"] for row in outcomes),
        "reason_denominator": sum("reason_match" in row for row in outcomes),
        "reasons_correct": sum(row.get("reason_match", False) for row in outcomes),
        "false_verified": sum(row["status"] == "verified" and row["expected_status"] != "verified" for row in outcomes),
        "outcomes": outcomes,
    }


def verified_result(row):
    evidence = row.get("spec82_evidence") or {}
    news = row.get("news_evidence") or {}
    return (
        row.get("state") == "verified"
        and row.get("policy") == "spec82_page_only"
        and row.get("time_range_status") == "within"
        and evidence.get("status") == "verified"
        and evidence.get("evidence_level") in {"E1", "E2"}
        and row.get("date_level") == evidence["evidence_level"]
        and evidence.get("conflict_count") == 0
        and isinstance(evidence.get("evidence_url"), str)
        and bool(evidence["evidence_url"])
        and news.get("status") == "verified"
        and news.get("verified_eligible") is True
        and news.get("source_kind") == "page_publisher"
    )


def score_attempt(arguments, attempt):
    if attempt is None:
        return "not_run", 0, 0
    if attempt["arguments"] != arguments:
        raise ValueError("capture arguments do not match the frozen query")
    if "failure" in attempt:
        if attempt["failure"] not in CAPTURE_FAILURES or "response" in attempt:
            raise ValueError("invalid capture failure")
        return attempt["failure"], 0, 0
    response = attempt["response"]
    payload = response.get("structuredContent") or {}
    rows = payload.get("results", [])
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("invalid result list in strict query capture")
    verified = sum(verified_result(row) for row in rows)
    nonverified = len(rows) - verified
    if response.get("isError") is True:
        return "tool_error", 0, nonverified
    if (payload.get("query") != arguments["query"]
            or payload.get("time_range") != "day"
            or payload.get("time_range_applied") is not True
            or payload.get("time_window_strict") is not True
            or payload.get("evidence_policy") != "spec82_page_only"
            or (payload.get("news_verification") or {}).get("window") != arguments["news_window"]
            or "results" not in payload):
        return "invalid_response", 0, len(rows)
    return ("returned" if rows else "empty"), verified, nonverified


def score_strict_queries(plan, captures):
    plan_bytes = plan.read_bytes()
    plan_digest = hashlib.sha256(plan_bytes).hexdigest()
    queries = json.loads(plan_bytes)["queries"]
    capture_bytes = captures.read_bytes()
    capture = json.loads(capture_bytes)
    if capture["plan_sha256"] != plan_digest:
        raise ValueError("capture does not match the frozen query plan digest")
    attempts = {row["id"]: row for row in capture["attempts"]}
    ids = {row["id"] for row in queries}
    if (not queries or len(ids) != len(queries) or len(attempts) != len(capture["attempts"])
            or attempts.keys() - ids):
        raise ValueError("strict plan and captures require unique, matching query IDs")

    seen = set()
    outcomes = []
    for row in queries:
        arguments = row["arguments"]
        query_key = " ".join(arguments["query"].casefold().split())
        if (not query_key or query_key in seen or arguments.get("news_mode") != "verified"
                or arguments.get("time_range") != "day" or arguments.get("time_window_strict") is not True
                or arguments.get("news_window") not in WINDOWS):
            raise ValueError("plan requires distinct strict day queries with explicit news windows")
        seen.add(query_key)
        status, verified, nonverified = score_attempt(arguments, attempts.get(row["id"]))
        outcomes.append({"id": row["id"], "status": status, "verified": verified, "nonverified": nonverified})
    count = len(outcomes)
    with_verified = sum(row["verified"] > 0 for row in outcomes)
    nonverified = sum(row["nonverified"] for row in outcomes)
    complete = all(row["status"] != "not_run" for row in outcomes)
    return {
        "plan_sha256": plan_digest,
        "captures_sha256": hashlib.sha256(capture_bytes).hexdigest(),
        "queries": count,
        "queries_with_verified": with_verified,
        "verified_query_rate": with_verified / count,
        "nonverified_results": nonverified,
        "capture_complete": complete,
        "thresholds_met": complete and 5 * with_verified >= 4 * count and nonverified == 0,
        "outcomes": outcomes,
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=(
            "Each sample supplies id, url, snapshot, sha256, retrieved_at, now, window, "
            "and expected (status plus a nullable publication object). Publication uses "
            "published_on (ISO calendar date or month), published_at (UTC ISO timestamp "
            "with milliseconds for instant precision only), and precision."
        ),
    )
    parser.add_argument("manifest", nargs="?", type=Path,
                        help="JSON with a samples array and relative HTML snapshot paths.")
    parser.add_argument("--strict-plan", type=Path, help="Frozen JSON query plan for strict day scoring.")
    parser.add_argument("--strict-captures", type=Path, help="Saved MCP envelopes for the frozen strict plan.")
    args = parser.parse_args()
    if bool(args.strict_plan) != bool(args.strict_captures) or not (args.manifest or args.strict_plan):
        parser.error("supply a page manifest, both strict query files, or both inputs")
    node = shutil.which("node") if args.manifest else None
    if args.manifest and not node:
        parser.exit(1, "Node is required to run the existing SPEC82 evidence bridge.\n")
    try:
        result = score(args.manifest.resolve(), node) if args.manifest else {}
        if args.strict_plan:
            result["strict_day"] = score_strict_queries(args.strict_plan, args.strict_captures)
    except (AttributeError, KeyError, OSError, ValueError, TypeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Date benchmark could not be evaluated ({type(error).__name__}).\n")
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
