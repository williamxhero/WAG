"""Explicit synthetic/offline acceptance, NOT live 91-source coverage."""
import contextlib
from datetime import datetime, timezone
import http.server
import importlib.util
import socket
import shutil
import ssl
import subprocess
import threading
import time
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("subscription_probe", ROOT / "scripts/spec82-subscription-probe.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)
import spec82_rsshub_government as gov
import spec82_rsshub_qbitai as qb
CATALOG = ROOT / "docs/subscription-validation-20261013.json"
CLOCK = "2026-10-13T04:00:00.000Z"


def openssl_executable():
    executable = shutil.which("openssl")
    if executable:
        return executable
    for variable, suffix in (
        ("ProgramFiles", "Git/usr/bin/openssl.exe"),
        ("LOCALAPPDATA", "Programs/Git/usr/bin/openssl.exe"),
    ):
        root = Path(os.environ.get(variable, ""))
        if root.is_absolute() and (root / suffix).is_file():
            return str(root / suffix)
    return None


@contextlib.contextmanager
def fixture(respond, tls=None):
    received = []
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            received.append({"path": self.path, "host": self.headers.get("Host"),
                             "authorization": self.headers.get("Authorization"), "cookie": self.headers.get("Cookie")})
            respond(self)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    if tls:
        server.socket = tls.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port, received
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)


def reply(handler, body=b'<article>synthetic</article>', status=200, headers=None):
    handler.send_response(status)
    for key, value in (headers or {}).items():
        handler.send_header(key, value)
    handler.end_headers()
    try:
        handler.wfile.write(body)
        handler.wfile.flush()
    except (OSError, ssl.SSLError):
        pass


class ProbeTests(unittest.TestCase):
    def test_repository_feed_candidates_preserve_the_review_catalog_without_enabling_routes(self):
        import yaml

        path = ROOT / "sources/feeds.yaml"
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.assertEqual(config["status"], "pending_admission")
        self.assertEqual(config["interval_unit"], "minutes")
        self.assertEqual(ROOT / config["source_catalog"], CATALOG)
        expected = probe.load_catalog(CATALOG)
        feeds = config["feeds"]
        self.assertEqual(len(feeds), len(expected))
        for feed, original in zip(feeds, expected, strict=True):
            with self.subTest(route=original["route"]):
                self.assertEqual({field: feed.get(field, "") for field in probe.SOURCE_FIELDS}, original)
                self.assertIs(feed["enabled"], False)
                self.assertIs(feed["proxy"], original["note"] == "走代理")
                self.assertIn(feed["interval"], (10, 30, 120, None))
        by_route = {feed["route"]: feed for feed in feeds}
        self.assertEqual(by_route["/cls/telegraph"]["interval"], 10)
        self.assertEqual(by_route["/gov/zhengce/zuixin"]["interval"], 30)
        self.assertEqual(by_route["/inewsweek/survey"]["interval"], 120)
        self.assertIsNone(by_route["/nytimes/daily_briefing_chinese"]["interval"])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="wag99-synthetic-")
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def test_openssl_lookup_finds_git_for_windows_fallback_without_path(self):
        openssl = self.directory / "Git/usr/bin/openssl.exe"
        openssl.parent.mkdir(parents=True)
        openssl.write_bytes(b"fixture")
        with patch("shutil.which", return_value=None), patch.dict(
            os.environ,
            {"ProgramFiles": str(self.directory), "LOCALAPPDATA": str(self.directory / "local")},
            clear=True,
        ):
            self.assertEqual(openssl_executable(), str(openssl))

    def test_openssl_lookup_supports_per_user_git(self):
        openssl = self.directory / "Programs/Git/usr/bin/openssl.exe"
        openssl.parent.mkdir(parents=True)
        openssl.write_bytes(b"fixture")
        with patch("shutil.which", return_value=None), patch.dict(
            os.environ, {"LOCALAPPDATA": str(self.directory)}, clear=True
        ):
            self.assertEqual(openssl_executable(), str(openssl))

    def test_openssl_fallback_ignores_missing_and_relative_roots(self):
        for env in ({}, {"ProgramFiles": ".", "LOCALAPPDATA": "relative"}):
            with self.subTest(env=env), patch("shutil.which", return_value=None), patch.dict(
                os.environ, env, clear=True
            ), patch.object(Path, "is_file", return_value=True) as exists:
                self.assertIsNone(openssl_executable())
                exists.assert_not_called()

    def poll_module(self):
        spec = importlib.util.spec_from_file_location("poll", ROOT / "scripts/spec82-subscription-poll.py")
        poll = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(poll)
        return poll

    def test_schedule_reserves_redirect_budget_and_rotates_all_three_hundred_routes(self):
        poll = self.poll_module()
        routes = {str(i): {} for i in range(300)}
        last = {}
        for tick in range(9):
            batch = poll.budget_routes(routes, last, probe.POLICY)
            self.assertLessEqual(len(batch) * (1 + 3 * (1 + probe.POLICY["max_redirects"])),
                                 probe.POLICY["max_requests"])
            last.update(dict.fromkeys(batch, tick))
        self.assertEqual(last.keys(), routes.keys())
        self.assertEqual(list(poll.budget_routes(routes, last, probe.POLICY))[0], "24")

    def test_sitemap_is_explicit_bounded_and_never_recurses(self):
        ns = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
        body = f'<urlset {ns}><url><loc>https://synthetic.example/article</loc></url></urlset>'.encode()
        self.assertEqual(probe.parse_feed(body, sitemap=True)["items"][0]["feed_dates"], [])
        with self.assertRaises(ValueError):
            probe.parse_feed(body)
        for invalid in (f'<sitemapindex {ns}><sitemap><loc>https://synthetic.example/map</loc></sitemap></sitemapindex>'.encode(),
                        b"<!DOCTYPE urlset>" + body, b"x" * 1048577, b"<urlset/>",
                        b'<rss><channel><item><title>x</title></item></channel></rss>'):
            with self.assertRaises(ValueError):
                probe.parse_feed(invalid, sitemap=True)

    @unittest.skipUnless(sys.platform == "linux", "private scheduled inbox")
    def test_publisher_xml_schedules_only_approved_sources_and_lastmod_is_not_publication(self):
        poll = self.poll_module()
        origin = "http://127.0.0.1:18081"
        base = "https://synthetic.example"
        catalog = self.directory / "sources.json"
        policy = self.directory / "policy.json"
        database = self.directory / "index.sqlite"
        rows = [dict(name=name, tier="T1", group=kind, source_line=i, route=base + "/" + name, note="")
                for i, (name, kind) in enumerate([("map", "sitemap"), ("rss", "feed"), ("hold", "feed")])]
        catalog.write_bytes(probe.canonical(dict(kind="publisher_xml", count=3, rows=rows)))
        with self.assertRaises(ValueError):
            probe.load_catalog(catalog)
        sources = {row["route"]: dict(source_id=row["name"], publisher="city", tier="T1", host="synthetic.example",
                   enabled=True, proxy=False, interval_minutes=10, discovery_url=row["route"],
                   discovery_format=row["group"], robots_terms_approved=True) for row in rows[:2]}
        registry = {s["source_id"]: dict(publisher="city", tier="T1") for s in sources.values()}
        (self.directory / "publishers.json").write_bytes(probe.canonical(registry))
        config = dict(version=1, scheduled_snapshots_approved=True, catalog_sha256=probe.digest(catalog.read_bytes()),
                      origin=origin, routes=sources)
        modified = "2026-12-24"
        redirect = False
        def respond(handler):
            if redirect:
                return reply(handler, status=302, headers={"Location": "/elsewhere"})
            if handler.path == "/map":
                return reply(handler, f"""<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
                    <url><loc>{base}/news</loc><lastmod>{modified}</lastmod></url>
                    <url><loc>https://elsewhere.example/article</loc></url>
                    <url><loc>{base}/hold</loc></url>
                    <url><loc>{base}/news</loc></url><url><loc>{base}/map</loc></url>
                    </urlset>""".encode())
            if handler.path == "/rss":
                return reply(handler, f"<rss><channel><item><link>{base}/report</link></item></channel></rss>".encode())
            reply(handler, b"<article><h1>Transit</h1><p>New public bus service today.</p></article>")
        server, client = self.tls_fixture_contexts()
        # A datetime round trip rounds this fractional timestamp up at the expiry boundary.
        start = datetime(2026, 12, 27, tzinfo=timezone.utc).timestamp() + 0.1234567
        def tick(offset):
            policy.write_bytes(probe.canonical(config))
            # Keep retrieval and ingestion on the same simulated clock even on slow filesystems.
            now = start + offset
            stamp = datetime.fromtimestamp(now, timezone.utc).isoformat(timespec="milliseconds")
            with patch.object(probe, "iso_now", return_value=stamp.replace("+00:00", "Z")):
                return poll.tick(catalog, policy, origin, self.directory, database, clock=lambda: now)
        with fixture(respond, server) as (port, requests), patch.object(poll.probe, "SafeHTTP",
                lambda journal, _: self.http(journal, port, context=client)):
            for invalid in (0, True, 91, None):
                with patch.dict(config, spool_retention_days=invalid), self.assertRaises(ValueError):
                    tick(0)
            config["spool_retention_days"] = 1
            entry = sources[base + "/map"]
            for key, invalid in (("robots_terms_approved", False), ("discovery_format", "feed"),
                                 ("discovery_url", base + "/other"), ("host", "elsewhere.example")):
                with patch.dict(entry, {key: invalid}), self.assertRaises(ValueError):
                    tick(0)
            approval = entry.pop("robots_terms_approved")
            try:
                with self.assertRaises(ValueError):
                    tick(0)
            finally:
                entry["robots_terms_approved"] = approval
            self.assertEqual(requests, [])
            first = tick(10)
            self.assertEqual((first["due"], first["processed"], first["requests"]), (2, 2, 4))
            events = [json.loads(line)["event"] for line in (self.directory / first["artifact"]).read_bytes().splitlines()]
            page = next(event for event in events if event["type"] == "page")
            self.assertEqual(page["retrieved_at"], "2026-12-27T00:00:10.123Z")
            self.assertEqual(page["classification"], "unknown")
            self.assertEqual(page["feed_dates"], [])
            self.assertEqual(tick(610)["processed"], 0)
            modified = "2026-12-25"
            updated = tick(1210)
            self.assertEqual(updated["processed"], 1)
            first_journal = self.directory / first["artifact"]
            latest = self.directory / updated["artifact"]
            snapshots = self.directory / (latest.stem + "-snapshots")
            manifest = latest.with_suffix(".batch.json")
            self.assertEqual(tick(86410)["expired_batches"], 0)
            self.assertTrue(first_journal.with_suffix(".batch.json").exists())
            self.assertEqual(tick(86510)["expired_batches"], 1)
            self.assertFalse(first_journal.with_suffix(".batch.json").exists())
            self.assertTrue(first_journal.exists())
            self.assertTrue(manifest.exists())
            current = self.directory / "current.json"
            self.assertEqual(current.read_bytes(), manifest.read_bytes())
            hold = snapshots / "manual-labels.json"
            hold.write_bytes(b"independent review")
            with self.assertRaises(ValueError):
                tick(87611)
            self.assertTrue(manifest.exists())
            self.assertEqual(hold.read_bytes(), b"independent review")
            hold.rename(self.directory / "manual-labels.json")
            snapshot = next(snapshots.iterdir())
            original = snapshot.read_bytes()
            snapshot.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                tick(87611)
            self.assertTrue(manifest.exists())
            snapshot.write_bytes(original)
            with latest.with_suffix(".lock").open("rb") as lock:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX)
                with self.assertRaises(BlockingIOError):
                    tick(87611)
            self.assertTrue(snapshot.exists())
            unlink = Path.unlink
            def interrupt(path, *args, **kwargs):
                if path == snapshot:
                    raise OSError("interrupted cleanup")
                return unlink(path, *args, **kwargs)
            with patch.object(Path, "unlink", interrupt), self.assertRaises(OSError):
                tick(87611)
            self.assertFalse(manifest.exists())
            self.assertTrue(snapshot.exists())
            self.assertEqual(tick(87611)["expired_batches"], 1)
            self.assertFalse(snapshots.exists())
            self.assertFalse(manifest.exists())
            self.assertEqual(json.loads(current.read_bytes())["documents"], [])
            with contextlib.closing(poll.OfflineIndex(database, "pretokenized", read_only=True)) as db:
                self.assertTrue(db.acknowledged_inbox(str(current), probe.digest(current.read_bytes())))
                self.assertEqual(db.db.execute("SELECT COUNT(*) FROM documents").fetchone()[0], 2)
            modified = "2026-12-26"
            self.assertEqual(tick(88211)["processed"], 1)
            redirect = True
            with self.assertRaises(RuntimeError):
                tick(88811)
            self.assertEqual([r["path"] for r in requests], [
                "/map", "/news", "/rss", "/report", "/map", "/rss", "/map", "/news", "/rss",
                "/map", "/rss", "/map", "/rss", "/map", "/news", "/rss", "/map"])

    @unittest.skipUnless(sys.platform == "linux", "private scheduled inbox")
    def test_poll_queue_keeps_unsampled_and_failed_links_eligible_without_reusing_changed_policy(self):
        poll = self.poll_module()
        items = [{"page_url": f"https://synthetic.example/{i}", "feed_dates": []} for i in range(5)]
        manifest = self.directory / "run.batch.json"
        route = "/feed"
        raw = probe.canonical({"documents": [{"page_url": items[0]["page_url"], "route": route}]})
        poll.publish(manifest, raw)
        events = []
        for i, item in enumerate(items[:3]):
            events.extend([dict(type="page", id=str(i), final_url=item["page_url"]),
                           dict(type="sample", route=route, page_id=str(i), **item)])
        with contextlib.closing(probe.SubscriptionHealth(self.directory)) as health:
            def queue(t, policy="p1"):
                return poll.PageQueue(health.db, t, policy)
            first = queue(0)
            with self.assertRaises(RuntimeError):
                first.acknowledge(events, manifest, "changed")
            self.assertEqual(first.select(route, items), items[:3])
            first.acknowledge(events, manifest, probe.digest(raw))
            self.assertEqual(queue(600).select(route, items), [items[3], items[4], items[1]])
            self.assertEqual(queue(600, "p2").select(route, items), items[:3])
            self.assertEqual(queue(600).select("/other", items), items[:3])
            self.assertEqual(queue(604799).select(route, items[:1]), [])
            self.assertEqual(queue(604800).select(route, items), items[:3])

    @unittest.skipUnless(sys.platform == "linux", "private scheduled inbox")
    def test_queue_rechecks_only_publisher_dates_at_beijing_midnight(self):
        poll = self.poll_module()
        future = poll.PageQueue.future_release
        proof = dict(evidence_level="E2", precision="day", published_on="2026-12-26")
        page = dict(retrieved_at="2026-12-25T15:59:59Z", evidence=proof)
        self.assertEqual(future(page), poll.parse_time("2026-12-25T16:00:00Z").timestamp())
        self.assertIsNone(future(dict(page, retrieved_at="2026-12-25T16:00:00Z")))
        self.assertIsNone(future(dict(page, evidence=dict(proof, evidence_level="E4"))))
        self.assertIsNone(future(dict(page, evidence=dict(proof, reason="conflicting_evidence"))))

    @unittest.skipUnless(sys.platform == "linux", "private scheduled inbox")
    def test_scheduled_snapshots_use_intervals_and_stop_across_processes(self):
        import fcntl
        poll = self.poll_module()
        rows = probe.load_catalog(CATALOG)[:2]
        policy = self.directory / "policy.json"
        database = self.directory / "index.sqlite"
        sources = {row["route"]: dict(source_id=f"test-{i}", publisher="gov", tier="T1",
                   host="synthetic.example", interval_minutes=interval, enabled=True, proxy=False,
                   robots_terms_approved=True)
                   for i, (row, interval) in enumerate(zip(rows, [10, 120]))}
        registry = {s["source_id"]: dict(publisher="gov", tier="T1") for s in sources.values()}
        (self.directory / "publishers.json").write_text(json.dumps(registry))
        status = 200
        feed = b"<rss><channel><item><title>x</title></item></channel></rss>"
        html = b"<article><h1>Policy</h1><p>Approved announcement today.</p></article>"
        server, client = self.tls_fixture_contexts()
        with fixture(lambda handler: reply(handler, feed, status=status)) as (port, requests), \
                fixture(lambda handler: reply(handler, html), server) as (publisher_port, pages):
            origin = f"http://127.0.0.1:{port}"
            config = dict(version=1, origin=origin, catalog_sha256=probe.digest(CATALOG.read_bytes()), routes=sources)
            policy.write_text(json.dumps(config))
            command = ["bash", ROOT / "scripts/spec82-index-maintenance.sh", "--gateway", "--poll-approved",
                       CATALOG, policy, origin, self.directory, database]
            def invoke():
                return subprocess.run(command, capture_output=True, timeout=25)
            self.assertEqual(invoke().returncode, 1)
            config["scheduled_snapshots_approved"] = True
            policy.write_text(json.dumps(config))
            with open(str(database) + ".schedule.lock", "ab") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                self.assertEqual(invoke().returncode, 75)
            self.assertEqual(requests, [])
            result = invoke()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["due"], 2)
            self.assertEqual(json.loads(invoke().stdout)["status"], "cooling")
            state = self.directory / "subscription-poll.json"
            completed = json.loads(state.read_bytes())["completed_at"]
            def tick(seconds):
                return poll.tick(CATALOG, policy, origin, self.directory, database, clock=lambda: completed + seconds)
            self.assertEqual(tick(599)["status"], "not_due")
            ledger = self.directory / "subscription-health.sqlite"
            offline = ledger.rename(self.directory / "ledger-offline")
            with self.assertRaisesRegex(ValueError, "missing subscription health ledger"):
                tick(600)
            self.assertFalse(ledger.exists())
            offline.rename(ledger)
            def articles(date=""):
                items = "".join(f"<item><link>https://synthetic.example/{path}</link>"
                                f"{date if path == 'report' else ''}</item>"
                                for path in ("report", "two", "three", "four"))
                return f"<rss><channel>{items}</channel></rss>".encode()
            feed = articles()
            def transport(journal, origin):
                return probe.SafeHTTP(journal, origin, resolve=lambda *_: ["8.8.8.8"], context=client,
                    connect=lambda address, target, timeout: socket.create_connection(
                        ("127.0.0.1", publisher_port if target == 443 else port), timeout))
            with patch.object(poll.probe, "SafeHTTP", transport):
                indexed = tick(600)
            self.assertEqual((indexed["due"], indexed["processed"], indexed["deferred_pages"]), (1, 3, 1))
            self.assertEqual([r["path"] for r in pages], ["/report", "/two", "/three"])
            with contextlib.closing(poll.OfflineIndex(database, "pretokenized", read_only=True)) as db:
                self.assertTrue(db.acknowledged_inbox(str(self.directory / "current.json"), indexed["manifest_sha256"]))
            self.assertEqual([r["path"] for r in requests], [rows[0]["route"], rows[1]["route"], rows[0]["route"]])
            def instant(offset):
                return poll.timestamp(poll.datetime.fromtimestamp(completed + offset, poll.timezone.utc))
            with contextlib.closing(poll.OfflineIndex(database, "pretokenized")) as db:
                with db.db:
                    db.db.execute("UPDATE documents SET expires_at=? WHERE canonical_url LIKE '%/two'", (instant(700),))
                self.assertEqual(tick(700), {"status": "not_due", "expired": 0})
                self.assertEqual(tick(701), {"status": "not_due", "expired": 1})
                for table in ("documents", "documents_fts"):
                    self.assertEqual(db.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 2)
            self.assertEqual((len(requests), len(pages)), (3, 3))
            html = f'<meta property="article:published_time" content="{instant(2000)}">'.encode() + html
            with patch.object(poll.probe, "SafeHTTP", transport):
                next_run = tick(1200)
                self.assertEqual((next_run["cached_pages"], next_run["processed"]), (3, 1))
                self.assertEqual(tick(1800)["processed"], 0)
                feed = articles("<pubDate>2026-12-23</pubDate>")
                with patch.object(probe, "iso_now", return_value=instant(2400)):
                    refreshed = tick(2400)
                self.assertEqual((refreshed["cached_pages"], refreshed["processed"]), (2, 2))
                self.assertEqual(tick(3000)["processed"], 0)
            self.assertEqual([r["path"] for r in pages], ["/report", "/two", "/three", "/four", "/four", "/report"])
            status = 429
            with self.assertRaises(RuntimeError):
                tick(7200)
            self.assertEqual(json.loads(state.read_bytes())["status"], "pending")
            self.assertEqual(invoke().returncode, 1)
            self.assertEqual(len(requests), 8)

    @unittest.skipUnless(os.name == "posix", "private subscription ledger")
    def test_thirty_complete_days_disable_before_fetch_and_survive_restart_and_monthly_report(self):
        row = probe.load_catalog(CATALOG)[0]
        route = row["route"]
        publisher = {"source_id": "official", "publisher": "gov", "host": "synthetic.example", "tier": "T1"}
        clock = 1704067200  # 2024-01-01 UTC
        with contextlib.closing(probe.SubscriptionHealth(self.directory, clock=lambda: clock)) as health:
            for _ in range(30):
                self.assertTrue(health.check(route, publisher, []))
                clock += 86400
            self.assertEqual(health.monthly("2024-01"), [])
        with contextlib.closing(probe.SubscriptionHealth(self.directory, clock=lambda: clock)) as health:
            journal = self.journal()
            http = self.http(journal, 18081)
            with patch.object(http, "fetch", side_effect=AssertionError("disabled source contacted")):
                report = probe.run_probe([row], journal, http, coverage_routes={route: publisher}, health=health)
            self.assertEqual(report["sources"][0]["cause"], "subscription_disabled")
            self.assertEqual(report["raw_event_counts"]["request"], 0)
            clock += 90 * 86400
            self.assertFalse(health.check(route, publisher))
            with self.assertRaises(ValueError):
                health.check(route, {**publisher, "host": "changed.example"})
        result = subprocess.run([sys.executable, str(ROOT / "scripts/spec82-subscription-candidates.py"),
            "--month", "2024-01", "--health-directory", str(self.directory)], capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout)["auto_disabled"], [
            {"source_id": "official", "disabled_on": "2024-01-31", "reason": "fetch_failed"}])

    @unittest.skipUnless(os.name == "posix", "private subscription ledger")
    def test_missing_days_and_late_new_items_break_streak_and_reordered_links_do_not(self):
        entry = {"source_id": "feed", "host": "synthetic.example", "publisher": "publisher"}
        clock = 1704067200
        urls = ["https://synthetic.example/" + str(i) for i in range(4)]
        with contextlib.closing(probe.SubscriptionHealth(self.directory, clock=lambda: clock)) as health:
            for day in range(62):
                if day != 10:
                    self.assertTrue(health.check("/feed", entry, urls[::-1]))
                if day == 31:
                    urls.append("https://synthetic.example/fifth")
                    self.assertTrue(health.check("/feed", entry, urls))
                    self.assertTrue(health.check("/feed", entry, []))
                clock += 86400
            self.assertFalse(health.check("/feed", entry))
            self.assertEqual(health.monthly("2024-03")[0]["reason"], "no_new_content")
        self.assertNotIn(b"synthetic.example", (self.directory / "subscription-health.sqlite").read_bytes())

    def test_registry_warnings_follow_first_match_and_are_bound_to_selection(self):
        rows = probe.load_catalog(CATALOG)
        paths = ["/gov/zhengce/wenjian", "/gov/zhengce/zhengceku/bmwj", "/bilibili/hot-search", "/zhihu/hot"]
        paths.extend(["/gov/cn/news/yw", "/gov/cn/news/bm", "/gov/npc/c12435", "/gov/moe/newest_file"])
        routes = {route: dict(source_id=str(i), host="news.example", tier="T1", publisher="news")
                  for i, route in enumerate(paths)}
        args = (rows, "http://127.0.0.1:18081", "a" * 64, routes, "b" * 64, False)
        report = probe.selection_report(*args)
        registry = report["offline_registry"]["routes"]
        self.assertEqual(set(registry), set(paths))
        self.assertIn("upstream_may_ignore_limit", registry[paths[0]]["handler_notes"])
        self.assertIn("non_utf8_index_refetch", registry[paths[1]]["handler_notes"])
        self.assertEqual(registry[paths[2]]["warnings"], ["browser"])
        self.assertEqual(registry[paths[3]]["warnings"], ["antiCrawler"])
        for path in paths[4:]:
            self.assertIn("limit_alone_does_not_bound_reads", registry[path]["handler_notes"])
        for path in paths[4:6]:
            self.assertIn("first_20_entries", registry[path]["handler_notes"])
            self.assertIn("article_concurrency_3", registry[path]["handler_notes"])
        self.assertIn("http_index", registry["/gov/npc/c12435"]["handler_notes"])
        self.assertIn("pdf_enclosure_only", registry["/gov/npc/c12435"]["handler_notes"])
        self.assertIn("no_handler_concurrency_cap", registry["/gov/moe/newest_file"]["handler_notes"])
        self.assertIsNone(report["upstream_requests"])
        self.assertEqual(registry[paths[0]]["other_patterns"], ["/gov/zhengce/:category{.+}?"])
        with patch.object(probe, "HANDLER_NOTES", {}):
            self.assertNotEqual(probe.selection_report(*args)["selection_sha256"], report["selection_sha256"])
        with self.assertRaisesRegex(ValueError, "unmatched RSSHub registry"):
            probe.selection_report(rows[:-1], *args[1:])

    def test_preview_binds_private_selection_without_requests_or_journal(self):
        origin = "http://127.0.0.1:18081"
        policy = self.directory / "policy.json"
        rows = probe.load_catalog(CATALOG)
        route = rows[0]["route"]
        entry = dict(source_id="example", publisher="publisher", tier="T2", host="news.example",
                     body_selector="private-selector", robots_terms_approved=True)
        data = dict(version=1, catalog_sha256=probe.digest(CATALOG.read_bytes()), origin=origin,
                    routes={route: entry})
        policy.write_bytes(probe.canonical(data))
        command = [sys.executable, probe.__file__, "preview", "--origin", origin]
        for option in ("--snapshot-policy", "--coverage-policy"):
            report = json.loads(subprocess.check_output([*command, option, policy], timeout=10))
            self.assertEqual(report["retain_html"], option == "--snapshot-policy")
            self.assertEqual(report["policy_sha256"], probe.digest(policy.read_bytes()))
            self.assertEqual(report["catalog_sha256"], data["catalog_sha256"])
            self.assertEqual((report["feed_count"], report["sample_slots"]), (1, 3))
            self.assertIsNone(report["upstream_requests"])
            reference = report["offline_registry"]
            self.assertIn(reference["image"], (ROOT / "runtime/rsshub/compose.yaml").read_text())
            self.assertEqual(list(reference["routes"]), [route])
            self.assertIn("article_reads_before_feed", reference["routes"][route]["handler_notes"])
            self.assertEqual(report["routes"], [dict(route=route, catalog_tier="T1", source_id="example",
                                                       publisher="publisher", tier="T2", host="news.example")])
            self.assertNotIn("private-selector", str(report))
        self.assertEqual(list(self.directory.glob("*.jsonl")), [])
        entry.pop("robots_terms_approved")
        policy.write_bytes(probe.canonical(data))
        with patch.object(probe.sys, "stderr") as stderr:
            self.assertEqual(probe.main(["preview", "--origin", origin, "--coverage-policy", str(policy)]), 1)
            stderr.write.assert_called_once_with("subscription_probe_failed_closed\n")
        entry["robots_terms_approved"] = True
        for raw in (probe.canonical(dict(data, origin=origin + "1")),
                    probe.canonical(dict(data, catalog_sha256="0" * 64)),
                    probe.canonical(dict(data, version=True)),
                    probe.canonical(dict(data, routes={route: dict(entry, robots_terms_approved=False)})),
                    probe.canonical(data).replace(b'"tier":', b'"tier":"T3","tier":')):
            policy.write_bytes(raw)
            with self.assertRaises(ValueError):
                probe.preview(CATALOG, origin, policy, False)
        with self.assertRaises(ValueError):
            probe.parse_catalog(CATALOG.read_bytes().replace(b'"count":', b'"count":91,"count":', 1))

    def test_policy_rejects_malformed_route_keys_and_source_entries_before_identity_lookup(self):
        row = probe.load_catalog(CATALOG)[0]
        valid = {"source_id": "news", "publisher": "example", "tier": "T1", "host": "news.example",
                 "robots_terms_approved": True}
        cases = [
            {"version": 1, "routes": {1: valid}},
            {"version": 1, "routes": {"news.example": valid}},
            {"version": 1, "routes": {row["route"]: {"source_id": "news"}}},
            {"version": 1, "routes": {row["route"]: None}},
        ]
        unapproved = dict(valid)
        del unapproved["robots_terms_approved"]
        cases.append({"version": 1, "routes": {row["route"]: unapproved}})
        for data in cases:
            path = self.directory / "malformed-policy.json"
            path.write_bytes(probe.canonical(data))
            with self.subTest(data=data), self.assertRaises(ValueError):
                probe.read_policy(path, [row])

    @unittest.skipUnless(os.name == "posix", "private policy spool")
    def test_manual_probe_respects_disabled_and_proxy_routes_before_journal_or_http(self):
        origin = "http://127.0.0.1:18081"
        policy = self.directory / "direct.json"
        rows = probe.load_catalog(CATALOG)
        proxy = next(row for row in rows if row["note"] == "走代理")
        entry = dict(source_id="news", publisher="example", tier="T1", host="news.example",
                     enabled=True, proxy=False, robots_terms_approved=True)
        artifact = self.directory / "direct.jsonl"
        with patch.object(probe, "SafeHTTP") as client, patch.object(probe, "Journal") as journal, \
                patch.object(probe.sys, "stderr"):
            for row, flags in ((rows[0], {"enabled": False}), (rows[0], {"proxy": True}),
                               (rows[0], {"enabled": 1}), (rows[0], {"proxy": 0}), (proxy, {})):
                policy.write_bytes(probe.canonical(dict(version=1, routes={row["route"]: {**entry, **flags}})))
                for mode in ("--coverage-policy", "--snapshot-policy"):
                    with self.subTest(route=row["route"], flags=flags, mode=mode):
                        args = ["--origin", origin, mode, str(policy)]
                        self.assertEqual(probe.main(["preview", *args]), 1)
                        self.assertEqual(probe.main(["run", *args, "--artifact", str(artifact),
                                                     "--now", CLOCK, "--operator-approved"]), 1)
            journal.assert_not_called()
            client.assert_not_called()
        binding = probe.make_binding(CATALOG, origin, CLOCK, "rolling_24h")
        binding.update(catalog=[proxy], coverage_policy_sha256=probe.digest(policy.read_bytes()))
        with probe.Journal(artifact, binding):
            pass
        with patch.object(probe.sys, "stdout"), patch.object(probe, "SafeHTTP") as client:
            self.assertEqual(probe.main(["aggregate", "--origin", origin, "--coverage-policy", str(policy),
                                         "--artifact", str(artifact), "--now", CLOCK]), 0)
            client.assert_not_called()

    def test_matched_but_unusable_handlers_are_blocked_before_policy_bound_requests(self):
        causes = {**{route: "robots_review_hold" for route in probe.ROBOTS_HOLDS},
                  **{route: "publisher_terms_hold" for route in probe.TERMS_HOLDS},
                  **{route: "host_stopped" for route in probe.STOPPED_ENTRIES},
                  "/infoq/recommend": "dynamic_content_url_hold",
                  "/36kr/hot-list": "waf_challenge_hold",
                  "/163/news/rank/whole/click/day": "unsupported_rank_category",
                  "/nbd/daily": "policy_bound_feed_redirect_forbidden"}
        rows = [row for row in probe.load_catalog(CATALOG) if row["route"] in causes]
        routes = {path: dict(source_id=str(i), host="news.example", tier="T1", publisher="news")
                  for i, path in enumerate(causes)}
        journal = self.journal(catalog=rows, coverage_policy_sha256="b" * 64)
        with fixture(lambda handler: reply(handler)) as (port, requests):
            for _ in range(2):
                report = probe.run_probe(rows, journal, self.http(journal, port), coverage_routes=routes)
                self.assertEqual(report["sample_denominator"], 3 * len(causes))
                self.assertEqual(report["raw_event_counts"]["attempt"], 0)
                self.assertEqual(report["raw_event_counts"]["feed"], len(causes))
                for entry in report["sources"]:
                    route = entry["source"]["route"]
                    self.assertEqual(entry["feed_status"], "blocked")
                    self.assertEqual(entry["cause"], causes[route])
                    self.assertIn(entry["cause"], probe.HANDLER_NOTES[route])
            self.assertEqual(requests, [])

    def test_review_stops_follow_exact_hosts_across_journals_and_block_before_dns(self):
        def read_report(name):
            return json.loads((ROOT / "docs" / name).read_bytes())
        followup = read_report("spec141-tech-news-review-20261229.json")
        stopped = {probe.urlsplit(p["url"]).hostname: "captcha" for p in followup["pages"]
                   if p["assessment"] == "captcha_stop"}
        earlier = read_report("spec141-publisher-review-20261229.json")
        for p in earlier["homepages"]:
            if p["status"] == 403:
                stopped[probe.urlsplit(p["url"]).hostname] = "http_403"
        for report in ("spec82-rsshub-robots-review-20261228.json", "spec82-rsshub-handler-robots-review-20261228.json"):
            for host in read_report(report)["hosts"]:
                if host["status"] == 403:
                    stopped[host.get("publisher_host", host.get("publisher_namespace_host"))] = "http_403"
        self.assertEqual(stopped, probe.REVIEW_STOPS)
        self.assertEqual(len(stopped), 4)
        self.assertEqual(probe.STOPPED_ENTRIES, {"/pingwest/status": "www.pingwest.com",
                         "/gov/ndrc/xwdt": "www.ndrc.gov.cn", "/gov/nmpa/xxgk/ggtg": "www.nmpa.gov.cn"})
        self.assertFalse(probe.review_stopped("mainssl.geekpark.net"))
        self.assertFalse(probe.review_stopped("www.pingwest.com.example.org"))
        for i, host in enumerate(stopped):
            journal = self.journal("held" + str(i))
            with patch.object(probe, "resolve_addresses") as dns:
                client = probe.SafeHTTP(journal, "http://127.0.0.1:18081", resolve=dns)
                for variant in (host, host.upper() + "."):
                    url = "https://" + variant + "/index.xml"
                    self.assertEqual(probe.static_refusal(dict(route=url, note=""), direct=True), "host_stopped")
                    with self.assertRaisesRegex(ValueError, "host_stopped"):
                        client.fetch(url, "page", "page:" + probe.digest(url.encode()))
                dns.assert_not_called()
            self.assertFalse(any(e["type"] == "request" for e in journal.events))

    def test_preflight_is_offline_and_agrees_with_the_91_route_inventory(self):
        with (patch.object(probe, "Journal") as journal, patch.object(probe, "SafeHTTP") as client,
              patch.object(probe, "evidence_bridge") as bridge, patch.object(probe.sys, "stdout") as stdout,
              patch.object(probe.sys, "stderr")):
            self.assertEqual(probe.main(["preflight"]), 0)
            raw = stdout.buffer.write.call_args.args[0]
            for forbidden in (["--origin", "http://127.0.0.1:18081"], ["--operator-approved"],
                              ["--selection-sha256", "1" * 64], ["--artifact", "evidence.jsonl"],
                              ["--window", "rolling_24h"], ["--now", CLOCK],
                              ["--coverage-policy", "policy.json"], ["--snapshot-policy", "policy.json"],
                              ["--coverage-batch", "e", "p", CLOCK, "a" * 64]):
                with self.subTest(option=forbidden[0]):
                    self.assertEqual(probe.main(["preflight", *forbidden]), 1)
            with self.assertRaises(SystemExit):
                probe.main(["run", "--operator-approved"])
            stdout.buffer.write.assert_called_once()
            journal.assert_not_called()
            client.assert_not_called()
            bridge.assert_not_called()
        self.assertEqual(raw, probe.canonical(probe.preflight(CATALOG)) + b"\n")
        report = json.loads(raw)
        self.assertEqual(report["counts"], {"proxy_required": 3, "publisher_terms_hold": 6, "host_stopped": 3,
                         "robots_review_hold": 8, "waf_challenge_hold": 1, "unsafe_feed_redirect": 1,
                         "unsupported_rank_category": 1, "dynamic_content_url_hold": 1, "review_required": 67})
        self.assertEqual((report["route_count"], report["sample_slots"]), (91, 273))
        self.assertEqual(report["catalog_sha256"], probe.digest(CATALOG.read_bytes()))
        rows = probe.load_catalog(CATALOG)
        self.assertEqual([r["route"] for r in report["sources"]], [r["route"] for r in rows])
        registry = json.loads(probe.REGISTRY.read_bytes())
        self.assertEqual(report["registry_sha256"], probe.digest(probe.canonical(registry)))
        self.assertEqual(report["image"], registry["image"])
        for row, record in zip(rows, report["sources"], strict=True):
            self.assertEqual(record["refusal"], probe.static_refusal(row))
            self.assertEqual(record["pattern"], registry["routes"][row["route"]]["pattern"])
            self.assertNotIn("enabled", record)
        self.assertNotIn("selection_sha256", report)
        registry["routes"].pop(rows[0]["route"])
        bad = self.directory / "registry.json"
        bad.write_bytes(probe.canonical(registry))
        with patch.object(probe, "REGISTRY", bad), self.assertRaisesRegex(ValueError, "unmatched"):
            probe.preflight(CATALOG)

    def test_infoq_review_blocks_article_reads_from_an_existing_feed(self):
        review = json.loads((ROOT / "docs/spec82-rsshub-infoq-handler-policy-followup-20261228.json").read_bytes())
        self.assertEqual(review["decision"], "disabled_permission_and_dynamic_path_unresolved")
        row = next(r for r in probe.load_catalog(CATALOG) if r["route"] == review["source"]["route"])
        self.assertEqual(probe.static_refusal(row), "dynamic_content_url_hold")
        journal = self.journal(catalog=[row])
        origin = "http://127.0.0.1:18081"
        journal.append({"type": "feed", "source": row, "source_url": origin + row["route"],
                        "status": "ok", "cause": None, "item_count": 1, "format": "rss",
                        "items": [{"page_url": "https://example.org/1", "feed_dates": []}]})
        with patch.object(probe, "SafeHTTP") as client:
            client.origin = origin
            report = probe.run_probe([row], journal, client)
            client.fetch.assert_not_called()
            self.assertEqual(report["raw_event_counts"]["attempt"], 0)
            self.assertEqual(report["sample_denominator"], 3)
            self.assertEqual(report["observed_source_samples"], 0)

    def test_publisher_sampling_decisions_block_even_an_interrupted_feed_before_article_reads(self):
        findings = json.loads((ROOT / "docs/spec82-rsshub-terms-review-20261228.json").read_bytes())
        followup = json.loads((ROOT / "docs/spec141-tech-news-review-20261229.json").read_bytes())
        denied = {route for page in findings["pages"] + followup["pages"]
                  if page["assessment"].endswith("_no_route_sampling_without_written_permission")
                  for route in page["candidate_routes"]}
        self.assertEqual(denied, probe.TERMS_HOLDS)
        rows = [row for row in probe.load_catalog(CATALOG) if row["route"] in denied]
        self.assertEqual(len(rows), 6)
        journal = self.journal(catalog=rows)
        origin = "http://127.0.0.1:18081"
        journal.append({"type": "feed", "source": rows[0], "source_url": origin + rows[0]["route"],
                        "status": "ok", "cause": None, "item_count": 1, "format": "rss",
                        "items": [{"page_url": "https://example.org/1", "feed_dates": []}]})
        with patch.object(probe, "SafeHTTP") as client:
            client.origin = origin
            for _ in range(2):
                report = probe.run_probe(rows, journal, client)
                self.assertEqual(report["raw_event_counts"]["feed"], 6)
                self.assertEqual(report["raw_event_counts"]["attempt"], 0)
                self.assertEqual(report["observed_source_samples"], 0)
                self.assertEqual(report["sample_denominator"], 18)
                self.assertEqual(report["sources"][0]["feed_status"], "ok")
                self.assertEqual([r["cause"] for r in report["sources"][1:]], ["publisher_terms_hold"] * 5)
            client.fetch.assert_not_called()

    def test_full_catalog_never_follows_another_rsshub_handler_on_resume(self):
        rows = probe.load_catalog(CATALOG)
        rows = [rows[0], next(row for row in rows if row["route"] == "/nbd/daily")]
        journal = self.journal(catalog=rows)
        def redirect(handler):
            reply(handler, status=302, headers={"Location": "/nbd/332"})
        with fixture(redirect) as (port, requests):
            for _ in range(2):
                report = probe.run_probe(rows, journal, self.http(journal, port))
                self.assertEqual(report["sample_denominator"], 6)
                self.assertEqual(report["raw_event_counts"]["attempt"], 1)
                self.assertEqual([r["cause"] for r in report["sources"]], ["unsafe_feed_redirect"] * 2)
                self.assertEqual([r["path"] for r in requests], [rows[0]["route"]])

    def test_full_catalog_keeps_proxy_only_slots_without_contacting_rsshub_on_resume(self):
        rows = [row for row in probe.load_catalog(CATALOG) if row["note"] == "走代理"]
        self.assertEqual(len(rows), 3)
        journal = self.journal(catalog=rows)
        with fixture(lambda handler: reply(handler)) as (port, requests):
            for _ in range(2):
                report = probe.run_probe(rows, journal, self.http(journal, port))
                self.assertEqual(report["sample_denominator"], 9)
                self.assertEqual(report["raw_event_counts"]["feed"], 3)
                self.assertEqual(report["raw_event_counts"]["attempt"], 0)
                self.assertEqual([(r["feed_status"], r["cause"]) for r in report["sources"]],
                                 [("blocked", "proxy_required")] * 3)
            self.assertEqual(requests, [])

    @unittest.skipUnless(os.name == "posix", "private spool requires POSIX modes")
    def test_selection_digest_cannot_authorize_retention_or_a_changed_policy(self):
        origin = "http://127.0.0.1:18081"
        policy = self.directory / "review.json"
        row = probe.load_catalog(CATALOG)[0]
        entry = dict(source_id="news", publisher="example", tier="T1", host="news.example",
                     robots_terms_approved=True)
        data = dict(version=1, routes={row["route"]: entry})
        policy.write_bytes(probe.canonical(data))
        selected = probe.preview(CATALOG, origin, policy, False)["selection_sha256"]
        artifact = self.directory / "review.jsonl"
        args = ["--artifact", str(artifact), "--origin", origin, "--now", CLOCK, "--selection-sha256", selected]
        with patch.object(probe, "SafeHTTP") as client, patch.object(probe, "Journal") as journal, \
                patch.object(probe.sys, "stderr") as stderr:
            self.assertEqual(probe.main(["run", *args, "--coverage-policy", str(policy)]), 1)
            self.assertEqual(probe.main(["run", *args, "--operator-approved", "--snapshot-policy", str(policy)]), 1)
            with patch.dict(entry, host="other.example"):
                policy.write_bytes(probe.canonical(data))
                self.assertEqual(probe.main(["run", *args, "--operator-approved", "--coverage-policy", str(policy)]), 1)
            self.assertEqual(stderr.write.call_count, 3)
            journal.assert_not_called()
            client.assert_not_called()
        policy.write_bytes(probe.canonical(data))
        binding = probe.make_binding(CATALOG, origin, CLOCK, "rolling_24h")
        binding.update(catalog=[row], coverage_policy_sha256=probe.digest(policy.read_bytes()))
        with probe.Journal(artifact, binding):
            pass
        with patch.object(probe.sys, "stdout") as stdout:
            self.assertEqual(probe.main(["aggregate", *args, "--coverage-policy", str(policy)]), 0)
            stdout.buffer.write.assert_called_once()

    def test_catalog_exact_91_identity_and_duplicate_fail_closed(self):
        rows = probe.load_catalog(CATALOG)
        self.assertEqual(len(rows), 91)
        self.assertEqual(rows[0], {"name": "中国政府网 · 最新政策", "tier": "T1", "group": "T1 官方（22 个）",
                                  "route": "/gov/zhengce/zuixin", "source_line": 13, "note": ""})
        original = json.loads(CATALOG.read_text(encoding="utf-8"))
        for row, source in zip(rows, original["rows"]):
            self.assertEqual(row, {key: source[key] for key in rows[0]})
        original["rows"][-1]["route"] = original["rows"][0]["route"]
        path = self.directory / "duplicate.json"
        path.write_text(json.dumps(original), encoding="utf-8")
        with self.assertRaises(ValueError):
            probe.load_catalog(path)
        original["rows"].pop()
        path.write_text(json.dumps(original), encoding="utf-8")
        with self.assertRaises(ValueError):
            probe.load_catalog(path)

    def test_journal_fsync_binding_resume_corruption_and_exclusive_writer(self):
        path = self.directory / "evidence.jsonl"
        binding = {"catalog": "synthetic", "window": CLOCK, "origin": "http://127.0.0.1:18081", "policy": 1}
        calls = []
        fsync = os.fsync
        with patch.object(probe.os, "fsync", side_effect=lambda fd: (calls.append(fd), fsync(fd))):
            with probe.Journal(path, binding) as journal:
                journal.append({"type": "attempt", "id": "feed:0", "kind": "feed", "url": "http://127.0.0.1:18081/r"})
                self.assertEqual(len(calls), 2, "run and attempt must both be durable")
                with self.assertRaises(ValueError):
                    probe.Journal(path, binding)
        with probe.Journal(path, binding) as resumed:
            self.assertEqual(len(resumed.events), 2)
        for key in binding:
            with self.subTest(key=key), self.assertRaises(ValueError):
                probe.Journal(path, {**binding, key: "changed"})
        contents = path.read_bytes()
        path.write_bytes(contents[:-1])
        with self.assertRaises(ValueError):
            probe.Journal(path, binding)
        path.write_bytes(contents.replace(b"feed:0", b"feed:1"))
        with self.assertRaises(ValueError):
            probe.Journal(path, binding)

    def test_rss_atom_require_real_structure_and_dates_remain_raw_claims(self):
        rss = b'<rss version="2.0"><channel><item><link>https://synthetic.example/a</link><pubDate>Tue, 13 Oct 2026 03:30:00 GMT</pubDate></item></channel></rss>'
        parsed = probe.parse_feed(rss)
        self.assertEqual(parsed["format"], "rss")
        self.assertEqual(parsed["item_count"], 1)
        self.assertEqual(parsed["pubdate_items"], 1)
        redacted = probe.parse_feed(b'<rss><channel><item><pubDate> </pubDate></item><item><pubDate>secret</pubDate></item></channel></rss>')
        self.assertEqual(redacted["pubdate_items"], 1)
        self.assertNotIn("secret", str(redacted))
        self.assertEqual(parsed["items"], [{"page_url": "https://synthetic.example/a", "feed_dates": [{"source": "feed.item.pubDate", "raw": "Tue, 13 Oct 2026 03:30:00 GMT"}]}])
        atom = '<feed xmlns="http://www.w3.org/2005/Atom"><entry><link href="https://synthetic.example/a"/><published>2026-10-13T03:30Z</published></entry></feed>'.encode()
        self.assertEqual(probe.parse_feed(atom)["format"], "atom")
        self.assertEqual(probe.parse_feed(atom)["item_count"], 1)
        self.assertNotIn("pubdate_items", probe.parse_feed(atom))
        for body in [b'<html><item>not a feed</item></html>', b'<rss><channel/></rss>', b'<rss><item><link>https://synthetic.example/a</link></item></rss>', b'<rss><channel><item/></channel></rss>', b'<feed xmlns="http://www.w3.org/2005/Atom"/>', b'<!DOCTYPE rss [<!ENTITY x "private">]><rss><channel><item><title>&x;</title></item></channel></rss>']:
            with self.subTest(body=body), self.assertRaises(ValueError):
                probe.parse_feed(body)

    def evidence(self, html, **overrides):
        request = {"operation": "evaluate", "now": CLOCK, "window": "rolling_24h", "html": html,
                   "page_url": "https://synthetic.example/a", "validated_url": "https://synthetic.example/a",
                   "retrieved_at": CLOCK, "feed_dates": [], **overrides}
        return probe.evidence_bridge(request)

    def test_escaped_snapshot_limits_apply_to_decoded_utf8_bytes(self):
        prefix = '<meta name="pubdate" content="2026-10-13T03:00:00Z"><main><h1>新闻</h1><p>正文</p></main><!--'
        html = prefix + '"' * (1048576 - len(prefix.encode()) - 3) + '-->'
        self.assertEqual(len(html.encode()), 1048576)
        self.assertEqual(self.evidence(html)["classification"], "verified")
        article = dict(operation="snapshot_article", url="https://synthetic.example/a", selector="main")
        self.assertEqual(self.evidence(html, **article)["body"], "正文")
        for options in ({}, article):
            with self.assertRaisesRegex(ValueError, "evidence_unavailable"):
                self.evidence(html + "x", **options)
        with self.assertRaisesRegex(ValueError, "evidence_unavailable"):
            self.evidence("<main/>", extra="a" * 1_100_000)

    def test_later_evaluation_cannot_validate_a_release_after_capture(self):
        html = '<meta name="pubdate" content="2026-10-13T04:00:00.001Z">'
        for now in ('2026-10-14T04:00:00.001Z', '2026-10-14T04:00:00.002Z'):
            early = self.evidence(html, now=now)
            self.assertEqual(early['classification'], 'unknown')
            self.assertEqual(early['evidence']['reason'], 'publication_after_capture')
            self.assertEqual(early['evidence']['published_at'], '2026-10-13T04:00:00.001Z')
        recaptured = self.evidence(html, now='2026-10-14T04:00:00.001Z',
                                   retrieved_at='2026-10-13T04:00:00.001Z')
        self.assertEqual(recaptured['classification'], 'verified')
        ambiguous = self.evidence(html, now='2026-10-13T05:00:00Z', retrieved_at='2026-10-13T04:30:00')
        self.assertEqual(ambiguous['classification'], 'unknown')
        self.assertEqual(ambiguous['evidence']['reason'], 'invalid_snapshot_time')
        day = '<meta name="pubdate" content="2026-10-14">'
        before = self.evidence(day, window='calendar_today', now='2026-10-14T04:00:00Z',
                               retrieved_at='2026-10-13T15:59:59.999Z')
        self.assertEqual(before['classification'], 'unknown')
        self.assertEqual(before['evidence']['reason'], 'publication_after_capture')
        later = self.evidence(day, window='calendar_today', now='2026-10-14T04:00:00Z',
                              retrieved_at='2026-10-15T00:00:00Z')
        self.assertEqual(later['classification'], 'verified')

    def test_actual_html_evidence_matched_url_gate_precision_claims_and_noise(self):
        html = '<meta name="pubdate" content="2026-10-13T03:30Z">'
        self.assertEqual(self.evidence(html)["classification"], "verified")
        self.assertEqual(self.evidence(html, page_url="https://synthetic.example/other")["classification"], "unknown")
        self.assertEqual(self.evidence('<script type="application/ld+json">{"@type":"NewsArticle","url":"https://synthetic.example/other","datePublished":"2026-10-13T03:30Z"}</script>')["classification"], "unknown")
        cases = [
            ('<article><p>发布时间：2026-10-13T03:30Z</p></article>', "verified"),
            ('<article><p>发布日期：2026年10月13日</p></article>', "unknown"),
            ('<article><p>发布时间：2026-10-13 11:30</p></article>', "unknown"),
            ('<meta name="pubdate" content="2026-02-30T03:30Z">', "unknown"),
            ('<meta name="pubdate" content="2026-10-13T04:00:00.001Z">', "unknown"),
            ('<article><time datetime="2026-10-13T03:30Z">Event</time></article>', "unknown"),
            ('<script type="application/ld+json">{"@type":"Event","datePublished":"2026-10-13T03:30Z"}</script>', "unknown"),
            ('<article><aside>发布时间：2026年10月13日</aside></article>', "unknown"),
            ('<meta name="pubdate" content="2026-10-12T04:00Z">', "verified"),
            ('<meta name="pubdate" content="2026-10-12T03:59:59.999Z">', "out_of_window"),
        ]
        for body, expected in cases:
            with self.subTest(body=body):
                self.assertEqual(self.evidence(body)["classification"], expected)
        day = self.evidence('<article><p>发布日期：2026年10月13日</p></article>', window="calendar_today")
        self.assertEqual(day["classification"], "verified")
        self.assertEqual(day["evidence"]["precision"], "day")
        self.assertIsNone(day["evidence"]["published_at"])
        claim = self.evidence('<article>no date</article>', feed_dates=[{"source": "feed.item.pubDate", "raw": "2026-10-13T03:30Z"}])
        self.assertEqual(claim["classification"], "claimed")
        self.assertEqual(claim["evidence"]["evidence_level"], "E4")
        safe = self.evidence(html + '<meta name="author" content="SECRET-BODY"><script type="application/ld+json">{"@type":"NewsArticle","author":"SECRET-BODY"}</script>')
        self.assertNotIn("SECRET-BODY", json.dumps(safe))

    def journal(self, name="run", **binding):
        journal = probe.Journal(self.directory / f"{name}.jsonl", {"synthetic": True, **binding})
        self.addCleanup(journal.close)
        return journal

    def http(self, journal, port, addresses=None, **options):
        return probe.SafeHTTP(journal, f"http://127.0.0.1:{port}",
            resolve=lambda host, timeout: addresses or ["8.8.8.8"],
            connect=lambda address, remote_port, timeout: socket.create_connection(("127.0.0.1", port), timeout), **options)

    def test_mixed_dns_and_redirect_private_userinfo_are_refused_before_target_socket(self):
        def respond(handler):
            redirects = {"/private": "http://127.0.0.1/secret", "/mixed": "https://mixed.synthetic/a",
                         "/userinfo": "https://user:SECRET@synthetic.example/a", "/scheme": "file:///private",
                         "/query": "https://synthetic.example/a?token=SECRET"}
            reply(handler, status=302, headers={"Location": redirects[handler.path]})
        with fixture(respond) as (port, received):
            mixed = self.http(self.journal("mixed"), port, ["8.8.8.8", "127.0.0.1"])
            with self.assertRaisesRegex(ValueError, "non_public_address"):
                mixed.fetch("http://synthetic.example/mixed", "page", "page:mixed")
            self.assertEqual(received, [], "any private DNS answer forbids the initial socket")
            for index, path in enumerate(["private", "userinfo", "scheme", "query"]):
                http = self.http(self.journal(str(index)), port)
                with self.assertRaises(ValueError):
                    http.fetch(f"http://synthetic.example/{path}", "page", f"page:{index}")
                self.assertEqual(len(received), index + 1)
                self.assertNotIn("SECRET", http.journal.path.read_text(encoding="utf-8"))
        for address in ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "::ffff:8.8.8.8", "2002:0808:0808::1", "224.0.0.1", "100.64.0.1"]:
            self.assertFalse(probe.public_address(address), address)

    def test_date_hits_distinguish_extraction_from_freshness(self):
        rows = probe.load_catalog(CATALOG)[:2]
        events = [{"type": "run", "binding": {}}]
        for index, html in enumerate([
                '<time pubdate datetime="2026-10-10T19:30Z">published</time>',
                '<meta name="pubdate" content="2026-10-13">',
                '<meta name="pubdate" content="2026-10-14">']):
            url = f"https://synthetic.example/{index}"
            result = self.evidence(html, page_url=url, validated_url=url)
            page = {"type": "page", "id": index, "status": "ok", "final_url": url, "retrieved_at": CLOCK, **result}
            events.extend([page, {"type": "sample", "route": rows[0]["route"], "page_id": index}])
            for invalid in ({"conflict_count": False}, {"conflicts": [{}]}, {"reason": "conflicting_evidence"},
                            {"evidence_level": "E4"}, {"evidence_url": url + "x"}):
                self.assertIsNone(probe.page_date_hit({**page, "evidence": {**page["evidence"], **invalid}}))
        found, missing = probe.aggregate(events, rows)["sources"]
        self.assertEqual(found["page_date_hits"], {"E1": 1, "E2": 1})
        self.assertEqual(found["page_date_hit_rate"], 2 / 3)
        self.assertEqual(found["verified_coverage"], 0)
        self.assertIsNone(missing["pubdate_items"])
        self.assertIsNone(missing["item_count"])
        self.assertEqual(missing["page_date_hit_rate"], 0)
        feed = {"type": "feed", "source": rows[0], "source_url": "http://127.0.0.1:18081/feed",
                "status": "ok", "cause": None, "items": [], "format": "rss", "item_count": 1}
        for count in (True, 2, -1, "0", None):
            with self.assertRaisesRegex(ValueError, "journal_schema"):
                probe.validate_event({**feed, "pubdate_items": count}, events[:1])

    def test_saved_verified_label_requires_bound_window_and_valid_capture(self):
        row = probe.load_catalog(CATALOG)[0]
        result = self.evidence('<meta name="pubdate" content="2026-10-13T03:30Z">')
        page = dict(result, type="page", id="a", status="ok", retrieved_at=CLOCK,
                    final_url="https://synthetic.example/a")
        def report(**changes):
            events = [dict(type="run", binding={"window": result["window"]}),
                      dict(type="feed", source=row, status="ok", items=[{}]), {**page, **changes},
                      dict(type="sample", route=row["route"], page_id="a")]
            return probe.aggregate(events, [row])
        self.assertEqual(report()["verified_pages"], 1)
        proof = result["evidence"]
        for changes in [
            dict(evidence=None), dict(evidence=dict(proof, checked_at="2026-10-13T03:59:59Z")),
            dict(evidence=dict(proof, published_at="2026-10-13X03:30:00Z")),
            dict(evidence=dict(proof, published_at="2026-10-13T04:30:00+00:60")),
            dict(evidence=dict(proof, published_at="2026-10-12T03:30:00Z", published_on="2026-10-12")),
            dict(evidence=dict(proof, precision="day", published_at=None)),
            dict(window=dict(result["window"], window="calendar_today")),
        ]:
            data = report(**changes)
            self.assertEqual((data["verified_pages"], data["observed_source_samples"], data["sample_denominator"]),
                             (0, 1, 3), changes)
            self.assertEqual(data["sources"][0]["classifications"], {"unknown": 1})

    def test_short_samples_separate_blocked_duplicate_and_unrecorded_slots(self):
        row = probe.load_catalog(CATALOG)[0]
        feed = dict(type="feed", source=row, status="ok", items=[{}, {}, {}])
        page = dict(type="page", id="a", final_url="https://synthetic.example/a", status="ok",
                    classification="unknown")
        sample = dict(type="sample", route=row["route"], page_id="a")
        events = [dict(type="run", binding={}), feed, page, sample, dict(page, id="b"), dict(sample, page_id="b")]
        def source():
            return probe.aggregate(events, [row])["sources"][0]
        self.assertEqual(source()["short_sample_causes"], {"duplicate_final_url": 1, "sample_not_recorded": 1})
        events.extend([dict(type="page", id="c", status="blocked", cause="http_429"), dict(sample, page_id="c")])
        self.assertEqual(source()["short_sample_causes"], {"duplicate_final_url": 1, "page_http_429": 1})
        self.assertEqual(source()["observed_unique_pages"], 1)

    def test_run_three_unique_global_dedupe_durable_resume_and_raw_aggregate(self):
        rows = probe.load_catalog(CATALOG)[:2]
        items = ''.join(f'<item><link>http://synthetic.example/{path}</link></item>' for path in ['a', 'a', 'b', 'c'])
        items += '<item><link>http://synthetic.example/d</link><pubDate>2026-10-13</pubDate></item>'
        feed = f'<rss><channel>{items}</channel></rss>'.encode()
        def respond(handler):
            if handler.path.startswith('/gov/'):
                reply(handler, feed)
            else:
                reply(handler, b'<meta name="pubdate" content="2026-10-13T03:30Z">')
        with fixture(respond) as (port, received):
            window = probe.evidence_bridge({"operation": "window", "window": "rolling_24h", "now": CLOCK})
            journal = self.journal("engine", now=CLOCK, window=window)
            http = self.http(journal, port)
            report = probe.run_probe(rows, journal, http)
            self.assertEqual([entry['path'] for entry in received if not entry['path'].startswith('/gov/')], ['/a', '/b', '/c'])
            self.assertEqual(report['sample_denominator'], 6)
            self.assertEqual(report['verified_pages'], 6)
            for source in report["sources"]:
                self.assertEqual((source["format"], source["item_count"], source["pubdate_items"]), ("rss", 5, 1))
                self.assertEqual(source["page_date_hits"], {"E1": 3, "E2": 0})
                self.assertEqual(source["page_date_hit_rate"], 1)
            self.assertEqual(report['observed_unique_pages'], 3, 'global final-page dedupe must not count shared source slots twice')
            self.assertEqual(report['raw_event_counts']['page'], 3)
            self.assertEqual(report['raw_event_counts']['sample'], 6)
            self.assertIsNone(report['accuracy'])
            before = len(received)
            self.assertEqual(probe.run_probe(rows, journal, http), report)
            self.assertEqual(len(received), before)
            binding, path = journal.events[0]['binding'], journal.path
            journal.close()
            with probe.Journal(path, binding) as resumed:
                self.assertEqual(probe.run_probe(rows, resumed, self.http(resumed, port)), report)
                self.assertEqual(len(received), before)

    def test_http_terminal_bounds_truncation_and_stop_have_no_secret_body(self):
        def respond(handler):
            if handler.path == '/truncated':
                reply(handler, b'abc', headers={'Content-Length': '20'})
            elif handler.path == '/large':
                reply(handler, b'x' * 101)
            elif handler.path == '/headers':
                reply(handler, headers={'X-Synthetic': 'x' * 17000})
            elif handler.path == '/gzip':
                reply(handler, headers={'Content-Encoding': 'gzip'})
            elif handler.path == '/slow':
                time.sleep(0.3)
                reply(handler)
            elif handler.path == '/redirect':
                reply(handler, status=302, headers={'Location': '/redirect'})
            elif handler.path in ['/403', '/429']:
                reply(handler, b'SECRET-BODY', status=int(handler.path[1:]))
            else:
                reply(handler, b'<html>CAPTCHA SECRET-BODY</html>')
        cases = [('truncated', 'transport_error'), ('large', 'byte_cap'), ('headers', 'header_cap'),
                 ('gzip', 'unsupported_encoding'), ('slow', 'timeout'), ('redirect', 'page_already_requested'),
                 ('403', 'http_403'), ('429', 'http_429'), ('captcha', 'captcha')]
        with fixture(respond) as (port, received):
            for path, cause in cases:
                with self.subTest(path=path):
                    journal = self.journal(path)
                    # Only the delayed response is testing the deadline. The other
                    # cases must reach their protocol checks even on a busy runner.
                    policy = {**probe.POLICY, 'max_bytes': 100}
                    if path == 'slow':
                        policy['timeout'] = 0.15
                    http = self.http(journal, port, policy=policy)
                    with self.assertRaisesRegex(ValueError, cause):
                        http.fetch('http://synthetic.example/' + path, 'page', 'page:' + path)
                    self.assertNotIn('SECRET-BODY', journal.path.read_text(encoding="utf-8"))
                    self.assertEqual(sum(e['type'] == 'request' for e in journal.events), 1)
                    self.assertEqual(sum(e['type'] == 'response' for e in journal.events), 1)
                    before = len(received)
                    if path in ['403', '429', 'captcha']:
                        with self.assertRaisesRegex(ValueError, 'host_stopped'):
                            http.fetch('http://synthetic.example/new', 'page', 'page:new')
                        self.assertEqual(len(received), before)

    def test_journal_rejects_semantically_corrupt_events_even_with_valid_hash(self):
        journal = self.journal('state')
        attempt = {'type': 'attempt', 'id': 'feed:0', 'kind': 'feed', 'url': 'http://127.0.0.1:18081/r'}
        journal.append(attempt)
        with self.assertRaises(ValueError):
            journal.append(attempt)
        with self.assertRaises(ValueError):
            journal.append({'type': 'response', 'request_id': 'never_sent', 'cause': 'timeout'})
        with self.assertRaises(ValueError):
            journal.append({'type': 'invented_verified', 'secret': 'SECRET'})
        binding, path = journal.events[0]['binding'], journal.path
        journal.close()
        event = {'type': 'response', 'request_id': 'never_sent', 'cause': 'timeout'}
        previous = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])['hash']
        payload = {'seq': 2, 'previous': previous, 'event': event}
        with path.open('ab') as stored:
            stored.write(probe.canonical({**payload, 'hash': probe.digest(probe.canonical(payload))}) + b'\n')
        with self.assertRaises(ValueError):
            probe.Journal(path, binding)

    def tls_fixture_contexts(self, hostname="synthetic.example"):
        key, cert = self.directory / 'synthetic-key.pem', self.directory / 'synthetic-cert.pem'
        openssl = openssl_executable()
        self.assertIsNotNone(openssl, 'local TLS acceptance requires openssl, never silently skipped')
        subprocess.run([openssl, 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', str(key), '-out', str(cert),
                        '-days', '1', '-subj', '/CN=' + hostname, '-addext', 'subjectAltName=DNS:' + hostname],
                       check=True, capture_output=True, timeout=30)
        server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server_context.load_cert_chain(cert, key)
        return server_context, ssl.create_default_context(cafile=str(cert))

    def test_real_tls_trust_hostname_pinned_address_host_and_no_credentials(self):
        server_context, client_context = self.tls_fixture_contexts()
        names = []
        server_context.set_servername_callback(lambda sock, name, context: names.append(name))
        with fixture(lambda handler: reply(handler), server_context) as (port, received):
            connects, resolves = [], []
            def resolve(host, timeout):
                resolves.append(host)
                return ['8.8.8.8', '1.1.1.1']
            def connect(address, remote_port, timeout):
                connects.append((address, remote_port))
                return socket.create_connection(('127.0.0.1', port), timeout)
            journal = self.journal('tls-valid')
            http = probe.SafeHTTP(journal, f'http://127.0.0.1:{port}', resolve=resolve, connect=connect, context=client_context)
            with patch.dict(os.environ, {'HTTPS_PROXY': 'http://user:SECRET@127.0.0.1:1', 'HTTP_PROXY': 'http://127.0.0.1:1'}):
                response = http.fetch('https://synthetic.example/a', 'page', 'page:tls')
            self.assertEqual(response['body'], b'<article>synthetic</article>')
            self.assertEqual(connects, [('8.8.8.8', 443)])
            self.assertEqual(resolves, ['synthetic.example'])
            self.assertEqual(received, [{'path': '/a', 'host': 'synthetic.example', 'authorization': None, 'cookie': None}])
            for index, (host, context) in enumerate([('wrong.synthetic', client_context), ('synthetic.example', ssl.create_default_context())]):
                http = self.http(self.journal('tls-refuse' + str(index)), port, context=context)
                with self.assertRaisesRegex(ValueError, 'tls_failed'):
                    http.fetch(f'https://{host}/a', 'page', 'page:tls')
            self.assertEqual(len(received), 1)
            self.assertEqual(names, ['synthetic.example', 'wrong.synthetic', 'synthetic.example'])
        insecure = ssl._create_unverified_context()
        with self.assertRaisesRegex(ValueError, 'unsafe_tls_context'):
            self.http(self.journal('tls-insecure'), 18081, context=insecure)

    def test_translation_export_admits_text_without_borrowing_original_publication(self):
        path = "/blog/2026/10/13/synthetic-project-update"
        url = f"https://kubernetes.io/zh-cn{path}/"
        upstream = f"https://www.kubernetes.dev{path}"
        html = ('<html lang="zh-cn"><head>'
                f'<link rel="canonical" href="{upstream}"><meta property="og:url" content="{url}">'
                f'<link rel="alternate" hreflang="en" href="https://kubernetes.io{path}/">'
                '<meta property="article:published_time" content="2026-10-13T03:30:00Z"></head>'
                f'<body><main><h1>项目更新译文</h1><a href="{upstream}">原文</a><p>公开正文。</p></main></body></html>')
        request = {"html": html, "now": CLOCK, "window": "rolling_24h"}
        extract = probe.evidence_bridge({**request, "operation": "snapshot_article", "url": url, "selector": "main"})
        self.assertEqual(extract, {"title": "项目更新译文", "body": "公开正文。"})
        verdict = probe.evidence_bridge({**request, "operation": "evaluate", "page_url": url,
                                         "validated_url": url, "retrieved_at": CLOCK})
        self.assertEqual(verdict["evidence"]["status"], "unknown")
        self.assertEqual(verdict["evidence"]["reason"], "mismatched_evidence_url")
        self.assertIsNone(verdict["evidence"]["published_at"])

    def test_snapshot_title_ignores_scripts_and_uses_homepage_title(self):
        url = "https://synthetic.example"
        html = ('<title>Publisher home</title><meta name="ArticleTitle" content="Publisher bulletin">'
                '<h1><script>var title1 = "script-only heading"</script><span hidden>hidden heading</span></h1>'
                '<main><p>Public bulletin content.</p><p aria-hidden="true">Hidden menu text.</p></main>')

        def snapshot(content, path, title_selector=None, cluster_title_selector=None):
            return probe.evidence_bridge({"operation": "snapshot_article", "html": content,
                                          "url": url + path, "selector": "main", "title_selector": title_selector,
                                          "cluster_title_selector": cluster_title_selector,
                                          "now": CLOCK, "window": "rolling_24h"})

        article = snapshot(html, "/article")
        self.assertEqual(article, {"title": "Publisher bulletin", "body": "Public bulletin content."})
        with_heading = html.replace('<main>', '<main><h1>Visible headline <script>noise</script></h1>')
        self.assertEqual(snapshot(with_heading, "/article")["title"], "Visible headline")
        self.assertEqual(snapshot(with_heading, "/")["title"], "Publisher home")
        self.assertEqual(snapshot(with_heading, "/", 'meta[name="ArticleTitle"]')["title"], "Publisher bulletin")
        with_lead = with_heading.replace('</h1>', '</h1><h2 id="lead">  Shared headline  </h2>', 1)
        lead = snapshot(with_lead, "/article", cluster_title_selector="#lead")
        self.assertEqual(lead, {"title": "Visible headline", "body": "Public bulletin content.",
                                "cluster_title": "Shared headline"})
        self.assertEqual(snapshot(with_lead, "/article", cluster_title_selector="#missing"),
                         snapshot(with_lead, "/article"))
        hidden = with_lead.replace('id="lead"', 'id="lead" hidden')
        self.assertEqual(snapshot(hidden, "/article", cluster_title_selector="#lead"),
                         snapshot(hidden, "/article"))
        self.assertIsNone(snapshot(html, "/article", "h2.missing"))
        self.assertIsNone(snapshot(html.replace('<main>', '<main hidden>'), "/article"))
        mismatched = '<link rel="canonical" href="https://synthetic.example/different">' + html
        self.assertIsNone(snapshot(mismatched, "/article"))

    @unittest.skipUnless(os.name == "posix", "private publisher spool uses POSIX modes")
    def test_admitted_https_snapshots_feed_the_existing_index_and_resume_offline(self):
        source = probe.load_catalog(CATALOG)[0]
        allowlist = self.directory / "admitted.json"
        allowlist.write_text(json.dumps({"version": 1, "routes": {source["route"]: {
            "source_id": "official-test", "publisher": "publisher-test", "tier": "T1",
            "host": "synthetic.example", "body_selector": "article", "title_selector": "h2.heading",
            "robots_terms_approved": True,
            "cluster_title_selector": "h3.lead",
        }}}), encoding="utf-8")
        routes, sources, policy_sha = probe.read_policy(allowlist, [source])
        feed = '<rss><channel>' + ''.join(f'<item><link>https://{host}/{path}</link></item>' for host, path in (
            ('outside.example', 'private'), ('synthetic.example', 'valid'),
            ('synthetic.example', 'unrelated'), ('synthetic.example', 'redirect'),
        )) + '</channel></rss>'
        html = ('<title>站名</title><article><h2 class="heading">公共政策索引</h2><h3 class="lead">专题引题验证</h3>'
                '<p>面向居民的正式政策原文。</p>'
                '<aside>UNRELATED-MARKER</aside></article>'
                '<meta name="pubdate" content="2026-10-13T03:30:00Z">').encode()

        def publisher(handler):
            if handler.path == '/redirect':
                reply(handler, status=302, headers={'Location': 'https://outside.example/other'})
            elif handler.path == '/unrelated':
                reply(handler, b'<link rel="canonical" href="https://synthetic.example/valid">' + html)
            else:
                reply(handler, html)

        def article(raw, url, entry):
            return probe.evidence_bridge({"operation": "snapshot_article", "html": raw,
                "url": url, "selector": entry["body_selector"], "title_selector": entry["title_selector"],
                "cluster_title_selector": entry["cluster_title_selector"],
                "now": CLOCK, "window": "rolling_24h"})

        server_context, client_context = self.tls_fixture_contexts()
        with fixture(lambda handler: reply(handler, feed.encode())) as (feed_port, feed_requests), \
                fixture(publisher, server_context) as (publisher_port, publisher_requests):
            window = probe.evidence_bridge({"operation": "window", "window": "rolling_24h", "now": CLOCK})
            journal = self.journal("snapshot", now=CLOCK, window=window, snapshot_policy_sha256=policy_sha)
            snapshots = probe.SnapshotBatch(journal.path, routes, sources)
            dns = []

            def resolve(host, timeout):
                dns.append(host)
                return ['8.8.8.8']

            def connector(address, port, timeout):
                endpoint = publisher_port if port == 443 else feed_port
                return socket.create_connection(('127.0.0.1', endpoint), timeout)

            http = probe.SafeHTTP(journal, f'http://127.0.0.1:{feed_port}', resolve=resolve, connect=connector,
                                  context=client_context)
            with patch.object(probe, 'iso_now', return_value=CLOCK):
                report = probe.run_probe([source], journal, http, snapshots=snapshots)
            self.assertEqual(report['sample_denominator'], 3)
            self.assertEqual(len(feed_requests), 1)
            self.assertEqual([row['path'] for row in publisher_requests], ['/valid', '/unrelated', '/redirect'])
            self.assertNotIn('outside.example', dns)
            self.assertNotIn('UNRELATED-MARKER', journal.path.read_text(encoding="utf-8"))
            self.assertEqual(len(list(snapshots.paths.glob('*.html'))), 1)
            output = snapshots.export(journal.events, article)
            manifest = self.directory / output['manifest']
            valid = json.loads(manifest.read_bytes())['documents']
            self.assertEqual(output['documents'], 1)
            self.assertEqual(valid[0]['title'], '公共政策索引')
            self.assertEqual(valid[0]['cluster_title'], '专题引题验证')
            self.assertEqual(valid[0]['body'], '面向居民的正式政策原文。')
            self.assertEqual((manifest.parent / valid[0]['snapshot']).read_bytes(), html)

            self.assertEqual(valid[0]['registered_publisher'], 'publisher-test')
            database = self.directory / 'index.sqlite'
            registry = self.directory / 'publishers.json'
            registry.write_bytes((self.directory / output['publishers']).read_bytes())
            ingest = [sys.executable, str(ROOT / 'scripts/spec82-index-ingest.py'), '--gateway', '--inbox', str(self.directory),
                      '--database', str(database), '--now', CLOCK]
            publication = json.loads(subprocess.check_output([*ingest, '--publish-batch', str(manifest)], timeout=30))
            self.assertEqual(publication['manifest_sha256'], output['manifest_sha256'])
            self.assertEqual(json.loads(subprocess.check_output(ingest, timeout=30))['processed'], 1)
            search = [sys.executable, str(ROOT / 'scripts/spec82-index-search.py'), '--database', str(database),
                      '--publishers', str(registry), '--strict', '--now', CLOCK]
            found = json.loads(subprocess.check_output([*search, '--query', '公共政策'], timeout=30))['results']
            self.assertEqual([(row['url'], row['status']) for row in found], [('https://synthetic.example/valid', 'verified')])
            alias_results = json.loads(subprocess.check_output([*search, '--query', '专题引题验证'], timeout=30))['results']
            self.assertEqual(alias_results, [])
            local = [*search, '--gateway']
            query = json.dumps('公共政策').encode()
            hit = json.loads(subprocess.check_output(local, input=query, timeout=30))['results']
            self.assertEqual(hit[0]['publisher'], 'publisher-test')
            registry.write_text(json.dumps({'official-test': {'publisher': 'other', 'tier': 'T1'}}))
            drift = subprocess.run(local, input=query, capture_output=True, timeout=30)
            self.assertEqual(drift.returncode, 1)
            self.assertFalse(drift.stdout)
            before = manifest.read_bytes()
            binding, path = journal.events[0]['binding'], journal.path
            journal.close()
            with probe.Journal(path, binding) as resumed:
                self.assertEqual(snapshots.export(resumed.events, article), output)
                self.assertEqual(len(publisher_requests), 3)
                (manifest.parent / valid[0]['snapshot']).write_bytes(b'tampered')
                with self.assertRaisesRegex(ValueError, 'snapshot digest mismatch'):
                    snapshots.export(resumed.events, article)
            self.assertEqual(manifest.read_bytes(), before)
            coverage = self.journal("coverage", now=CLOCK, window=window, coverage_policy_sha256=policy_sha)
            client = probe.SafeHTTP(coverage, http.origin, resolve=resolve, connect=connector, context=client_context)
            with patch.object(probe, "iso_now", return_value=CLOCK):
                measured = probe.run_probe([source], coverage, client, coverage_routes=routes)
            self.assertEqual(measured["sources"], report["sources"])
            self.assertNotIn("outside.example", dns)
            self.assertNotIn("UNRELATED-MARKER", coverage.path.read_text(encoding="utf-8"))
            self.assertFalse((self.directory / "coverage-snapshots").exists())
            self.assertEqual([row["path"] for row in publisher_requests], ["/valid", "/unrelated", "/redirect"] * 2)

    def test_interrupted_attempts_and_requests_never_resend_and_origin_stop(self):
        rows = probe.load_catalog(CATALOG)
        expected = ['proxy_required' if row['note'] == '走代理' else
                    'robots_review_hold' if row['route'] in probe.ROBOTS_HOLDS else
                    'dynamic_content_url_hold' if row['route'] == '/infoq/recommend' else
                    'waf_challenge_hold' if row['route'] in probe.WAF_HOLDS else
                    'publisher_terms_hold' if row['route'] in probe.TERMS_HOLDS else
                    'unsafe_feed_redirect' if row['route'] == '/nbd/daily' else
                    'unsupported_rank_category' if row['route'] == '/163/news/rank/whole/click/day'
                    else 'host_stopped' for row in rows[1:]]
        window = probe.evidence_bridge({'operation': 'window', 'now': CLOCK, 'window': 'rolling_24h'})
        with fixture(lambda handler: reply(handler, b'<html>not an RSS feed SECRET-BODY</html>')) as (port, received):
            journal = self.journal('origin-stop', now=CLOCK, window=window)
            report = probe.run_probe(rows, journal, self.http(journal, port))
            self.assertEqual(len(received), 1)
            self.assertEqual(report['sample_denominator'], 273)
            self.assertEqual(report['observed_unique_pages'], 0)
            self.assertEqual(report['sources'][0]['cause'], 'html_not_feed')
            self.assertEqual([row['cause'] for row in report['sources'][1:]], expected)
            self.assertTrue(all(e['no_request'] for e in journal.events if e['type'] == 'feed' and e['source']['route'] != rows[0]['route']))
            journal = self.journal('crash', now=CLOCK, window=window)
            origin = f'http://127.0.0.1:{port}'
            feed_id = 'feed:' + probe.digest(rows[0]['route'].encode())
            url = origin + rows[0]['route']
            journal.append({'type': 'attempt', 'id': feed_id, 'kind': 'feed', 'url': url})
            journal.append({'type': 'request', 'id': feed_id + ':0', 'attempt_id': feed_id, 'kind': 'feed', 'url': url,
                            'host': '127.0.0.1', 'address': '127.0.0.1', 'at': time.time()})
            binding, path = journal.events[0]['binding'], journal.path
            journal.close()
            with probe.Journal(path, binding) as resumed:
                report = probe.run_probe(rows, resumed, self.http(resumed, port))
                self.assertEqual(len(received), 1, 'crash/resume cannot send any already-attempted or stopped-origin request')
                self.assertEqual(report['sources'][0]['cause'], 'interrupted_attempt')
                self.assertEqual([row['cause'] for row in report['sources'][1:]], expected)
            self.assertNotIn('SECRET-BODY', path.read_text(encoding="utf-8"))

    def test_rate_hop_total_request_caps_and_invalid_policy_fail_closed(self):
        def respond(handler):
            index = int(handler.path[1:])
            reply(handler, status=302 if index < 3 else 200, headers={'Location': f'/{index + 1}'})
        with fixture(respond) as (port, received):
            http = self.http(self.journal('hops'), port)
            with self.assertRaisesRegex(ValueError, 'redirect_cap'):
                http.fetch('http://synthetic.example/0', 'page', 'page:hops')
            self.assertEqual(len(received), 3)
        with fixture(lambda handler: reply(handler)) as (port, received):
            now, waits = [1000.0], []
            def sleep(seconds):
                waits.append(seconds)
                now[0] += seconds
            journal = self.journal('rate')
            http = self.http(journal, port, clock=lambda: now[0], sleep=sleep, policy={**probe.POLICY, 'max_requests': 4, 'global_per_minute': 2, 'host_per_minute': 1})
            for index in range(4):
                http.fetch(f'http://synthetic{index % 2}.example/{index}', 'page', 'page:' + str(index))
            self.assertEqual(len(received), 4)
            self.assertEqual(len(waits), 1)
            self.assertGreaterEqual(waits[0], 60)
            with self.assertRaisesRegex(ValueError, 'request_cap'):
                http.fetch('http://third.example/a', 'page', 'page:cap')
            self.assertEqual(len(received), 4)
            now[0] = 999
            with self.assertRaises(ValueError):
                http.fetch('http://fourth.example/a', 'page', 'page:rollback')
        for key, value in [('timeout', float('nan')), ('max_requests', 2.5), ('max_redirects', True), ('version', 0.5), ('max_bytes', 1048577)]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'invalid_policy'):
                self.http(self.journal('policy' + key), 18081, policy={**probe.POLICY, key: value})

    def test_literal_private_urls_refused_and_encoded_publisher_path_preserved(self):
        for value in ['http://127.0.0.1/a', 'http://10.0.0.1/a', 'https://[::1]/a', 'https://[::ffff:8.8.8.8]/a',
                      'https://synthetic.example/a%0d%0aX-Private:value', 'https://synthetic.example/a?password=SECRET']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                probe.publisher_url(value)
        self.assertEqual(probe.publisher_url('https://synthetic.example/a%2Fb'), 'https://synthetic.example/a%2Fb')

    def test_cli_binding_operator_gate_offline_aggregate_and_mismatch(self):
        path = self.directory / 'cli.jsonl'
        args = ['--artifact', str(path), '--origin', 'http://127.0.0.1:18081', '--now', CLOCK]
        command = [sys.executable, str(ROOT / 'scripts/spec82-subscription-probe.py')]
        denied = subprocess.run([*command, 'run', *args], capture_output=True, timeout=20)
        self.assertEqual(denied.returncode, 1)
        self.assertEqual(denied.stderr.splitlines(), [b'subscription_probe_failed_closed'])
        self.assertFalse(path.exists())
        binding = probe.make_binding(CATALOG, 'http://127.0.0.1:18081', CLOCK, 'rolling_24h')
        with probe.Journal(path, binding):
            pass
        output = subprocess.run([*command, 'aggregate', *args], capture_output=True, timeout=20, check=True)
        report = json.loads(output.stdout)
        self.assertEqual(report['sample_denominator'], 273)
        self.assertEqual(len(report['sources']), 91)
        self.assertIsNone(report['accuracy'])
        mismatch = subprocess.run([*command, 'aggregate', *args, '--window', 'calendar_today'], capture_output=True, timeout=20)
        self.assertEqual(mismatch.returncode, 1)
        self.assertEqual(mismatch.stdout, b'')
        self.assertEqual(mismatch.stderr.splitlines(), [b'subscription_probe_failed_closed'])
        original = path.read_bytes()
        lock = path.with_suffix(".lock")
        lock.unlink()
        missing = subprocess.run([*command, 'aggregate', *args], capture_output=True, timeout=20)
        self.assertEqual(missing.returncode, 1)
        self.assertEqual(missing.stdout, b'')
        self.assertFalse(lock.exists())
        self.assertEqual(path.read_bytes(), original)
        for origin in ['http://localhost:18081', 'http://127.0.0.1:8000', 'http://127.0.0.1:8080', 'http://127.0.0.1:8317',
                       'https://127.0.0.1:18081', 'http://127.0.0.1:18081/', 'http://user:SECRET@127.0.0.1:18081']:
            with self.subTest(origin=origin), self.assertRaises(ValueError):
                probe.isolated_origin(origin)

    def government_policy(self):
        return {gov.ROUTE: dict(source_id="gov-test", publisher="gov-test", tier="T1", host="www.gov.cn",
                                robots_terms_approved=True, rsshub_article_limit=3, rsshub_transport=gov.MODE)}

    def test_isolated_government_selection_pins_image_code_origin_and_approval(self):
        policy = self.directory / "gov.json"
        routes = self.government_policy()
        policy.write_bytes(probe.canonical(dict(version=1, routes=routes)))
        report = probe.preview(CATALOG, gov.ORIGIN, policy, False)
        self.assertEqual(report["upstream_requests"], 8)
        self.assertEqual(report["probe_limits"], {**probe.POLICY, "max_requests": 9, "max_redirects": 0})
        self.assertEqual(report["rsshub_transport"]["image"], gov.IMAGE)
        self.assertEqual(report["rsshub_transport"]["bridge_sha256"], probe.digest(gov.BRIDGE.read_bytes()))
        with self.assertRaises(ValueError):
            probe.preview(CATALOG, gov.ORIGIN, policy, True)
        with self.assertRaises(ValueError):
            probe.preview(CATALOG, "http://127.0.0.1:18082", policy, False)
        for extra in ({"host": "gov.cn"}, {"tier": "T2"}, {"rsshub_transport": "unknown"},
                      {"proxy": False}, {"robots_terms_approved": False}, {"rsshub_article_limit": None}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                probe.coverage_options({gov.ROUTE: {**routes[gov.ROUTE], **extra}}, False, gov.ORIGIN)
        misplaced = self.directory / "misplaced.json"
        for extra in ({"rsshub_transport": gov.MODE}, {"scheduled_snapshots_approved": True}):
            misplaced.write_bytes(probe.canonical(dict(version=1, routes=routes, **extra)))
            with self.assertRaisesRegex(ValueError, "invalid RSSHub source policy"):
                probe.preview(CATALOG, gov.ORIGIN, misplaced, False)
        with self.assertRaises(ValueError):
            probe.coverage_options({**routes, "/other": {}}, False, gov.ORIGIN)
        with self.assertRaises(ValueError):
            gov.options(routes, False, gov.ORIGIN, "another image")
        with self.assertRaisesRegex(ValueError, "bridge_changed"), patch("subprocess.Popen") as process:
            gov.isolated_feed("0" * 64, None, None)
        process.assert_not_called()
        if os.name == "posix":
            path = self.directory / "gov.jsonl"
            def binding():
                return dict(origin=gov.ORIGIN, catalog=probe.load_catalog(CATALOG),
                            catalog_sha256=report["catalog_sha256"])
            for selection in (None, "", "0" * 64):
                with self.assertRaises(ValueError):
                    probe.bind_selection(binding(), path, policy, False, selection, True)
            actual = binding()
            probe.bind_selection(actual, path, policy, False, report["selection_sha256"], True)
            self.assertEqual(actual["policy"], report["probe_limits"])
            self.assertEqual(actual["rsshub_transport"], report["rsshub_transport"])
            self.assertFalse(path.exists())

    def test_normal_probe_import_does_not_require_operator_transport_in_the_release(self):
        with patch.dict(sys.modules, {"spec82_rsshub_government": None}):
            released = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(released)
            self.assertEqual(released.coverage_options({"/ordinary": {}}, False), {})
            self.assertEqual(released.bounded_feed_urls({}), {})
            self.assertEqual(released.coverage_options({gov.ROUTE: {"rsshub_article_limit": 3}}, False),
                             {"rsshub_queries": {gov.ROUTE: "sorted=false&limit=3"}})

    def qbitai_policy(self):
        return {qb.ROUTE: dict(source_id="qbitai-news", publisher="qbitai-com", tier="T3",
                host=qb.HOST, robots_terms_approved=True, rsshub_transport=qb.MODE)}

    def test_qbitai_native_rss_requires_an_approved_selection_and_canonical_utf8_path(self):
        policy = self.directory / "qbitai.json"
        sources = self.qbitai_policy()
        policy.write_bytes(probe.canonical(dict(version=1, routes=sources)))
        report = probe.preview(CATALOG, gov.ORIGIN, policy, False)
        self.assertEqual((report["sample_slots"], report["upstream_requests"]), (3, 22))
        self.assertEqual(report["probe_limits"], {**probe.POLICY, "max_redirects": 0, "max_requests": 23})
        transport = report["rsshub_transport"]
        self.assertEqual(transport["adapter_sha256"], probe.digest(Path(qb.__file__).read_bytes()))
        binding = dict(coverage_policy_sha256=report["policy_sha256"], origin=gov.ORIGIN,
                       rsshub_transport=transport, rsshub_queries=report["rsshub_queries"])
        local = gov.ORIGIN + "/qbitai/category/%E8%B5%84%E8%AE%AF?sorted=false"
        self.assertEqual(probe.bounded_feed_urls(binding), {qb.ROUTE: local})
        self.assertTrue(probe.valid_feed_query(local, probe.urlsplit(local), binding))
        for value in (local.lower(), local.replace("false", "true"), local + "&limit=3", probe.unquote(local)):
            self.assertFalse(probe.valid_feed_query(value, probe.urlsplit(value), binding))
        for bad in (dict(index=gov.INDEX), dict(mode=gov.MODE), dict(review_sha256={}), dict(max_redirects=1)):
            with self.assertRaises(ValueError):
                probe.bounded_feed_urls({**binding, "rsshub_transport": {**transport, **bad}})
        for change in (dict(host="qbitai.com"), dict(tier="T1"), dict(robots_terms_approved=False),
                       dict(rsshub_article_limit=3), dict(rsshub_transport=gov.MODE)):
            with self.assertRaises(ValueError):
                probe.coverage_options({qb.ROUTE: {**sources[qb.ROUTE], **change}}, False, gov.ORIGIN)
        with self.assertRaises(ValueError):
            probe.coverage_options({**sources, **self.cac_policy()}, False, gov.ORIGIN)
        with self.assertRaises(ValueError):
            probe.preview(CATALOG, gov.ORIGIN, policy, True)

    def qbitai_feed(self, urls):
        return ('<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>' +
                f'<atom:link rel="self" href="{qb.FEED.lower()}"/>' +
                "".join(f'<item><link>{url}</link><pubDate>Tue, 13 Oct 2026 03:30:00 GMT</pubDate></item>'
                        for url in urls) + '</channel></rss>').encode()

    def test_qbitai_inspects_all_native_items_before_any_article_and_compares_both_parsers(self):
        from unittest.mock import Mock
        urls = [qb.BASE + f"/2026/10/{i}.html" for i in range(21)]
        def links(blob, kind="application/rss+xml"):
            return qb.native_links(dict(body=blob, content_type=kind))
        self.assertEqual(links(self.qbitai_feed(urls[:20])), urls[:20])
        for tail in (urls[0], "", urls[-1].replace("/10/", "/13/"), urls[-1] + "?query",
                     urls[-1].replace("https:", "http:"), urls[-1].replace(qb.HOST, "example.org"),
                     urls[-1].replace("20.html", "20.pdf"), urls[-1] + "</link><link>" + urls[-2]):
            with self.subTest(tail=tail), self.assertRaises(ValueError):
                links(self.qbitai_feed(urls[:10] + [tail]))
        rss = self.qbitai_feed(urls[:4])
        for data in (b"<!DOCTYPE rss>" + rss, self.qbitai_feed(urls), self.qbitai_feed([]), b"\xff",
                     rss.replace(b'rel="self"', b'rel="other"'), rss.replace(b"/category/", b"/tag/")):
            with self.assertRaises(ValueError):
                links(data)
        with self.assertRaises(ValueError):
            links(rss, "text/html")
        client = Mock()
        client.fetch.side_effect = lambda url, *a, **k: dict(final_url=url, body=rss,
            content_type="application/xml" if url == qb.FEED else "text/html", sha256=qb.REVIEWS.get(url))
        reader = qb.Publisher(client, self.qbitai_policy()[qb.ROUTE])
        def refuse(url, kind):
            before = client.fetch.call_count
            with self.assertRaisesRegex(ValueError, "publisher_not_admitted"):
                reader.request(url, kind)
            self.assertEqual(before, client.fetch.call_count)
        refuse(qb.FEED, "rss")
        reader.review()
        refuse(qb.BASE + "/feed", "rss")
        self.assertEqual(reader.request(qb.FEED, "rss"), rss)
        refuse(urls[0], "article")
        refuse(urls[:4][::-1], "rss_links")
        refuse(urls[:3], "rss_links")
        self.assertEqual(reader.request(urls[:4], "rss_links"), b"approved")
        refuse(urls[:4], "rss_links")
        refuse(urls[1], "article")
        for url in urls[:4]:
            reader.request(url, "article")
        refuse(urls[4], "article")
        with self.assertRaises(ValueError):
            reader.accept_feed(probe.parse_feed(self.qbitai_feed(urls[:3])))
        reader.accept_feed(probe.parse_feed(rss))
        reader.page(urls[0])
        for url in (urls[0], urls[3]):
            with self.assertRaises(ValueError):
                reader.page(url)

    def test_qbitai_tls_limits_order_page_reuse_and_resume(self):
        server, client = self.tls_fixture_contexts(qb.HOST)
        routes = self.qbitai_policy()
        rows = [r for r in probe.load_catalog(CATALOG) if r["route"] == qb.ROUTE]
        reviews = {url: probe.digest(b"rules") for url in qb.REVIEWS}
        links = [qb.BASE + f"/2026/10/{number}.html" for number in range(6)]
        rss = self.qbitai_feed(links)
        window = probe.evidence_bridge({"operation": "window", "now": CLOCK, "window": "rolling_24h"})
        def respond(handler):
            url = qb.BASE + handler.path
            if url in reviews:
                reply(handler, b"changed" if label == "changed" else b"rules")
            elif url == qb.FEED:
                reply(handler, rss, headers={"Content-Type": "application/rss+xml; charset=UTF-8"})
            elif label == "throttle" and url == links[1]:
                reply(handler, b"PRIVATE-BODY", status=429)
            else:
                reply(handler, b'<meta property="article:published_time" content="2026-10-13T03:30Z">PRIVATE-BODY',
                      headers={"Content-Type": "text/html"})

        def serve(expected, start, request, *, route):
            self.assertEqual(route, qb.ROUTE)
            start()
            self.assertEqual(request(qb.FEED, "rss"), rss)
            request(links, "rss_links")
            for url in links:
                request(url, "article")
            return 200, rss

        with patch.dict(qb.REVIEWS, reviews), patch.object(gov, "isolated_feed", side_effect=serve) as runner, \
                fixture(respond, server) as (port, received):
            binding = dict(catalog=rows, now=CLOCK, window=window, origin=gov.ORIGIN,
                           coverage_policy_sha256="a" * 64, selection_sha256="b" * 64,
                           **probe.coverage_options(routes, False, gov.ORIGIN))
            for label, cause, count in (("ok", None, 8), ("changed", "publisher_policy_changed", 1),
                                       ("throttle", "http_429", 4)):
                received.clear()
                now = [1000]
                def transport(log):
                    return probe.SafeHTTP(log, gov.ORIGIN, resolve=lambda *_: ["8.8.8.8"], context=client,
                        connect=lambda *args: socket.create_connection(("127.0.0.1", port), args[-1]),
                        sleep=lambda delay: now.append(now[-1] + delay), clock=lambda: now[-1])
                journal = self.journal("qb-" + label, **binding)
                result = probe.run_probe(rows, journal, transport(journal), coverage_routes=routes)
                self.assertEqual([qb.BASE + r["path"] for r in received], [*reviews, qb.FEED, *links][:count])
                self.assertEqual(result["sources"][0]["cause"], cause)
                self.assertEqual(result["observed_unique_pages"], 0 if cause else 3)
                if cause is None:
                    self.assertGreaterEqual(now[-1], 1060)
                    self.assertEqual([e["page_url"] for e in journal.events if e["type"] == "sample"], links[:3])
                    feed = next(e for e in journal.events if e["type"] == "feed")
                    before = journal.events[:journal.events.index(feed)]
                    for update in (dict(items=feed["items"][::-1]), dict(item_count=7), dict(rejected_urls=1)):
                        with self.assertRaisesRegex(ValueError, "journal_state"):
                            probe.validate_event({**feed, **update}, before)
                    for url in (next(iter(reviews)), qb.FEED, links[-1]):
                        req = next(e for e in before if e["type"] == "request" and e["url"] == url)
                        with self.assertRaisesRegex(ValueError, "journal_state"):
                            probe.validate_event(feed, [e for e in before if e.get("request_id") != req["id"]])
                journal.close()
                saved = journal.path.read_bytes()
                self.assertNotIn(b"PRIVATE-", saved)
                with probe.Journal(journal.path, journal.events[0]["binding"]) as reopened:
                    self.assertEqual(probe.run_probe(rows, reopened, transport(reopened), coverage_routes=routes), result)
                self.assertEqual(saved, journal.path.read_bytes())
                self.assertEqual(len(received), count)
            self.assertEqual(runner.call_count, 3)

    def cac_policy(self):
        return {gov.CAC_ROUTE: dict(source_id="cac-releases", publisher="cac-test", tier="T1",
                host="www.cac.gov.cn", robots_terms_approved=True, rsshub_transport=gov.CAC_MODE)}

    def test_cac_selection_pins_the_channel_review_and_disallows_other_sources(self):
        route = gov.CAC_ROUTE
        policy = self.directory / "cac.json"
        policy.write_bytes(probe.canonical(dict(version=1, routes=self.cac_policy())))
        report = probe.preview(CATALOG, gov.ORIGIN, policy, False)
        proof = report["rsshub_transport"]
        self.assertEqual((report["upstream_requests"], report["sample_slots"]), (33, 3))
        self.assertEqual(report["probe_limits"], {**probe.POLICY, "max_redirects": 0, "max_requests": 34})
        self.assertEqual((proof["review_sha256"], proof["homepage"], proof["index"]),
                         (gov.CAC_REVIEWS, gov.CAC_HOME, gov.CAC_INDEX))
        bound = dict(origin=gov.ORIGIN, coverage_policy_sha256=report["policy_sha256"],
                     rsshub_queries=report["rsshub_queries"], rsshub_transport=proof)
        self.assertEqual(probe.bounded_feed_urls(bound), {route: gov.ORIGIN + route + "?sorted=false"})
        for key, value in (("index", gov.INDEX), ("homepage", gov.CAC_INDEX), ("review_sha256", gov.REVIEWS),
                           ("mode", gov.NEWS_MODE)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                probe.bounded_feed_urls({**bound, "rsshub_transport": {**proof, key: value}})
        with self.assertRaises(ValueError):
            probe.preview(CATALOG, gov.ORIGIN, policy, True)
        for extra in ({"host": "www.gov.cn"}, {"tier": "T2"}, {"robots_terms_approved": False},
                      {"rsshub_article_limit": 3}, {"prior_article_sha256": ["a" * 64]}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                probe.coverage_options({route: {**self.cac_policy()[route], **extra}}, False, gov.ORIGIN)

    def test_cac_requires_all_links_before_details_and_rejects_reordered_or_incomplete_feeds(self):
        from unittest.mock import Mock
        original = gov.CAC_BASE + "/2026-12/01/c_123.htm"
        path = original.removeprefix(gov.CAC_BASE)
        http = Mock()
        http.fetch.side_effect = lambda url, *a, **kw: dict(final_url=url, body=b"sample", content_type="text/html",
                                                           sha256=gov.CAC_REVIEWS.get(url, "a" * 64))
        reader = gov.Publisher(http, self.cac_policy()[gov.CAC_ROUTE], gov.CAC_ROUTE)
        def denied(value, kind="html"):
            before = http.fetch.call_count
            with self.assertRaisesRegex(ValueError, "publisher_not_admitted|page_already_requested"):
                reader.request(value, kind)
            self.assertEqual(before, http.fetch.call_count)
        denied(gov.CAC_HOME)
        reader.review()
        denied(gov.CAC_INDEX)
        denied(gov.CAC_HOME, "json")
        denied([gov.CAC_INDEX], "cac_channels")
        reader.request(gov.CAC_HOME, "html")
        denied(gov.CAC_INDEX)
        for channels in ([], [gov.CAC_INDEX, gov.INDEX], [gov.INDEX], [gov.CAC_INDEX + "?a"]):
            denied(channels, "cac_channels")
        self.assertEqual(reader.request([gov.CAC_INDEX], "cac_channels"), b"approved")
        denied([gov.CAC_INDEX], "cac_channels")
        denied(gov.CAC_INDEX.replace("1.htm", "2.htm"))
        denied([path], "cac_links")
        reader.request(gov.CAC_INDEX, "html")
        denied(original)
        for tail in (None, "", path, original.replace("https:", "http:"), path + "?x", path + "#other",
                     path.replace("-12/01", "-02/29"), path.replace("/c_", "/%63_"), path + "\n",
                     "https://other.example" + path, "https://www.cac.gov.cn:443" + path,
                     "https://user@www.cac.gov.cn" + path, "/wxzf/" + path, "../" + path):
            denied([original, tail], "cac_links")
        denied([], "cac_links")
        denied([path.replace("123", str(i)) for i in range(31)], "cac_links")
        links = [original, original.replace("123", "124").replace("https:", "http:")]
        self.assertEqual(reader.request(["../.." + path, links[1]], "cac_links"), b"approved")
        denied(links, "cac_links")
        denied(links[1])
        reader.request(links[0], "html")
        denied(links[0])
        def feed(urls):
            return dict(format="rss", items=[{"page_url": u} for u in urls])
        with self.assertRaisesRegex(ValueError, "invalid_feed"):
            reader.accept_feed(feed(links))
        reader.request(links[1], "html")
        with self.assertRaisesRegex(ValueError, "invalid_feed"):
            reader.accept_feed(feed(links[::-1]))
        parsed = feed(links)
        reader.accept_feed(parsed)
        normalized = [u.replace("http:", "https:") for u in links]
        self.assertEqual([i["page_url"] for i in parsed["items"]], normalized)
        self.assertEqual([call.args[0] for call in http.fetch.call_args_list],
                         [*gov.CAC_REVIEWS, gov.CAC_HOME, gov.CAC_INDEX, *normalized])

    def test_cac_tls_stops_at_first_refusal_and_replays_three_exact_pages_without_network(self):
        server, client = self.tls_fixture_contexts("www.cac.gov.cn")
        selected = gov.CAC_ROUTE
        routes = self.cac_policy()
        rows = [r for r in probe.load_catalog(CATALOG) if r["route"] == selected]
        reviews = {url: probe.digest(b"review") for url in gov.CAC_REVIEWS}
        links = [gov.CAC_BASE + f"/2026-10/13/c_{n}.htm" for n in range(5)]
        window = probe.evidence_bridge({"operation": "window", "now": CLOCK, "window": "rolling_24h"})
        body = b'<meta property="article:published_time" content="2026-10-13T03:30Z"><p>PRIVATE-BODY</p>'

        def respond(handler):
            url = gov.CAC_BASE + handler.path
            if url in reviews:
                reply(handler, b"drift" if label == "changed" else b"review")
            elif url == links[1] and label == "throttle":
                reply(handler, b"PRIVATE-ERROR", status=429)
            else:
                bad_encoding = label == "wrong-charset" and url == links[0]
                bad_type = label == "wrong-type" and url == gov.CAC_HOME
                headers = {"Content-Type": "text/plain" if bad_type else
                           "text/html;charset=GBK" if bad_encoding else "text/html;charset=UTF-8"}
                reply(handler, b"\xff" if label == "invalid" and url == gov.CAC_INDEX else body, headers=headers)

        def serve(expected, start, request, *, route):
            self.assertEqual(route, selected)
            start()
            request(gov.CAC_HOME, "html")
            request([gov.CAC_INDEX], "cac_channels")
            request(gov.CAC_INDEX, "html")
            request(links, "cac_links")
            for url in links:
                request(url, "html")
            return 200, ("<rss><channel>" + "".join("<item><link>" + url +
                         "</link><pubDate>Tue, 13 Oct 2026 03:30:00 GMT</pubDate></item>" for url in links)
                         + "</channel></rss>").encode()

        with patch.dict(gov.CAC_REVIEWS, reviews), patch.object(gov, "isolated_feed", side_effect=serve) as runner, \
                fixture(respond, server) as (port, received):
            binding = dict(catalog=rows, now=CLOCK, window=window, origin=gov.ORIGIN,
                           coverage_policy_sha256="a" * 64, selection_sha256="b" * 64,
                           **probe.coverage_options(routes, False, gov.ORIGIN))
            for label, cause, requests in (("ok", None, 8), ("changed", "publisher_policy_changed", 1),
                                           ("wrong-type", "invalid_html_encoding", 2),
                                           ("invalid", "invalid_html_encoding", 3),
                                           ("wrong-charset", "invalid_html_encoding", 4),
                                           ("throttle", "http_429", 5)):
                received.clear()
                now = [1000]
                def transport(log):
                    return probe.SafeHTTP(log, gov.ORIGIN, resolve=lambda *_: ["8.8.8.8"], context=client,
                        connect=lambda *args: socket.create_connection(("127.0.0.1", port), args[-1]),
                        sleep=lambda delay: now.append(now[-1] + delay), clock=lambda: now[-1])
                journal = self.journal("cac-" + label, **binding)
                result = probe.run_probe(rows, journal, transport(journal), coverage_routes=routes)
                self.assertEqual([gov.CAC_BASE + r["path"] for r in received],
                                 [*reviews, gov.CAC_HOME, gov.CAC_INDEX, *links][:requests])
                self.assertEqual(result["sources"][0]["cause"], cause)
                self.assertEqual(result["observed_unique_pages"], 0 if cause else 3)
                if not cause:
                    self.assertGreaterEqual(now[-1], 1060)
                    self.assertEqual([e["page_url"] for e in journal.events if e["type"] == "sample"], links[:3])
                    feed = next(e for e in journal.events if e["type"] == "feed")
                    before = journal.events[:journal.events.index(feed)]
                    for update in (dict(items=feed["items"][::-1]), dict(item_count=6), dict(rejected_urls=1)):
                        with self.assertRaisesRegex(ValueError, "journal_state"):
                            probe.validate_event({**feed, **update}, before)
                    for url in (next(iter(reviews)), gov.CAC_HOME, gov.CAC_INDEX, links[-1]):
                        req = next(e for e in before if e["type"] == "request" and e["url"] == url)
                        with self.assertRaisesRegex(ValueError, "journal_state"):
                            probe.validate_event(feed, [e for e in before if e.get("request_id") != req["id"]])
                journal.close()
                saved = journal.path.read_bytes()
                self.assertNotIn(b"PRIVATE-", saved)
                with probe.Journal(journal.path, journal.events[0]["binding"]) as reopened:
                    self.assertEqual(probe.run_probe(rows, reopened, transport(reopened), coverage_routes=routes), result)
                self.assertEqual(saved, journal.path.read_bytes())
                self.assertEqual(len(received), requests)
            self.assertEqual(runner.call_count, 6)

    def library_policy(self):
        return {gov.LIBRARY_ROUTE: dict(source_id="gov-library", publisher="gov-test", tier="T1",
                host="www.gov.cn", robots_terms_approved=True, rsshub_transport=gov.LIBRARY_MODE,
                prior_article_sha256=["%064x" % n for n in range(3)])}

    def test_library_selection_binds_one_https_index_three_prior_articles_and_no_retention(self):
        route = gov.LIBRARY_ROUTE
        source = self.library_policy()[route]
        policy = self.directory / "library.json"
        policy.write_bytes(probe.canonical(dict(version=1, routes=self.library_policy())))
        report = probe.preview(CATALOG, gov.ORIGIN, policy, False)
        self.assertEqual((report["upstream_requests"], report["sample_slots"]), (6, 3))
        self.assertEqual(report["probe_limits"], {**probe.POLICY, "max_redirects": 0, "max_requests": 7})
        proof = report["rsshub_transport"]
        self.assertEqual([proof["max_" + key + "_reads"] for key in ("review", "discovery", "article")], [2, 1, 3])
        self.assertEqual(proof["prior_article_sha256"], source["prior_article_sha256"])
        self.assertEqual((proof["index"], proof["handler_input"]), (gov.LIBRARY_INDEX, gov.LIBRARY_INPUT))
        bound = dict(origin=gov.ORIGIN, coverage_policy_sha256=report["policy_sha256"],
                     rsshub_queries=report["rsshub_queries"], rsshub_transport=proof)
        self.assertEqual(probe.bounded_feed_urls(bound), {route: gov.ORIGIN + route + "?sorted=false"})
        for key, value in (("index", gov.INDEX), ("handler_input", gov.LIBRARY_INDEX), ("mode", gov.NEWS_MODE)):
            with self.assertRaisesRegex(ValueError, "query binding"):
                probe.bounded_feed_urls({**bound, "rsshub_transport": {**proof, key: value}})
        with self.assertRaises(ValueError):
            probe.preview(CATALOG, gov.ORIGIN, policy, True)
        for extra in ({"rsshub_article_limit": 3}, {"host": "sousuo.gov.cn"}, {"rsshub_transport": gov.MODE},
                      {"robots_terms_approved": False}, {"prior_article_sha256": None},
                      {"prior_article_sha256": ["a" * 64]}, {"prior_article_sha256": ["a" * 64] * 3}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                probe.coverage_options({route: {**source, **extra}}, False, gov.ORIGIN)
        del source["prior_article_sha256"]
        with self.assertRaises(ValueError):
            probe.coverage_options({route: source}, False, gov.ORIGIN)

    def test_library_admits_only_the_exact_handler_input_and_three_distinct_already_reviewed_paths(self):
        from unittest.mock import Mock
        reader = gov.Publisher(Mock(), self.library_policy()[gov.LIBRARY_ROUTE], gov.LIBRARY_ROUTE)
        with self.assertRaises(ValueError):
            reader.request(gov.LIBRARY_INPUT, "library")
        reader.reviewed = True
        for url, kind in [(gov.LIBRARY_INDEX, "library"), (gov.LIBRARY_INPUT, "html"),
                          (gov.LIBRARY_INPUT + "?x", "library"), (gov.LIBRARY_INPUT + "../", "library")]:
            with self.assertRaises(ValueError):
                reader.request(url, kind)
        reader.http.fetch.assert_not_called()
        reader.http.fetch.return_value = dict(final_url=gov.LIBRARY_INDEX, body=b"html", content_type="text/html")
        self.assertEqual(reader.request(gov.LIBRARY_INPUT, "library"), b"html")
        with self.assertRaises(ValueError):
            reader.request(gov.LIBRARY_INPUT, "library")
        reader.http.fetch.assert_called_once()
        items = [{"page_url": value} for value in ("../202610/content_1.htm", "/zhengce/content/202612/content_2.htm",
                                                  "http://www.gov.cn/zhengce/202601/content_3.htm")]
        expected = [gov.BASE + path for path in ("/zhengce/zhengceku/202610/content_1.htm",
            "/zhengce/content/202612/content_2.htm", "/zhengce/202601/content_3.htm")]
        self.assertEqual(gov.library_urls(items, []), expected)
        for invalid in ("//www.gov.cn", "https://sousuo.gov.cn", "https://www.gov.cn:443",
                        "https://www.gov.cn@outside.example", "https://www.gov.cn/../",
                        "https://www.gov.cn/%2e", "https://www.gov.cn?"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                gov.library_urls([*items[:2], {"page_url": invalid + "/zhengce/202601/content_3.htm"}], [])
        for invalid in (items[:2], [*items[:2], {"page_url": expected[0]}],
                        [*items[:2], {"page_url": "/zhengce/202613/content_3.htm"}]):
            with self.assertRaises(ValueError):
                gov.library_urls(invalid, [])
        with self.assertRaisesRegex(ValueError, "page_already_requested"):
            gov.library_urls(items, [gov.sha(expected[2].encode())])

    def test_library_tls_counts_before_selection_stops_on_failure_and_never_resumes_network(self):
        server, client = self.tls_fixture_contexts("www.gov.cn")
        selected = gov.LIBRARY_ROUTE
        rows = [r for r in probe.load_catalog(CATALOG) if r["route"] == selected]
        reviews = {url: probe.digest(b"review") for url in gov.REVIEWS}
        links = [gov.BASE + "/zhengce/zhengceku/202612/content_%d.htm" % n for n in range(8)]
        html = b'<meta name="firstpublishedtime" content="2026-10-13-09:00:00"><p>PRIVATE-BODY</p>'
        window = probe.evidence_bridge({"operation": "window", "now": CLOCK, "window": "rolling_24h"})

        def respond(handler):
            url = gov.BASE + handler.path
            if url in reviews:
                reply(handler, b"review")
            elif url == gov.LIBRARY_INDEX:
                content = "text/html; charset=gbk" if label == "gbk" else "text/html; charset=UTF-8"
                reply(handler, b"\xff" if label == "bad_utf8" else b"PRIVATE-LIST", 200, {"Content-Type": content})
            elif label == "denied" and url == links[1]:
                reply(handler, b"", 403)
            else:
                reply(handler, html)

        def serve(expected, start, request, *, route):
            self.assertEqual(route, selected)
            start()
            self.assertEqual(request(gov.LIBRARY_INPUT, "library"), b"PRIVATE-LIST")
            return 200, ("<rss><channel>" + "".join("<item><title>PRIVATE-TITLE</title><link>" + u +
                         "</link><pubDate>Tue, 13 Oct 2026 01:00:00 GMT</pubDate></item>" for u in links)
                         + "</channel></rss>").encode()

        with patch.dict(gov.REVIEWS, reviews), patch.object(gov, "isolated_feed", side_effect=serve) as runner, \
                fixture(respond, server) as (port, received):
            def transport(log):
                return probe.SafeHTTP(log, gov.ORIGIN, resolve=lambda *_: ["8.8.8.8"], context=client,
                    connect=lambda address, remote_port, timeout: socket.create_connection(("127.0.0.1", port), timeout))

            for label, cause, details in (("ok", None, 3), ("denied", None, 2), ("prior", "page_already_requested", 0),
                                          ("gbk", "invalid_html_encoding", 0), ("bad_utf8", "invalid_html_encoding", 0)):
                received.clear()
                routes = self.library_policy()
                if label == "prior":
                    routes[selected]["prior_article_sha256"][-1] = gov.sha(links[2].encode())
                binding = dict(catalog=rows, now=CLOCK, window=window, origin=gov.ORIGIN,
                               coverage_policy_sha256="a" * 64, selection_sha256="b" * 64,
                               **probe.coverage_options(routes, False, gov.ORIGIN))
                log = self.journal("library-" + label, **binding)
                result = probe.run_probe(rows, log, transport(log), coverage_routes=routes)
                source = result["sources"][0]
                self.assertEqual(source["cause"], cause)
                self.assertEqual([gov.BASE + r["path"] for r in received], [*reviews, gov.LIBRARY_INDEX, *links[:details]])
                self.assertTrue(all(r["host"] == "www.gov.cn" and not r["authorization"] and not r["cookie"]
                                    for r in received))
                for kind in ("attempt", "request", "response"):
                    self.assertEqual(result["raw_event_counts"][kind], 4 + details)
                if label == "ok":
                    self.assertEqual((source["item_count"], source["pubdate_items"]), (8, 8))
                    self.assertEqual(result["observed_unique_pages"], 3)
                    feed = next(e for e in log.events if e["type"] == "feed")
                    prefix = log.events[:log.events.index(feed)]
                    for change in (dict(items=feed["items"][:2]), dict(item_count=2, pubdate_items=2),
                                   dict(rejected_urls=1), dict(items=[feed["items"][0]] * 3)):
                        with self.assertRaisesRegex(ValueError, "journal_state"):
                            probe.validate_event({**feed, **change}, prefix)
                    for url in [*reviews, gov.LIBRARY_INDEX]:
                        key = "upstream:" + gov.sha(url.encode()) + ":0"
                        with self.assertRaisesRegex(ValueError, "journal_state"):
                            probe.validate_event(feed, [e for e in prefix if e.get("request_id") != key])
                    page = next(e for e in log.events if e["type"] == "page")
                    before_page = log.events[:log.events.index(page)]
                    with self.assertRaisesRegex(ValueError, "journal_state"):
                        probe.validate_event(page, [{**e, "items": feed["items"][::-1]} if e is feed else e
                                                    for e in before_page])
                    # A crash after the feed cannot reconstruct the in-process detail queue.
                    interrupted = self.journal("interrupted-library", **binding)
                    for event in [*prefix[1:], feed]:
                        interrupted.append(event)
                    resumed = probe.run_probe(rows, interrupted, transport(interrupted), coverage_routes=routes)
                    self.assertEqual(resumed["observed_unique_pages"], 0)
                elif label == "denied":
                    self.assertEqual(result["observed_unique_pages"], 1)
                    pages = [e for e in log.events if e["type"] == "page"]
                    self.assertEqual([p["cause"] for p in pages], [None, "http_403", "article_not_in_memory"])
                    self.assertEqual([p["no_request"] for p in pages[1:]], [False, True])
                log.close()
                before = log.path.read_bytes()
                self.assertNotIn(b"PRIVATE-", before)
                with probe.Journal(log.path, log.events[0]["binding"]) as reopened:
                    self.assertEqual(probe.run_probe(rows, reopened, transport(reopened), coverage_routes=routes), result)
                self.assertEqual(log.path.read_bytes(), before)
                self.assertEqual(len(received), 3 + details)
            self.assertEqual(runner.call_count, 5)

    def news_policy(self, route):
        return {route: dict(source_id="gov-" + route.rsplit("/", 1)[1], publisher="gov-test", tier="T1",
                            host="www.gov.cn", robots_terms_approved=True, rsshub_transport=gov.NEWS_MODE)}

    def test_news_selection_pins_one_handler_and_rejects_false_limits(self):
        self.assertEqual(probe.NEWS_ROUTES, gov.NEWS_INDEX.keys())
        policy = self.directory / "news.json"
        signatures = set()
        for route, index in gov.NEWS_INDEX.items():
            routes = self.news_policy(route)
            policy.write_bytes(probe.canonical(dict(version=1, routes=routes)))
            report = probe.preview(CATALOG, gov.ORIGIN, policy, False)
            proof = report["rsshub_transport"]
            self.assertEqual((report["upstream_requests"], report["sample_slots"]), (23, 3))
            self.assertEqual(report["probe_limits"], {**probe.POLICY, "max_redirects": 0, "max_requests": 24})
            self.assertEqual(report["rsshub_queries"], {route: "sorted=false"})
            self.assertEqual((proof["index"], proof["mode"]), (index, gov.NEWS_MODE))
            self.assertEqual([proof["max_" + key + "_reads"] for key in ("review", "discovery", "article")],
                             [2, 1, 20])
            self.assertEqual(proof["reader_sha256"], probe.digest(Path(gov.__file__).read_bytes()))
            signatures.add(report["selection_sha256"])
            bound = dict(origin=gov.ORIGIN, coverage_policy_sha256=report["policy_sha256"],
                         rsshub_queries=report["rsshub_queries"], rsshub_transport=proof)
            self.assertEqual(probe.bounded_feed_urls(bound), {route: gov.ORIGIN + route + "?sorted=false"})
            other = next(r for r in gov.NEWS_INDEX if r != route)
            for change in (dict(rsshub_transport=None), dict(rsshub_transport=[]),
                           dict(rsshub_transport={**proof, "mode": gov.MODE}),
                           dict(rsshub_transport={**proof, "index": gov.NEWS_INDEX[other]}),
                           dict(rsshub_queries={other: "sorted=false"}),
                           dict(rsshub_queries={route: "sorted=false", probe.DIGEST_ROUTE: "limit=3"}),
                           dict(rsshub_queries={route: "sorted=false&limit=3"}),
                           dict(origin="http://127.0.0.1:18082"), dict(snapshot_policy_sha256="c" * 64)):
                with self.subTest(route=route, change=change), self.assertRaisesRegex(ValueError, "query binding"):
                    probe.bounded_feed_urls({**bound, **change})
            for extra in ({"rsshub_article_limit": 3}, {"proxy": False}, {"enabled": True}, {"interval": 30},
                          {"tier": "T2"}, {"host": "gov.cn"}, {"robots_terms_approved": False},
                          {"rsshub_transport": gov.MODE}, {"scheduled_snapshots_approved": True}):
                with self.subTest(route=route, extra=extra), self.assertRaises(ValueError):
                    probe.coverage_options({route: {**routes[route], **extra}}, False, gov.ORIGIN)
            with self.assertRaises(ValueError):
                probe.preview(CATALOG, gov.ORIGIN, policy, True)
            with self.assertRaises(ValueError):
                probe.coverage_options({**routes, **self.news_policy(other)}, False, gov.ORIGIN)
            with self.assertRaises(ValueError):
                probe.coverage_options({**routes, **self.government_policy()}, False, gov.ORIGIN)
            with self.assertRaises(ValueError):
                gov.options(routes, False, gov.ORIGIN, "another image")
            for invalid in ([], [None], ["a" * 63], "a" * 64, ["a" * 64] * 2, ["b" * 64, "a" * 64],
                            ["%064x" % i for i in range(21)]):
                with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "previous article"):
                    probe.coverage_options({route: {**routes[route], "prior_article_sha256": invalid}}, False, gov.ORIGIN)
            prior = ["a" * 64]
            routes[route]["prior_article_sha256"] = prior
            policy.write_bytes(probe.canonical(dict(version=1, routes=routes)))
            next_report = probe.preview(CATALOG, gov.ORIGIN, policy, False)
            self.assertNotEqual(report["selection_sha256"], next_report["selection_sha256"])
            self.assertEqual(next_report["rsshub_transport"]["prior_article_sha256"], prior)
        self.assertEqual(len(signatures), 2)
        with self.assertRaises(ValueError):
            gov.docker_command("unused", gov.sha(gov.BRIDGE.read_bytes()), "/gov/cn/news/gd")

    def test_news_validates_every_selected_link_before_any_detail_and_preserves_order(self):
        from unittest.mock import Mock
        route = "/gov/cn/news/bm"
        index = gov.NEWS_INDEX[route]
        links = [gov.BASE + "/lianbo/bumen/202612/content_%d.htm" % i for i in range(21)]
        paths = [link.removeprefix(gov.BASE) for link in links]
        data = probe.canonical([{"URL": path} for path in paths[:20]] + [{"URL": "https://outside.example/"}])
        self.assertEqual(gov.news_urls(data, index), links[:20])
        for value in (links[0], paths[0], "bumen/202612/content_0.htm", "./bumen/202612/content_0.htm",
                      "../lianbo/bumen/202612/content_0.htm"):
            self.assertEqual(gov.news_urls(probe.canonical([{"URL": value}]), index), links[:1])
        for body in (b"", b"null", b"[]", b"{}", b"[NaN]", b'[{"URL":"a","URL":"b"}]', b"\xff"):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, "invalid_feed"):
                gov.news_urls(body, index)
        for bad in (None, "", paths[0], links[0], "https://outside.example" + paths[19], "//www.gov.cn" + paths[19],
                    "https://www.gov.cn:443" + paths[19], "http://www.gov.cn" + paths[19], paths[19] + "?x",
                    paths[19] + "#x", paths[19] + "\n", paths[19].replace("/bumen/", "/%62umen/"),
                    paths[19].replace("/bumen/", "/other/"), paths[19].replace("202612", "2026")):
            body = probe.canonical([{"URL": u} for u in paths[:19] + [bad]])
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "publisher_not_admitted"):
                gov.news_urls(body, index)
        http = Mock()
        http.fetch.side_effect = lambda url, *args, **kwargs: {
            "body": data if url == index else b"fixture", "final_url": url, "sha256": gov.REVIEWS.get(url)}
        reader = gov.Publisher(http, {}, route)

        def denied(url, kind):
            before = http.fetch.call_count
            with self.subTest(url=url, kind=kind), self.assertRaisesRegex(ValueError, "publisher_not_admitted"):
                reader.request(url, kind)
            self.assertEqual(http.fetch.call_count, before)

        denied(index, "json")
        reader.review()
        denied(links[0], "html")
        denied(gov.NEWS_INDEX["/gov/cn/news/yw"], "json")
        denied(index, "html")
        self.assertEqual(reader.request(index, "json"), data)
        denied(index, "json")
        denied(links[1], "html")
        denied(links[0], "json")
        for url in links[:20]:
            self.assertEqual(reader.request(url, "html"), b"fixture")
            denied(url, "html")
        denied(links[20], "html")
        self.assertEqual(http.fetch.call_count, 23)
        self.assertEqual([link for link, body in reader.articles.items() if body], links[:3])
        second = gov.Publisher(http, {"prior_article_sha256": [gov.sha(links[19].encode())]}, route)
        second.review()
        with self.assertRaisesRegex(ValueError, "page_already_requested"):
            second.request(index, "json")
        self.assertEqual(http.fetch.call_count, 26)
        self.assertEqual(second.articles, {})

    def test_isolated_government_pipe_refuses_truncated_repeated_and_oversized_messages(self):
        from io import BytesIO
        start = b'{"ready":true}\n'
        request = probe.canonical({"get": gov.INDEX, "kind": "html"}) + b"\n"
        bad = [b"", b'{"ready":1}\n', b'{"ready":true,"ready":true}\n',
               start + b'{"get":"url"}\n', start + b'{"status":200,"feed":"!!"}\n',
               start + b'{"status":true,"feed":""}\n', start + b'{"status":200,"feed":""}',
               start + request * 7, start + b"x" * (gov.MAX_LINE + 1) + b"\n"]
        for message in bad:
            calls = []
            with self.assertRaises(ValueError):
                gov.exchange(BytesIO(message), BytesIO(), lambda: None,
                             lambda *args: calls.append(args) or b"synthetic")
            self.assertLessEqual(len(calls), 6)
        with self.assertRaisesRegex(ValueError, "byte_cap"):
            gov.exchange(BytesIO(start + request), BytesIO(), lambda: None,
                         lambda *_: b"x" * (gov.MAX_BYTES + 1))

    def test_government_reader_checks_phases_scope_and_duplicate_before_network(self):
        from unittest.mock import Mock
        http = Mock()
        http.fetch.side_effect = lambda url, *args, **kwargs: {
            "body": b"fixture", "final_url": url, "sha256": gov.REVIEWS.get(url)}
        reader = gov.Publisher(http, {})
        article = gov.BASE + "/zhengce/content/202612/content_123.htm"
        def denied(url, kind="html"):
            before = http.fetch.call_count
            with self.subTest(url=url, kind=kind), self.assertRaisesRegex(ValueError, "publisher_not_admitted"):
                reader.request(url, kind)
            self.assertEqual(http.fetch.call_count, before)
        denied(gov.INDEX)
        reader.review()
        denied(article)
        denied(gov.INDEX, "json")
        reader.request(gov.INDEX, "html")
        denied(gov.INDEX)
        for url in (article + "?x", article + "#x", article + "\n", article.replace("https:", "http:"),
                    article.replace("www.", "sub.www."), article.replace("www.", "user@www."),
                    article.replace(".cn/", ".cn:443/"), article.replace("/content/", "/%63ontent/"),
                    gov.INDEX + "../archive/", gov.BASE + "/other/content_1.htm"):
            denied(url)
        reader.request(gov.INDEX + "archive/", "html")
        denied(gov.INDEX + "second/")
        denied(gov.INDEX + "other.json", "json")
        reader.request(gov.INDEX + "archive/list.json", "json")
        denied(gov.INDEX + "archive/second.json", "json")
        for n in range(3):
            url = article.replace("123", str(n))
            reader.request(url, "html")
            denied(url)
        denied(article)
        self.assertEqual(http.fetch.call_count, 8)

    def test_government_coverage_tls_audit_rate_and_resume_never_reread_articles(self):
        server, client = self.tls_fixture_contexts("www.gov.cn")
        routes = self.government_policy()
        rows = probe.load_catalog(CATALOG)[:1]
        reviews = {url: probe.digest(b"review") for url in gov.REVIEWS}
        links = [gov.BASE + "/zhengce/202612/content_%d.htm" % n for n in range(3)]
        html = b'<meta name="firstpublishedtime" content="2026-10-13-09:00:00"><p>PRIVATE-BODY</p>'
        window = probe.evidence_bridge({"operation": "window", "now": CLOCK, "window": "rolling_24h"})

        def respond(handler):
            reply(handler, b"review" if gov.BASE + handler.path in reviews else html)

        def serve(expected, start, request, *, route):
            self.assertEqual(route, gov.ROUTE)
            start()
            for url, kind in [(gov.INDEX, "html"), (gov.INDEX + "archive/", "html"),
                              (gov.INDEX + "archive/news.json", "json")]:
                request(url, kind)
            for url in links:
                self.assertEqual(request(url, "html"), html)
            return 200, ("<rss><channel>" + "".join("<item><link>" + u + "</link></item>" for u in links)
                         + "</channel></rss>").encode()

        with patch.dict(gov.REVIEWS, reviews), patch.object(gov, "isolated_feed", side_effect=serve) as runner, \
                fixture(respond, server) as (port, received):
            binding = dict(catalog=rows, now=CLOCK, window=window, origin=gov.ORIGIN,
                           coverage_policy_sha256="a" * 64, selection_sha256="b" * 64,
                           **probe.coverage_options(routes, False, gov.ORIGIN))
            journal = self.journal("gov", **binding)
            now, waits = [1000], []
            def sleep(seconds):
                waits.append(seconds)
                now[0] += seconds

            def transport(log):
                return probe.SafeHTTP(log, gov.ORIGIN, resolve=lambda *_: ["8.8.8.8"], context=client,
                    connect=lambda address, remote_port, timeout: socket.create_connection(("127.0.0.1", port), timeout),
                    sleep=sleep, clock=lambda: now[0])

            result = probe.run_probe(rows, journal, transport(journal), coverage_routes=routes)
            self.assertEqual(result["observed_unique_pages"], 3, result)
            self.assertEqual(len(received), 8)
            self.assertEqual(len(waits), 1)
            self.assertGreaterEqual(waits[0], 60)
            self.assertTrue(all(r["host"] == "www.gov.cn" and not r["authorization"] and not r["cookie"]
                                for r in received))
            for kind in ("attempt", "request", "response"):
                self.assertEqual(result["raw_event_counts"][kind], 9)
            self.assertNotIn("PRIVATE-BODY", journal.path.read_text(encoding="utf-8"))
            events = journal.events
            for index, event in enumerate(events):
                if event["type"] in {"feed", "page"}:
                    for key in ("sha256", "retrieved_at", "final_url"):
                        with self.assertRaisesRegex(ValueError, "journal_state"):
                            probe.validate_event({**event, key: "unbound"}, events[:index])
            journal.close()
            with probe.Journal(journal.path, events[0]["binding"]) as reopened:
                self.assertEqual(probe.run_probe(rows, reopened, transport(reopened), coverage_routes=routes), result)
            for phase in ("request", "feed"):
                interrupted = self.journal("gov-" + phase, **binding)
                for event in events[1:]:
                    interrupted.append(event)
                    if event["type"] == phase:
                        break
                report = probe.run_probe(rows, interrupted, transport(interrupted), coverage_routes=routes)
                self.assertEqual(report["observed_unique_pages"], 0)
                key = "feed_interrupted_attempt" if phase == "request" else "page_article_not_in_memory"
                self.assertEqual(report["sources"][0]["short_sample_causes"], {key: 3})
            self.assertEqual(runner.call_count, 1)
            self.assertEqual(len(received), 8)

    def test_news_tls_counts_all_reads_keeps_three_samples_and_does_not_replay(self):
        server, client = self.tls_fixture_contexts("www.gov.cn")
        selected = "/gov/cn/news/yw"
        routes = self.news_policy(selected)
        rows = [r for r in probe.load_catalog(CATALOG) if r["route"] == selected]
        reviews = {url: probe.digest(b"review") for url in gov.REVIEWS}
        index = gov.NEWS_INDEX[selected]
        links = [gov.BASE + "/yaowen/liebiao/202612/content_%d.htm" % n for n in range(20)]
        data = probe.canonical([{"URL": url, "TITLE": "PRIVATE-TITLE"} for url in links])
        html = b'<meta name="firstpublishedtime" content="2026-10-13-09:00:00"><p>PRIVATE-BODY</p>'
        window = probe.evidence_bridge({"operation": "window", "now": CLOCK, "window": "rolling_24h"})

        def respond(handler):
            url = gov.BASE + handler.path
            reply(handler, b"review" if url in reviews else data if url == index else html)

        def serve(expected, start, request, *, route):
            self.assertEqual(route, selected)
            self.assertEqual(expected, gov.sha(gov.BRIDGE.read_bytes()))
            start()
            self.assertEqual(request(index, "json"), data)
            for url in links:
                self.assertEqual(request(url, "html"), html)
            return 200, ("<rss><channel>" + "".join("<item><title>PRIVATE-TITLE</title><link>" + u +
                         "</link><pubDate>Tue, 13 Oct 2026 01:00:00 GMT</pubDate></item>" for u in feed_links)
                         + "</channel></rss>").encode()

        with patch.dict(gov.REVIEWS, reviews), patch.object(gov, "isolated_feed", side_effect=serve) as runner, \
                fixture(respond, server) as (port, received):
            binding = dict(catalog=rows, now=CLOCK, window=window, origin=gov.ORIGIN,
                           coverage_policy_sha256="a" * 64, selection_sha256="b" * 64,
                           **probe.coverage_options(routes, False, gov.ORIGIN))
            now, waits = [1000], []

            def sleep(seconds):
                waits.append(seconds)
                now[0] += seconds

            def transport(log):
                return probe.SafeHTTP(log, gov.ORIGIN, resolve=lambda *_: ["8.8.8.8"], context=client,
                    connect=lambda address, remote_port, timeout: socket.create_connection(("127.0.0.1", port), timeout),
                    sleep=sleep, clock=lambda: now[0])

            for label, feed_links in (("ok", links), ("reordered", links[::-1]), ("truncated", links[:3])):
                received.clear()
                waits.clear()
                journal = self.journal("news-" + label, **binding)
                actual = transport(journal)
                result = probe.run_probe(rows, journal, actual, coverage_routes=routes)
                source = result["sources"][0]
                self.assertEqual(actual.policy["max_requests"], 24)
                self.assertEqual(actual.policy["max_redirects"], 0)
                self.assertEqual([gov.BASE + request["path"] for request in received], [*reviews, index, *links])
                self.assertTrue(all(r["host"] == "www.gov.cn" and not r["authorization"] and not r["cookie"]
                                    for r in received))
                self.assertEqual(len(waits), 3)
                self.assertTrue(all(wait >= 60 for wait in waits))
                for kind in ("attempt", "request", "response"):
                    self.assertEqual(result["raw_event_counts"][kind], 24)
                if label == "ok":
                    self.assertEqual((source["item_count"], source["pubdate_items"]), (20, 20))
                    self.assertEqual([e["page_url"] for e in journal.events if e["type"] == "sample"], links[:3])
                    self.assertEqual(result["observed_unique_pages"], 3)
                    feed = next(e for e in journal.events if e["type"] == "feed")
                    before_feed = journal.events[:journal.events.index(feed)]
                    for changed in (dict(item_count=3, pubdate_items=3), dict(items=feed["items"][::-1]),
                                    dict(rejected_urls=1)):
                        with self.assertRaisesRegex(ValueError, "journal_state"):
                            probe.validate_event({**feed, **changed}, before_feed)
                    for url in (next(iter(reviews)), index, links[-1]):
                        req = next(e for e in before_feed if e["type"] == "request" and e["url"] == url)
                        altered = [e for e in before_feed if e.get("request_id") != req["id"]]
                        with self.assertRaisesRegex(ValueError, "journal_state"):
                            probe.validate_event(feed, altered)
                    for page in (e for e in journal.events if e["type"] == "page"):
                        self.assertEqual(page["evidence"]["evidence_level"], "E1")
                        self.assertEqual(page["classification"], "unknown")
                        self.assertIsNone(page["evidence"]["published_at"])
                else:
                    self.assertEqual(source["cause"], "invalid_feed")
                    self.assertEqual(result["observed_unique_pages"], 0)
                journal.close()
                before = journal.path.read_bytes()
                self.assertNotIn(b"PRIVATE-", before)
                with probe.Journal(journal.path, journal.events[0]["binding"]) as reopened:
                    self.assertEqual(probe.run_probe(rows, reopened, transport(reopened), coverage_routes=routes), result)
                self.assertEqual(journal.path.read_bytes(), before)
                self.assertEqual(len(received), 23)
            self.assertEqual(runner.call_count, 3)

    def test_government_changed_review_redirect_and_host_stops_prevent_further_reads(self):
        server, client = self.tls_fixture_contexts("www.gov.cn")
        routes = self.government_policy()
        rows = probe.load_catalog(CATALOG)[:1]
        reviews = {url: probe.digest(b"review") for url in gov.REVIEWS}
        cases = [(200, b"changed", "publisher_policy_changed"), (302, b"", "redirect_cap"),
                 (429, b"", "http_429"), (403, b"", "http_403"), (200, b"captcha", "captcha")]

        def serve(expected, start, request, *, route):
            self.assertEqual(route, gov.ROUTE)
            start()
            request(gov.INDEX, "html")
            self.fail("unexpected request")

        def respond(handler):
            if handler.path == "/robots.txt" and cause != "publisher_policy_changed":
                reply(handler, b"review")
            else:
                reply(handler, body, status, {"Location": gov.INDEX})

        with patch.dict(gov.REVIEWS, reviews), patch.object(gov, "isolated_feed", side_effect=serve), \
                fixture(respond, server) as (port, received):
            for status, body, cause in cases:
                with self.subTest(cause=cause):
                    received.clear()
                    journal = self.journal(cause, catalog=rows, origin=gov.ORIGIN,
                        coverage_policy_sha256="a" * 64, selection_sha256="b" * 64,
                        **probe.coverage_options(routes, False, gov.ORIGIN))
                    http = probe.SafeHTTP(journal, gov.ORIGIN, resolve=lambda *_: ["8.8.8.8"], context=client,
                        connect=lambda address, remote_port, timeout: socket.create_connection(("127.0.0.1", port), timeout))
                    for _ in range(2):
                        result = probe.run_probe(rows, journal, http, coverage_routes=routes)
                        self.assertEqual(result["sources"][0]["cause"], cause)
                        self.assertEqual(len(received), 1 if cause == "publisher_policy_changed" else 2)
                        self.assertEqual(result["observed_unique_pages"], 0)
                    self.assertFalse(any(e.get("kind") == "feed" and e["type"] == "request" for e in journal.events))

    def test_article_limit_is_bound_to_reviewed_coverage_and_recorded_on_the_wire(self):
        route = "/gov/zhengce/zuixin"
        policy = self.directory / "policy.json"
        source = dict(source_id="official-test", publisher="publisher-test", tier="T1", host="synthetic.example",
                      robots_terms_approved=True)
        with fixture(lambda h: reply(h, status=429)) as (port, requests):
            origin = f"http://127.0.0.1:{port}"
            policy.write_bytes(probe.canonical(dict(version=1, routes={route: source})))
            original = probe.preview(CATALOG, origin, policy, False)
            source["rsshub_article_limit"] = 3
            policy.write_bytes(probe.canonical(dict(version=1, routes={route: source})))
            limited = probe.preview(CATALOG, origin, policy, False)
            self.assertNotEqual(original["selection_sha256"], limited["selection_sha256"])
            self.assertEqual(limited["rsshub_queries"], {route: "sorted=false&limit=3"})
            with self.assertRaises(ValueError):
                probe.preview(CATALOG, origin, policy, True)
            for invalid in (True, 3.0, "3", 4, None):
                with self.assertRaises(ValueError):
                    probe.coverage_options({route: {"rsshub_article_limit": invalid}}, False)
            with self.assertRaises(ValueError):
                probe.coverage_options({"/other": source}, False)
            journal = self.journal(origin=origin, coverage_policy_sha256=limited["policy_sha256"],
                                   rsshub_queries=limited["rsshub_queries"])
            http = self.http(journal, port)
            for suffix in (route, "/other?sorted=false&limit=3", route + "?limit=3", route + "?sorted=false&limit=30"):
                with self.assertRaisesRegex(ValueError, "unsafe_feed_url"):
                    http.fetch(origin + suffix, "feed", "feed:invalid")
            missing = self.journal("missing", origin=origin, coverage_policy_sha256=limited["policy_sha256"])
            with self.assertRaisesRegex(ValueError, "invalid RSSHub query binding"):
                probe.run_probe([probe.load_catalog(CATALOG)[0]], missing, self.http(missing, port),
                                coverage_routes={route: source})
            self.assertEqual(requests, [])
            probe.run_probe([probe.load_catalog(CATALOG)[0]], journal, http, coverage_routes={route: source})
            target = route + "?sorted=false&limit=3"
            self.assertEqual([r["path"] for r in requests], [target])
            self.assertEqual([e["url"] for e in journal.events if e["type"] == "request"], [origin + target])
            binding = journal.events[0]["binding"]
            journal.close()
            with probe.Journal(journal.path, binding) as reopened:
                probe.run_probe([probe.load_catalog(CATALOG)[0]], reopened, self.http(reopened, port),
                                coverage_routes={route: source})
            self.assertEqual(len(requests), 1)
            with self.assertRaises(ValueError):
                probe.Journal(journal.path, {**binding, "rsshub_queries": {}})

    def test_digest_limit_is_route_specific_and_resumes_without_repeating_the_feed(self):
        route, other = "/ifanr/digest", "/gov/zhengce/zuixin"
        source = dict(source_id="digest-test", publisher="publisher-test", tier="T3",
                      host="synthetic.example", robots_terms_approved=True, rsshub_article_limit=3)
        policy = self.directory / "digest.json"
        policy.write_bytes(probe.canonical(dict(version=1, routes={route: source})))
        row = next(row for row in probe.load_catalog(CATALOG) if row["route"] == route)
        with fixture(lambda h: reply(h, status=429)) as (port, requests):
            origin = f"http://127.0.0.1:{port}"
            preview = probe.preview(CATALOG, origin, policy, False)
            self.assertEqual(preview["rsshub_queries"], {route: "limit=3"})
            self.assertIn("full_descriptions", preview["offline_registry"]["routes"][route]["handler_notes"])
            with self.assertRaisesRegex(ValueError, "unsupported RSSHub article limit"):
                probe.preview(CATALOG, origin, policy, True)
            journal = self.journal(origin=origin, coverage_policy_sha256=preview["policy_sha256"],
                                   rsshub_queries=preview["rsshub_queries"])
            http = self.http(journal, port)
            for suffix in (route, route + "?limit=4", route + "?sorted=false&limit=3",
                           route + "?limit=3&limit=3", other + "?limit=3", other + "?sorted=false&limit=3"):
                with self.assertRaisesRegex(ValueError, "unsafe_feed_url"):
                    http.fetch(origin + suffix, "feed", "feed:invalid")
            self.assertEqual(requests, [])
            probe.run_probe([row], journal, http, coverage_routes={route: source})
            binding = journal.events[0]["binding"]
            journal.close()
            with probe.Journal(journal.path, binding) as reopened:
                probe.run_probe([row], reopened, self.http(reopened, port), coverage_routes={route: source})
            self.assertEqual([r["path"] for r in requests], [route + "?limit=3"])

    def test_mixed_limits_require_the_exact_query_for_each_route(self):
        origin = "http://127.0.0.1:18081"
        gov, digest = "/gov/zhengce/zuixin", "/ifanr/digest"
        queries = {gov: "sorted=false&limit=3", digest: "limit=3"}
        binding = dict(origin=origin, coverage_policy_sha256="f" * 64, rsshub_queries=queries)
        self.assertEqual(probe.bounded_feed_urls(binding),
                         {path: origin + path + "?" + query for path, query in queries.items()})
        for invalid in (None, [], {}, {digest: queries[gov]}, {gov: queries[digest]},
                        {**queries, "/other": "limit=3"}):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "invalid RSSHub query binding"):
                probe.bounded_feed_urls(dict(binding, rsshub_queries=invalid))
        for invalid in (dict(binding, snapshot_policy_sha256="a" * 64), dict(binding, coverage_policy_sha256=None)):
            with self.assertRaisesRegex(ValueError, "invalid RSSHub query binding"):
                probe.bounded_feed_urls(invalid)

    @unittest.skipUnless(os.name == "posix", "private policy-bound journal")
    def test_first_pass_counts_shared_page_once_and_credits_each_source_slot(self):
        origin = "http://127.0.0.1:18081"
        command = [sys.executable, "-B", probe.__file__, "first-pass", "--origin", origin]
        url = "https://synthetic.example/a"
        result = self.evidence('<meta name="pubdate" content="2026-10-13T03:00:00Z">')
        for i, row in enumerate(probe.load_catalog(CATALOG)[:2]):
            route = row["route"]
            policy = self.directory / f"policy{i}.json"
            path = self.directory / f"sample{i}.jsonl"
            source = dict(source_id=f"source{i}", publisher="test", tier="T1", host="synthetic.example",
                          robots_terms_approved=True)
            policy.write_bytes(probe.canonical(dict(version=1, routes={route: source})))
            selection = probe.preview(CATALOG, origin, policy, False)["selection_sha256"]
            binding = probe.make_binding(CATALOG, origin, CLOCK, "rolling_24h")
            probe.bind_selection(binding, path, policy, False, selection, True)
            with probe.Journal(path, binding) as journal:
                journal.append(dict(type="feed", source=row, source_url=origin + route, status="ok", cause=None,
                                    items=[dict(page_url=url, feed_dates=[])], item_count=1, format="rss", pubdate_items=0))
                journal.append(dict(type="page", id="page:a", page_url=url, status="ok", cause=None,
                                    final_url=url, retrieved_at=CLOCK, **result))
                journal.append(dict(type="sample", route=route, source_url=origin + route, page_url=url,
                                    page_id="page:a", feed_dates=[]))
            command.extend(["--coverage-batch", path, policy, CLOCK, selection])
        report = json.loads(subprocess.check_output(command, timeout=20))
        self.assertEqual((report["observed_unique_pages"], report["observed_source_samples"]), (1, 2))
        self.assertEqual(report["verified_pages"], 2)
        self.assertEqual(report["short_sample_causes"], {"feed_not_checked": 267, "no_selected_link": 4})
        self.assertEqual(report["page_date_hit_rate"], 2 / 273)
        self.assertEqual(report["page_date_hits"], {"E1": 2, "E2": 0})
        self.assertNotIn(url, str(report))

    @unittest.skipUnless(os.name == "posix", "private policy-bound journal")
    def test_first_pass_replays_disjoint_selections_without_mutating_or_reissuing(self):
        command = [sys.executable, "-B", probe.__file__]
        with fixture(lambda h: reply(h, status=429)) as (port, requests):
            origin = f"http://127.0.0.1:{port}"
            batches = []
            for i, mode in enumerate(("coverage", "snapshot")):
                policy = self.directory / f"source{i}.json"
                journal = self.directory / f"sample{i}.jsonl"
                route = probe.load_catalog(CATALOG)[i]["route"]
                entry = dict(source_id=f"source{i}", publisher="test", tier="T1", host="synthetic.example",
                             robots_terms_approved=True)
                policy.write_bytes(probe.canonical(dict(version=1, routes={route: entry})))
                sha = probe.preview(CATALOG, origin, policy, mode == "snapshot")["selection_sha256"]
                subprocess.check_output([*command, "run", "--operator-approved", "--origin", origin,
                                         "--now", CLOCK, "--artifact", journal, f"--{mode}-policy", policy,
                                         "--selection-sha256", sha], timeout=20)
                batches.append([f"--{mode}-batch", journal, policy, CLOCK, sha])
            base = [*command, "first-pass", "--origin", origin]
            def files():
                return {p: p.read_bytes() for p in self.directory.iterdir() if p.is_file()}
            before = files()
            report = json.loads(subprocess.check_output([*base, *batches[1], *batches[0]], timeout=20))
            self.assertEqual((len(report["sources"]), report["sample_denominator"]), (91, 273))
            self.assertEqual((report["selected_routes"], len(report["unchecked_routes"])), (2, 89))
            self.assertEqual([row["cause"] for row in report["sources"][:2]], ["http_429"] * 2)
            self.assertEqual(report["short_sample_causes"], {"feed_http_429": 6, "feed_not_checked": 267})
            self.assertEqual(report["raw_event_counts"]["request"], 2)
            self.assertEqual([r["retain_html"] for r in report["batches"]], [False, True])
            self.assertIsNone(report["accuracy"])
            for args in ([], batches[0] * 2, [*batches[0][:-1], "0" * 64],
                         ["--snapshot-batch", *batches[0][1:]], [*batches[1], "--operator-approved"]):
                result = subprocess.run([*base, *args], capture_output=True, timeout=20)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(result.stdout)
            self.assertEqual(files(), before)
            self.assertEqual(len(requests), 2)

    @unittest.skipUnless(os.name == "posix", "private policy-bound journal")
    def test_bounded_coverage_cli_checks_selection_before_request_and_replays(self):
        for name, route, query in (("policy", "/gov/zhengce/zuixin", "sorted=false&limit=3"),
                                   ("digest", "/ifanr/digest", "limit=3")):
            with self.subTest(route=route):
                self.check_bounded_coverage_cli(name, route, query)

    def check_bounded_coverage_cli(self, name, route, query):
        policy = self.directory / f"{name}.json"
        source = dict(source_id=f"{name}-test", publisher="publisher-test", tier="T1",
                      host="synthetic.example", rsshub_article_limit=3, robots_terms_approved=True)
        policy.write_bytes(probe.canonical(dict(version=1, routes={route: source})))
        path = self.directory / f"{name}.jsonl"
        command = [sys.executable, str(ROOT / "scripts/spec82-subscription-probe.py")]
        with fixture(lambda h: reply(h, status=429)) as (port, requests):
            origin = f"http://127.0.0.1:{port}"
            with self.assertRaisesRegex(ValueError, "unsupported RSSHub article limit"):
                self.poll_module().tick(CATALOG, policy, origin, self.directory, self.directory / "index.sqlite")
            selection = ["--coverage-policy", str(policy), "--origin", origin]
            preview = subprocess.run([*command, "preview", *selection], capture_output=True, check=True, timeout=20)
            args = [*selection, "--artifact", str(path), "--now", CLOCK, "--selection-sha256"]
            run = [*command, "run", "--operator-approved", *args]
            self.assertEqual(subprocess.run([*run, "0" * 64], capture_output=True, timeout=20).returncode, 1)
            self.assertFalse(path.exists())
            self.assertEqual(requests, [])
            sha = json.loads(preview.stdout)["selection_sha256"]
            result = subprocess.run([*run, sha], capture_output=True, check=True, timeout=20)
            resume = subprocess.run([*run, sha], capture_output=True, check=True, timeout=20)
            replay = subprocess.run([*command, "aggregate", *args, sha], capture_output=True, check=True, timeout=20)
            self.assertEqual(json.loads(result.stdout), json.loads(resume.stdout))
            self.assertEqual(json.loads(result.stdout), json.loads(replay.stdout))
            self.assertEqual([r["path"] for r in requests], [route + "?" + query])

    @unittest.skipUnless(os.name == "posix", "private policy-bound journal")
    def test_coverage_policy_selects_one_route_without_retaining_html_or_following_another_route(self):
        policy = self.directory / "coverage-policy.json"
        row = probe.load_catalog(CATALOG)[0]
        policy.write_text(json.dumps({"version": 1, "routes": {row["route"]: {
            "source_id": "official-test", "publisher": "publisher-test", "tier": "T1",
            "host": "synthetic.example", "body_selector": "article", "robots_terms_approved": True}}}), encoding="utf-8")
        path = self.directory / "coverage.jsonl"
        def redirect(handler):
            reply(handler, status=302, headers={"Location": "/not-approved"})
        with fixture(redirect) as (port, requests):
            command = [sys.executable, str(ROOT / "scripts/spec82-subscription-probe.py")]
            args = ["--artifact", str(path), "--origin", f"http://127.0.0.1:{port}", "--now", CLOCK]
            selected = [*args, "--coverage-policy", str(policy)]
            result = subprocess.run([*command, "run", *selected, "--operator-approved"],
                                    capture_output=True, check=True, timeout=20)
            self.assertEqual([r["path"] for r in requests], [row["route"]])
        report = json.loads(result.stdout)
        self.assertEqual(report["sample_denominator"], 3)
        self.assertIn("unsafe_feed_redirect", path.read_text(encoding="utf-8"))
        self.assertNotIn("snapshot_batch", report)
        self.assertFalse((self.directory / "coverage-snapshots").exists())
        replay = subprocess.run([*command, "aggregate", *selected], capture_output=True, check=True, timeout=20)
        self.assertEqual(json.loads(replay.stdout), report)
        for options in (args, [*args, "--snapshot-policy", str(policy)]):
            rejected = subprocess.run([*command, "aggregate", *options], capture_output=True, timeout=20)
            self.assertEqual(rejected.returncode, 1)
        policy.write_bytes(policy.read_bytes() + b"\n")
        changed = subprocess.run([*command, "aggregate", *selected], capture_output=True, timeout=20)
        self.assertEqual(changed.returncode, 1)
        with self.assertRaisesRegex(ValueError, "unapproved_route"):
            probe.run_probe([row], None, None, coverage_routes={})

    def test_headers_are_bounded_during_read_and_utf16_entities_rejected(self):
        def respond(handler):
            try:
                handler.wfile.write(b'HTTP/1.1 200 OK\r\nX-Big: ' + b'x' * 17000)
                handler.wfile.flush()
                time.sleep(0.3)
            except OSError:
                pass
        with fixture(respond) as (port, received):
            http = self.http(self.journal('bounded-header-read'), port, policy={**probe.POLICY, 'timeout': 0.15})
            with self.assertRaisesRegex(ValueError, 'header_cap'):
                http.fetch('http://synthetic.example/a', 'page', 'page:header')
        xml = '<!DOCTYPE rss [<!ENTITY x "private">]><rss><channel><item><title>&x;</title></item></channel></rss>'
        with self.assertRaises(ValueError):
            probe.parse_feed(xml.encode('utf-16'))

    def test_durable_write_failure_closes_writer_and_blocks_future_events(self):
        journal = self.journal('write-failed')
        with patch.object(probe.os, 'fsync', side_effect=OSError('SECRET-SYNTHETIC')):
            with self.assertRaises(Exception):
                journal.append({'type': 'attempt', 'id': 'feed:0', 'kind': 'feed', 'url': 'http://127.0.0.1:18081/r'})
        with self.assertRaises(ValueError):
            journal.append({'type': 'attempt', 'id': 'feed:1', 'kind': 'feed', 'url': 'http://127.0.0.1:18081/next'})
        self.assertNotIn('SECRET-SYNTHETIC', journal.path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
