import json
from pathlib import Path
import runpy
import unittest

SCRIPT = Path(__file__).with_name("spec132-acceptance.py")
validate = runpy.run_path(str(SCRIPT))["validate"]
REPORT = Path(__file__).resolve().parents[1] / "docs/spec132-archive-20261229.json"


class AcceptanceTest(unittest.TestCase):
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
