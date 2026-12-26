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


def protection_summary():
    return {"version": 2, "enabled": True, "contract": "wag.outbound.v2", "artifact_digest": "a" * 64,
            "registry_digest": "b" * 64, "config_digest": "c" * 64, "status": "complete", "retryable": True,
            "engines": []}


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
            self.assertEqual(saved["diagnostics"]["complete_rate"], 1)
            self.assertEqual(saved["outcomes"][0]["diagnostics"], {"results": 1, "invalid_by_rank": {}})
            scorer = replay["BENCH"]["DATES"]["score_strict_queries"]
            plan, records = output / "plan.json", output / "captures.json"
            self.assertEqual(saved, scorer(plan, records, replay["BENCH"]["GOLDEN"]))
            benchmark = replay["BENCH"]
            gateway = benchmark["make_plan"](benchmark["labels"]())
            attempts = [dict(q, elapsed_ms=600, failure="timeout") for q in gateway["queries"]
                        if "reference_clock" not in q]
            live = folder / "live.json"
            live.write_bytes(replay["encode"]({"mode": "live", "attempts": attempts,
                                               "plan_sha256": replay["digest"](replay["encode"](gateway))}))
            combine = [sys.executable, "-B", SCRIPT.with_name("spec82-gateway-benchmark.py"),
                       "--captures", live, "--local-replay", output]
            combined = json.loads(subprocess.check_output(combine, timeout=30))
            self.assertEqual(combined["coverage"], {"planned": 150, "live_queries": 120, "historical_queries": 30,
                                                    "both_slices_captured": True})
            self.assertFalse(combined["capture_complete"])
            self.assertEqual(combined["nonhistorical"]["success_rate"], 0)
            checks = combined["calibration"]["checks"]
            self.assertEqual(checks["gateway_success"]["denominator"], 120)
            self.assertFalse(checks["gateway_success"]["within_proposal"])
            self.assertIsNone(checks["strict_p95_ms"]["within_proposal"])
            self.assertEqual(checks["strict_verified_queries"]["scope"], "local_index_replay")
            self.assertEqual(checks["recall_at_10"]["scope"], "live_with_local_replay")
            self.assertEqual(checks["recall_at_10"]["denominator"], 150)
            self.assertEqual(combined["overall"]["p95_ms"], 600)
            historical = combined["historical_replay"]
            self.assertGreater(historical.pop("local_p95_ms"), 0)
            self.assertEqual(historical, saved)
            self.assertNotIn("private article", str(combined))
            self.assertEqual(combined["combined_quality"]["mean_recall_at_10"], 0)
            self.assertNotIn("p95_ms", combined["combined_quality"])
            self.assertNotIn("success_rate", combined["combined_quality"])
            # One successful live query plus the historical hit. The latter is
            # verified but unrelated to the golden URL, and must earn no recall.
            item = attempts[0]
            del item["failure"]
            target = benchmark["labels"]()[0]["expected"][0]["url"]
            item["response"] = {"structuredContent": {"query": item["arguments"]["query"],
                                                      "results": [{"url": target}],
                                                      "outbound_protection": protection_summary()}}
            original_live = live.read_bytes()
            live.write_bytes(replay["encode"]({**json.loads(original_live), "attempts": attempts}))
            template = json.loads(subprocess.check_output([*combine, "--review-template"], timeout=30))
            self.assertEqual(template["mode"], "live_with_local_replay")
            historical_item = next(r for r in template["items"] if r["id"] == first["id"])
            self.assertEqual(historical_item["reference_clock"], first["reference_clock"])
            self.assertEqual(historical_item["news_window"], first["arguments"]["news_window"])
            self.assertIn(item["id"], {r["id"] for r in template["items"]})
            for answer in template["items"]:
                answer["first_relevant"] = answer["id"] in (first["id"], item["id"])
                for result_row in answer["results"]:
                    result_row.update(original_publisher="fixture", cluster="one")
            review = folder / "review.json"
            review.write_bytes(replay["encode"](template))
            reviewed = json.loads(subprocess.check_output([*combine, "--review", review], timeout=30))
            quality = reviewed["combined_quality"]
            calibrated = reviewed["calibration"]["checks"]
            self.assertEqual(calibrated["gateway_success"]["scope"], "live_nonhistorical")
            self.assertEqual(calibrated["first_relevant_rate"]["observed"], 2 / 150)
            self.assertFalse(calibrated["two_publisher_rate"]["within_proposal"])
            self.assertEqual(calibrated["max_cluster_at_10"]["observed"], quality["review"]["max_cluster_at_10"])
            self.assertNotIn("fixture", str(calibrated))
            self.assertEqual(quality["planned"], 150)
            self.assertEqual(quality["mean_recall_at_10"], 1 / len(benchmark["labels"]()[0]["expected"]) / 150)
            self.assertEqual(quality["review"]["first_relevant_rate"], 2 / 150)
            self.assertEqual(quality["review"]["two_publisher_rate"], 0)
            self.assertNotIn("review", reviewed)
            self.assertNotIn(target, str(reviewed))
            item["response"]["structuredContent"]["degraded"] = True
            degraded = replay["encode"]({**json.loads(original_live), "attempts": attempts})
            updated = benchmark["score"](degraded, local_replay=output, template=True)
            self.assertEqual([r["id"] for r in updated["items"]], [r["id"] for r in template["items"]])
            updated["items"] = template["items"]
            rescored = benchmark["score"](degraded, local_replay=output, review=replay["encode"](updated))
            self.assertEqual(rescored["combined_quality"]["review"]["excluded_from_rates"], 1)
            self.assertEqual(rescored["calibration"]["checks"]["first_relevant_rate"]["observed"], 1 / 150)
            del item["response"]["structuredContent"]["degraded"]
            previous = records.read_bytes()
            records.write_bytes(previous + b" ")
            self.assertNotEqual(subprocess.run([*combine, "--review", review], capture_output=True).returncode, 0)
            matched = json.loads(previous)
            hit = matched["attempts"][0]["response"]["structuredContent"]["results"][0]
            label = next(r for r in benchmark["labels"]() if r["id"] == first["id"])
            expected_url = label["expected"][0]["url"]
            hit["source"]["url"] = hit["url"] = expected_url
            hit["spec82_evidence"]["evidence_url"] = hit["news_evidence"]["evidence_url"] = expected_url
            records.write_bytes(replay["encode"](matched))
            matched_score = benchmark["score"](live.read_bytes(), local_replay=output)
            self.assertEqual(matched_score["combined_quality"]["first_expected_rate"], 2 / 150)
            self.assertEqual(matched_score["overall"]["first_expected_rate"], 1 / 150)
            self.assertEqual(matched_score["historical_replay"]["queries_with_verified_expected"], 1)
            records.write_bytes(previous)
            live.write_bytes(original_live)
            self.assertNotEqual(subprocess.run([*combine, "--review", review], capture_output=True).returncode, 0)
            with self.assertRaises(ValueError):
                benchmark["attach_local_replay"]({"mode": "synthetic"}, output)
            with self.assertRaises(ValueError):
                scorer(plan, records)
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            self.assertEqual(json.loads((output / "score.json").read_bytes()), saved)
            raw = records.read_bytes()
            bad = json.loads(raw)
            bad["attempts"][0]["elapsed_ms"] = True
            records.write_bytes(replay["encode"](bad))
            self.assertNotEqual(subprocess.run(combine, capture_output=True).returncode, 0)
            golden = replay["BENCH"]["GOLDEN"]
            for key, value in (("expansion_sha256", "invalid"), ("convert_chinese", "false")):
                records.write_bytes(replay["encode"]({**json.loads(raw), key: value}))
                with self.assertRaises(ValueError):
                    scorer(plan, records, golden)
            for field in ("provider", "time", "reads", "protection"):
                data = json.loads(raw)
                payload = data["attempts"][0]["response"]["structuredContent"]
                if field == "provider":
                    payload["results"][0]["provider"] = "external"
                elif field == "time":
                    payload["news_verification"]["evaluated_at"] = "2025-01-01T00:00:00Z"
                elif field == "protection":
                    payload["outbound_protection"] = {"status": "partial"}
                else:
                    payload["news_verification"]["read_attempts"] = 1
                records.write_bytes(replay["encode"](data))
                with self.assertRaises(ValueError):
                    scorer(plan, records, golden)
            data = json.loads(raw)
            data["attempts"].pop()
            records.write_bytes(replay["encode"](data))
            incomplete = scorer(plan, records, golden)
            combined = json.loads(subprocess.check_output(combine, timeout=30))
            self.assertFalse(combined["coverage"]["both_slices_captured"])
            self.assertEqual(combined["coverage"]["historical_queries"], 29)
            self.assertEqual(combined["combined_quality"]["planned"], 150)
            self.assertEqual(sum(r["status"] == "not_run" for r in combined["combined_quality"]["outcomes"]), 1)
            self.assertFalse(combined["historical_replay"]["thresholds_met"])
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
