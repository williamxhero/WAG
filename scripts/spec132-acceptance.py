"""Validate the reproducible SPEC132 P0 archive evaluation receipt."""
import argparse
from collections import Counter
import hashlib
import json
import math
import re
from pathlib import Path

REPORT_SCHEMA = "wag.spec132.archive-evaluation.v1"
DEFAULT_REPORT = Path(__file__).resolve().parents[1] / "docs/spec132-archive-20261229.json"
GOLDEN = DEFAULT_REPORT.parents[1] / "eval/spec82-golden-v2.json"


def _counts(actual, expected):
    return (isinstance(actual, dict) and actual == expected
            and all(type(value) is int for value in actual.values()))


def _check_baseline(report, summary, queries):
    categories = ("general", "news", "strict_day", "long_tail", "platform")
    rows = report.get("by_category")
    if not isinstance(rows, dict) or set(rows) != set(categories):
        raise ValueError("missing P0 category")
    if (len(queries) != 150 or len({q["id"] for q in queries}) != 150
            or not _counts(summary.get("categories"), dict(Counter(q["category"] for q in queries)))
            or summary["categories"] != {category: 30 for category in categories}
            or not _counts(summary.get("languages"), dict(Counter(q["language"] for q in queries)))
            or not _counts(summary.get("query_statuses"), {"completed": len(queries)})
            or any(len(q["expected"]) != 1 for q in queries)):
        raise ValueError("P0 population differs from golden v2")
    for row in rows.values():
        if (not isinstance(row, dict)
                or any(type(row.get(k)) is not int for k in
                       ("queries", "first", "top10", "retained", "two_publishers", "empty"))
                or row["queries"] != 30 or not 0 <= row["empty"] <= 30
                or not 0 <= row["first"] <= row["top10"] <= row["retained"] <= 30
                or max(row["top10"], row["two_publishers"]) > 30 - row["empty"]
                or row["two_publishers"] < 0):
            raise ValueError("invalid P0 category counts")
    retained = sum(r["retained"] for r in rows.values())
    hits = sum(r["top10"] for r in rows.values())
    conditional = summary.get("mean_recall_at_10_when_retained")
    if (not retained or any(type(summary.get(k)) is not int or summary[k] != retained
                            for k in ("queries_with_retained_expected", "expected_retained_urls"))
            or type(conditional) not in (int, float) or not math.isclose(conditional, hits / retained)):
        raise ValueError("inconsistent P0 retained targets")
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
    target = math.ceil(len(queries) * .60)
    return {"absent_from_index": len(queries) - retained, "retained_outside_top10": retained - hits,
            "two_publisher_target": target, "two_publisher_shortfall": max(0, target - publishers)}


def _check_date_subset(report, total):
    subset = report.get("golden_page_subset")
    coverage = subset.get("coverage") if isinstance(subset, dict) else None
    if not isinstance(coverage, dict):
        raise ValueError("missing date subset")
    for source, fields, expected in (
            (subset, ("page_count", "date_denominator", "dates_correct", "status_correct"), total),
            (subset, ("dates_missing", "dates_mismatched", "dates_rejected", "unscored_publications",
                      "verified_without_reference_date", "false_verified"), 0),
            (coverage, ("unique_snapshots", "unique_dated_snapshots"), total),
            (coverage, ("pages_short_of_200",), 200 - total)):
        if any(type(source.get(key)) is not int or source[key] != expected for key in fields):
            raise ValueError("inconsistent historical date subset")
    if (coverage.get("duplicate_snapshots") != [] or type(subset.get("date_accuracy")) not in (int, float)
            or subset["date_accuracy"] != 1 or subset.get("date_accuracy_at_least_95_percent") is not True):
        raise ValueError("inconsistent historical date accuracy")
    return {"verified_dates": total, "pages_short_of_200": coverage["pages_short_of_200"]}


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
    plan, labels = _load(GOLDEN)
    gaps = _check_baseline(report, summary, labels["queries"])
    golden = hashlib.sha256(plan).hexdigest()
    if local.get("plan_sha256") != golden or strict.get("golden_sha256") != golden:
        raise ValueError("wrong golden set")
    for key, other in (("index_snapshot_sha256", "index_sha256"), ("publishers_sha256", "publishers_sha256")):
        digest = local.get(key)
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest) or strict.get(other) != digest:
            raise ValueError("inconsistent replay inputs")
    diagnostics = strict.get("diagnostics")
    if (strict.get("mode") != "local_index_replay" or strict.get("capture_complete") is not True
            or strict.get("convert_chinese") is not False or local.get("convert_chinese") is not False
            or strict.get("expansion_sha256", "") is not None or local.get("expansion_config_sha256", "") is not None
            or type(strict.get("queries_with_verified_expected")) is not int
            or strict["queries_with_verified_expected"] != 30
            or any(type(strict.get(k)) not in (int, float) or strict[k] != 1
                   for k in ("verified_expected_query_rate", "verified_query_rate"))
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
    day = report["by_category"]["strict_day"]
    verified = day["two_publishers"]
    if (day["top10"] != strict["queries_with_verified_expected"]
            or not _counts(report.get("query_verdicts"), {"verified": verified, "partial": 30 - verified})):
        raise ValueError("inconsistent strict query verdicts")
    return {
        "schema": REPORT_SCHEMA,
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "scope": "historical_offline_only",
        "golden_queries": summary["queries"],
        "completed_queries": summary["completed"],
        "historical_gaps": gaps,
        "historical_date_subset": _check_date_subset(report, strict["queries"]),
        "live_acceptance": None,
        "human_first_relevant_rate": None,
        "strict_day": {
            "query_verdicts": report["query_verdicts"],
            "threshold_scope": "verified_result_presence_and_purity",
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


def audit_outcomes(queries, outcomes, categories):
    """Rebuild category totals from frozen labels without exposing private URLs."""
    if not isinstance(outcomes, list) or len(outcomes) != len(queries):
        raise ValueError("incomplete private capture")
    totals = {name: dict.fromkeys(("queries", "retained", "top10", "first", "two_publishers", "empty"), 0)
              for name in categories}
    for label, row in zip(queries, outcomes):
        if (not isinstance(row, dict) or row.get("status") != "completed"
                or any(row.get(k) != label[k] for k in ("id", "category", "language"))):
            raise ValueError("capture does not match plan")
        urls = row.get("returned_top10")
        count = row.get("returned_count")
        publishers = row.get("top10_distinct_representative_publishers")
        retained = row.get("expected_retained_count")
        if (type(count) is not int or count < 0 or not isinstance(urls, list)
                or len(urls) != min(10, count) or not all(isinstance(url, str) and url for url in urls)
                or type(publishers) is not int or not 0 <= publishers <= len(urls)
                or type(retained) is not int or retained not in (0, 1)):
            raise ValueError("invalid private result")
        expected = label["expected"][0]["url"]
        hit = expected in urls
        first = urls[:1] == [expected]
        if (hit > retained or row.get("first_relevant") is not first
                or type(row.get("recall_at_10")) not in (int, float) or row["recall_at_10"] != int(hit)):
            raise ValueError("inconsistent URL score")
        group = totals[label["category"]]
        group["queries"] += 1
        group["retained"] += retained
        group["top10"] += hit
        group["first"] += first
        group["two_publishers"] += publishers >= 2
        group["empty"] += count == 0
    if totals != categories:
        raise ValueError("private outcomes disagree with category totals")
    return len(outcomes)


def audit_archive(report, directory):
    raw, capture = _load(directory / "local150.json")
    if (not isinstance(capture, dict) or hashlib.sha256(raw).hexdigest() != report.get("local150_sha256")
            or hashlib.sha256((directory / "data/index.sqlite").read_bytes()).hexdigest() != report.get("source_index_sha256")
            or hashlib.sha256((directory / "data/publishers.json").read_bytes()).hexdigest() != report["local150"]["publishers_sha256"]):
        raise ValueError("private archive digest mismatch")
    outcomes = capture.pop("outcomes", None)
    if capture != report["local150"]:
        raise ValueError("private summary mismatch")
    return audit_outcomes(_load(GOLDEN)[1]["queries"], outcomes, report["by_category"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, nargs="?", default=DEFAULT_REPORT)
    parser.add_argument("--private-archive", type=Path, help="Verify local150.json and the original data directory")
    args = parser.parse_args(argv)
    try:
        raw, report = _load(args.report)
        result = validate(raw, report)
        if args.private_archive:
            result["private_outcomes_verified"] = audit_archive(report, args.private_archive)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        parser.exit(1, "Cannot validate SPEC132 P0 acceptance receipt.\n")


if __name__ == "__main__":
    main()
