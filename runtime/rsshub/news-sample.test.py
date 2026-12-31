"""Offline checks for the bounded publisher samples."""
import importlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
news = importlib.import_module("news-sample")
LINK = "https://wallstreetcn.com/articles/"
NEWS = "/wallstreetcn/news"


def article(key):
    return dict(resource_type="article", resource=dict(id=key, uri=LINK + str(key), display_time=100))


def payload(**data):
    return json.dumps(dict(code=20000, data=data))


class Samples(unittest.TestCase):
    def test_fixed_targets(self):
        reader = object.__new__(news.Reader)
        for target in news.TARGETS.values():
            parsed = urlsplit(target.split("?")[0])
            self.assertEqual("https://" + parsed.netloc + reader.page_target(parsed), target)
        for url in (news.API + "articles/0", news.API + "articles/2?extra=1",
                    news.API + "articles/2/more", "https://other.example/board",
                    "http://top.baidu.com/board"):
            with self.assertRaises(ValueError):
                reader.page_target(urlsplit(url))

    def test_invalid_index_prevents_detail_requests(self):
        for items in ([], [article(1)] * 2, [article(True)], [article(-1)], [None],
                      [article(i) for i in range(1, 5)], [dict(resource_type="ad")]):
            read = Mock(return_value=payload(items=items))
            with self.assertRaises(ValueError):
                news.sample(NEWS, read)
            read.assert_called_once_with(news.TARGETS[NEWS])

    def test_bad_detail_stops_before_next_read(self):
        for detail in (payload(title=" "), payload(title=123), payload(id=2, title="wrong"),
                       payload(title="ok", value=float("nan")), '{"code":20000,"data":{},"data":{}}'):
            read = Mock(side_effect=[payload(items=[article(1), article(2)]), detail])
            with self.assertRaises(ValueError):
                news.sample(NEWS, read)
            self.assertEqual(read.call_count, 2)

    def test_wrong_epoch(self):
        item = dict(page_url=LINK + "1", feed_dates=[dict(raw="Thu, 01 Jan 1970 00:01:41 GMT")])
        with patch.object(news, "render_fixture", return_value=dict(format="rss", items=[item], pubdate_items=1)):
            with self.assertRaises(ValueError):
                news.sample(NEWS, Mock(side_effect=[payload(items=[article(1)]), payload(title="ok")]))

    def test_board_requires_distinct_baidu_links(self):
        link = "https://www.baidu.com/s?wd=test"
        for links in ([], [link, link], ["https://www.baidu.com.example.org/"]):
            feed = dict(format="rss", items=[dict(page_url=url) for url in links], pubdate_items=0)
            with patch.object(news, "render_fixture", return_value=feed):
                with self.assertRaises(ValueError):
                    news.sample("/baidu/top", Mock(return_value="html"))


if __name__ == "__main__":
    unittest.main()
