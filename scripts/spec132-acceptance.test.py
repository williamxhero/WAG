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
