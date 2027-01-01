"""Offline gateway benchmark checks with synthetic MCP responses."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("spec82-gateway-benchmark.py")
bench = runpy.run_path(str(SCRIPT))
rows = bench["labels"]()
plan = bench["make_plan"](rows)
queries = {item["id"]: item for item in plan["queries"]}
pin = hashlib.sha256(bench["encode"](plan)).hexdigest()


def capture(attempts, digest=pin):
    return json.dumps({"plan_sha256": digest, "mode": "synthetic", "attempts": attempts}).encode()


def attempt(key, results, elapsed=100):
    args = queries[key]["arguments"]
    return {"id": key, "arguments": args, "elapsed_ms": elapsed,
            "response": {"structuredContent": {"query": args["query"], "results": results,
                                                   "outbound_protection": protection()}}}


def protection(status="complete"):
    engines = [] if status == "complete" else [{
        "engine": "fixture", "category": "general", "status": "admitted" if status == "partial" else status,
        "reason": None if status == "partial" else "cooldown",
        "outcome": "runtime_error" if status == "partial" else None, "reservations": 1,
        "connection_attempts": 1, "http_attempts": 1, "result_count": 1, "elapsed_s": 0.1,
        "deadline_exceeded": False,
    }, *([{"engine": "fixture-two", "category": "general", "status": "admitted", "reason": None,
           "outcome": "ok", "reservations": 1, "connection_attempts": 1, "http_attempts": 1,
           "result_count": 1, "elapsed_s": 0.1, "deadline_exceeded": False}] if status == "partial" else [])]
    return {"version": 2, "enabled": True, "contract": "wag.outbound.v2",
            "artifact_digest": "a" * 64, "registry_digest": "b" * 64, "config_digest": "c" * 64,
            "status": status, "retryable": status == "complete", "engines": engines}


def annotate(raw):
    template = bench["score"](raw, template=True)
    for item in template["items"]:
        item["first_relevant"] = True
        for i, result in enumerate(item["results"]):
            result.update(original_publisher="publisher-a", cluster="article-" + str(i))
    return template


class GatewayBenchmarkTests(unittest.TestCase):
    def test_single_engine_review_survives_stop_without_leaking_results(self):
        script = SCRIPT.with_name("searxng-result-review.py")
        summary = protection()
        entry = protection("partial")["engines"][1]
        summary["engines"] = [entry]
        source = entry["engine"]
        result = dict(engine=source, engines=[source], url="https://private.example/a",
                      title="Other words", content="Private evidence 北京大学")
        body = dict(query="北京大学", results=[result], unresponsive_engines=[], outbound_protection=summary)
        with tempfile.TemporaryDirectory() as folder:
            def run(name, expected):
                path = Path(folder) / name
                proc = subprocess.run([sys.executable, "-B", script, source, path],
                                      input=bench["encode"](body), capture_output=True, timeout=10)
                self.assertEqual(proc.returncode, expected, proc.stderr)
                for value in (body["query"], "private.example", "Private evidence", "Other words"):
                    self.assertNotIn(value.encode(), proc.stdout + proc.stderr)
                return path, proc.stdout

            file, output = run("first", 2)
            saved = file.read_bytes()
            self.assertEqual(json.loads(output), dict(results=1, title_matches=0, snippet_matches=1,
                                                      stop=True, review_sha256=hashlib.sha256(saved).hexdigest()))
            if os.name == "posix":
                self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            row = json.loads(saved)["results"][0]
            self.assertEqual((row["content"], row["rank"], row["relevant"]), (result["content"], 1, None))
            result["title"] = body["query"]
            run("first", 2)
            self.assertEqual(file.read_bytes(), saved)
            self.assertFalse(json.loads(run("second", 0)[1])["stop"])
            original = result["url"]
            for i, url in enumerate(("https://www.google.com/url?url=opaque", "https://google.com/url?q=x",
                                     "https://[", "/relative", "file:///local")):
                result["url"] = url
                receipt, output = run(f"link-{i}", 2)
                self.assertTrue(json.loads(output)["stop"])
                self.assertEqual(json.loads(receipt.read_bytes())["results"][0]["url"], url)
            result["url"] = original
            entry["connection_attempts"] = 0
            self.assertFalse(json.loads(run("reuse", 0)[1])["stop"])
            entry["reservations"] = 0
            self.assertTrue(json.loads(run("unreserved", 2)[1])["stop"])
            entry["reservations"] = 1
            body["unresponsive_engines"] = [[source, "timeout"]]
            self.assertTrue(json.loads(run("timeout", 2)[1])["stop"])
            body["unresponsive_engines"] = []
            entry["deadline_exceeded"] = True
            self.assertTrue(json.loads(run("late", 2)[1])["stop"])
            entry["deadline_exceeded"] = False
            result["engines"].append("another")
            self.assertFalse(run("mixed", 2)[0].exists())
            body["results"] = []
            entry.update(outcome="empty", result_count=0)
            self.assertTrue(json.loads(run("empty", 2)[1])["stop"])
            del body["outbound_protection"]
            self.assertFalse(run("missing", 2)[0].exists())

    def test_replay_honors_present_protection_and_binds_identity(self):
        def replay(*items):
            return bench["score"](capture(items).replace(b'"synthetic"', b'"replay"'))

        row = next(r for r in rows if r["id"] == "general-zh-04")
        item = attempt(row["id"], [row["expected"][0]])
        payload = item["response"]["structuredContent"]
        del payload["outbound_protection"]
        self.assertEqual(replay(item)["overall"]["first_expected_rate"], 1 / 150)
        for summary, status in [(protection("partial"), "returned"), (protection("refused"), "refused"),
                                (None, "invalid_response"), ({"status": "complete"}, "invalid_response")]:
            payload["outbound_protection"] = summary
            group = replay(item)["overall"]
            self.assertEqual(group["statuses"][status], 1)
            self.assertEqual(group["first_expected_rate"], 0)
            self.assertEqual(group["partial_responses"], int(status == "returned"))
        payload["outbound_protection"] = dict(protection(), config_digest="d" * 64)
        with self.assertRaisesRegex(ValueError, "mixed protection"):
            replay(item, attempt("general-zh-03", []))

    def test_malformed_delivery_flags_do_not_count_as_success(self):
        item = attempt("general-zh-04", [])
        for key, value in (("degraded", 1), ("retryable", 0), ("retryable", "false"), ("degraded", None)):
            payload = item["response"]["structuredContent"]
            payload[key] = value
            self.assertEqual(bench["score"](capture([item]))["overall"]["statuses"]["invalid_response"], 1)
            del payload[key]

    def test_engine_limits_exclude_hits_from_complete_delivery(self):
        key = "general-zh-04"
        row = next(r for r in rows if r["id"] == key)
        for signal in [
            {"failure_classes": {"rate_limited": 1}},
            {"reason": "lock_busy"},
            *[{"failure_classes": {}, "unresponsive_engines": [["fixture", text]]} for text in
              ("验证码", "CAPTCHA", "访问频繁", "限流", "too many requests", "rate_limit",
               "HTTP/1.1 429", "status code: 429", "429")],
        ]:
            item = attempt(key, [row["expected"][0]])
            item["response"]["structuredContent"].update(signal)
            outcome = bench["evaluate"](row, queries[key], item)
            self.assertEqual(outcome["status"], "degraded", signal)
            self.assertEqual(bench["summarize"]([outcome])["successful"], 0)
        item = attempt(key, [])
        item["response"]["structuredContent"].update(unresponsive_engines=[["fixture", "timeout after 429 ms"]])
        self.assertEqual(bench["evaluate"](row, queries[key], item)["status"], "empty")

    def test_conflicting_success_cannot_count_toward_recall(self):
        row = next(r for r in rows if r["id"] == "general-zh-04")
        item = attempt(row["id"], [row["expected"][0]])
        response = item["response"]
        payload = response["structuredContent"]
        payload["retryable"] = True
        for body in [json.dumps(dict(payload, retryable=1)), '{"error":{"kind":"lock_busy"}}',
                     '{"status":429,' + json.dumps(dict(payload, status=200))[1:]]:
            response["content"] = [{"type": "text", "text": body}]
            result = bench["evaluate"](row, queries[row["id"]], item)
            self.assertEqual((result["status"], result["recall_at_10"]), ("invalid_response", 0))
        response["content"] = [{"type": "text", "text": json.dumps(payload, sort_keys=True)}]
        self.assertEqual(bench["evaluate"](row, queries[row["id"]], item)["status"], "returned")

    def test_legacy_stop_requires_frozen_plan_and_matching_intent_without_unlocking(self):
        key = "general-zh-01"
        inspect = bench["inspect_stopped"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "pending-or-stopped.json"
            marker.write_bytes(bench["encode"]({"id": key, "stopped": True}))
            frozen = root / "plan.json"
            frozen.write_bytes(bench["encode"](plan))
            intent = root / (key + ".intent")
            intent.write_bytes(bench["encode"](dict(id=key, mode="synthetic", plan_sha256=pin)))
            record = root / (key + ".json")
            record.write_bytes(capture([dict(queries[key], failure="connection", elapsed_ms=19)]))
            before = {p: p.read_bytes() for p in root.iterdir()}
            report = inspect(root)
            self.assertTrue(report["stopped"])
            self.assertFalse(report["record_authenticated"])
            self.assertEqual(report["receipt"], "legacy_marker")
            self.assertEqual(report["status"], "connection")
            self.assertEqual(report["intent_sha256"], hashlib.sha256(before[intent]).hexdigest())
            with self.assertRaises(ValueError):
                bench["read_unstopped_capture"](record)
            self.assertEqual(before, {p: p.read_bytes() for p in root.iterdir()})
            for path, bad in [(frozen, before[frozen] + b" "),
                              (intent, before[intent].replace(key.encode(), b"general-zh-02")),
                              (intent, before[intent].replace(b"synthetic", b"live")),
                              (marker, before[marker].replace(key.encode(), b"../escape"))]:
                path.write_bytes(bad)
                with self.assertRaises(ValueError):
                    inspect(root)
                path.write_bytes(before[path])
            intent.unlink()
            with self.assertRaises(FileNotFoundError):
                inspect(root)

    def test_stopped_batch_binds_intent_and_redacts_refusal_without_unlocking(self):
        key = "general-zh-04"
        item = attempt(key, [])
        item["response"].update(isError=True, content=[{"text": "private message"}])
        item["response"]["structuredContent"].update(
            error={"kind": "outbound_protection_refused"}, outbound_protection=protection("partial"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "pending-or-stopped.json"
            marker.write_bytes(bench["encode"](dict(id=key, mode="synthetic", plan_sha256=pin)))
            intent = root / (key + ".intent")
            intent.write_bytes(marker.read_bytes())
            record = root / (key + ".json")
            record.write_bytes(capture([item]))
            before = {p: p.read_bytes() for p in root.iterdir()}
            raw = subprocess.check_output([sys.executable, SCRIPT, "--inspect-stopped", root])
            report = json.loads(raw)
            self.assertTrue(report["stopped"])
            self.assertEqual((report["status"], report["protection"]), ("refused", "partial"))
            self.assertEqual(report["engines"][0]["outcome"], "runtime_error")
            self.assertEqual(report["record_sha256"], hashlib.sha256(before[record]).hexdigest())
            self.assertNotIn(b"private message", raw)
            self.assertNotIn(b"fixture", raw)
            self.assertNotIn(item["arguments"]["query"].encode(), raw)
            self.assertEqual(before, {p: p.read_bytes() for p in root.iterdir()})

    def test_stopped_inventory_distinguishes_proxy_requests_from_local_rate_refusal(self):
        stopped = "general-zh-01"
        previous = "general-en-01"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for key in (previous, stopped):
                intent = dict(id=key, mode="synthetic", plan_sha256=pin)
                (root / (key + ".intent")).write_bytes(bench["encode"](intent))
            (root / "pending-or-stopped.json").write_bytes(bench["encode"](intent))
            blocked = attempt(stopped, [])
            refusal = protection("refused")
            refusal["engines"][0].update(reason="engine_rate", reservations=0,
                                         connection_attempts=None, http_attempts=None)
            blocked["response"]["structuredContent"]["outbound_protection"] = refusal
            (root / (stopped + ".json")).write_bytes(capture([blocked]))
            item = attempt(previous, [{"url": "https://private.example/article"}])
            summary = item["response"]["structuredContent"]["outbound_protection"]
            entry = dict(protection("partial")["engines"][1], reservations=2, http_attempts=2)
            summary["engines"] = [entry]
            path = root / (previous + ".json")
            path.write_bytes(capture([item]))
            before = {p: p.read_bytes() for p in root.iterdir()}
            raw = subprocess.check_output([sys.executable, SCRIPT, "--inspect-stopped", root, "--inventory"])
            self.assertNotIn(b"private.example", raw)
            self.assertNotIn(b"fixture", raw)
            self.assertEqual(json.loads(raw)["inventory"], dict(
                planned=120, recorded=2, without_record=118, statuses=dict(returned=1, refused=1),
                records_without_engine_evidence=0, zero_reservation_refusals=dict(engine_rate=1), reservations=2,
                connection_attempts=dict(confirmed=1, unknown_entries=1),
                http_attempts=dict(confirmed=2, unknown_entries=1)))
            self.assertEqual(before, {p: p.read_bytes() for p in root.iterdir()})
            with self.assertRaises(ValueError):
                bench["read_unstopped_capture"](path)
            for invalid in (capture([blocked]), capture([item, item]), capture([item], "0" * 64)):
                path.write_bytes(invalid)
                with self.assertRaises(ValueError):
                    bench["inspect_stopped"](root, inventory=True)
            entry.update(http_attempts=3)
            path.write_bytes(capture([item]))
            with self.assertRaisesRegex(ValueError, "exceed reservations"):
                bench["inspect_stopped"](root, inventory=True)
            path.unlink()
            with self.assertRaisesRegex(ValueError, "unpaired"):
                bench["inspect_stopped"](root, inventory=True)

    def test_stopped_batch_preserves_interruption_and_rejects_unrelated_receipts(self):
        inspect = bench["inspect_stopped"]
        key = "general-zh-03"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "pending-or-stopped.json"
            marker.write_bytes(bench["encode"](dict(id=key, mode="synthetic", plan_sha256=pin)))
            self.assertEqual(inspect(root)["receipt"], "missing_intent")
            record = root / (key + ".json")
            failed = dict(queries[key], failure="connection", elapsed_ms=19)
            record.write_bytes(capture([failed]))
            before = {p: p.read_bytes() for p in root.iterdir()}
            orphan = inspect(root)
            self.assertEqual(orphan["receipt"], "missing_intent")
            self.assertFalse(orphan["record_authenticated"])
            self.assertEqual(orphan["status"], "connection")
            self.assertEqual(orphan["record_sha256"], hashlib.sha256(before[record]).hexdigest())
            self.assertEqual(before, {p: p.read_bytes() for p in root.iterdir()})
            record.write_bytes(b'{"mode":"synthetic","attempts":[]}')
            with self.assertRaises(ValueError):
                inspect(root)
            record.write_bytes(before[record])
            intent = root / (key + ".intent")
            intent.write_bytes(marker.read_bytes())
            recorded = inspect(root)
            self.assertEqual(recorded["receipt"], "recorded")
            self.assertTrue(recorded["record_authenticated"])
            record.write_bytes(b"")
            self.assertEqual(inspect(root)["receipt"], "empty_record")
            record.write_bytes(capture([failed]))
            self.assertEqual(inspect(root)["status"], "connection")
            self.assertIsNone(inspect(root)["protection_identity"])
            for data in (capture([failed, failed]), capture([dict(failed, id="general-zh-02")]),
                         capture([failed], "0" * 64), capture([failed]).replace(b"synthetic", b"live"),
                         capture([dict(failed, arguments={})]), b'{"mode":1,"mode":2}'):
                record.write_bytes(data)
                with self.assertRaises(ValueError):
                    inspect(root)
            intent.write_bytes(b"{}")
            with self.assertRaises(ValueError):
                inspect(root)
            marker.write_bytes(bench["encode"](dict(id="../escape", mode="live", plan_sha256=pin)))
            with self.assertRaises(ValueError):
                inspect(root)

    def test_calibration_keeps_coverage_modes_and_review_requirements_separate(self):
        items = [attempt(row["id"], row["expected"] if row["category"] != "strict_day" else [], 8000)
                 for row in rows]
        for item in items[:2]:
            item["response"]["structuredContent"]["results"] = []
        complete = bench["score"](capture(items))["calibration"]["checks"]
        self.assertTrue(complete["general_p95_ms"]["within_proposal"])
        self.assertEqual(complete["zh_general_zero"]["observed"], 2 / 21)
        self.assertTrue(complete["zh_general_zero"]["within_proposal"])
        self.assertEqual(complete["wechat_expected_at_10"]["denominator"], 1)
        self.assertEqual(complete["recall_at_10"]["scope"], "synthetic")
        self.assertFalse(complete["strict_verified_queries"]["within_proposal"])
        self.assertIsNone(complete["first_relevant_rate"]["within_proposal"])
        items[2]["response"]["structuredContent"]["results"] = []
        items[0]["elapsed_ms"] = items[1]["elapsed_ms"] = 8001
        checks = bench["score"](capture([q for q in items if q["id"] != "platform-zh-08"]))["calibration"]["checks"]
        self.assertFalse(checks["zh_general_zero"]["within_proposal"])
        self.assertFalse(checks["general_p95_ms"]["within_proposal"])
        self.assertIsNone(checks["recall_at_10"]["within_proposal"])
        self.assertIsNone(checks["gateway_success"]["observed"])
        self.assertIsNone(checks["wechat_expected_at_10"]["within_proposal"])

    def test_gateway_tier_and_reprint_diagnostics_are_checked_when_present(self):
        row = dict(rows[0]["expected"][0], provider="searxng", date_level="E1", state="verified",
                   cluster_representative=True, spec82_evidence={"source_tier": "T2", "reprint_count": 1})
        results = [row, dict(row, spec82_evidence={"source_tier": "private-tier"}),
                   dict(row, cluster_representative=False), dict(row, spec82_evidence={"reprint_count": True}),
                   dict(row, cluster_representative=False, spec82_evidence={})]
        report = bench["score"](capture([attempt(rows[0]["id"], results)]))
        self.assertNotIn("private-tier", str(report))
        self.assertEqual(report["overall"]["diagnostics"], {"results": 5, "invalid_results": 3,
            "issues": {"source_tier": 1, "reprint_count": 2, "cluster_count_mismatch": 1}, "complete_rate": 2 / 5})

    def test_review_tracks_normalized_url_aliases_across_queries_without_collapsing_slots(self):
        variants = [{"url": "https://news.example/a?id=1&utm_source=feed"},
                    {"url": "https://NEWS.example:443/a?id=1#section"},
                    {"url": "https://news.example/a?fbclid=abc&id=1"}]
        raw = capture([attempt("general-zh-01", variants),
                       attempt("general-zh-02", [{"url": "https://news.example/a?id=1"},
                                                 {"url": "https://news.example/a?id=2"}])])
        reviewed = annotate(raw)
        with self.assertRaisesRegex(ValueError, "inconsistent attribution"):
            bench["score"](raw, review=bench["encode"](reviewed))
        for slot in reviewed["items"][0]["results"]:
            slot["cluster"] = "story"
        reviewed["items"][1]["results"][1]["original_publisher"] = "publisher-b"
        report = bench["score"](raw, review=bench["encode"](reviewed))
        self.assertEqual(report["review"]["cluster_violations"], ["general-zh-01"])
        self.assertEqual(report["review"]["two_publisher_rate"], 1 / 150)
        reviewed["items"][1]["results"][0]["original_publisher"] = "publisher-c"
        with self.assertRaisesRegex(ValueError, "inconsistent attribution"):
            bench["score"](raw, review=bench["encode"](reviewed))

    def test_diagnostics_check_every_returned_rank_without_exposing_result_values(self):
        good = dict(rows[0]["expected"][0], provider="baidu", date_level="E4",
                    state="claimed", cluster_representative=False)
        local = dict(good, provider="local_index", date_level="E2", state="verified",
                     cluster_representative=True, spec82_evidence={
                         "publisher": "private-publisher", "source_tier": "T2", "reprint_count": 1})
        results = [good] * 9 + [local, dict(local, cluster_representative=False),
                   dict(local, spec82_evidence={"reprint_count": True}, cluster_representative=1),
                   dict(good, provider="private-provider", state="verified"), {"url": good["url"]}]
        item = attempt(rows[0]["id"], results)
        item["response"]["structuredContent"]["outbound_protection"] = protection("partial")
        failure = attempt(rows[1]["id"], [good])
        failure["response"]["isError"] = True
        report = bench["score"](capture([item, failure]))
        self.assertNotIn("private-", str(report))
        summary = report["overall"]["diagnostics"]
        self.assertEqual(summary["results"], 14)
        self.assertEqual(summary["invalid_results"], 4)
        self.assertEqual(summary["complete_rate"], 10 / 14)
        self.assertEqual(summary["issues"]["cluster_representative"], 2)
        self.assertIsNone(report["categories"]["news"]["diagnostics"]["complete_rate"])
        issues = report["outcomes"][0]["diagnostics"]["invalid_by_rank"]
        self.assertEqual(issues["11"], ["cluster_count_mismatch"])
        self.assertEqual(issues["12"], ["cluster_representative", "publisher", "source_tier", "reprint_count"])
        self.assertEqual(issues["13"], ["provider", "state_level_mismatch"])
        self.assertEqual(issues["14"], ["provider", "date_level", "state", "cluster_representative"])

    def test_comparison_rescores_raw_batches_without_treating_failed_pairs_as_losses(self):
        other = {"url": "https://private.example/unrelated"}
        def hit(i, rank=1):
            return attempt(rows[i]["id"], [other] * (rank - 1) + rows[i]["expected"])

        baseline = [attempt(rows[0]["id"], []), hit(1), hit(2, 3), hit(3), hit(4), hit(5), hit(6), hit(7)]
        candidate = [hit(0, 10), attempt(rows[1]["id"], []), hit(2), hit(3, 2), hit(4, 11),
                     dict(queries[rows[5]["id"]], failure="timeout", elapsed_ms=8000), hit(6)]
        candidate[-1]["response"]["structuredContent"]["outbound_protection"] = protection("partial")
        routed = candidate[0]["response"]["structuredContent"]
        routed["provider_attempts"] = [{"provider": "baidu", "status": "cache_hit"}]
        routed["results"] = [dict(row, providers=["searxng"]) for row in routed["results"]]
        routed["results"][-1]["providers"].append("baidu")
        with tempfile.TemporaryDirectory() as folder:
            first, second, new = (Path(folder) / name for name in ("a", "b", "c"))
            first.write_bytes(capture(baseline[::2]))
            second.write_bytes(capture(baseline[1::2]))
            new.write_bytes(capture(candidate[::-1]))
            cmd = [sys.executable, SCRIPT, "--captures", new, "--baseline-captures", first, second]
            report = json.loads(subprocess.check_output(cmd))
            self.assertNotIn("private.example", str(report))
            self.assertEqual(report["baseline"]["input_sha256"],
                             [hashlib.sha256(path.read_bytes()).hexdigest() for path in (first, second)])
            self.assertEqual(report["candidate"]["overall"]["statuses"]["timeout"], 1)
            self.assertEqual(report["overall"]["excluded"], 145)
            group = report["chinese"]["general"]
            self.assertEqual(group["planned"], 21)
            self.assertEqual(group["paired_successes"], 5)
            self.assertEqual(group["expected_at_10"],
                             {"gained": 1, "lost": 2, "moved_up": 1, "moved_down": 1})
            self.assertEqual((group["empty_to_returned"], group["returned_to_empty"]), (1, 1))
            self.assertEqual(group["baseline_paired"]["mean_recall_at_10"], 4 / 5)
            self.assertEqual(group["candidate_paired"]["mean_recall_at_10"], 3 / 5)
            gains = group["official_api_on_gains"]["providers"]["baidu"]
            self.assertEqual(gains["statuses"], {"cache_hit": 1})
            self.assertEqual(gains["queries_with_expected_at_10"], 1)
            self.assertEqual(gains["queries_with_exclusive_expected_at_10"], 0)
            self.assertEqual(report["outcomes"][0]["expected_at_10"], "gained")
            self.assertEqual(report["outcomes"][5]["expected_at_10"], "excluded")
            self.assertIsNone(report["categories"]["news"]["baseline_paired"])
            self.assertEqual(report["outcomes"][0]["candidate"]["first_expected_rank_at_10"], 10)
            self.assertEqual(report["outcomes"][6]["candidate"]["protection"], "partial")
            self.assertEqual(report["outcomes"][7]["candidate"]["status"], "not_run")
            new.write_bytes(capture(candidate).replace(b"synthetic", b"live"))
            rejected = subprocess.run(cmd, capture_output=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertEqual(rejected.stdout, b"")

    def test_provider_contribution_distinguishes_cached_shared_and_exclusive_hits(self):
        items = []
        for i, status in enumerate(("success", "cache_hit", "timeout", "provider_unconfigured")):
            target = rows[i]["expected"][0]
            hit = dict(target, providers=["baidu"])
            shared = dict(target, providers=["searxng"])
            results = [[hit, hit], [hit, shared], [], [shared]][i]
            item = attempt(rows[i]["id"], results)
            payload = item["response"]["structuredContent"]
            payload["provider_attempts"] = [{"provider": "baidu", "status": status, "diagnostic": "private"}]
            items.append(item)
        items.append(attempt(rows[4]["id"], []))
        report = bench["score"](capture(items))
        summary = report["official_api"]
        self.assertNotIn("private", str(report))
        self.assertEqual(summary["responses_with_routing"], 4)
        self.assertEqual(summary["providers"]["baidu"], {
            "decisions": 4, "statuses": {"success": 1, "cache_hit": 1, "timeout": 1, "provider_unconfigured": 1},
            "queries_with_url_at_10": 2, "queries_with_expected_at_10": 2,
            "queries_with_exclusive_expected_at_10": 1})
        self.assertEqual(report["outcomes"][0]["provider_outcomes"]["baidu"]["urls_at_10"], 1)
        self.assertEqual(summary["providers"]["aliyun"]["decisions"], 0)
        for statuses in ([], ["timeout"], ["private"], ["success", "success"]):
            items[0]["response"]["structuredContent"]["provider_attempts"] = [
                {"provider": "baidu", "status": status} for status in statuses]
            with self.assertRaises(ValueError):
                bench["score"](capture(items))

    def test_review_cli_counts_original_publishers_and_top_ten_only(self):
        results = [{"url": f"https://host{i}.example/a", "title": "样本"} for i in range(11)]
        raw = capture([attempt("general-zh-01", results), attempt("general-zh-02", [results[0], {"url": "https://b.example"}]),
                       attempt("general-zh-03", [])])
        with tempfile.TemporaryDirectory() as folder:
            source, labels = Path(folder) / "raw.json", Path(folder) / "labels.json"
            source.write_bytes(raw)
            base = [sys.executable, SCRIPT, "--captures", source]
            blank = json.loads(subprocess.check_output([*base, "--review-template"]))
            self.assertIsNone(blank["items"][0]["first_relevant"])
            self.assertEqual(len(blank["items"]), 2)
            reviewed = annotate(raw)
            for i in (1, 2, 10):
                reviewed["items"][0]["results"][i]["cluster"] = "article-0"
            reviewed["items"][1]["results"][1]["original_publisher"] = "publisher-b"
            labels.write_bytes(bench["encode"](reviewed))
            output = subprocess.check_output([*base, "--review", labels])
            self.assertNotIn(b"host0.example", output)
            report = json.loads(output)
            self.assertEqual(report["review"]["max_cluster_at_10"], 3)
            self.assertEqual(report["review"]["cluster_violations"], ["general-zh-01"])
            self.assertEqual(report["review"]["two_publisher_rate"], 1 / 150)
            self.assertEqual(report["review"]["first_relevant_rate"], 2 / 150)
            self.assertFalse(report["capture_complete"])

    def test_review_binds_private_snippets_without_granting_title_credit(self):
        key = "general-zh-01"
        snippet = "Private evidence " + queries[key]["arguments"]["query"]
        results = [{"url": "https://example.org/a", "title": "Other words", "content": snippet,
                    "engine": "private-source"}, {"url": "https://example.org/b"}]
        raw = capture([attempt(key, results)])
        blank = bench["score"](raw, template=True)
        self.assertEqual(blank["schema"], "wag.spec82.gateway-review.v2")
        first, second = blank["items"][0]["results"]
        self.assertEqual((first["snippet"], first["engine"]), (snippet, "private-source"))
        self.assertEqual((second["snippet"], second["engine"]), (None, None))
        self.assertIsNone(blank["items"][0]["first_relevant"])
        review = annotate(raw)
        review["items"][0]["first_relevant"] = False
        report = bench["score"](raw, review=bench["encode"](review))
        self.assertEqual(report["review"]["first_relevant_rate"], 0)
        for text in (b"Private evidence", b"private-source", b"Other words"):
            self.assertNotIn(text, bench["encode"](report))
        for field in ("snippet", "engine"):
            changed = annotate(raw)
            changed["items"][0]["results"][0][field] = "rewritten"
            with self.assertRaises(ValueError):
                bench["score"](raw, review=bench["encode"](changed))
        review["schema"] = "wag.spec82.gateway-review.v1"
        with self.assertRaises(ValueError):
            bench["score"](raw, review=bench["encode"](review))
        for slot in review["items"][0]["results"]:
            del slot["snippet"], slot["engine"]
        legacy = bench["score"](raw, review=bench["encode"](review))
        self.assertEqual(legacy["review"]["by_query"], report["review"]["by_query"])
        review["schema"] = "unknown"
        with self.assertRaises(ValueError):
            bench["score"](raw, review=bench["encode"](review))

    def test_review_excludes_incomplete_credit_but_counts_reprint_violations(self):
        items = []
        for i, changes in enumerate(({"outbound_protection": protection("partial")},
                                     {"degraded": True}, {"retryable": False}, {}, {"degraded": True})):
            results = [{"url": f"https://example.org/{i}/{n}"} for n in range(4)] if i < 4 else []
            item = attempt(rows[i]["id"], results)
            item["response"]["structuredContent"].update(changes)
            items.append(item)
        raw = capture(items)
        template = annotate(raw)
        self.assertEqual(len(template["items"]), 4)
        for i, answer in enumerate(template["items"]):
            answer["results"][-1]["original_publisher"] = "publisher-b"
            if i < 3:
                for slot in answer["results"][:3]:
                    slot["cluster"] = "reprint"
        review = bench["score"](raw, review=bench["encode"](template))["review"]
        self.assertEqual(review["excluded_from_rates"], 3)
        self.assertEqual(review["first_relevant_rate"], 1 / 150)
        self.assertEqual(review["two_publisher_rate"], 1 / 150)
        self.assertEqual(review["cluster_violations"], [r["id"] for r in rows[:3]])
        for i, decision in enumerate(review["by_query"].values()):
            self.assertEqual(decision["eligible_for_rates"], i == 3)
            self.assertTrue(decision["first_relevant"])
            self.assertEqual(decision["independent_publishers"], 2)

    def test_review_rejects_stale_partial_or_contradictory_attribution(self):
        raw = capture([attempt("general-zh-01", [{"url": "https://one.example"}, {"url": "https://two.example"}])])
        for change in (lambda r: r["items"].clear(), lambda r: r["items"][0].update(first_relevant=1),
                       lambda r: r["items"][0]["results"].reverse(),
                       lambda r: r["items"][0]["results"][0].update(cluster=" "),
                       lambda r: r["items"][0]["results"][1].update(cluster="article-0", original_publisher="b"),
                       lambda r: r.update(captures_sha256="0"*64)):
            review = annotate(raw)
            change(review)
            with self.assertRaises(ValueError):
                bench["score"](raw, review=bench["encode"](review))
        with self.assertRaises(ValueError):
            bench["score"](raw + b" ", review=bench["encode"](annotate(raw)))
        shared = [{"url": "https://one.example"}]
        raw = capture([attempt("general-zh-01", shared), attempt("general-zh-02", shared)])
        review = annotate(raw)
        review["items"][1]["results"][0]["original_publisher"] = "other"
        with self.assertRaises(ValueError):
            bench["score"](raw, review=bench["encode"](review))

    def test_plan_cli_and_full_denominators(self):
        raw = subprocess.check_output([sys.executable, SCRIPT, "--plan"])
        self.assertEqual(hashlib.sha256(raw).hexdigest(), pin)
        self.assertEqual(len(queries), 150)
        self.assertEqual(queries["news-zh-01"]["arguments"]["categories"], "news")
        results = bench["score"](capture([]))
        self.assertFalse(results["capture_complete"])
        self.assertEqual(results["overall"]["statuses"], {"not_run": 150})
        self.assertEqual(results["wechat"]["planned"], 1)
        self.assertEqual(results["chinese"]["news"]["planned"], 21)
        self.assertIsNone(results["overall"]["p95_ms"])
        self.assertIsNone(results["overall"]["zero_rate_among_successes"])

    def test_distinguishes_missing_zero_failure_and_relevance(self):
        target = rows[0]["expected"][0]
        items = [attempt("general-zh-01", [{"url": "https://other.example/a"}, target, target]),
                 attempt("general-zh-02", [], 200),
                 dict(queries["general-zh-03"], failure="timeout", elapsed_ms=9000)]
        result = bench["score"](capture(items))
        general = result["chinese"]["general"]
        self.assertEqual(general["statuses"], {"not_run": 18, "timeout": 1, "returned": 1, "empty": 1})
        self.assertEqual(general["zero_rate_among_successes"], .5)
        self.assertEqual(general["success_rate"], 2 / 21)
        self.assertEqual(general["mean_recall_at_10"], 1 / 21)
        self.assertEqual(general["first_expected_rate"], 0)
        self.assertEqual(general["two_host_rate"], 1 / 21)
        self.assertEqual(general["p95_ms"], 9000)
        self.assertEqual(general["nonempty_p95_ms"], 100)
        self.assertNotIn("other.example", str(result))

    def test_protection_refusal_is_neither_an_empty_success_nor_a_hit(self):
        item = attempt("general-zh-01", rows[0]["expected"])
        item["response"]["structuredContent"]["outbound_protection"] = protection("refused")
        overall = bench["score"](capture([item]))["overall"]
        self.assertEqual(overall["protection"], {"refused": 1})
        self.assertEqual(overall["successful"], 0)
        self.assertEqual(overall["mean_recall_at_10"], 0)
        self.assertIsNone(overall["zero_rate_among_successes"])

    def test_incomplete_delivery_keeps_raw_ranks_but_not_automatic_quality_credit(self):
        items = []
        for i, row in enumerate(rows[:4]):
            results = [dict(row["expected"][0], providers=["baidu"]),
                       {"url": "https://second.example/test", "providers": ["baidu"]}]
            item = attempt(row["id"], results)
            payload = item["response"]["structuredContent"]
            payload["provider_attempts"] = [{"provider": "baidu", "status": "success"}]
            if i == 0:
                payload["outbound_protection"] = protection("partial")
            elif i == 1:
                payload["degraded"] = True
            elif i == 2:
                payload["retryable"] = False
            items.append(item)
        report = bench["score"](capture(items))
        for outcome in report["outcomes"][:4]:
            self.assertEqual(outcome["first_expected_rank_at_10"], 1)
            self.assertEqual(outcome["provider_outcomes"]["baidu"]["expected_at_10"], 1)
        for metric in ("mean_recall_at_10", "first_expected_rate", "two_host_rate"):
            self.assertEqual(report["overall"][metric], 1 / len(rows))
        summary = report["official_api"]
        self.assertEqual(summary["responses_with_routing"], 1)
        self.assertEqual(summary["excluded_routing_responses"], 3)
        self.assertEqual(summary["providers"]["baidu"]["queries_with_expected_at_10"], 1)
        report["historical_replay"] = {"captures_sha256": "a" * 64}
        combined = bench["combined_quality"](report, rows, {})
        self.assertEqual(combined["outcomes"][0]["protection"], "partial")
        self.assertEqual(combined["mean_recall_at_10"], 1 / len(rows))
        self.assertEqual(combined["first_expected_rate"], 1 / len(rows))

    def test_degraded_provider_replies_keep_evidence_without_counting_as_healthy(self):
        items = [attempt(rows[0]["id"], []), attempt(rows[1]["id"], rows[1]["expected"])]
        items[0]["response"]["structuredContent"].update(degraded=True, retryable=True,
            provider_attempts=[{"provider": "baidu", "status": "budget_period_changed"}])
        items[1]["response"]["structuredContent"].update(retryable=False)
        report = bench["score"](capture(items))
        self.assertEqual(report["overall"]["successful"], 0)
        self.assertEqual(report["overall"]["statuses"]["degraded"], 2)
        self.assertEqual(report["outcomes"][0]["provider_outcomes"]["baidu"]["status"], "budget_period_changed")
        self.assertEqual(report["outcomes"][1]["result_count"], len(rows[1]["expected"]))
        self.assertEqual(bench["rank_change"](*report["outcomes"][:2]), "excluded")

    def test_provider_stop_excludes_fallback_hits_even_when_marked_retryable(self):
        target = dict(rows[0]["expected"][0], providers=["aliyun"])
        item = attempt(rows[0]["id"], [target])
        payload = item["response"]["structuredContent"]
        payload.update(retryable=True, provider_attempts=[
            {"provider": "baidu", "status": "rate_limited", "diagnostic": "private"},
            {"provider": "aliyun", "status": "success"}])
        report = bench["score"](capture([item]))
        self.assertEqual(report["overall"]["first_expected_rate"], 0)
        self.assertTrue(report["outcomes"][0]["first_expected"])
        summary = report["official_api"]
        self.assertEqual(summary["excluded_statuses"]["baidu"], {"rate_limited": 1})
        self.assertEqual(summary["excluded_statuses"]["aliyun"], {"success": 1})
        self.assertEqual(summary["providers"]["aliyun"]["decisions"], 0)
        self.assertNotIn("private", str(report))

    def test_date_target_audit_keeps_golden_and_unfiltered_live_hosts_separate(self):
        with tempfile.TemporaryDirectory() as folder:
            targets = Path(folder) / "hosts.json"
            targets.write_text(json.dumps(["www.news.example.com"] + [f"h{i}.com" for i in range(49)]))
            command = [sys.executable, SCRIPT, "--audit-date-targets", targets]
            plan = json.loads(subprocess.check_output([*command, "--plan"]))
            self.assertEqual((plan["planned"], plan["golden"]["distinct_hosts"]), (84, 36))
            self.assertNotIn("live", plan)
            items = []
            for row in rows:
                if row["category"] == "strict_day":
                    continue
                results = [{"url": "https://english.example.com/private"}] if row["language"] != "zh" else []
                items.append(attempt(row["id"], results))
            items[0] = attempt(items[0]["id"], [{"url": f"https://{prefix}news.example.com/private?x=1"}
                                                  for prefix in ("", "www.")])
            items[1] = attempt(items[1]["id"], [{"url": "https://excluded.example.com/private"}])
            items[1]["response"]["structuredContent"]["outbound_protection"] = protection("partial")
            raw = capture(items).replace(b"synthetic", b"live")
            path = Path(folder) / "capture.json"
            path.write_bytes(raw)
            output = subprocess.check_output([*command, "--captures", path])
            self.assertNotIn(b"private", output)
            result = json.loads(output)
            live = result.pop("live")
            self.assertEqual(result, plan)
            self.assertEqual((live["usable"], live["excluded"]), (83, 1))
            self.assertEqual(live["top_50"], [{"host": "news.example.com", "queries": 1, "in_targets": True}])
            self.assertEqual(len(live["unseen_targets"]), 49)
            self.assertEqual(live["input_sha256"], [hashlib.sha256(raw).hexdigest()])
            for bad in (capture(items), capture(items[:-1]).replace(b"synthetic", b"live")):
                with self.assertRaises(ValueError):
                    bench["score"](bad, date_targets=targets)

    def test_nonhistorical_coverage_distinguishes_degraded_results_from_normal_empty_and_refusal(self):
        items = [attempt(key, []) for key, q in queries.items() if "reference_clock" not in q]
        items[0] = attempt(items[0]["id"], rows[0]["expected"])
        items[0]["response"]["structuredContent"]["outbound_protection"] = protection("partial")
        items[1]["response"]["structuredContent"]["outbound_protection"] = protection("refused")
        report = bench["score"](capture(items).replace(b"synthetic", b"live"))
        self.assertFalse(report["capture_complete"])
        live = report["nonhistorical"]
        self.assertTrue(live["capture_complete"])
        self.assertEqual((live["planned"], live["captured"], live["partial_responses"]), (120, 120, 1))
        self.assertEqual(live["success_rate"], 119 / 120)
        self.assertEqual(live["nonpartial_success_rate"], 118 / 120)
        gateway_success = report["calibration"]["checks"]["gateway_success"]
        self.assertEqual(gateway_success["observed"], 118 / 120)
        self.assertFalse(gateway_success["within_proposal"])
        self.assertEqual(live["nonpartial_zero_rate"], 1)
        self.assertEqual(live["zero_rate_among_successes"], 118 / 119)
        self.assertFalse(bench["score"](capture(items[:-1]))["nonhistorical"]["capture_complete"])
        items[0]["response"]["structuredContent"]["results"] = []
        invalid = bench["score"](capture(items[:1]))["nonhistorical"]
        self.assertEqual(invalid["statuses"]["invalid_response"], 1)
        self.assertEqual(invalid["successful"], 0)
        self.assertIsNone(invalid["zero_rate_among_successes"])

    def test_missing_or_contradictory_protection_is_not_success(self):
        item = attempt("general-zh-01", rows[0]["expected"])
        payload = item["response"]["structuredContent"]
        payload.pop("outbound_protection")
        report = bench["score"](capture([item]))
        self.assertEqual(report["overall"]["statuses"]["invalid_response"], 1)
        payload["outbound_protection"] = protection()
        report = bench["score"](capture([item]))
        self.assertEqual(report["overall"]["statuses"]["returned"], 1)
        payload["outbound_protection"]["engines"] = [protection("partial")["engines"][0]]
        self.assertEqual(bench["score"](capture([item]))["overall"]["statuses"],
                         {"invalid_response": 1, "not_run": 149})

    def test_native_summary_limits_match_gateway(self):
        for field, value in (("engine", " fixture"), ("category", "news "), ("reservations", 2**53),
                             ("connection_attempts", 2**53), ("result_count", 2**53), ("http_attempts", 2**53),
                             ("reason", "ok")):
            summary = protection("refused")
            summary["engines"][0][field] = value
            with self.subTest(field=field):
                self.assertIsNone(bench["protection_status"]({"outbound_protection": summary}))

    def test_same_url_different_verified_dates_do_not_transfer_provider_credit(self):
        label = next(row for row in rows if row["id"] == "strict_day-zh-01")
        target = label["expected"][0]
        publisher = runpy.run_path(str(SCRIPT.with_name("spec82-date-benchmark.test.py")))["publisher_result"]
        # Both instants fall on Nov 16 in UTC+8. Only one matches the golden UTC publication day.
        results = []
        for provider, stamp in (("baidu", "2026-11-15T17:00:00Z"), ("aliyun", "2026-11-16T01:00:00Z")):
            row = publisher(published_at=stamp, published_on=stamp[:10], precision="instant")
            row.update(url=target["url"], providers=[provider])
            for key in ("news_evidence", "spec82_evidence"):
                row[key]["evidence_url"] = target["url"]
            results.append(row)
        item = attempt(label["id"], results)
        payload = item["response"]["structuredContent"]
        payload.update(time_range="day", time_range_applied=True, time_window_strict=True,
                       evidence_policy="spec82_page_only",
                       news_verification={"window": label["window"], "evaluated_at": label["reference_clock"]},
                       provider_attempts=[{"provider": name, "status": "success"} for name in ("baidu", "aliyun")])
        for order in (results, results[::-1]):
            payload["results"] = order
            summary = bench["score"](capture([item]))["official_api"]["providers"]
            self.assertEqual(summary["baidu"]["queries_with_url_at_10"], 1)
            self.assertEqual(summary["baidu"]["queries_with_expected_at_10"], 0)
            self.assertEqual(summary["aliyun"]["queries_with_expected_at_10"], 1)
            self.assertEqual(summary["aliyun"]["queries_with_exclusive_expected_at_10"], 1)

    def test_strict_leaks_cannot_promote_or_match_a_result(self):
        label = next(row for row in rows if row["category"] == "strict_day")
        target = label["expected"][0]
        publisher = runpy.run_path(str(SCRIPT.with_name("spec82-date-benchmark.test.py")))["publisher_result"]
        verified = publisher(published_on=target["published_on"])
        verified["url"] = target["url"]
        for key in ("news_evidence", "spec82_evidence"):
            verified[key]["evidence_url"] = target["url"]
        item = attempt(label["id"], [target, verified])
        payload = item["response"]["structuredContent"]
        payload.update(time_range="day", time_range_applied=True, time_window_strict=True,
                       evidence_policy="spec82_page_only",
                       news_verification={"window": label["window"], "evaluated_at": label["reference_clock"]})
        result = bench["score"](capture([item]))
        with_leak = result
        payload["outbound_protection"] = protection("partial")
        partial = bench["score"](capture([item]))
        self.assertEqual(next(r for r in partial["outcomes"] if r["id"] == label["id"])["verified"], 1)
        self.assertEqual(partial["strict_day"]["verified_query_rate"], 0)
        self.assertEqual(partial["strict_day"]["nonverified_results"], 1)
        self.assertEqual(partial["categories"]["strict_day"]["mean_recall_at_10"], 0)
        payload["outbound_protection"] = protection()
        payload.update(degraded=True, retryable=False)
        degraded = bench["score"](capture([item]))
        evidence = next(r for r in degraded["outcomes"] if r["id"] == label["id"])
        self.assertEqual((evidence["status"], evidence["verified"]), ("degraded", 1))
        self.assertEqual(degraded["strict_day"], {"verified_query_rate": 0, "nonverified_results": 1})
        self.assertEqual(degraded["categories"]["strict_day"]["mean_recall_at_10"], 0)
        del payload["degraded"], payload["retryable"]
        self.assertEqual(next(r for r in result["outcomes"] if r["id"] == label["id"])["first_expected_rank_at_10"], 2)
        self.assertEqual(result["strict_day"], {"verified_query_rate": 1 / 30, "nonverified_results": 1})
        self.assertEqual(result["categories"]["strict_day"]["first_expected_rate"], 0)
        routed = dict(verified, providers=["aliyun", "baidu"])
        payload["provider_attempts"] = [{"provider": "aliyun", "status": "success"},
                                        {"provider": "baidu", "status": "cache_hit"}]
        payload["results"] = [dict(target, providers=["baidu"]), routed]
        providers = bench["score"](capture([item]))["official_api"]["providers"]
        self.assertEqual(providers["aliyun"]["queries_with_expected_at_10"], 1)
        self.assertEqual(providers["baidu"]["queries_with_exclusive_expected_at_10"], 0)
        payload["results"] = [target] * 10 + [routed]
        providers = bench["score"](capture([item]))["official_api"]["providers"]
        self.assertEqual(providers["aliyun"]["queries_with_url_at_10"], 0)
        del payload["provider_attempts"]
        payload["results"] = [target] * 10 + [verified]
        raw = capture([item])
        review = annotate(raw)
        for slot in review["items"][0]["results"]:
            slot["cluster"] = "same-url"
        result = bench["score"](raw, review=bench["encode"](review))
        self.assertEqual(result["review"]["first_relevant_rate"], 0)
        self.assertEqual(result["review"]["max_cluster_at_10"], 10)
        self.assertEqual(result["categories"]["strict_day"]["mean_recall_at_10"], 0)
        comparison = bench["compare"](with_leak, result)
        self.assertEqual(comparison["categories"]["strict_day"]["expected_at_10"], {"lost": 1})
        self.assertEqual(comparison["candidate"]["strict_day"]["nonverified_results"], 10)
        payload["news_verification"]["evaluated_at"] = "2000-01-01T00:00:00Z"
        result = bench["score"](capture([item]))
        self.assertEqual(result["strict_day"], {"verified_query_rate": 0, "nonverified_results": 11})

    def test_full_synthetic_failure_run_is_complete_but_scores_zero(self):
        items = [dict(q, failure="refused", elapsed_ms=i + 1) for i, q in enumerate(queries.values())]
        result = bench["score"](capture(items))
        self.assertTrue(result["capture_complete"])
        self.assertEqual(result["mode"], "synthetic")
        self.assertEqual(result["overall"]["success_rate"], 0)
        self.assertEqual(result["overall"]["p95_ms"], 143)

    def test_admission_refusal_without_engine_summary(self):
        item = attempt("general-zh-01", [])
        item["response"] = {"isError": True, "structuredContent": {
            "error": {"kind": "outbound_protection_refused"}, "retryable": False}}
        self.assertEqual(bench["score"](capture([item]))["overall"]["statuses"], {"refused": 1, "not_run": 149})

    def test_live_scores_bind_one_protection_identity_per_comparison_side(self):
        def live(*items):
            return capture(items).replace(b'"synthetic"', b'"live"')

        first = attempt("general-zh-01", [])
        base = bench["score"](live(first))
        for field in ("artifact_digest", "registry_digest", "config_digest"):
            second = attempt("general-zh-02", [])
            summary = second["response"]["structuredContent"]["outbound_protection"]
            summary[field] = "d" * 64
            for inputs in ((live(first, second),), (live(first), live(second))):
                with self.subTest(field=field, files=len(inputs)), self.assertRaises(ValueError):
                    bench["score"](*inputs)
            comparison = bench["compare"](base, bench["score"](live(second)))
            self.assertEqual(comparison["candidate"]["protection_identity"][field], "d" * 64)
            self.assertNotEqual(comparison["baseline"]["protection_identity"][field], "d" * 64)
        failed = dict(queries["general-zh-02"], failure="timeout", elapsed_ms=100)
        self.assertIsNone(bench["score"](live(failed))["protection_identity"])
        self.assertEqual(bench["score"](live(first, failed))["protection_identity"], base["protection_identity"])
        refusal = attempt("general-zh-02", [])
        refusal["response"]["isError"] = True
        payload = refusal["response"]["structuredContent"]
        payload["error"] = {"kind": "outbound_protection_refused"}
        payload["outbound_protection"] = dict(protection("refused"), config_digest="d" * 64)
        with self.assertRaises(ValueError):
            bench["score"](live(first, refusal))
        del payload["outbound_protection"]
        report = bench["score"](live(first, refusal))
        self.assertEqual(report["overall"]["statuses"]["refused"], 1)
        self.assertEqual(report["protection_identity"], base["protection_identity"])
        payload["outbound_protection"] = dict(protection(), version=2.0)
        self.assertIsNone(bench["score"](live(refusal))["protection_identity"])

    def test_multi_file_rejects_mixed_duplicate_and_historical_live(self):
        first = capture([attempt("general-zh-01", [])])
        second = capture([attempt("general-zh-02", [])])
        historical = capture([attempt(next(q["id"] for q in queries.values() if "reference_clock" in q), [])])
        for inputs in ((first, first), (first, second.replace(b"synthetic", b"replay")),
                       (first, second.replace(pin.encode(), b"0"*64)),
                       (historical.replace(b"synthetic", b"live"),)):
            with self.assertRaises(ValueError):
                bench["score"](*inputs)

    def test_invalid_inputs_produce_no_report_or_raw_data(self):
        item = attempt("general-zh-01", [])
        for raw in (capture([]).replace(b'"attempts":', b'"attempts":[],"attempts":'),
                    capture([item], "0"*64), capture([item, item]), capture([dict(item, id="private")]),
                    capture([dict(item, elapsed_ms=True)]), capture([dict(item, elapsed_ms=float("nan"))]),
                    capture([dict(item, arguments={"query": "private"})]), capture([dict(item, failure="timeout")])):
            with self.assertRaises(ValueError):
                bench["score"](raw)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "captures.json"
            path.write_bytes(capture([dict(item, id="private")]))
            result = subprocess.run([sys.executable, SCRIPT, "--captures", path], capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, b"")
            self.assertNotIn(b"private", result.stderr)

    def test_cli_quarantines_valid_record_beside_stopped_batch_marker(self):
        item = attempt("general-zh-01", [])
        raw = capture([item])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "general-zh-01.json"
            marker = root / "pending-or-stopped.json"
            path.write_bytes(raw)
            marker.write_bytes(bench["encode"]({"id": "general-zh-01", "mode": "synthetic",
                                                 "plan_sha256": pin}))
            before = {entry.name: entry.read_bytes() for entry in root.iterdir()}
            rejected = subprocess.run([sys.executable, SCRIPT, "--captures", path], capture_output=True)
            self.assertEqual(rejected.returncode, 1)
            self.assertEqual(rejected.stdout, b"")
            self.assertEqual(before, {entry.name: entry.read_bytes() for entry in root.iterdir()})

            baseline_dir = root / "baseline"
            baseline_dir.mkdir()
            baseline_path = baseline_dir / path.name
            baseline_path.write_bytes(raw)
            (baseline_dir / marker.name).write_bytes(marker.read_bytes())
            rejected_baseline = subprocess.run(
                [sys.executable, SCRIPT, "--captures", path, "--baseline-captures", baseline_path],
                capture_output=True)
            self.assertEqual(rejected_baseline.returncode, 1)
            self.assertEqual(rejected_baseline.stdout, b"")

            marker.unlink()
            accepted = subprocess.run([sys.executable, SCRIPT, "--captures", path], capture_output=True)
            self.assertEqual(accepted.returncode, 0, accepted.stderr)
            report = json.loads(accepted.stdout)
            self.assertEqual(report["overall"]["captured"], 1)
            self.assertEqual(report["overall"]["statuses"], {"empty": 1, "not_run": 149})

    def test_cli_quarantines_stopped_record_reached_through_symlink(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            stopped = root / "stopped"
            stopped.mkdir()
            path = stopped / "general-zh-01.json"
            path.write_bytes(capture([attempt("general-zh-01", [])]))
            (stopped / "pending-or-stopped.json").write_bytes(
                bench["encode"]({"id": "general-zh-01", "mode": "synthetic", "plan_sha256": pin}))
            alias_dir = root / "unlocked"
            alias_dir.mkdir()
            alias = alias_dir / path.name
            try:
                alias.symlink_to(path)
            except (NotImplementedError, OSError) as error:
                self.skipTest(f"symlinks unavailable: {type(error).__name__}")
            result = subprocess.run([sys.executable, SCRIPT, "--captures", alias], capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, b"")

    def test_cli_quarantines_stopped_record_reached_through_hardlink(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            stopped = root / "stopped"
            stopped.mkdir()
            source = stopped / "general-zh-01.json"
            source.write_bytes(capture([attempt("general-zh-01", [])]))
            (stopped / "pending-or-stopped.json").write_bytes(
                bench["encode"]({"id": "general-zh-01", "mode": "synthetic", "plan_sha256": pin}))
            alias_dir = root / "unlocked"
            alias_dir.mkdir()
            alias = alias_dir / source.name
            try:
                os.link(source, alias)
            except (NotImplementedError, OSError) as error:
                self.skipTest(f"hardlinks unavailable: {type(error).__name__}")
            result = subprocess.run([sys.executable, SCRIPT, "--captures", alias], capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, b"")


if __name__ == "__main__":
    unittest.main()
