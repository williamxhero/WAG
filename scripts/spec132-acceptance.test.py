import json
from pathlib import Path
import runpy
import unittest

SCRIPT = Path(__file__).with_name("spec132-acceptance.py")
validate = runpy.run_path(str(SCRIPT))["validate"]
REPORT = Path(__file__).resolve().parents[1] / "docs/spec132-archive-20261229.json"


class AcceptanceTest(unittest.TestCase):
    def test_rejects_inconsistent_baseline(self):
        for path, value in (
            ("local150.summary.mean_recall_at_10", None),
            ("local150.summary.first_relevant_rate", 0.9),
            ("local150.summary.queries_with_two_top10_representative_publishers", 73),
            ("local150.summary.strict_nonverified_results", False),
            ("local150.summary.languages.zh", 104),
            ("local150.summary.categories.news", 29),
            ("local150.summary.query_statuses.completed", 150.0),
            ("local150.summary.queries_with_retained_expected", 139),
            ("local150.summary.expected_retained_urls", 137),
            ("local150.summary.mean_recall_at_10_when_retained", 1),
            ("query_verdicts.verified", 30),
            ("query_verdicts.partial", 0),
            ("strict.mode", "live"),
            ("strict.convert_chinese", True),
            ("local150.expansion_config_sha256", "a" * 64),
            ("strict.queries_with_verified_expected", 29),
            ("strict.verified_query_rate", True),
            ("strict.verified_expected_query_rate", 0.9),
            ("golden_page_subset.coverage.pages_short_of_200", 0),
            ("golden_page_subset.coverage.unique_snapshots", 29),
            ("golden_page_subset.coverage.duplicate_snapshots", ["duplicate"]),
            ("golden_page_subset.dates_correct", 29),
            ("golden_page_subset.false_verified", False),
            ("golden_page_subset.date_accuracy", True),
            ("local_p95_ms", float("nan")),
            ("by_category.platform.empty", 20),
            ("strict.diagnostics", None),
            ("strict.diagnostics.results", 29),
            ("strict.diagnostics.complete_rate", True),
            ("local150.plan_sha256", "a" * 64),
            ("strict.index_sha256", "b" * 64),
            ("strict.publishers_sha256", "c" * 64),
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                report = json.loads(REPORT.read_bytes())
                parent = report
                *keys, field = path.split(".")
                for key in keys:
                    parent = parent[key]
                parent[field] = value
                validate(json.dumps(report).encode(), report)

    def test_archive_meets_p0_receipt_contract(self):
        raw = REPORT.read_bytes()
        result = validate(raw, json.loads(raw))
        self.assertTrue(result["accepted"])
        self.assertEqual(result["golden_queries"], 150)
        self.assertEqual(result["strict_day"]["verified_queries"], 30)
        self.assertEqual(result["strict_day"]["query_verdicts"], {"verified": 3, "partial": 27})
        self.assertEqual(result["historical_gaps"], {
            "absent_from_index": 12, "retained_outside_top10": 8,
            "two_publisher_target": 90, "two_publisher_shortfall": 18})
        self.assertEqual(result["historical_date_subset"], {"verified_dates": 30, "pages_short_of_200": 170})
        self.assertIsNone(result["live_acceptance"])
        self.assertIsNone(result["human_first_relevant_rate"])

    def test_verdicts_must_match_strict_slice_even_when_total_is_unchanged(self):
        report = json.loads(REPORT.read_bytes())
        report["query_verdicts"] = {"verified": 4, "partial": 26}
        with self.assertRaises(ValueError):
            validate(json.dumps(report).encode(), report)

    def test_rejects_incomplete_archive(self):
        raw = REPORT.read_bytes()
        report = json.loads(raw)
        report["local150"]["summary"]["completed"] = 149
        with self.assertRaises(ValueError):
            validate(raw, report)

    def test_rejects_strict_nonverified_results(self):
        raw = REPORT.read_bytes()
        report = json.loads(raw)
        report["strict"]["nonverified_results"] = 1
        with self.assertRaises(ValueError):
            validate(raw, report)


if __name__ == "__main__":
    unittest.main()
