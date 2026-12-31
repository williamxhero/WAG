"""Exercise list-only diagnostics without opening sockets."""
import importlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
index = importlib.import_module("cctv-index")
ARTICLE = dict(title="Report", url="https://news.cctv.com/2026/12/30/ARTI123.shtml",
               focus_date="2026-12-30 12:00:00")


def payload(category, rows):
    return (category + "(" + json.dumps({"data": {"list": rows}}) + ");").encode()


class IndexTests(unittest.TestCase):
    def test_counts_only_without_following_any_urls(self):
        for category, url in index.INDEXES.items():
            client = Mock()
            rows = [ARTICLE, dict(ARTICLE, url="http://localhost/private", focus_date="2026-02-30 10:00:00")]
            client.fetch.return_value = dict(final_url=url, body=payload(category, rows),
                                             sha256="a" * 64, retrieved_at="2026-12-31T00:00:00Z")
            report = index.observe(category, client)
            self.assertEqual((report["items"], report["civil_timestamps"], report["same_host_articles"]), (2, 1, 1))
            client.fetch.assert_called_once_with(url, "page", index.probe.digest(url.encode()),
                                                 publisher={"host": "news.cctv.com"})
            self.assertNotIn("localhost", json.dumps(report))

    def test_invalid_callbacks_and_rows(self):
        body = payload("china", [ARTICLE])
        for value in (body + b"alert(1)", payload("china", [dict(ARTICLE, extra=float("nan"))]),
                      payload("world", [ARTICLE]), payload("china", []),
                      payload("china", [ARTICLE, ARTICLE]), payload("china", [{}]),
                      b'china({"data":{},"data":{}})', b'china(null)', b'china({"data":{"list":42}})'):
            with self.assertRaises(ValueError):
                index.inspect_list("china", value)

    def test_redirect_and_timeout_stop_after_one_call(self):
        for error in (None, ValueError("timeout")):
            client = Mock()
            client.fetch.return_value = {"final_url": index.INDEXES["tech"]}
            client.fetch.side_effect = error
            with self.assertRaises(ValueError):
                index.observe("china", client)
            client.fetch.assert_called_once()


if __name__ == "__main__":
    unittest.main()
