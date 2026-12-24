"""Exercise the offline local route with a synthetic index and the pinned historical queries."""
from contextlib import closing
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

from spec82_index import OfflineIndex


SCRIPT = Path(__file__).with_name("spec82-strict-replay.py")
replay = runpy.run_path(str(SCRIPT))


class StrictReplayTests(unittest.TestCase):
    def test_readonly_replay_and_independent_rescore(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            output = folder / "private"
            registry = folder / "publishers.json"
            registry.write_text(json.dumps({"source": {"publisher": "fixture", "tier": "T1"}}))
            db = folder / "index.sqlite"
            command = [sys.executable, "-B", SCRIPT, "--index", folder, "--output", output]
            first = replay["strict_plan"]()["queries"][0]
            with closing(OfflineIndex(db, "pretokenized")) as index:
                self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
                self.assertFalse(output.exists())
                index.ingest([{"source_id": "source", "source_tier": "T1", "document_id": "one",
                               "title": "FixtureAliasUnique", "body": "private article",
                               "canonical_url": "https://fixture.example/news",
                               "page_url": "https://fixture.example/news?utm_source=archive",
                               "html": '<meta name="pubdate" content="2026-11-16">',
                               "retrieved_at": "2026-11-17T00:00:00Z"}], "2026-11-17T00:00:00Z")
            before = db.read_bytes()
            vocabulary = replay["encode"]({"aliases": [[first["arguments"]["query"], "FixtureAliasUnique"]]})
            (folder / "expansion.json").write_bytes(vocabulary)
            command.append("--expansion-sha256")
            self.assertNotEqual(subprocess.run(command + ["0" * 64], capture_output=True).returncode, 0)
            self.assertFalse(output.exists())
            command.append(replay["digest"](vocabulary))
            result = subprocess.run(command, capture_output=True, timeout=360)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn(b"private article", result.stdout)
            self.assertEqual(db.read_bytes(), before)
            report = json.loads(result.stdout)
            self.assertEqual(report["mode"], "local_index_replay")
            self.assertEqual(report["expansion_sha256"], replay["digest"](vocabulary))
            self.assertFalse(report["convert_chinese"])
            self.assertTrue(report["capture_complete"])
            self.assertFalse(report["thresholds_met"])
            self.assertEqual(report["queries"], 30)
            self.assertGreaterEqual(report["queries_with_verified"], 1)
            self.assertEqual(report["queries_with_verified_expected"], 0)
            self.assertEqual(report["nonverified_results"], 0)
            saved = json.loads((output / "score.json").read_bytes())
            self.assertEqual(saved["outcomes"][0]["verified"], 1)
            scorer = replay["BENCH"]["DATES"]["score_strict_queries"]
            plan, records = output / "plan.json", output / "captures.json"
            self.assertEqual(saved, scorer(plan, records, replay["BENCH"]["GOLDEN"]))
            with self.assertRaises(ValueError):
                scorer(plan, records)
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            self.assertEqual(json.loads((output / "score.json").read_bytes()), saved)
            raw = records.read_bytes()
            golden = replay["BENCH"]["GOLDEN"]
            for key, value in (("expansion_sha256", "invalid"), ("convert_chinese", "false")):
                records.write_bytes(replay["encode"]({**json.loads(raw), key: value}))
                with self.assertRaises(ValueError):
                    scorer(plan, records, golden)
            for field in ("provider", "time", "reads"):
                data = json.loads(raw)
                payload = data["attempts"][0]["response"]["structuredContent"]
                if field == "provider":
                    payload["results"][0]["provider"] = "external"
                elif field == "time":
                    payload["news_verification"]["evaluated_at"] = "2025-01-01T00:00:00Z"
                else:
                    payload["news_verification"]["read_attempts"] = 1
                records.write_bytes(replay["encode"](data))
                with self.assertRaises(ValueError):
                    scorer(plan, records, golden)
            data = json.loads(raw)
            data["attempts"].pop()
            records.write_bytes(replay["encode"](data))
            incomplete = scorer(plan, records, golden)
            self.assertFalse(incomplete["capture_complete"])
            self.assertFalse(incomplete["thresholds_met"])
            self.assertEqual(incomplete["queries"], 30)
            changed = json.loads(plan.read_bytes())
            changed["queries"][0]["reference_clock"] = "2025-01-01T00:00:00Z"
            plan.write_bytes(replay["encode"](changed))
            data["plan_sha256"] = replay["digest"](plan.read_bytes())
            records.write_bytes(replay["encode"](data))
            with self.assertRaises(ValueError):
                scorer(plan, records, golden)


if __name__ == "__main__":
    unittest.main()
