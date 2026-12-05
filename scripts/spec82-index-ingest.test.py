"""Exercise the scheduler-facing command without a network or scheduler."""

from contextlib import closing
import hashlib
import json
from pathlib import Path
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


if __name__ == "__main__":
    unittest.main()
