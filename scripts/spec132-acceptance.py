"""Validate the reproducible SPEC132 P0 archive evaluation receipt."""
import argparse
import hashlib
import json
import math
import re
from pathlib import Path

REPORT_SCHEMA = "wag.spec132.archive-evaluation.v1"
DEFAULT_REPORT = Path(__file__).resolve().parents[1] / "docs/spec132-archive-20261229.json"
GOLDEN = DEFAULT_REPORT.parents[1] / "eval/spec82-golden-v2.json"


def _check_baseline(report, summary):
    categories = ("general", "news", "strict_day", "long_tail", "platform")
    rows = report.get("by_category")
    if not isinstance(rows, dict) or set(rows) != set(categories):
        raise ValueError("missing P0 category")
    for row in rows.values():
        if (not isinstance(row, dict)
                or any(type(row.get(k)) is not int for k in
                       ("queries", "first", "top10", "retained", "two_publishers", "empty"))
                or row["queries"] != 30 or not 0 <= row["empty"] <= 30
                or not 0 <= row["first"] <= row["top10"] <= row["retained"] <= 30
                or max(row["top10"], row["two_publishers"]) > 30 - row["empty"]
                or row["two_publishers"] < 0):
            raise ValueError("invalid P0 category counts")
    for metric, column in (("mean_recall_at_10", "top10"), ("first_relevant_rate", "first")):
        value = summary.get(metric)
        if (type(value) not in (int, float) or not 0 <= value <= 1
                or not math.isclose(value, sum(r[column] for r in rows.values()) / 150)):
            raise ValueError("inconsistent P0 rate")
    publishers = summary.get("queries_with_two_top10_representative_publishers")
    latency = report.get("local_p95_ms")
    if (type(publishers) is not int or publishers != sum(r["two_publishers"] for r in rows.values())
            or type(latency) not in (int, float) or not 0 <= latency < math.inf):
        raise ValueError("invalid publisher count or latency")


def _load(path):
    raw = path.read_bytes()

    def unique(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("duplicate JSON key")
        return value

    return raw, json.loads(raw, object_pairs_hook=unique)


def validate(raw, report):
    if (not isinstance(report, dict)
            or report.get("scope") != "historical_offline_only"
            or not isinstance(report.get("revision"), str)
            or not re.fullmatch("[0-9a-f]{40}", report["revision"])):
        raise ValueError("unexpected SPEC132 report")
    local = report.get("local150")
    summary = local.get("summary") if isinstance(local, dict) else None
    strict = report.get("strict")
    if not isinstance(summary, dict) or not isinstance(strict, dict):
        raise ValueError("missing SPEC132 evaluation sections")
    required = {
        "queries": 150,
        "completed": 150,
        "positive_queries": 150,
        "strict_queries": 30,
        "strict_with_verified": 30,
        "strict_nonverified_results": 0,
        "strict_reference_dates": 30,
        "strict_reference_dates_correct": 30,
    }
    if any(type(summary.get(key)) is not int or summary[key] != value for key, value in required.items()):
        raise ValueError("SPEC132 P0 summary does not cover the required golden set")
    _check_baseline(report, summary)
    golden = hashlib.sha256(GOLDEN.read_bytes()).hexdigest()
    if local.get("plan_sha256") != golden or strict.get("golden_sha256") != golden:
        raise ValueError("wrong golden set")
    for key, other in (("index_snapshot_sha256", "index_sha256"), ("publishers_sha256", "publishers_sha256")):
        digest = local.get(key)
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest) or strict.get(other) != digest:
            raise ValueError("inconsistent replay inputs")
    diagnostics = strict.get("diagnostics")
    if (strict.get("capture_complete") is not True
            or strict.get("thresholds_met") is not True
            or any(type(strict.get(k)) is not int for k in ("queries", "queries_with_verified", "nonverified_results"))
            or strict.get("queries") != 30
            or strict.get("queries_with_verified") != 30
            or strict.get("nonverified_results") != 0
            or not isinstance(diagnostics, dict)
            or type(diagnostics.get("results")) is not int or diagnostics["results"] < 30
            or type(diagnostics.get("invalid_results")) is not int or diagnostics["invalid_results"] != 0
            or type(diagnostics.get("complete_rate")) not in (int, float)
            or diagnostics["complete_rate"] != 1 or diagnostics.get("issues") != {}):
        raise ValueError("SPEC132 strict-day acceptance failed")
    return {
        "schema": REPORT_SCHEMA,
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "scope": "historical_offline_only",
        "golden_queries": summary["queries"],
        "completed_queries": summary["completed"],
        "strict_day": {
            "queries": strict["queries"],
            "verified_queries": strict["queries_with_verified"],
            "verified_rate": strict["queries_with_verified"] / strict["queries"],
            "nonverified_results": strict["nonverified_results"],
            "thresholds_met": True,
        },
        "p0_metrics": {
            "mean_recall_at_10": summary.get("mean_recall_at_10"),
            "first_relevant_rate": summary.get("first_relevant_rate"),
            "two_publisher_queries": summary.get("queries_with_two_top10_representative_publishers"),
            "local_p95_ms": report.get("local_p95_ms"),
        },
        "accepted": True,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, nargs="?", default=DEFAULT_REPORT)
    args = parser.parse_args(argv)
    try:
        raw, report = _load(args.report)
        print(json.dumps(validate(raw, report), ensure_ascii=False, indent=2))
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        parser.exit(1, "Cannot validate SPEC132 P0 acceptance receipt.\n")


if __name__ == "__main__":
    main()
