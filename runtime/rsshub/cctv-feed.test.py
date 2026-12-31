"""Verify the CCTV request boundary and stop behavior without publisher access."""
import importlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
feed = importlib.import_module("cctv-feed")
INDEX = feed.index.INDEXES["china"]
ITEM = dict(title="Article", url="https://news.cctv.com/2026/12/31/ARTIa1.shtml", focus_date="2026-12-31 09:00:00")


def payload(rows):
    return ("china(" + json.dumps({"data": {"list": rows}}) + ");").encode()


def client_for(rows, content):
    client = Mock()
    client.page_target.side_effect = lambda url: feed.Reader.page_target(client, url)

    def fetch(url, *_args, **_kwargs):
        return dict(final_url=url, sha256="a" * 64, retrieved_at="2026-12-31T01:02:03Z",
                    body=payload(rows) if url == INDEX else content)

    client.fetch.side_effect = fetch
    return client


class FeedTests(unittest.TestCase):
    def test_fixed_api_only(self):
        base = feed.API + feed.PATH + "/ARTIa1"
        self.assertEqual(feed.Reader.page_target(None, urlsplit(base)), feed.PATH + "?serviceId=sjnews&id=ARTIa1&t=json")
        for url in (base + "?id=other", base + "#fragment", base + "/more", base.replace("https:", "http:"),
                    base.replace("cntv.cn", "cntv.cn.example.org"), base + "%2Fother", INDEX + "?x"):
            with self.assertRaisesRegex(ValueError, "publisher_not_admitted"):
                feed.Reader.page_target(None, urlsplit(url))

    def test_bad_index_stops_before_api(self):
        for rows in ([dict(ITEM, url="https://example.org/video")], [dict(ITEM, focus_date="bad")],
                     [ITEM, dict(ITEM, url=ITEM["url"].replace("/31/", "/30/"))]):
            client = client_for(rows, b"")
            with self.assertRaises(ValueError):
                feed.observe("china", client, {"reads": []})
            self.assertEqual(client.fetch.call_count, 1)

    def test_invalid_content_stops_without_follow_up(self):
        for content in (b"{}", b'{"article_content":" "}', b'{"article_content":"a","article_content":"b"}',
                        b"<html>blocked</html>"):
            client = client_for([ITEM, dict(ITEM, url=ITEM["url"].replace("a1", "b2"))], content)
            with self.assertRaisesRegex(ValueError, "invalid_feed"):
                feed.observe("china", client, {"reads": []})
            self.assertEqual(client.fetch.call_count, 2)

    def test_no_extra_lookups_and_no_body_in_receipt(self):
        rows = [dict(ITEM, url=ITEM["url"].replace("a1", str(i))) for i in range(80)]
        client = client_for(rows, b'{"article_content":"private text"}')
        report = {"reads": []}
        result = dict(format="rss", item_count=3, pubdate_items=3, items=[dict(page_url=r["url"]) for r in rows[:3]])
        with patch.object(feed, "render_fixture", return_value=result) as bridge:
            feed.observe("china", client, report)
        self.assertEqual(client.fetch.call_count, 4)
        self.assertEqual(len(bridge.call_args.args[0]["pages"]), 3)
        self.assertEqual(report["item_count"], 3)
        self.assertNotIn("private text", json.dumps(report))
        self.assertNotIn("https:", json.dumps(report))


if __name__ == "__main__":
    unittest.main()
