"""Validate the reproducible SPEC132 P0 archive evaluation receipt."""
import argparse
import hashlib
import json
from pathlib import Path

REPORT_SCHEMA = "wag.spec132.archive-evaluation.v1"
DEFAULT_REPORT = Path(__file__).resolve().parents[1] / "docs/spec132-archive-20261229.json"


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
            or len(report["revision"]) != 40):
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
    if any(summary.get(key) != value for key, value in required.items()):
        raise ValueError("SPEC132 P0 summary does not cover the required golden set")
    if (strict.get("capture_complete") is not True
            or strict.get("thresholds_met") is not True
            or strict.get("queries") != 30
            or strict.get("queries_with_verified") != 30
            or strict.get("nonverified_results") != 0
            or strict.get("diagnostics", {}).get("invalid_results") != 0):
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
