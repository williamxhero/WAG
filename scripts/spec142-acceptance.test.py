import json
from pathlib import Path
import runpy
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("spec142-acceptance.py")
module = runpy.run_path(str(SCRIPT))
validate = module["validate"]

class AcceptanceTest(unittest.TestCase):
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


