"""Exercise the scheduler-facing command without a network or scheduler."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from spec82_index import OfflineIndex


SCRIPT = Path(__file__).with_name("spec82-index-ingest.py")
OBSERVED = "2026-01-01T00:00:00.000Z"
EXPIRES = "2026-04-01T00:00:00.000Z"
AFTER_EXPIRY = "2026-04-01T00:00:00.001Z"


class IndexIngestTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.database = self.directory / "index.sqlite"

    def document(self, name, html):
        snapshot = self.directory / f"{name}.html"
        body = html.encode()
        snapshot.write_bytes(body)
        return {
            "document_id": name, "canonical_url": f"https://source.example/{name}",
            "title": "中国经济政策", "body": "合成正文", "source_id": "source-test", "source_tier": "T1",
            "snapshot": snapshot.name, "sha256": hashlib.sha256(body).hexdigest(), "retrieved_at": OBSERVED,
        }

    def run_batch(self, documents, now, check=True):
        manifest = self.directory / "batch.json"
        manifest.write_text(json.dumps({"version": 1, "documents": documents}), encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--manifest", str(manifest), "--database", str(self.database), "--now", now],
            capture_output=True, check=check, timeout=30,
        )
        return json.loads(result.stdout) if check else result

    def test_malformed_capture_clock_is_not_normalized_into_an_accepted_snapshot(self):
        page = self.document("dated", f'<meta name="pubdate" content="{OBSERVED}">')
        for value in ("2026-01-01X00:00:00Z", "2026-01-01T01:00:00+00:60", "2026-01-01T00:00:00"):
            self.assertNotEqual(self.run_batch([dict(page, retrieved_at=value)], OBSERVED, check=False).returncode, 0)
        self.assertEqual(self.run_batch([dict(page, retrieved_at="2026-01-01T08:00:00+08:00")], OBSERVED)["processed"], 1)

    def test_scheduled_batch_can_replay_and_cannot_revive_an_old_snapshot(self):
        dated = self.document("dated", f'<meta name="pubdate" content="{OBSERVED}">')
        unknown = self.document("unknown", "<article>没有日期</article>")
        wrong_url = self.document("wrong-url", '<link rel="canonical" href="https://source.example/other">'
                                  f'<meta name="pubdate" content="{OBSERVED}">')
        documents = [dated, unknown, wrong_url]
        self.assertEqual(self.run_batch(documents, OBSERVED)["processed"], 3)
        with closing(OfflineIndex(self.database, "pretokenized")) as index:
            rows = index.query("经济", OBSERVED, strict=True)
            self.assertEqual([item["document_id"] for item in rows], ["dated"])
            self.assertEqual(index.get("unknown")["retention_basis"], "first_observed_at")
            self.assertEqual(index.get("dated")["snapshot_sha256"], dated["sha256"])

        self.assertEqual(self.run_batch([], EXPIRES)["removed"], [])
        self.assertEqual(self.run_batch([], AFTER_EXPIRY)["removed"], ["dated", "unknown", "wrong-url"])
        self.assertEqual(self.run_batch(documents, AFTER_EXPIRY)["removed"], ["dated", "unknown", "wrong-url"])
        with closing(OfflineIndex(self.database, "pretokenized")) as index:
            self.assertEqual(index.query("经济", AFTER_EXPIRY), [])

    def test_scheduled_publication_requires_a_new_observation_before_verification(self):
        release = "2026-01-01T05:00:00.000Z"
        doc = self.document("scheduled", f'<meta name="pubdate" content="{release}">')
        self.run_batch([doc], OBSERVED)
        with closing(OfflineIndex(self.database, "pretokenized", read_only=True)) as index:
            self.assertEqual(index.query("经济", release, strict=True), [])
            evidence = index.query("经济", release)[0]["evidence"]
            self.assertEqual((evidence["reason"], evidence["published_at"]), ("publication_after_capture", release))
        self.run_batch([doc], release)
        with closing(OfflineIndex(self.database, "pretokenized", read_only=True)) as index:
            self.assertEqual(index.get("scheduled")["expires_at"], EXPIRES)
        self.assertEqual(self.run_batch([], EXPIRES)["removed"], [])
        self.assertEqual(self.run_batch([], AFTER_EXPIRY)["removed"], ["scheduled"])
        self.assertEqual(self.run_batch([doc], AFTER_EXPIRY)["removed"], ["scheduled"])

        # An independent capture at publication can validate unchanged HTML.
        self.database = self.directory / "recaptured.sqlite"
        self.run_batch([doc], OBSERVED)
        self.run_batch([{**doc, "retrieved_at": release}], release)
        with closing(OfflineIndex(self.database, "pretokenized", read_only=True)) as index:
            self.assertEqual(index.get("scheduled")["expires_at"], "2026-04-01T05:00:00.000Z")
            self.assertEqual(len(index.query("经济", release, strict=True)), 1)

    def test_rebuild_repairs_legacy_expiry_and_preserves_receipts_without_overwriting(self):
        doc = self.document("legacy", '\ufeff<meta name="pubdate" content="2026-01-01T05:00:00Z">')
        self.run_batch([doc], OBSERVED)
        with closing(OfflineIndex(self.database, "pretokenized")) as index:
            row = index.get("legacy")
            row.update(expires_at="2026-04-01T05:00:00.000Z", retention_basis="page_publication")
            labels = {"cluster_id": "group", "cluster_role": "original", "date_case": "future",
                      "expected_date_status": "unknown", "auxiliary": [{"source": "feed.pubDate", "on": "2026-01-01"}]}
            row.update(labels)
            with index.db:
                index.db.execute("UPDATE documents SET payload=?, expires_at=?", (json.dumps(row), row["expires_at"]))
            index.ingest([], OBSERVED, inbox_receipt=("inbox", "digest"))
        original = self.database.read_bytes()
        target = self.directory / "rebuilt.sqlite"
        command = [sys.executable, str(SCRIPT), "--rebuild-from", str(self.database), "--database", str(target), "--now"]
        report = json.loads(subprocess.check_output(command + [EXPIRES], timeout=30))
        self.assertEqual((report["processed"], report["removed"]), (1, []))
        with closing(OfflineIndex(target, "pretokenized", read_only=True)) as index:
            self.assertTrue(index.acknowledged_inbox("inbox", "digest"))
            self.assertEqual(index.get("legacy")["expires_at"], EXPIRES)
            self.assertEqual(index.get("legacy")["snapshot_sha256"], doc["sha256"])
            self.assertEqual({key: index.get("legacy")[key] for key in labels}, labels)
        rebuilt = target.read_bytes()
        self.assertNotEqual(subprocess.run(command + [AFTER_EXPIRY], capture_output=True).returncode, 0)
        self.assertEqual(target.read_bytes(), rebuilt)
        target.unlink()
        self.assertEqual(json.loads(subprocess.check_output(command + [AFTER_EXPIRY], timeout=30))["removed"], ["legacy"])
        self.assertEqual(self.database.read_bytes(), original)
        target.unlink()
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE documents SET payload=json_set(payload, '$.html', 'damaged')")
        self.assertNotEqual(subprocess.run(command + [EXPIRES], capture_output=True).returncode, 0)
        self.assertFalse(target.exists())

    def test_invalid_snapshot_keeps_mixed_batch_and_expiry_from_mutating_the_index(self):
        saved = self.document("saved", "<article>已有内容</article>")
        self.run_batch([saved], OBSERVED)
        new = self.document("new", "<article>新内容</article>")
        bad = self.document("bad", "<article>内容被替换</article>")
        (self.directory / bad["snapshot"]).write_text("<article>替换后</article>", encoding="utf-8")
        failed = self.run_batch([new, bad], AFTER_EXPIRY, check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(failed.stdout, b"")
        with closing(OfflineIndex(self.database, "pretokenized")) as index:
            self.assertIsNotNone(index.get("saved"))
            self.assertIsNone(index.get("new"))

    def test_late_arriving_snapshot_keeps_newer_content_and_earliest_retention(self):
        newer_at = "2026-01-03T00:00:00.000Z"
        latest = {**self.document("report", "<article>Updated content</article>"),
                  "title": "Revised bulletin", "retrieved_at": newer_at}
        verified = self.document("dated", '<meta name="pubdate" content="2026-01-02T12:00:00Z">')
        self.run_batch([latest, {**verified, "retrieved_at": newer_at}], newer_at)
        unrelated = self.document("report", '<link rel="canonical" href="https://source.example/unrelated">')
        self.run_batch([unrelated], newer_at)
        with closing(OfflineIndex(self.database, "pretokenized", read_only=True)) as index:
            self.assertEqual(index.get("report")["first_observed_at"], newer_at)
        older = {**self.document("report", "<article>Original content</article>"), "title": "Retired headline"}
        self.run_batch([older, self.document("dated", "<article>Earlier undated copy</article>")], newer_at)
        with closing(OfflineIndex(self.database, "pretokenized", read_only=True)) as index:
            row = index.get("report")
            self.assertEqual((row["title"], row["snapshot_sha256"], row["page"]["retrieved_at"]),
                             (latest["title"], latest["sha256"], newer_at))
            self.assertEqual((row["first_observed_at"], row["expires_at"]), (OBSERVED, EXPIRES))
            self.assertEqual([hit["document_id"] for hit in index.candidates("revised bulletin", newer_at)], ["report"])
            self.assertEqual(index.candidates("retired headline", newer_at), [])
            dated = index.get("dated")
            self.assertEqual((dated["published_at"], dated["retention_basis"], dated["expires_at"], dated["first_observed_at"]),
                             ("2026-01-02T12:00:00.000Z", "page_publication", "2026-04-02T12:00:00.000Z", OBSERVED))
        self.assertEqual(self.run_batch([], AFTER_EXPIRY)["removed"], ["report"])

    @unittest.skipUnless(sys.platform == "linux", "managed inbox uses POSIX spool locking")
    def test_managed_publication_rejects_invalid_documents_before_replacing_current(self):
        current = self.directory / "current.json"
        incoming = self.directory / "incoming.batch.json"
        valid = self.document("report", "<article>Publisher content</article>")
        command = [sys.executable, str(SCRIPT), "--inbox", str(self.directory), "--database", str(self.database),
                   "--now", OBSERVED]

        def publish(documents):
            incoming.write_text(json.dumps({"version": 1, "documents": documents}), encoding="utf-8")
            incoming.chmod(0o600)
            return subprocess.run([*command, "--publish-batch", str(incoming)], capture_output=True, timeout=30)

        for invalid in ({"title": []}, {"body": {}}, {"source_id": " "}, {"cluster_title": "x" * 301}, {"title": "\ud800"},
                        {"canonical_url": "file:///var/report"}, {"page_url": "https://user:pass@source.example/report"}):
            with self.subTest(invalid=invalid):
                self.assertEqual(publish([{**valid, **invalid}]).returncode, 1)
                self.assertFalse(current.exists())
                self.assertFalse(self.database.exists())

        self.assertEqual(publish([valid]).returncode, 0)
        subprocess.run(command, check=True, capture_output=True, timeout=30)
        confirmed = current.read_bytes()
        retained = self.database.read_bytes()
        self.assertEqual(publish([{**valid, "body": None}]).returncode, 1)
        self.assertEqual(current.read_bytes(), confirmed)
        self.assertEqual(self.database.read_bytes(), retained)
        self.assertEqual(publish([{**valid, "title": "Ready successor"}]).returncode, 0)

    @unittest.skipUnless(sys.platform == "linux", "managed inbox uses POSIX spool locking")
    def test_gateway_schedule_rechecks_registry_before_publication_and_acknowledgement(self):
        command = ["bash", str(SCRIPT.with_name("spec82-index-maintenance.sh")), "--gateway"]
        registry = self.directory / "publishers.json"
        batch = self.directory / "incoming.json"
        current = self.directory / "current.json"
        approved = {"source-test": {"publisher": "city", "tier": "T1"}}
        other = {"source-next": {"publisher": "council", "tier": "T1"}}
        observed = datetime.now(timezone.utc).isoformat()
        article = dict(self.document("first", "<main>first</main>"), retrieved_at=observed, registered_publisher="city")
        second = dict(self.document("second", "<main>second</main>"), retrieved_at=observed,
                      source_id="source-next", registered_publisher="council")

        def run(*documents, success=True):
            if documents:
                batch.write_text(json.dumps({"version": 1, "documents": documents}))
                batch.chmod(0o600)
            mode = ["--publish-batch", str(batch)] if documents else ["--inbox"]
            result = subprocess.run([*command, *mode, str(self.directory), str(self.database)],
                                    capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0 if success else 1, result.stderr)
            if not success and registry.exists():
                self.assertIn(b"PublisherRegistryError", result.stderr)
            return json.loads(result.stdout) if success else None

        run(article, success=False)
        self.assertFalse(current.exists())
        registry.write_text(json.dumps(approved))
        self.assertEqual(run(article)["publication"], "published")
        self.assertEqual(run()["processed"], 1)
        previous = current.read_bytes()
        before = self.database.read_bytes()
        for invalid in [second, dict(article, source_tier="T2"), dict(article, registered_publisher="other"),
                        {k: v for k, v in article.items() if k != "registered_publisher"}]:
            run(article, invalid, success=False)
            self.assertEqual(current.read_bytes(), previous)
            self.assertEqual(self.database.read_bytes(), before)
        registry.write_text(json.dumps({**approved, **other}))
        receipt = run(second)
        registry.write_text(json.dumps(approved))
        run(success=False)
        self.assertEqual(self.database.read_bytes(), before)
        with closing(OfflineIndex(self.database, "pretokenized", read_only=True)) as index:
            self.assertFalse(index.acknowledged_inbox(str(current), receipt["manifest_sha256"]))
        registry.write_text(json.dumps({**approved, **other}))
        self.assertEqual(run()["processed"], 1)
        self.assertEqual(run()["processed"], 0)
        registry.write_text(json.dumps(other))
        run(success=False)
        with closing(OfflineIndex(self.database, "pretokenized", read_only=True)) as index:
            self.assertEqual(index.get("first")["registered_publisher"], "city")
            self.assertEqual(index.get("second")["registered_publisher"], "council")

    @unittest.skipUnless(sys.platform == "linux", "managed inbox uses POSIX spool locking")
    def test_gateway_upgrade_drains_pending_legacy_batch_and_preserves_bound_rows_on_rebuild(self):
        command = [sys.executable, str(SCRIPT), "--inbox", str(self.directory),
                   "--database", str(self.database), "--now", OBSERVED]
        registry = self.directory / "publishers.json"
        registry.write_text(json.dumps({"source-test": {"publisher": "city", "tier": "T1"}}))
        legacy = self.document("legacy", "<main>legacy</main>")
        bound = dict(self.document("bound", "<main>new</main>"), registered_publisher="city")
        incoming = self.directory / "incoming.json"
        incoming.write_text(json.dumps({"version": 1, "documents": [legacy]}))
        incoming.chmod(0o600)
        publish = ["--publish-batch", str(incoming)]
        subprocess.check_output([*command, *publish], timeout=30)
        incoming.write_text(json.dumps({"version": 1, "documents": [bound]}))
        for flags in ([], publish):
            refused = subprocess.run([*command, "--gateway", *flags], capture_output=True, timeout=30)
            self.assertEqual(refused.returncode, 1)
            self.assertFalse(self.database.exists())
        self.assertEqual(json.loads(subprocess.check_output(command, timeout=30))["processed"], 1)
        self.assertEqual(json.loads(subprocess.check_output([*command, "--gateway"], timeout=30))["processed"], 0)
        subprocess.check_output([*command, "--gateway", *publish], timeout=30)
        self.assertEqual(json.loads(subprocess.check_output([*command, "--gateway"], timeout=30))["processed"], 1)
        refresh = {key: value for key, value in bound.items() if key != "registered_publisher"}
        self.run_batch([dict(refresh, title="legacy refresh")], OBSERVED)
        self.assertEqual(self.run_batch([dict(refresh, source_id="other")], OBSERVED, check=False).returncode, 1)
        rebuilt = self.directory / "rebuilt.sqlite"
        subprocess.check_output([sys.executable, str(SCRIPT), "--rebuild-from", str(self.database),
                                 "--database", str(rebuilt), "--now", OBSERVED], timeout=30)
        with closing(OfflineIndex(rebuilt, "pretokenized", read_only=True)) as index:
            self.assertNotIn("registered_publisher", index.get("legacy"))
            self.assertEqual(index.get("bound")["title"], "legacy refresh")
            self.assertEqual(index.get("bound")["registered_publisher"], "city")
            index.check_publishers(json.loads(registry.read_bytes()), OBSERVED)
            with self.assertRaises(ValueError):
                index.check_publishers({"source-test": {"publisher": "other", "tier": "T1"}}, OBSERVED)

    @unittest.skipUnless(sys.platform == "linux", "managed inbox uses POSIX spool locking")
    def test_managed_inbox_publishes_only_after_ack_and_preserves_expiry(self):
        def batch(name, documents):
            file = self.directory / f"{name}.batch.json"
            file.write_text(json.dumps({"version": 1, "documents": documents}), encoding="utf-8")
            file.chmod(0o600)
            return file

        def run(*flags, now=OBSERVED, database=None, check=True):
            output = subprocess.run([sys.executable, str(SCRIPT), "--inbox", str(self.directory),
                                     "--database", str(database or self.database), "--now", now, *flags],
                                    capture_output=True, check=check, timeout=30)
            return json.loads(output.stdout) if check else output

        html = f'<meta name="pubdate" content="{OBSERVED}">'
        document = self.document("old", html)
        first, second = batch("first", [document]), batch("next", [])
        old_snapshot = self.directory / document["snapshot"]
        current = self.directory / "current.json"
        digest = hashlib.sha256(first.read_bytes()).hexdigest()
        self.assertEqual(run("--publish-batch", str(first)), {"publication": "published", "manifest_sha256": digest})
        self.assertFalse(self.database.exists())
        self.assertEqual(run("--publish-batch", str(first))["publication"], "already_current")
        self.assertEqual(run("--publish-batch", str(second), check=False).returncode, 1)
        self.assertEqual(current.read_bytes(), first.read_bytes())

        old_snapshot.write_text("tampered", encoding="utf-8")
        self.assertEqual(run(check=False).returncode, 1)
        self.assertFalse(self.database.exists())
        self.assertEqual(run("--publish-batch", str(second), check=False).returncode, 1)
        old_snapshot.write_text(html, encoding="utf-8")
        self.assertEqual(run()["processed"], 1)
        self.assertEqual(run("--publish-batch", str(second), database=self.directory / "wrong.sqlite",
                             check=False).returncode, 1)

        old_snapshot.unlink()
        self.assertEqual(run(now=EXPIRES)["removed"], [])
        expired = run(now=AFTER_EXPIRY)
        self.assertEqual((expired["processed"], expired["removed"]), (0, ["old"]))
        self.assertEqual(run("--publish-batch", str(second), now=AFTER_EXPIRY)["publication"], "published")
        self.assertEqual(run("--publish-batch", str(first), now=AFTER_EXPIRY)["publication"], "already_acknowledged")
        self.assertEqual(current.read_bytes(), second.read_bytes())

    def test_cluster_title_is_private_to_matching_and_can_be_removed_on_replay(self):
        saved = self.document("saved", "<article>已有内容</article>")
        self.run_batch([{**saved, "cluster_title": "转载专用引题"}], OBSERVED)
        with closing(OfflineIndex(self.database, "pretokenized", read_only=True)) as index:
            self.assertEqual(index.get("saved")["cluster_title"], "转载专用引题")
            self.assertEqual(index.get("saved")["title"], saved["title"])
            self.assertEqual(index.candidates("转载专用引题", OBSERVED), [])
        self.assertNotEqual(self.run_batch([{**saved, "cluster_title": []}], OBSERVED, check=False).returncode, 0)
        with closing(OfflineIndex(self.database, "pretokenized", read_only=True)) as index:
            self.assertEqual(index.get("saved")["cluster_title"], "转载专用引题")
        self.run_batch([saved], OBSERVED)
        with closing(OfflineIndex(self.database, "pretokenized", read_only=True)) as index:
            self.assertNotIn("cluster_title", index.get("saved"))

    def test_website_root_retains_from_first_observation_instead_of_cms_creation(self):
        template = '<meta property="article:published_time" content="2025-05-01T01:00:00Z">'
        home = {**self.document("home", '<meta property="og:type" content="website">' + template),
                "canonical_url": "https://source.example/"}
        article = self.document("old-article", '<meta property="og:type" content="article">' + template)
        self.assertEqual(self.run_batch([home, article], OBSERVED)["removed"], ["old-article"])
        with closing(OfflineIndex(self.database, "pretokenized")) as index:
            portal = index.get("home")
            self.assertEqual(portal["retention_basis"], "first_observed_at")
            self.assertEqual(portal["expires_at"], EXPIRES)
            self.assertIsNone(portal["published_on"])
        self.assertEqual(self.run_batch([home], EXPIRES)["removed"], [])
        self.assertEqual(self.run_batch([home], AFTER_EXPIRY)["removed"], ["home"])

    @unittest.skipUnless(sys.platform == "linux", "Task Center shell_file runs on Linux")
    def test_scheduled_command_uses_deployed_runtime_and_refuses_overlapping_runs(self):
        import fcntl

        release = self.directory / "release"
        scripts = release / "scripts"
        scripts.mkdir(parents=True)
        for name in ("spec82-index-maintenance.sh", "spec82-index-ingest.py", "spec82_index.py", "spec82_snapshot_batch.py"):
            shutil.copyfile(SCRIPT.with_name(name), scripts / name)
        runtime = release / "runtime"
        node_bin = runtime / "node/bin"
        node_bin.mkdir(parents=True)
        (node_bin / "node").symlink_to(shutil.which("node"))
        (runtime / "gateway").symlink_to(SCRIPT.parents[1] / "gateway", target_is_directory=True)

        now = datetime.now(timezone.utc)
        fresh_at = (now - timedelta(hours=1)).isoformat()
        old_at = (now - timedelta(days=91)).isoformat()
        fresh = {**self.document("fresh", f'<meta name="pubdate" content="{fresh_at}">'), "retrieved_at": fresh_at}
        old = {**self.document("old", f'<meta name="pubdate" content="{old_at}">'), "retrieved_at": old_at}
        manifest = self.directory / "batch.json"
        manifest.write_text(json.dumps({"version": 1, "documents": [fresh, old]}), encoding="utf-8")
        command = ["/bin/bash", str(scripts / "spec82-index-maintenance.sh"), str(manifest), str(self.database)]
        result = json.loads(subprocess.check_output(command, cwd=self.directory, timeout=30))
        self.assertEqual(result["manifest_sha256"], hashlib.sha256(manifest.read_bytes()).hexdigest())
        self.assertEqual(result["processed"], 2)
        self.assertEqual(result["removed"], ["old"])
        before = self.database.read_bytes()
        lock_path = self.database.with_name(self.database.name + ".schedule.lock")
        with lock_path.open("ab") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            alias = self.directory / "index-alias.sqlite"
            alias.symlink_to(self.database)
            blocked = subprocess.run([*command[:-1], str(alias)], cwd=self.directory, capture_output=True, timeout=30)
            self.assertEqual(blocked.returncode, 75)
            self.assertIn(b"already running", blocked.stderr)
            self.assertEqual(self.database.read_bytes(), before)
        self.assertEqual(json.loads(subprocess.check_output(command, cwd=self.directory, timeout=30))["processed"], 2)
        manifest.chmod(0o600)
        managed = [*command[:-2], "--inbox", str(self.directory), str(self.database)]
        publish_command = [*command[:-2], "--publish-batch", str(manifest), str(self.directory), str(self.database)]
        self.assertEqual(json.loads(subprocess.check_output(publish_command, timeout=30))["publication"], "published")
        self.assertEqual(json.loads(subprocess.check_output(managed, timeout=30))["processed"], 2)
        self.assertEqual(json.loads(subprocess.check_output(managed, timeout=30))["processed"], 0)
        with closing(OfflineIndex(self.database, "pretokenized")) as index:
            self.assertIsNotNone(index.get("fresh"))
            self.assertIsNone(index.get("old"))


if __name__ == "__main__":
    unittest.main()
