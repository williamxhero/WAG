"""Exercise the date benchmark with the real, offline SPEC82 evidence bridge."""

import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("spec82-date-benchmark.py")


def publisher_result(**publication):
    url = "https://publisher.example/report"
    dates = {"published_on": "2026-10-13", "published_at": None, "precision": "day", **publication}
    proof = {"status": "verified", "source": 'html.meta[name="pubdate"]', "evidence_url": url,
             "conflict_count": 0, **dates}
    return {"url": url, "state": "verified", "policy": "spec82_page_only", "time_range_status": "within", "date_level": "E1",
            **dates, "spec82_evidence": {**proof, "evidence_level": "E1"},
            "news_evidence": {**proof, "verified_eligible": True, "source_kind": "page_publisher"}}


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
        valid = self.sample("published", positive, {"status": "verified", "publication": date, "reason": None})
        missing = self.sample("missing", "<article><p>正文</p></article>", {
            "status": "verified", "publication": date,
        })
        false_verified = self.sample("false-verified", positive, {"status": "unknown", "publication": None})
        conflict = self.sample("conflict", positive + '<meta name="pubdate" content="2026-10-14">',
                               {"status": "unknown", "publication": None, "reason": "conflicting_evidence"})
        missed_conflict = self.sample("missed-conflict", "<article></article>", {
            "status": "unknown", "publication": None, "reason": "conflicting_evidence",
        })
        result = self.run_benchmark([valid, missing, false_verified, missed_conflict, conflict])
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["page_count"], 5)
        self.assertEqual(report["date_denominator"], 2)
        self.assertEqual(report["date_accuracy"], 0.5)
        self.assertEqual(report["status_correct"], 3)
        self.assertEqual(report["reason_denominator"], 3)
        self.assertEqual(report["reasons_correct"], 2)
        self.assertEqual(report["false_verified"], 1)
        self.assertEqual(report["outcomes"][-1]["reason"], "conflicting_evidence")
        self.assertFalse(report["outcomes"][-2]["reason_match"])

    def test_refuses_changed_snapshot_instead_of_dropping_it_from_denominator(self):
        sample = self.sample("changed", "<article></article>", {"status": "unknown", "publication": None})
        (self.directory / sample["snapshot"]).write_text("<article>changed</article>", encoding="utf-8")
        result = self.run_benchmark([sample])
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b"")

    def test_strict_query_scoring_keeps_denominator_and_detects_unverified_results(self):
        plan = self.directory / "strict-plan.json"
        captures = self.directory / "strict-captures.json"
        queries = [{"id": str(index), "arguments": {
            "query": f"publisher query {index}", "time_range": "day", "time_window_strict": True,
            "news_mode": "verified", "news_window": "calendar_today",
        }} for index in range(5)]
        plan.write_text(json.dumps({"queries": queries}), encoding="utf-8")
        digest = hashlib.sha256(plan.read_bytes()).hexdigest()

        def capture(attempts, plan_sha=digest):
            captures.write_text(json.dumps({"plan_sha256": plan_sha, "attempts": attempts}), encoding="utf-8")
            return subprocess.run([sys.executable, str(SCRIPT), "--strict-plan", str(plan),
                                   "--strict-captures", str(captures)], capture_output=True, timeout=30)

        def score(attempts):
            result = capture(attempts)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)["strict_day"]

        verified = publisher_result()
        successes = [{**row, "response": {"structuredContent": {
            "query": row["arguments"]["query"], "time_range": "day", "time_window_strict": True,
            "time_range_applied": True, "evidence_policy": "spec82_page_only",
            "news_verification": {"window": "calendar_today", "evaluated_at": "2026-10-13T04:00:00.000Z"},
            "results": [verified],
        }}} for row in queries[:4]]
        incomplete = score(successes)
        self.assertEqual(incomplete["verified_query_rate"], 0.8)
        self.assertFalse(incomplete["capture_complete"])
        self.assertFalse(incomplete["thresholds_met"])
        self.assertEqual(incomplete["outcomes"][-1]["status"], "not_run")

        complete = successes + [{**queries[4], "failure": "refused"}]
        report = score(complete)
        self.assertTrue(report["thresholds_met"])
        self.assertEqual(report["outcomes"][-1]["status"], "refused")

        payload = complete[0]["response"]["structuredContent"]
        payload["results"] = [verified, {**verified, "spec82_evidence": {"status": "claimed", "evidence_level": "E4"}}]
        report = score(complete)
        self.assertEqual(report["verified_query_rate"], 0.8)
        self.assertEqual(report["nonverified_results"], 1)
        self.assertFalse(report["thresholds_met"])

        payload["time_range_applied"] = False
        report = score(complete)
        self.assertEqual(report["outcomes"][0]["status"], "invalid_response")
        self.assertEqual(report["queries_with_verified"], 3)
        self.assertEqual(report["nonverified_results"], 2)

        payload["time_range_applied"] = True
        payload["results"] = [verified]
        complete[0]["response"]["isError"] = True
        report = score(complete)
        self.assertEqual(report["outcomes"][0]["status"], "tool_error")
        self.assertEqual(report["queries_with_verified"], 3)
        self.assertEqual(report["nonverified_results"], 1)
        self.assertNotEqual(capture(complete, plan_sha="0" * 64).returncode, 0)
        self.assertNotEqual(capture([*complete, complete[0]]).returncode, 0)

    def test_strict_query_requires_bound_publication_evidence_in_the_requested_window(self):
        score_attempt = runpy.run_path(str(SCRIPT))["score_attempt"]
        arguments = {"query": "published report", "news_window": "rolling_24h"}
        verified = publisher_result(published_at="2026-10-13T02:00:00.000Z", precision="instant")
        payload = {"query": arguments["query"], "time_range": "day", "time_window_strict": True,
                   "time_range_applied": True, "evidence_policy": "spec82_page_only",
                   "news_verification": {"window": "rolling_24h", "evaluated_at": "2026-10-13T04:00:00Z"},
                   "results": [verified]}
        attempt = {"arguments": arguments, "response": {"structuredContent": payload}}
        self.assertEqual(score_attempt(arguments, attempt), ("returned", 1, 0))
        payload["results"] = [
            {**verified, "url": "https://publisher.example/unrelated"},
            {**verified, "news_evidence": {**verified["news_evidence"], "published_on": "2026-10-12"}},
            publisher_result(published_on="2026-10-12", published_at="2026-10-12T03:59:59Z", precision="instant"),
            publisher_result(published_at="2026-10-13T04:00:01Z", precision="instant"),
            publisher_result(published_at="2026-10-13T02:00:00", precision="instant"),
            publisher_result(),
        ]
        self.assertEqual(score_attempt(arguments, attempt), ("returned", 0, 6))


if __name__ == "__main__":
    unittest.main()
