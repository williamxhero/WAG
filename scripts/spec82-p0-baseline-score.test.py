"""Verify the offline reporting contract with saved protected result shapes."""

import hashlib
import json
from pathlib import Path
import runpy
import unittest


score = runpy.run_path(str(Path(__file__).with_name("spec82-p0-baseline-score.py")))["score"]


def arm(side, number, status, attempted=True, **details):
    return {"engine": "quark", "case": "news", "sample": number, "arm": side, "status": status,
            "attempted": attempted, "reserved": attempted, **details}


def report(samples, **overrides):
    return {"schema": "wag.route-probe.v1", "mode": "synthetic", "partial": False, "samples": samples,
            "counts": {"planned": len(samples), "reserved": sum(row["reserved"] is True for row in samples),
                       "actual_attempted": sum(row["attempted"] is True for row in samples),
                       "skipped": sum(row["attempted"] is False for row in samples),
                       "unknown": sum(row["attempted"] is None for row in samples)}, **overrides}


class BaselineScoreTests(unittest.TestCase):
    def test_corpus_pair_requires_identical_reviewed_query_ids_and_categories(self):
        rows = [arm(side, 1, "ok", query_id="q026", result_count=1) for side in ("direct", "proxy")]
        digest = "cb5465f450cdaf4d19db5a2ac6727a62fd280229d03eea6a6685e94659de77c2"
        item = report(rows, corpus_sha256=digest)
        self.assertEqual(score(json.dumps(item).encode())["query_id"], "q026")
        for changed in ({"query_id": "q027"}, {"query_id": "q002"}, {"query_id": "q041"}, {"query_id": None}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                score(json.dumps({**item, "samples": [rows[0], {**rows[1], **changed}]}).encode())
        with self.assertRaises(ValueError):
            score(json.dumps({**item, "corpus_sha256": "0" * 64}).encode())

    def test_reports_only_observed_attempts_in_rates_latency_and_pairs(self):
        samples = [arm("direct", 1, "ok", result_count=2, elapsed=0.150),
                   arm("proxy", 1, "empty", result_count=0, elapsed=0.080),
                   arm("direct", 2, "captcha", elapsed=3.071),
                   arm("proxy", 2, "cooldown", attempted=False),
                   arm("direct", 3, "unfinished_attempt", attempted=None),
                   arm("proxy", 3, "timeout", elapsed=0.900)]
        raw = json.dumps(report(samples)).encode()
        result = score(raw)
        self.assertEqual(result["source_sha256"], hashlib.sha256(raw).hexdigest())
        direct = result["arms"]["direct"]
        self.assertEqual((direct["planned"], direct["actual_attempted"], direct["attempt_unknown"]), (3, 2, 1))
        self.assertEqual((direct["nonempty_rate"], direct["captcha_rate"], direct["p95_ms"], direct["nonempty_p95_ms"]),
                         (0.5, 0.5, 3071.0, 150.0))
        self.assertEqual(direct["observed_elapsed_over_3s"], 1)
        self.assertEqual(result["arms"]["proxy"]["parsed"], 1)
        self.assertEqual(result["arms"]["proxy"]["elapsed_samples"], 2)
        self.assertIsNone(result["arms"]["proxy"]["nonempty_p95_ms"])
        self.assertEqual(result["pairs"], {"planned_pairs": 3, "both_attempted": 1, "not_comparable": 2,
                                          "both_nonempty": 0, "only_direct_nonempty": 1,
                                          "only_proxy_nonempty": 0, "neither_nonempty": 0})
        self.assertEqual(result["strata"][0]["case"], "news")
        self.assertTrue(result["partial"])

    def test_preserves_failed_preflight_and_projects_only_provenance_digests(self):
        samples = [arm(side, 1, "internal-secret-marker", attempted=False) for side in ("direct", "proxy")]
        projected = {"revision": "a" * 40, "artifact_digest": "b" * 64, "parser_sha256": "c" * 64}
        raw = json.dumps(report(samples, status="runtime_error", provenance={
            "quark": {**projected, "internal": "private-value"}})).encode()
        result = score(raw)
        self.assertIsNone(result["arms"]["direct"]["p95_ms"])
        self.assertIsNone(result["arms"]["direct"]["captcha_rate"])
        self.assertEqual(result["provenance"], {"quark": projected})
        self.assertNotIn("private-value", json.dumps(result))
        self.assertEqual(result["arms"]["direct"]["outcomes"], {"other": 1})

    def test_counts_connect_http_and_reserved_rows_with_separate_unknown_denominators(self):
        samples = [arm("direct", 1, "ok", result_count=1, reservations=1, connection_attempts=1, http_attempts=1),
                   arm("proxy", 1, "ok", result_count=1, reservations=2, connection_attempts=1, http_attempts=2),
                   arm("direct", 2, "request_refused", attempted=False, reserved=True,
                       reservations=1, connection_attempts=0, http_attempts=0),
                   arm("proxy", 2, "unfinished_attempt", attempted=None, reserved=True,
                       reservations=1, connection_attempts=None, http_attempts=None),
                   arm("direct", 3, "disabled", attempted=False),
                   arm("proxy", 3, "unfinished_attempt", attempted=None)]
        result = score(json.dumps(report(samples)).encode())
        self.assertEqual(result["arms"]["direct"]["wire"], {
            "reservations": {"confirmed": 2, "unknown_arms": 0},
            "connection_attempts": {"confirmed": 1, "unknown_arms": 0},
            "http_attempts": {"confirmed": 1, "unknown_arms": 0},
        })
        self.assertEqual(result["arms"]["proxy"]["wire"], {
            "reservations": {"confirmed": 3, "unknown_arms": 1},
            "connection_attempts": {"confirmed": 1, "unknown_arms": 2},
            "http_attempts": {"confirmed": 2, "unknown_arms": 2},
        })
        self.assertEqual(result["strata"][0]["arms"]["proxy"]["wire"], result["arms"]["proxy"]["wire"])

    def test_rejects_fabricated_counts_duplicate_arms_and_parser_success_without_results(self):
        direct = arm("direct", 1, "ok", result_count=1)
        proxy = arm("proxy", 1, "empty", result_count=0)
        good = report([direct, proxy])
        bad_counts = {**good, "counts": {**good["counts"], "actual_attempted": 1}}
        cases = [bad_counts, report([direct]), report([direct, direct, proxy]), report([direct, proxy], mode="live"),
                 report([{**direct, "result_count": 0}, proxy]), report([{**direct, "elapsed": float("nan")}, proxy]),
                 report([{**direct, "reserved": False}, proxy])]
        for item in cases:
            with self.subTest(item=item), self.assertRaises(ValueError):
                score(json.dumps(item).encode())
        # A report-level failure remains partial even when both observed arms parsed.
        self.assertTrue(score(json.dumps({**good, "status": "runtime_error"}).encode())["partial"])

    def test_refuses_contradictory_or_invalid_wire_counts(self):
        proxy = arm("proxy", 1, "empty", result_count=0)
        direct = arm("direct", 1, "ok", result_count=1, reservations=1)
        for fields in ({"http_attempts": 2}, {"connection_attempts": 0}, {"reservations": 0},
                       {"connection_attempts": True}, {"http_attempts": -1}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                score(json.dumps(report([{**direct, **fields}, proxy])).encode())


if __name__ == "__main__":
    unittest.main()
