"""Exercise the date benchmark with the real, offline SPEC82 evidence bridge."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("spec82-date-benchmark.py")


class DateBenchmarkTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def sample(self, label, html, expected):
        path = self.directory / (label + ".html")
        body = html.encode()
        path.write_bytes(body)
        return {
            "id": label, "url": f"https://publisher.example/{label}", "snapshot": path.name,
            "sha256": hashlib.sha256(body).hexdigest(), "retrieved_at": "2026-10-13T04:00:00Z",
            "now": "2026-10-13T04:00:00Z", "window": "calendar_today", "expected": expected,
        }

    def run_benchmark(self, samples):
        manifest = self.directory / "labels.json"
        manifest.write_text(json.dumps({"samples": samples}), encoding="utf-8")
        return subprocess.run([sys.executable, str(SCRIPT), str(manifest)], capture_output=True, timeout=30)

    def test_separates_date_accuracy_from_strict_status_and_false_verification(self):
        date = {"published_on": "2026-10-13", "published_at": None, "precision": "day"}
        positive = '<meta name="pubdate" content="2026-10-13">'
        valid = self.sample("published", positive, {"status": "verified", "publication": date})
        missing = self.sample("missing", "<article><p>正文</p></article>", {
            "status": "verified", "publication": date,
        })
        false_verified = self.sample("false-verified", positive, {"status": "unknown", "publication": None})
        conflict = self.sample("conflict", positive + '<meta name="pubdate" content="2026-10-14">',
                               {"status": "unknown", "publication": None})
        result = self.run_benchmark([valid, missing, false_verified, conflict])
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["page_count"], 4)
        self.assertEqual(report["date_denominator"], 2)
        self.assertEqual(report["date_accuracy"], 0.5)
        self.assertEqual(report["status_correct"], 2)
        self.assertEqual(report["false_verified"], 1)
        self.assertEqual(report["outcomes"][-1]["reason"], "conflicting_evidence")

    def test_refuses_changed_snapshot_instead_of_dropping_it_from_denominator(self):
        sample = self.sample("changed", "<article></article>", {"status": "unknown", "publication": None})
        (self.directory / sample["snapshot"]).write_text("<article>changed</article>", encoding="utf-8")
        result = self.run_benchmark([sample])
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b"")


if __name__ == "__main__":
    unittest.main()
