import hashlib
import json
import tempfile
from pathlib import Path
import runpy
import unittest

SCRIPT = Path(__file__).with_name("spec132-acceptance.py")
module = runpy.run_path(str(SCRIPT))
validate = module["validate"]
REPORT = Path(__file__).resolve().parents[1] / "docs/spec132-archive-20261229.json"


class AcceptanceTest(unittest.TestCase):
    def test_private_outcomes_rebuild_totals_from_urls(self):
        label = dict(id="test", category="news", language="en", expected=[{"url": "https://expected.test"}])
        row = dict(id="test", category="news", language="en", status="completed",
                   returned_count=2, returned_top10=["https://other.test", "https://expected.test"],
                   top10_distinct_representative_publishers=2, expected_retained_count=1,
                   first_relevant=False, recall_at_10=1.0)
        groups = dict(news=dict(queries=1, retained=1, top10=1, first=0, two_publishers=1, empty=0))
        audit = module["audit_outcomes"]
        self.assertEqual(audit([label], [row], groups), 1)
        for change in (dict(id="other"), dict(returned_count=3), dict(recall_at_10=True),
                       dict(returned_top10=row["returned_top10"][::-1]), dict(expected_retained_count=0),
                       dict(top10_distinct_representative_publishers=1)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                audit([label], [dict(row, **change)], groups)
        with self.assertRaises(ValueError):
            audit([label], [], groups)

    def test_private_archive_binds_each_input(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "data").mkdir()
            files = {"data/index.sqlite": b"index", "data/publishers.json": b"{}"}
            summary = {"publishers_sha256": hashlib.sha256(files["data/publishers.json"]).hexdigest()}
            files["local150.json"] = json.dumps(dict(summary, outcomes=[])).encode()
            report = dict(local150=summary, by_category={},
                          local150_sha256=hashlib.sha256(files["local150.json"]).hexdigest(),
                          source_index_sha256=hashlib.sha256(files["data/index.sqlite"]).hexdigest())
            for path, data in files.items():
                (root / path).write_bytes(data)
            for path, data in files.items():
                (root / path).write_bytes(data + b" ")
                with self.subTest(path=path), self.assertRaisesRegex(ValueError, "digest mismatch"):
                    module["audit_archive"](report, root)
                (root / path).write_bytes(data)
            with self.assertRaisesRegex(ValueError, "incomplete private capture"):
                module["audit_archive"](report, root)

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
