"""Validate the reproducible SPEC142 strict-day replay acceptance receipt."""
import argparse
import hashlib
import json
from pathlib import Path

REPORT_SCHEMA = "wag.spec142.corpus-replay.v1"
ACCEPTANCE_SCHEMA = "wag.spec142.strict-day-acceptance.v1"
DEFAULT_REPORT = Path(__file__).resolve().parents[1] / "docs/spec142-corpus-replay-20261229.json"
MIN_QUERIES = 30
MIN_VERIFIED = 24


def load_unique(path):
    def unique(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("duplicate JSON key")
        return value
    raw = path.read_bytes()
    return raw, json.loads(raw, object_pairs_hook=unique)


def validate(report_raw, report):
    if (not isinstance(report, dict) or report.get("scope") != "historical_offline_only"
            or not isinstance(report.get("revision"), str) or len(report["revision"]) != 40):
        raise ValueError("unexpected replay report schema")
    strict = report.get("strict_day")
    if not isinstance(strict, dict):
        raise ValueError("missing strict-day report")
    modes = {}
    for mode in ("cold", "shared"):
        row = strict.get(mode)
        if not isinstance(row, dict):
            raise ValueError(f"missing strict-day mode: {mode}")
        queries = row.get("queries")
        verified = row.get("queries_with_verified")
        nonverified = row.get("nonverified_results")
        diagnostics = row.get("diagnostics")
        if (type(queries) is not int or queries < MIN_QUERIES
                or type(verified) is not int or verified < 0
                or type(nonverified) is not int or nonverified < 0
                or row.get("capture_complete") is not True
                or not isinstance(diagnostics, dict)
                or type(diagnostics.get("results")) is not int or diagnostics["results"] < 0
                or type(diagnostics.get("invalid_results")) is not int
                or diagnostics["invalid_results"] != 0
                or diagnostics.get("complete_rate") != 1.0):
            raise ValueError(f"invalid strict-day metrics: {mode}")
        if verified * MIN_QUERIES < MIN_VERIFIED * queries:
            raise ValueError(f"strict-day verified threshold failed: {mode}")
        if nonverified != 0:
            raise ValueError(f"strict-day nonverified results present: {mode}")
        modes[mode] = {
            "queries": queries,
            "queries_with_verified": verified,
            "verified_rate": verified / queries,
            "nonverified_results": nonverified,
            "capture_complete": True,
        }
    return {
        "schema": ACCEPTANCE_SCHEMA,
        "source_sha256": hashlib.sha256(report_raw).hexdigest(),
        "source_schema": REPORT_SCHEMA,
        "scope": "offline_replay",
        "thresholds": {
            "minimum_queries": MIN_QUERIES,
            "minimum_verified_rate": MIN_VERIFIED / MIN_QUERIES,
            "maximum_nonverified_results": 0,
        },
        "modes": modes,
        "accepted": True,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, nargs="?", default=DEFAULT_REPORT)
    args = parser.parse_args(argv)
    try:
        raw, report = load_unique(args.report)
        print(json.dumps(validate(raw, report), ensure_ascii=False, indent=2))
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        parser.exit(1, "Cannot validate SPEC142 strict-day acceptance receipt.\n")


if __name__ == "__main__":
    main()



