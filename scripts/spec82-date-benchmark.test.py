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

    def test_diagnostics_preserve_publication_selectors_with_namespaces(self):
        bench = runpy.run_path(str(SCRIPT))
        html = '<meta property="article:published_time" content="2026-10-13T03:00:00Z">'
        sample = self.sample("namespaced", html, {})
        evidence = bench["evaluate"](bench["NODE"], sample, html)
        self.assertEqual(evidence["source"], 'html.meta[property="article:published_time"]')
        self.assertEqual(evidence["diagnostics"][0]["source"], evidence["source"])

    def test_policy_first_publication_keeps_original_unzoned_clock(self):
        bench = runpy.run_path(str(SCRIPT))
        html = '<meta name="firstpublishedtime" content="2026-10-13-09:00:00">'
        sample = self.sample("policy", html, {})
        sample["url"] = "https://www.gov.cn/zhengce/content/202610/content_123.htm"
        evidence = bench["evaluate"](bench["NODE"], sample, html)
        self.assertEqual(evidence["diagnostics"][0]["raw"], "2026-10-13-09:00:00")
        self.assertEqual(evidence["precision"], "unknown-timezone")
        self.assertEqual(evidence["status"], "unknown")
        self.assertIsNone(evidence["published_at"])

    def test_capture_cutoff_preserves_extraction_but_disallows_verification(self):
        sample = self.sample('scheduled', '<meta name="pubdate" content="2026-10-13T05:00:00Z">', {
            "status": "unknown", "reason": "publication_after_capture",
            "publication": {"published_on": "2026-10-13", "published_at": "2026-10-13T05:00:00.000Z", "precision": "instant"},
        })
        sample["now"] = "2026-10-13T06:00:00Z"
        result = self.run_benchmark([sample])
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual((report["dates_correct"], report["status_correct"], report["reasons_correct"],
                          report["false_verified"]), (1, 1, 1, 0))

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
        self.assertEqual(report["coverage"]["unique_snapshots"], 4)
        self.assertEqual(report["coverage"]["duplicate_snapshots"], [
            {"sample_ids": ["published", "false-verified"], "publication_labels_differ": True}])
        self.assertEqual(report["coverage"]["by_host"]["publisher.example"], {"pages": 5, "dated": 2, "correct": 1})
        self.assertEqual(report["status_correct"], 3)
        self.assertEqual(report["reason_denominator"], 3)
        self.assertEqual(report["reasons_correct"], 2)
        self.assertEqual(report["false_verified"], 1)
        self.assertEqual(report["verified_without_reference_date"], 1)
        self.assertEqual(report["unscored_publications"], 3)
        self.assertEqual(report["dates_missing"], 1)
        self.assertEqual(report["dates_rejected"], 0)
        self.assertEqual(report["dates_mismatched"], 0)
        self.assertEqual(report["outcomes"][-1]["reason"], "conflicting_evidence")
        self.assertFalse(report["outcomes"][-2]["reason_match"])

    def test_wrong_date_and_conflicting_evidence_are_not_missing_dates(self):
        publication = {"published_on": "2026-10-12", "published_at": None, "precision": "day"}
        expected = {"status": "out_of_window", "publication": publication}
        today = '<meta name="pubdate" content="2026-10-13">'
        result = self.run_benchmark([
            self.sample("wrong", today, expected),
            self.sample("conflict", '<meta name="pubdate" content="2026-10-12">' + today, expected),
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual([row["extraction"] for row in report["outcomes"]], ["mismatch", "rejected"])
        self.assertEqual(report["mismatches_by_field"], {"published_on": 1, "precision": 0, "published_at": 0})
        self.assertNotIn("mismatch_field", report["outcomes"][1])
        self.assertEqual((report["dates_missing"], report["dates_mismatched"], report["dates_rejected"]), (0, 1, 1))
        self.assertEqual((report["false_verified"], report["verified_without_reference_date"]), (1, 0))
        self.assertEqual(report["date_denominator"], 2)
        self.assertEqual(report["date_accuracy"], 0)

    def test_same_day_does_not_hide_precision_or_instant_mismatches(self):
        day = {"published_on": "2026-10-13", "published_at": None, "precision": "day"}
        instant = {**day, "published_at": "2026-10-13T01:00:00.000Z", "precision": "instant"}
        result = self.run_benchmark([
            self.sample("precision", '<meta name="pubdate" content="2026-10-13 09:00">',
                        {"status": "verified", "publication": day}),
            self.sample("time", '<meta name="pubdate" content="2026-10-13T02:00:00Z">',
                        {"status": "verified", "publication": instant}),
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["mismatches_by_field"], {"published_on": 0, "precision": 1, "published_at": 1})
        self.assertEqual([row["mismatch_field"] for row in report["outcomes"]], ["precision", "published_at"])
        self.assertEqual((report["dates_mismatched"], report["date_accuracy"]), (2, 0))

    def test_coverage_distinguishes_unlabelled_domains_and_wechat(self):
        publication = {"published_on": "2026-10-13", "published_at": None, "precision": "day"}
        samples = []
        for i, host in enumerate(["www.publisher.example", "publisher.example", "mp.weixin.qq.com", "other.example"]):
            sample = self.sample(str(i), "<article></article>", {
                "status": "unknown", "publication": None if i == 3 else publication})
            sample["url"] = f"https://{host}/s/{i}"
            samples.append(sample)
        result = self.run_benchmark(samples)
        self.assertEqual(result.returncode, 0, result.stderr)
        coverage = json.loads(result.stdout)["coverage"]
        self.assertEqual((coverage["hosts"], coverage["dated_hosts"], coverage["wechat_dated_pages"]), (3, 2, 1))
        self.assertEqual(coverage["unique_snapshots"], 1)
        self.assertEqual(coverage["unique_dated_snapshots"], 1)
        self.assertEqual(coverage["duplicate_snapshots"][0]["sample_ids"], ["0", "1", "2", "3"])

    def test_frozen_host_accuracy_excludes_other_hosts_and_undated_pages(self):
        coverage = runpy.run_path(str(SCRIPT))["host_coverage"]
        path = self.directory / "hosts.json"
        path.write_text(json.dumps(["www.publisher.example"] + [f"other{i}.example" for i in range(49)]))
        stats = {"publisher.example": dict(pages=21, dated=20, correct=19),
                 "other0.example": dict(pages=1, dated=0, correct=0),
                 "sub.publisher.example": dict(pages=100, dated=100, correct=100),
                 "mp.weixin.qq.com": dict(pages=2, dated=2, correct=0)}
        result = coverage(path, stats)
        self.assertEqual(result["dated_target_hosts"], 1)
        self.assertEqual(result["target_sample"], dict(pages=22, excluded_pages=102, date_denominator=20,
                                                       dates_correct=19, date_accuracy=.95,
                                                       date_accuracy_at_least_95_percent=True))
        stats["publisher.example"]["correct"] = 18
        self.assertFalse(coverage(path, stats)["target_sample"]["date_accuracy_at_least_95_percent"])
        del stats["publisher.example"]
        empty = coverage(path, stats)["target_sample"]
        self.assertIsNone(empty["date_accuracy"])
        self.assertFalse(empty["date_accuracy_at_least_95_percent"])

    def test_wechat_header_through_offline_snapshot_scoring(self):
        html = ('<div id="js_article"><div id="img-content"><h1 id="activity-name">政策发布</h1>'
                '<div id="meta_content"><em id="publish_time">2026-10-13</em></div>'
                '<div id="js_content">公开正文</div></div></div>')
        sample = self.sample("wechat", html, {"status": "verified", "publication": {
            "published_on": "2026-10-13", "published_at": None, "precision": "day"}})
        sample["url"] = "https://mp.weixin.qq.com/s/synthetic-article"
        result = self.run_benchmark([sample])
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["coverage"]["by_host"]["mp.weixin.qq.com"], {"pages": 1, "dated": 1, "correct": 1})
        self.assertEqual(report["coverage"]["wechat_dated_articles"], 1)
        self.assertEqual(report["coverage"]["wechat_dates_correct"], 1)
        self.assertEqual(report["status_correct"], 1)
        self.assertNotIn("公开正文", str(report))

    def test_wechat_article_coverage_excludes_profiles_and_aliases_but_counts_misses(self):
        samples = []
        for i, url in enumerate(["https://mp.weixin.qq.com/profile", "https://www.mp.weixin.qq.com/s/a",
                                 "http://mp.weixin.qq.com/s/b", "https://mp.weixin.qq.com/s/c_d-1"]):
            sample = self.sample(str(i), "<article></article>", {"status": "unknown", "publication": {
                "published_on": "2026-10-13", "published_at": None, "precision": "day"}})
            sample["url"] = url
            samples.append(sample)
        result = self.run_benchmark(samples)
        self.assertEqual(result.returncode, 0, result.stderr)
        coverage = json.loads(result.stdout)["coverage"]
        self.assertEqual(coverage["wechat_dated_pages"], 4)
        self.assertEqual(coverage["wechat_dated_articles"], 1)
        self.assertEqual(coverage["wechat_dates_correct"], 0)

    def test_batch_labels_require_review_and_preserve_the_input_population(self):
        sample = self.sample("article", '<meta name="pubdate" content="2026-10-13">', {})
        doc = {k: sample[k] for k in ("snapshot", "retrieved_at", "sha256")}
        doc.update(canonical_url=sample["url"], page_url=sample["url"], body="private text",
                   document_id=hashlib.sha256(sample["url"].encode()).hexdigest())
        batch = self.directory / "private.batch.json"
        batch.write_text(json.dumps({"version": 1, "documents": [doc]}))
        command = [sys.executable, str(SCRIPT), "--batch", str(batch)]
        raw = subprocess.check_output(command, timeout=15)
        self.assertNotIn(b"private text", raw)
        labels = json.loads(raw)
        row = labels["samples"][0]
        self.assertEqual(row["expected"], {"publication": None, "status": None})
        path = self.directory / "labels.json"
        path.write_bytes(raw)
        self.assertNotEqual(subprocess.run(command + [str(path)], capture_output=True, timeout=15).returncode, 0)
        row["expected"] = {"status": "verified", "publication": {
            "published_on": "2026-10-13", "published_at": None, "precision": "day"}}
        path.write_text(json.dumps(labels))
        hosts = self.directory / "hosts.json"
        names = ["www.publisher.example"] + [f"other{i}.example" for i in range(49)]
        hosts.write_text(json.dumps(names))
        report = json.loads(subprocess.check_output(command + [str(path), "--target-hosts", str(hosts)], timeout=15))
        self.assertTrue(report["date_accuracy_at_least_95_percent"])
        self.assertEqual(report["coverage"]["dated_target_hosts"], 1)
        self.assertEqual(report["coverage"]["target_sample"]["date_accuracy"], 1)
        self.assertEqual(len(report["coverage"]["missing_dated_target_hosts"]), 49)
        self.assertEqual(report["coverage"]["pages_short_of_200"], 199)
        hosts.write_text(json.dumps(names[:-1] + ["publisher.example"]))
        bench = runpy.run_path(str(SCRIPT))
        with self.assertRaises(ValueError):
            bench["host_coverage"](hosts, {})
        row["url"] += "/changed"
        path.write_text(json.dumps(labels))
        with self.assertRaises(ValueError):
            bench["score"](path, "node", batch)
        (self.directory / doc["snapshot"]).write_text("changed")
        with self.assertRaises(ValueError):
            bench["label_template"](batch)

    def test_multiple_runs_bind_every_label_and_select_earliest_capture_per_page(self):
        bench = runpy.run_path(str(SCRIPT))

        def run(name, hour, hosts, html):
            directory = self.directory / name
            directory.mkdir()
            batch = directory / "run.batch.json"
            labels = directory / "labels.json"
            documents = []
            for host in hosts:
                url = f"https://{host}/article"
                page = directory / (host + ".html")
                page.write_bytes(html)
                documents.append(dict(page_url=url, canonical_url=url, snapshot=page.name,
                                      document_id=hashlib.sha256(url.encode()).hexdigest(),
                                      sha256=hashlib.sha256(html).hexdigest(),
                                      retrieved_at=f"2026-10-13T{hour}:00:00Z"))
            batch.write_text(json.dumps(dict(version=1, documents=documents)))
            template = bench["label_template"](batch)
            for row in template["samples"]:
                row["expected"] = {"status": "verified", "publication": {
                    "published_on": "2026-10-13", "published_at": None, "precision": "day"}}
            labels.write_text(json.dumps(template))
            return batch, labels

        early = run("first", "03", ["publisher.example"], b"<article>no date</article>")
        late = run("second", "04", ["publisher.example", "mp.weixin.qq.com"],
                   b'<meta name="pubdate" content="2026-10-13">')
        command = [sys.executable, str(SCRIPT), "--reviewed-batch", *late, "--reviewed-batch", *early]
        report = json.loads(subprocess.check_output(command, timeout=30))
        self.assertEqual(report, bench["score_batches"]([early, late], "node"))
        self.assertEqual((report["page_count"], report["repeat_captures"], report["date_accuracy"]), (2, 1, 0.5))
        self.assertEqual(report["coverage"]["wechat_dated_pages"], 1)
        self.assertEqual({row["batch_sha256"] for row in report["outcomes"]},
                         {hashlib.sha256(path.read_bytes()).hexdigest() for path in (early[0], late[0])})
        self.assertEqual([row["selected"] for row in report["batches"]], [1, 1])
        conflicting = run("third", "04", ["publisher.example"], b"<article>different</article>")
        with self.assertRaisesRegex(ValueError, "conflicting"):
            bench["score_batches"]([early, late, conflicting], "node")
        with self.assertRaisesRegex(ValueError, "duplicate batch"):
            bench["score_batches"]([early, early], "node")
        (late[0].parent / "publisher.example.html").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "digest"):
            bench["score_batches"]([early, late], "node")

    def test_pooled_review_freezes_targets_and_deduplicates_before_labelling(self):
        hosts = self.directory / "targets.json"
        targets = ["publisher.example"] + [f"h{i}.example" for i in range(49)]
        hosts.write_text(json.dumps(targets))
        batches = []
        for index, hour in enumerate(("05", "03")):
            folder = self.directory / str(index)
            folder.mkdir()
            documents = []
            for host in (["publisher.example", "mp.weixin.qq.com"] if not index else ["publisher.example"]):
                url = f"https://{host}/s/article"
                body = b'<meta name="pubdate" content="2026-10-13">' if not index else b"<p>no date</p>"
                (folder / "page.html").write_bytes(body)
                documents.append(dict(canonical_url=url, page_url=url, snapshot="page.html",
                                      retrieved_at=f"2026-10-13T{hour}:00:00Z", sha256=hashlib.sha256(body).hexdigest(),
                                      document_id=hashlib.sha256(url.encode()).hexdigest()))
            batch = folder / "run.batch.json"
            batch.write_text(json.dumps(dict(version=1, documents=documents)))
            batches.append(batch)
        base = [sys.executable, "-B", SCRIPT, "--target-hosts", hosts]
        command = [*base, "--pool-batch", batches[0], "--pool-batch", batches[1]]
        template = json.loads(subprocess.check_output(command, timeout=30))
        self.assertEqual(template, json.loads(subprocess.check_output(
            [*base, "--pool-batch", batches[1], "--pool-batch", batches[0]], timeout=30)))
        coverage = template["coverage_before_review"]
        self.assertEqual((coverage["pages"], coverage["wechat_articles"], len(coverage["missing_targets"])),
                         (2, 1, 49))
        self.assertEqual(template["repeat_captures"], 1)
        self.assertNotIn("no date", str(template))
        labels = self.directory / "review.json"
        for row in template["samples"]:
            self.assertIsNone(row["expected"]["status"])
            row["expected"] = {"status": "verified", "publication": {
                "published_on": "2026-10-13", "published_at": None, "precision": "day"}}
        labels.write_text(json.dumps(template))
        report = json.loads(subprocess.check_output([*command, labels], timeout=30))
        self.assertEqual((report["reviewed_pages"], report["dates_correct"]), (2, 1))
        self.assertEqual(report["coverage"]["wechat_dates_correct"], 1)
        self.assertEqual(report["coverage"]["by_host"]["publisher.example"]["correct"], 0)
        def reject(*args):
            result = subprocess.run(args, capture_output=True, timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(result.stdout)
        reject(sys.executable, SCRIPT, labels)
        reject(*base, "--pool-batch", batches[0], labels)
        reject(*command, "--pool-batch", batches[0])
        hosts.write_text(json.dumps(list(reversed(targets))))
        reject(*command, labels)
        hosts.write_text(json.dumps(targets))
        template["samples"].pop()
        labels.write_text(json.dumps(template))
        reject(*command, labels)

    def test_invalid_human_labels_are_rejected_before_extraction(self):
        validate = runpy.run_path(str(SCRIPT))["validate_label"]
        for day, stamp, precision in [("2026-02-29", None, "day"), ("2026-13", None, "month"),
                                      ("20261013", None, "day"), ("2026-10-13", "invalid", "instant"),
                                      ("2026-10-13", "2026-10-12T17:00:00.000Z", "instant")]:
            with self.assertRaises(ValueError):
                validate({"window": "calendar_today", "expected": {"status": "unknown", "publication": {
                    "published_on": day, "published_at": stamp, "precision": precision}}})

    def test_window_labels_respect_capture_cutoff_and_beijing_midnight(self):
        validate = runpy.run_path(str(SCRIPT))["validate_label"]
        day = dict(published_on="2026-10-13", precision="day", published_at=None)
        instant = dict(published_on="2026-10-12", precision="instant", published_at="2026-10-12T16:00:00.000Z")
        def label(publication, status="verified", window="calendar_today", captured="2026-10-12T16:00:00Z"):
            return validate(dict(window=window, retrieved_at=captured, now="2026-10-13T01:00:00Z",
                                 expected=dict(publication=publication, status=status)))
        label(day)
        label(instant)
        label(dict(day, published_on="2026-10-12"), "out_of_window")
        label(dict(instant, published_at="2026-10-12T01:00:00.000Z"), window="rolling_24h")
        label(dict(instant, published_at="2026-10-12T00:59:59.999Z"), "out_of_window", "rolling_24h")
        for publication in (day, instant):
            with self.assertRaises(ValueError):
                label(publication, captured="2026-10-12T15:59:59Z")
            with self.assertRaises(ValueError):
                label(publication, "out_of_window")
        for status in ("verified", "out_of_window"):
            with self.assertRaises(ValueError):
                label(day, status, "rolling_24h")
            with self.assertRaises(ValueError):
                label(None, status)
            with self.assertRaises(ValueError):
                label(dict(day, precision="month", published_on="2026-10"), status)

    def test_refuses_changed_snapshot_instead_of_dropping_it_from_denominator(self):
        sample = self.sample("changed", "<article></article>", {"status": "unknown", "publication": None})
        (self.directory / sample["snapshot"]).write_text("<article>changed</article>", encoding="utf-8")
        result = self.run_benchmark([sample])
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b"")

    def test_current_strict_latency_uses_the_full_frozen_plan_and_preserves_failed_timings(self):
        bench = runpy.run_path(str(SCRIPT))
        plan = bench["CURRENT_PLAN"].read_bytes()
        queries = json.loads(plan)["queries"]
        self.assertEqual(len(queries), 30)
        self.assertEqual(sum(q["arguments"]["language"] == "zh-CN" for q in queries), 21)
        protection = {"version": 2, "enabled": True, "contract": "wag.outbound.v2", "engines": [],
                      "artifact_digest": "a" * 64, "registry_digest": "b" * 64, "config_digest": "c" * 64,
                      "status": "complete", "retryable": True}
        start = "2026-10-13T04:00:00Z"
        end = "2026-10-13T04:00:30Z"
        items = []
        for i, row in enumerate(queries):
            payload = dict(query=row["arguments"]["query"], results=[publisher_result()] if i < 24 else [],
                           time_range="day", time_window_strict=True, time_range_applied=True, retryable=True,
                           outbound_protection=dict(protection), evidence_policy="spec82_page_only",
                           news_verification={"window": "calendar_today", "evaluated_at": start})
            items.append(dict(row, started_at=start, finished_at=end, elapsed_ms=100,
                              response={"structuredContent": payload}))
        items[-1].pop("response")
        items[-1].update(elapsed_ms=30000, failure="timeout")
        items[-2]["elapsed_ms"] = 15000

        def encode(rows, mode="live"):
            return json.dumps(dict(attempts=rows, mode=mode, plan_sha256=bench["CURRENT_PIN"])).encode()

        def score(*records):
            return bench["score_strict_bytes"](plan, records)

        result = score(encode(items[:20]), encode(items[20:]))
        self.assertEqual(len(result["input_sha256"]), 2)
        self.assertTrue(result["thresholds_met"])
        self.assertEqual(result["latency"], dict(timed=30, max_ms=15000, p95_ms=15000, within_proposal=True,
                                                 nonempty_timed=24, nonempty_p95_ms=100,
                                                 verified_timed=24, verified_p95_ms=100))
        self.assertEqual(result["statuses"], {"returned": 24, "empty": 5, "timeout": 1})
        self.assertIsNone(score(encode(items[:29]))["latency"]["within_proposal"])
        self.assertIsNone(score(encode(items, "synthetic"))["latency"]["within_proposal"])
        failed = [dict(items[-1], **q) for q in queries]
        failed_latency = score(encode(failed))["latency"]
        for key in ("within_proposal", "nonempty_p95_ms", "verified_p95_ms"):
            self.assertIsNone(failed_latency[key])
        leaked = json.loads(encode(items))["attempts"]
        leaked[0]["response"]["structuredContent"]["results"] = [{}]
        timings = score(encode(leaked))["latency"]
        self.assertEqual((timings["nonempty_timed"], timings["verified_timed"]), (24, 23))
        first = items[0]["response"]["structuredContent"]
        first["provider_attempts"] = [dict(provider="baidu", status="rate_limited", diagnostic="private")]
        stopped = score(encode(items))
        self.assertFalse(stopped["thresholds_met"])
        self.assertEqual(stopped["latency"]["nonempty_timed"], 23)
        self.assertNotIn("private", str(stopped))
        self.assertEqual(stopped["outcomes"][0]["provider_statuses"], {"baidu": "rate_limited"})
        del first["provider_attempts"]
        first.update(failure_classes={"captcha": 0}, unresponsive_engines=[["private", "暂停服务: 验证码"]])
        stopped = score(encode(items))
        self.assertFalse(stopped["thresholds_met"])
        self.assertEqual(stopped["queries_with_verified"], 23)
        self.assertEqual(stopped["outcomes"][0]["verified"], 1)
        self.assertEqual(stopped["latency"]["verified_timed"], 23)
        self.assertNotIn("private", str(stopped))
        del first["failure_classes"], first["unresponsive_engines"]
        first["reason"] = "access_denied"
        stopped = score(encode(items))
        self.assertFalse(stopped["thresholds_met"])
        self.assertEqual(stopped["queries_with_verified"], 23)
        del first["reason"]
        for classification in ("access_denied", "forbidden"):
            first["failure_classes"] = {classification: 1}
            stopped = score(encode(items))
            self.assertFalse(stopped["thresholds_met"])
            self.assertEqual(stopped["queries_with_verified"], 23)
        del first["failure_classes"]
        first["unresponsive_engines"] = [["private", "Access denied"]]
        stopped = score(encode(items))
        self.assertFalse(stopped["thresholds_met"])
        self.assertEqual(stopped["queries_with_verified"], 23)
        del first["unresponsive_engines"]
        items[-2]["elapsed_ms"] += 1
        self.assertFalse(score(encode(items))["latency"]["within_proposal"])
        for records in ((encode(items), encode(items[:1])), (encode(items[:1]), encode(items[1:], "synthetic"))):
            with self.assertRaises(ValueError):
                score(*records)
        for bad in (True, None, -1, float("inf")):
            with self.assertRaises(ValueError):
                score(encode([dict(items[0], elapsed_ms=bad)]))
        with self.assertRaises(ValueError):
            score(encode([dict(items[0], started_at=end, finished_at=start)]))
        items[0]["response"]["structuredContent"]["news_verification"]["evaluated_at"] = "2026-10-12T04:00:00Z"
        stale = score(encode(items))
        self.assertFalse(stale["thresholds_met"])
        self.assertEqual(stale["queries_with_verified"], 23)
        self.assertEqual(stale["nonverified_results"], 1)
        self.assertEqual(stale["outcomes"][0]["status"], "invalid_response")
        self.assertTrue(stale["outcomes"][0]["evaluation_day_mismatch"])

    def test_strict_query_scoring_keeps_denominator_and_detects_unverified_results(self):
        plan = self.directory / "strict-plan.json"
        captures = self.directory / "strict-captures.json"
        queries = [{"id": str(index), "arguments": {
            "query": f"publisher query {index}", "time_range": "day", "time_window_strict": True,
            "news_mode": "verified", "news_window": "calendar_today",
        }} for index in range(5)]
        plan.write_text(json.dumps({"queries": queries}), encoding="utf-8")
        digest = hashlib.sha256(plan.read_bytes()).hexdigest()

        def capture(attempts, plan_sha=digest, **metadata):
            captures.write_text(json.dumps({"plan_sha256": plan_sha, "attempts": attempts, **metadata}), encoding="utf-8")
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
        self.assertEqual(report["diagnostics"], {"results": 4, "invalid_results": 4,
                         "issues": {"provider": 4, "cluster_representative": 4}, "complete_rate": 0})

        self.assertEqual(report["mode"], "unspecified")
        live = json.loads(json.dumps(complete))
        summary = {"version": 2, "enabled": True, "contract": "wag.outbound.v2", "engines": [],
                   "artifact_digest": "a" * 64, "registry_digest": "b" * 64, "config_digest": "c" * 64,
                   "status": "complete", "retryable": True}
        for item in live[:4]:
            item["response"]["structuredContent"]["outbound_protection"] = dict(summary)
        result = json.loads(capture(live, mode="live").stdout)["strict_day"]
        self.assertEqual(result["mode"], "live")
        self.assertTrue(result["thresholds_met"])
        self.assertEqual(result["protection_identity"]["artifact_digest"], "a" * 64)
        replay = json.loads(capture(live, mode="replay").stdout)["strict_day"]
        self.assertEqual(replay["protection_identity"], result["protection_identity"])
        first = live[0]["response"]["structuredContent"]
        first["outbound_protection"]["config_digest"] = "d" * 64
        self.assertNotEqual(capture(live, mode="live").returncode, 0)
        self.assertNotEqual(capture(live, mode="replay").returncode, 0)
        first["outbound_protection"] = {"status": "complete"}
        replay = json.loads(capture(live, mode="replay").stdout)["strict_day"]
        self.assertEqual(replay["nonverified_results"], 1)
        self.assertFalse(replay["thresholds_met"])
        for invalid in ({"status": "complete"}, dict(summary, retryable=False), None):
            if invalid is None:
                del first["outbound_protection"]
            else:
                first["outbound_protection"] = invalid
            result = json.loads(capture(live, mode="live").stdout)["strict_day"]
            self.assertFalse(result["thresholds_met"])
            self.assertEqual(result["outcomes"][0]["status"], "invalid_response")
            self.assertEqual(result["nonverified_results"], 1)
            self.assertEqual(result["verified_query_rate"], 0.6)

        payload = complete[0]["response"]["structuredContent"]
        payload["outbound_protection"] = {"status": "partial"}
        report = score(complete)
        self.assertEqual(report["verified_query_rate"], 0.6)
        self.assertEqual(report["outcomes"][0]["verified"], 1)
        self.assertFalse(report["thresholds_met"])
        del payload["outbound_protection"]
        for key, value in (("degraded", 1), ("retryable", "false")):
            payload[key] = value
            report = score(complete)
            self.assertEqual(report["outcomes"][0]["status"], "invalid_response")
            self.assertEqual(report["nonverified_results"], 1)
            self.assertFalse(report["thresholds_met"])
            del payload[key]
        for key, value in (("degraded", True), ("retryable", False), ("reason", "access_denied")):
            payload[key] = value
            report = score(complete)
            self.assertEqual(report["outcomes"][0]["status"], "degraded")
            self.assertEqual(report["outcomes"][0]["verified"], 1)
            self.assertEqual(report["verified_query_rate"], 0.6)
            self.assertFalse(report["thresholds_met"])
            del payload[key]
        payload["results"] = [verified, {**verified, "spec82_evidence": {"status": "claimed", "evidence_level": "E4"}}]
        report = score(complete)
        self.assertEqual(report["verified_query_rate"], 0.8)
        self.assertEqual(report["nonverified_results"], 1)
        self.assertFalse(report["thresholds_met"])

        for status in ("rate_limited", "budget_clock_regression", "budget_storage_error"):
            payload["provider_attempts"] = [{"provider": "baidu", "status": status}]
            report = score(complete)
            self.assertEqual(report["verified_query_rate"], 0.6)
            self.assertEqual(report["nonverified_results"], 1)
        del payload["provider_attempts"]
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
        self.assertEqual(score_attempt(arguments, attempt), ("returned", 1, 0, 0))
        payload["results"] = [
            {**verified, "url": "https://publisher.example/unrelated"},
            {**verified, "news_evidence": {**verified["news_evidence"], "published_on": "2026-10-12"}},
            publisher_result(published_on="2026-10-12", published_at="2026-10-12T03:59:59Z", precision="instant"),
            publisher_result(published_at="2026-10-13T04:00:01Z", precision="instant"),
            publisher_result(published_at="2026-10-13T02:00:00", precision="instant"),
            publisher_result(),
        ]
        self.assertEqual(score_attempt(arguments, attempt), ("returned", 0, 6, 0))

    def test_only_publication_selectors_at_their_actual_level_count_as_verified(self):
        bench = runpy.run_path(str(SCRIPT))
        rows = []
        for source, level in [('html.jsonld[2].datePublished', 'E1'), ('html.time[pubdate]', 'E2'),
                              ('html.jsonld[2].dateCreated', 'E1'), ('html.meta[name="DC.date"]', 'E1'),
                              ('html.chinese.publication_label', 'E1'), ('html.meta[name="pubdate"]', 'E2'),
                              ('html.unknown', 'E2'), (['html.jsonld[2].datePublished'], 'E1')]:
            row = publisher_result()
            row["date_level"] = row["spec82_evidence"]["evidence_level"] = level
            row["news_evidence"]["source"] = row["spec82_evidence"]["source"] = source
            rows.append(row)
        now = bench["instant"]("2026-10-13T04:00:00Z")
        self.assertEqual(bench["verified_flags"](rows, "calendar_today", now), [True, True] + [False] * 6)

    def test_strict_results_reject_conflicting_page_identity_and_contradictory_conflict_lists(self):
        bench = runpy.run_path(str(SCRIPT))
        row = publisher_result()
        row.update(source={"url": row["url"]}, final_url=row["url"])
        rows = [row, dict(row, final_url="https://other.example/"),
                dict(row, source={"url": "https://other.example/"})]
        for key in ("spec82_evidence", "news_evidence"):
            for extra in ({"reason": "conflicting_evidence"}, {"conflicts": [{"source": "html.time[pubdate]"}]}):
                rows.append({**row, key: {**row[key], **extra}})
        now = bench["instant"]("2026-10-13T04:00:00Z")
        self.assertEqual(bench["verified_flags"](rows, "calendar_today", now), [True] + [False] * 6)

    def test_full_review_url_batch_is_split_at_the_bridge_limit_without_dropping_urls(self):
        bench = runpy.run_path(str(SCRIPT))
        urls = tuple(f"https://news.example/article/{i}?utm_source={'x' * 420}#top" for i in range(3000))
        normalized = bench["local_urls"](urls)
        self.assertEqual(normalized, {url: f"https://news.example/article/{i}" for i, url in enumerate(urls)})
        with self.assertRaisesRegex(ValueError, "oversized publisher URL"):
            bench["local_urls"](("https://news.example/" + "x" * 1_100_000,))

    def test_local_index_preserves_original_proof_on_canonical_result(self):
        bench = runpy.run_path(str(SCRIPT))
        def local(raw, observed="2026-10-14T04:00:00Z", **dates):
            row = publisher_result(**dates)
            row.update(provider="local_index", engine="local_index", retrieved_at=observed,
                       source={"url": row["url"], "search_engine": "local_index"})
            for key in ("news_evidence", "spec82_evidence"):
                row[key]["evidence_url"] = raw
                row[key]["checked_at"] = observed
            return row
        url = "https://publisher.example/report"
        raw = url + "?utm_source=archive#intro"
        rows = [local(raw), local(url + "?id=2"), local(url + "/other"), local("https://other.example/report"),
                local("https://user@publisher.example/report"), dict(local(raw), engine="other"),
                dict(local(raw), source={}), local(raw), local(raw)]
        rows[-2]["news_evidence"]["evidence_url"] = url
        rows[-1]["spec82_evidence"]["conflict_count"] = False
        self.assertEqual(bench["verified_flags"](rows, "calendar_today", bench["instant"]("2026-10-13T04:00:00Z")),
                         [True] + [False] * 8)
        precise = dict(precision="instant", published_at="2026-10-13T01:00:00Z")
        rows = [local(url), local(url, "2026-10-12T16:00:00Z"), local(raw, precise["published_at"], **precise),
                local(url, "2026-10-12T15:59:59Z"), local(raw, "2026-10-13T00:59:59Z", **precise),
                local(url, None), local(url, "invalid"), local(url, "9999-12-31T23:00:00Z"),
                dict(local(url), provider="other"), local(url), local(raw)]
        rows[-2]["news_evidence"].pop("checked_at")
        rows[-1]["spec82_evidence"]["checked_at"] = "2026-10-13T04:00:00Z"
        self.assertEqual(bench["verified_flags"](rows, "calendar_today", bench["instant"]("2026-10-13T04:00:00Z")),
                         [True] * 3 + [False] * 8)

    def test_failed_envelopes_never_contribute_verified_hits(self):
        score = runpy.run_path(str(SCRIPT))["score_attempt"]
        args = {"query": "test", "news_window": "calendar_today", "time_window_strict": True}
        payload = {"query": "test", "time_range": "day", "time_window_strict": True,
                   "time_range_applied": True, "evidence_policy": "spec82_page_only",
                   "news_verification": {"window": "calendar_today", "evaluated_at": "2026-10-13T04:00:00Z"},
                   "results": [publisher_result()]}
        for status, extra, envelope in [
            ("refused", {"outbound_protection": {"status": "refused"}}, {}),
            ("unfinished", {"outbound_protection": {"status": "unfinished"}}, {}),
            ("refused", {"error": {"kind": "outbound_protection_refused"}}, {"isError": True}),
            ("invalid_response", {"outbound_protection": None}, {}),
            ("invalid_response", {"status": 429, "http_status": 200}, {}),
            ("invalid_response", {"blocked_reason": "lock_busy"}, {}),
            ("invalid_response", {}, {"content": [{"type": "text", "text": '{"error":{"kind":"captcha"}}'}]}),
            ("invalid_response", {}, {"isError": 0}), ("tool_error", {"error": {}}, {}),
        ]:
            attempt = {"arguments": args, "response": {"structuredContent": {**payload, **extra}, **envelope}}
            self.assertEqual(score(args, attempt), (status, 0, 1, 0))
        partial = dict(payload, outbound_protection={"status": "partial"}, results=[])
        self.assertEqual(score(args, {"arguments": args, "response": {"structuredContent": partial}}),
                         ("invalid_response", 0, 0, 0))
        with self.assertRaises(ValueError):
            score(args, dict(attempt, arguments=dict(args, time_window_strict=1)))

    def test_strict_verification_rejects_normalized_invalid_timestamps(self):
        benchmark = runpy.run_path(str(SCRIPT))
        now = benchmark["instant"]("2026-10-13T04:00:00Z")
        for stamp in ("2026-10-13T03:00:00+00:60", "2026-10-13X03:00:00Z",
                      "2026-10-13T03:00:00+00:00:30", "2026-10-13T03:00.5Z"):
            with self.subTest(stamp=stamp):
                self.assertIsNone(benchmark["instant"](stamp))
                row = publisher_result(published_at=stamp, precision="instant")
                self.assertFalse(benchmark["verified_result"](row, "calendar_today", now))
        for stamp in ("2026-10-13T12:00+0800", "2026-10-13 12:00:00+08:00", "2026-10-13t04:00:00z"):
            self.assertEqual(benchmark["instant"](stamp), now)

    def test_instant_requires_utc_publication_day_even_across_beijing_midnight(self):
        benchmark = runpy.run_path(str(SCRIPT))
        now = benchmark["instant"]("2026-10-13T01:00:00+08:00")
        for window in ("calendar_today", "rolling_24h"):
            expected_by_day = {"2026-10-12": True, "2026-10-13": False}
            for day, expected in expected_by_day.items():
                with self.subTest(window=window, day=day):
                    row = publisher_result(published_on=day, published_at="2026-10-12T16:30:00.000Z",
                                           precision="instant")
                    self.assertEqual(benchmark["verified_result"](row, window, now), expected)

    def test_golden_replay_binds_the_reference_clock_and_scores_annotated_publisher_separately(self):
        score_strict = runpy.run_path(str(SCRIPT))["score_strict_queries"]
        verified = publisher_result()
        labels = [{"id": str(index), "category": "strict_day", "query": f"publisher query {index}",
                   "window": "calendar_today", "reference_clock": "2026-10-13T12:00:00+08:00",
                   "expected": [{"url": verified["url"] if index != 1 else "https://publisher.example/other",
                                 "published_on": verified["published_on"]}]} for index in range(3)]
        golden = self.directory / "golden.json"
        golden.write_text(json.dumps({"queries": labels}), encoding="utf-8")
        queries = [{"id": label["id"], "arguments": {
            "query": label["query"], "time_range": "day", "time_window_strict": True,
            "news_mode": "verified", "news_window": label["window"],
        }} for label in labels]
        plan = self.directory / "strict-plan.json"
        plan.write_text(json.dumps({"queries": queries, "golden_plan_sha256": hashlib.sha256(golden.read_bytes()).hexdigest()}),
                        encoding="utf-8")
        attempts = [{**row, "response": {"structuredContent": {
            "query": row["arguments"]["query"], "time_range": "day", "time_window_strict": True,
            "time_range_applied": True, "evidence_policy": "spec82_page_only",
            "news_verification": {"window": "calendar_today", "evaluated_at": f"2026-10-13T04:00:0{int(row['id'] == '2')}Z"},
            "results": [verified],
        }}} for row in queries]
        captures = self.directory / "strict-captures.json"
        captures.write_text(json.dumps({"plan_sha256": hashlib.sha256(plan.read_bytes()).hexdigest(), "attempts": attempts}),
                            encoding="utf-8")

        report = score_strict(plan, captures, golden)
        self.assertEqual(report["queries_with_verified"], 2)
        self.assertEqual(report["queries_with_verified_expected"], 1)
        self.assertEqual(report["nonverified_results"], 1)
        self.assertEqual(report["outcomes"][2]["status"], "invalid_response")
        self.assertTrue(score_strict(plan, captures)["thresholds_met"])
        golden.write_text(golden.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "golden file digest"):
            score_strict(plan, captures, golden)


if __name__ == "__main__":
    unittest.main()
