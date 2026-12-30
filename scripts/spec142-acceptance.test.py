import json
from pathlib import Path
import runpy
import unittest

SCRIPT = Path(__file__).with_name("spec142-acceptance.py")
module = runpy.run_path(str(SCRIPT))
validate = module["validate"]

class AcceptanceTest(unittest.TestCase):
    def test_rejects_inconsistent_mode_evidence(self):
        for field, value in (
            ("queries_with_verified", 31),
            ("diagnostics.results", 23),
            ("diagnostics.complete_rate", True),
            ("diagnostics.issues", {"invalid": 1}),
            ("unexpected_requests", 1),
            ("matched_result_multisets", 29),
            ("supply_sha256", "a" * 64),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                report = json.loads(module["DEFAULT_REPORT"].read_bytes())
                row = report["strict_day"]["cold"]
                if field.startswith("diagnostics."):
                    row = row["diagnostics"]
                row[field.split(".")[-1]] = value
                validate(json.dumps(report).encode(), report)

    def test_current_replay_meets_strict_day_gate(self):
        report = Path(__file__).resolve().parents[1] / "docs/spec142-corpus-replay-20261229.json"
        raw = report.read_bytes()
        result = validate(raw, json.loads(raw))
        self.assertTrue(result["accepted"])
        self.assertEqual(result["modes"]["cold"]["queries_with_verified"], 24)
        self.assertEqual(result["modes"]["shared"]["queries_with_verified"], 25)
        self.assertEqual(result["modes"]["cold"]["nonverified_results"], 0)

    def test_rejects_incomplete_diagnostics(self):
        report = Path(__file__).resolve().parents[1] / "docs/spec142-corpus-replay-20261229.json"
        raw = report.read_bytes()
        value = json.loads(raw)
        value["strict_day"]["cold"]["diagnostics"]["invalid_results"] = 1
        with self.assertRaises(ValueError):
            validate(raw, value)
    def test_rejects_nonverified_result(self):
        report = Path(__file__).resolve().parents[1] / "docs/spec142-corpus-replay-20261229.json"
        raw = report.read_bytes()
        value = json.loads(raw)
        value["strict_day"]["cold"]["nonverified_results"] = 1
        with self.assertRaises(ValueError):
            validate(raw, value)

    def test_rejects_below_threshold(self):
        report = Path(__file__).resolve().parents[1] / "docs/spec142-corpus-replay-20261229.json"
        raw = report.read_bytes()
        value = json.loads(raw)
        value["strict_day"]["shared"]["queries_with_verified"] = 23
        with self.assertRaises(ValueError):
            validate(raw, value)

if __name__ == "__main__":
    unittest.main()


