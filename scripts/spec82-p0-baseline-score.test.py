"""Verify the offline reporting contract with saved protected result shapes."""

import hashlib
import json
from pathlib import Path
import runpy
import unittest


module = runpy.run_path(str(Path(__file__).with_name("spec82-p0-baseline-score.py")))
score, score_batch = module["score"], module["score_batch"]


def arm(side, number, status, attempted=True, **details):
    return {"engine": "quark", "case": "news", "sample": number, "arm": side, "status": status,
            "attempted": attempted, "reserved": attempted, **details}


def report(samples, **overrides):
    return {"schema": "wag.route-probe.v1", "mode": "synthetic", "partial": False, "samples": samples,
            "counts": {"planned": len(samples), "reserved": sum(row["reserved"] is True for row in samples),
                       "actual_attempted": sum(row["attempted"] is True for row in samples),
                       "skipped": sum(row["attempted"] is False for row in samples),
                       "unknown": sum(row["attempted"] is None for row in samples)}, **overrides}


def fixed(number, engine="quark", **overrides):
    rows = [arm(side, 1, "ok", query_id=f"q{number:03}", result_count=1, elapsed=number / 100,
                engine=engine, case="general" if number <= 25 else "news") for side in ("direct", "proxy")]
    return report(rows, corpus_sha256="cb5465f450cdaf4d19db5a2ac6727a62fd280229d03eea6a6685e94659de77c2",
                  **overrides)


def batch(*items):
    return score_batch(json.dumps(item).encode() for item in items)


class BatchTests(unittest.TestCase):
    def test_ambiguous_saved_reports_are_rejected_before_pooling(self):
        clean = json.dumps(fixed(1))
        for field, replacement in (
            ('"mode":', '"mode": "live", "mode":'),
            ('"attempted":', '"attempted": false, "attempted":'),
            ('"status":', '"status": "captcha", "status":'),
            ('"planned":', '"planned": 0, "planned":'),
            ('"sample":', '"unused": NaN, "sample":'),
        ):
            raw = clean.replace(field, replacement, 1).encode()
            for scorer in (score, score_batch, module["score_hourly"]):
                with self.subTest(field=field, scorer=scorer.__name__), self.assertRaises(ValueError):
                    scorer(raw if scorer is score else [raw])

    def test_active_parser_pair_counts_reserved_arms_separately_from_wire_reservations(self):
        folder = Path(__file__).resolve().parents[1] / "reports/spec82-p0-baseline-20261225"
        result = score_batch([(folder / "yandex-q002-live.json").read_bytes()])
        self.assertEqual(result, json.loads((folder / "batch-summary.json").read_bytes()))
        self.assertEqual(result["counts"]["reserved"], 2)
        arms = result["engines"]["yandex"]["arms"]
        self.assertEqual(sum(a["wire"]["reservations"]["confirmed"] for a in arms.values()), 3)

    def test_hourly_keeps_routes_and_missing_timestamps_separate(self):
        def hourly(*items):
            return module["score_hourly"](json.dumps(item).encode() for item in items)

        first, second = fixed(8), fixed(8)
        for i, row in enumerate(first["samples"]):
            row["started_at"] = f"2026-12-20T1{i}:59:59.123456Z"
        second["samples"][0].update(started_at="2026-12-20T10:59:59.123457Z", status="captcha", result_count=None)
        result = hourly(first, second)
        direct, proxy = result["hourly"]
        self.assertEqual((direct["hour"], direct["arm"], direct["captcha_rate"]), ("2026-12-20T10:00:00Z", "direct", .5))
        self.assertEqual((proxy["hour"], proxy["arm"], proxy["actual_attempted"]), ("2026-12-20T11:00:00Z", "proxy", 1))
        self.assertEqual(result["undated"][0]["arm"], "proxy")
        with self.assertRaises(ValueError):
            hourly(first, first)
        second["samples"][0]["started_at"] = first["samples"][0]["started_at"]
        with self.assertRaises(ValueError):
            hourly(first, second)
        second["samples"][0]["started_at"] = "2026-12-20"
        with self.assertRaises(ValueError):
            hourly(second)

    def test_redirect_refusal_is_distinct_from_unrecognized_outcomes(self):
        item = fixed(1, "bing")
        for row, status in zip(item["samples"], ("redirect_refused", "private-detail")):
            row.update(status=status, result_count=None)
        result = batch(item)
        self.assertEqual(result["sources"][0]["outcomes"], {"direct": "redirect_refused", "proxy": "other"})
        direct = result["engines"]["bing"]["arms"]["direct"]
        self.assertEqual(direct["outcomes"], {"redirect_refused": 1})
        self.assertEqual(direct["parsed"], 0)
        self.assertNotIn("private-detail", json.dumps(result))

    def test_forbidden_is_retained_as_a_recognized_engine_outcome(self):
        item = fixed(1, "bing")
        for row in item["samples"]:
            row.update(status="forbidden", result_count=None)
        result = batch(item)
        self.assertEqual(result["engines"]["bing"]["arms"]["direct"]["outcomes"], {"forbidden": 1})
        self.assertEqual(result["sources"][0]["outcomes"], {"direct": "forbidden", "proxy": "forbidden"})

    def test_environment_report_statuses_are_retained(self):
        for status in ("runtime_unavailable", "unsafe_interpreter"):
            with self.subTest(status=status):
                item = fixed(1, "bing", status=status)
                for row in item["samples"]:
                    row.update(status="aborted", attempted=False, reserved=False, result_count=None)
                item["partial"] = True
                item["counts"] = report(item["samples"])["counts"]
                result = batch(item)
                self.assertEqual(result["sources"][0]["status"], status)

    def test_saved_baseline_reproduces_batch_and_source_digests(self):
        reports = Path(__file__).resolve().parents[1] / "reports"
        for name in ("spec82-p0-baseline-20261224", "spec82-p0-ec7caa-20261224"):
            with self.subTest(batch=name):
                folder = reports / name
                actual = score_batch(p.read_bytes() for p in sorted(folder.glob("*-q*.json")))
                self.assertEqual(actual, json.loads((folder / "batch-summary.json").read_bytes()))

    def test_coverage_distinguishes_missing_skipped_unknown_and_attempted_failures(self):
        items = [fixed(i, "bing") for i in (1, 2, 3)]
        for item, state in zip(items, (False, None)):
            item["samples"][1].update(attempted=state, reserved=state, status="aborted", result_count=None)
            item["counts"] = report(item["samples"])["counts"]
        items[2]["samples"][0].update(status="redirect_refused", result_count=None)
        result = batch(*reversed(items))
        coverage = result["coverage"]
        self.assertEqual(coverage["general_news_queries_per_engine"]["bing"], 3)
        self.assertEqual(coverage["both_attempted_ids"]["bing"], ["q003"])
        self.assertEqual(coverage["incomplete_pairs"], [
            {"engine": "bing", "query_id": "q001", "attempted": {"direct": True, "proxy": False}},
            {"engine": "bing", "query_id": "q002", "attempted": {"direct": True, "proxy": None}},
        ])
        self.assertEqual(result["missing_general_news"]["bing"][0], "q004")

    def test_pools_observed_latencies_and_keeps_distinct_engine_and_case_denominators(self):
        items = [fixed(i) for i in range(1, 21)] + [fixed(26), fixed(1, "bing")]
        items[0]["samples"][0].update(status="captcha", result_count=0)
        items[1]["samples"][1].update(status="cooldown", result_count=0, reserved=False, attempted=False)
        items[1]["counts"].update(reserved=1, actual_attempted=1, skipped=1)
        result = batch(*items)
        self.assertEqual(result, batch(*reversed(items)))
        self.assertEqual(result["counts"]["actual_attempted"], 43)
        quark = result["engines"]["quark"]
        self.assertEqual(quark["arms"]["direct"]["p95_ms"], 200)
        self.assertEqual(quark["arms"]["direct"]["captcha_rate"], 1 / 21)
        self.assertEqual(quark["arms"]["proxy"]["actual_attempted"], 20)
        self.assertEqual(quark["pairs"]["both_attempted"], 20)
        self.assertEqual(len(result["strata"]), 3)
        self.assertEqual(len(result["missing_general_news"]["quark"]), 19)
        self.assertEqual(result["missing_general_news"]["bing"][0], "q002")
        self.assertEqual(result["coverage"]["general_news_queries_per_engine"], {"bing": 1, "chinaso news": 0,
                                                                                  "quark": 21, "yandex": 0})
        self.assertEqual(result["coverage"]["strict_day"], {
            "evaluated": False, "query_ids": [f"q{i:03}" for i in range(41, 51)],
            "reason": "fixed historical dates require publisher-page evidence"})
        self.assertTrue(result["partial"])

    def test_rejects_mixed_origins_modes_duplicate_pairs_and_non_corpus_inputs(self):
        origin = {"revision": "a" * 40, "artifact_digest": "b" * 64, "parser_sha256": "c" * 64}
        item = fixed(1, provenance={"quark": origin})
        for other in (item, fixed(2, mode="live", provenance={"quark": origin}),
                      fixed(2, provenance={"quark": {**origin, "parser_sha256": "d" * 64}}),
                      fixed(2, "bing", provenance={"bing": {**origin, "artifact_digest": "e" * 64}}),
                      report([arm(side, 1, "timeout") for side in ("direct", "proxy")])):
            with self.subTest(other=other), self.assertRaises(ValueError):
                batch(item, other)
        with self.assertRaises(ValueError):
            batch()

    def test_rejects_incomplete_or_wrong_engine_provenance(self):
        origin = {"revision": "a" * 40, "artifact_digest": "b" * 64, "parser_sha256": "c" * 64}
        with self.assertRaises(ValueError):
            batch(fixed(1, provenance={"quark": origin}), fixed(2))
        with self.assertRaises(ValueError):
            batch(fixed(1, provenance={"bing": origin}))

    def test_retains_abort_evidence_and_hash_without_echoing_unknown_details(self):
        item = fixed(2, status="private-message")
        item["samples"][0].update(status="interrupted")
        result = batch(item)
        source = result["sources"][0]
        self.assertEqual(source["source_sha256"], hashlib.sha256(json.dumps(item).encode()).hexdigest())
        self.assertTrue(source["partial"])
        self.assertEqual(source["outcomes"]["direct"], "interrupted")
        self.assertNotIn("private-message", json.dumps(result))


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
        disconnected = arm("direct", 1, "error", attempted=False, reservations=1,
                           connection_attempts=0, http_attempts=1)
        disconnected["reserved"] = True
        with self.assertRaisesRegex(ValueError, "without a connection"):
            score(json.dumps(report([disconnected, proxy])).encode())
        direct = arm("direct", 1, "ok", result_count=1, reservations=1)
        for fields in ({"http_attempts": 2}, {"connection_attempts": 0}, {"reservations": 0},
                       {"connection_attempts": True}, {"http_attempts": -1}, {"http_attempts": 0}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                score(json.dumps(report([{**direct, **fields}, proxy])).encode())


if __name__ == "__main__":
    unittest.main()
