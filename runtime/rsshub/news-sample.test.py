"""Offline checks for the bounded publisher samples."""
import importlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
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
    def test_page_date_requires_a_page_instant_without_feed_input(self):
        url = "https://news.ifeng.com/c/Story001"
        now = "2027-01-01T02:00:00.000Z"
        proof = dict(status="verified", precision="instant", published_at="2027-01-01T08:00:00+08:00")
        for changes, expected in [({}, 1798761600), (dict(status="out_of_window"), 1798761600),
                                  (dict(status="unknown"), "unconfirmed"), (dict(status="claimed"), "unconfirmed"),
                                  (dict(precision="day"), "day"), (dict(published_at=None), "unconfirmed"),
                                  (dict(precision="unknown-timezone"), "unknown-timezone"),
                                  (dict(reason="conflicting_evidence"), "rejected")]:
            with patch.object(news.probe, "evidence_bridge", return_value={"evidence": {**proof, **changes}}) as bridge:
                self.assertEqual(news.page_date(url, "body", now), expected)
                bridge.assert_called_once_with(dict(operation="evaluate", now=now, window="rolling_24h",
                                                    html="body", page_url=url, validated_url=url, retrieved_at=now))

    def test_page_comparison_preserves_missing_and_disagreeing_rows(self):
        links = [f"https://news.ifeng.com/c/Story00{i}" for i in range(3)]
        feed = dict(format="rss", pubdate_items=3, items=[
            dict(page_url=url, feed_dates=[dict(raw="Fri, 01 Jan 2027 00:00:00 GMT")]) for url in links])
        parsed = ({}, dict.fromkeys(links, 1798761600), 3)
        with patch.object(news, "ifeng", return_value=parsed), patch.object(news, "render_fixture", return_value=feed):
            read = Mock(return_value="list")
            times = dict(zip(links, [1798761600, 1798761601, "day"]))
            result = news.sample("/ifeng/news", read, times)
            read.assert_called_once_with(news.TARGETS["/ifeng/news"])
            self.assertEqual(result["matched_epochs"], 3)
            self.assertEqual(result["page_date_comparison"],
                             dict(reference="list", matched=1, different=1, no_page_instant=1,
                                  missing_reasons={"day": 1}))
            self.assertNotIn("ifeng.com", json.dumps(result))
            self.assertNotIn("page_date_comparison", news.sample("/ifeng/news", read))
            with self.assertRaisesRegex(ValueError, "evidence_unavailable"):
                news.sample("/ifeng/news", read, {})
        read = Mock()
        with self.assertRaises(ValueError):
            news.sample(NEWS, read, {})
        read.assert_not_called()

    def test_ifeng_plans_before_reads(self):
        rows = [dict(url=f"https://news.ifeng.com/c/Story00{i}", title="News",
                     newsTime="2027-01-01 08:00:00", thumbnails=dict(image=[])) for i in range(4)]
        for replacement in [None, rows[0], dict(rows[2], url="https://example.org/c/Story002"),
                            dict(rows[2], newsTime="2027-02-29 08:00:00"), dict(rows[2], thumbnails={})]:
            read = Mock()
            with self.assertRaises(ValueError):
                news.ifeng('"newsstream":' + json.dumps(rows[:2] + [replacement]) + ',"cooperation"', read)
            read.assert_not_called()
        read = Mock(return_value="missing article")
        with self.assertRaises(ValueError):
            news.ifeng('"newsstream":' + json.dumps(rows) + ',"cooperation"', read)
        read.assert_called_once_with(rows[0]["url"])

    def test_article_date_formats_and_diagnostics(self):
        for value in ("2027/1/1 8:00:00", "2027-01-01 08:00"):
            self.assertEqual(news.article_epoch(value), 1798761600)
        for value, reason in (("", "missing_publication_time"), ("2027-02-29 13:45", "invalid_publication_time"),
                              ("2027/1-2 8:30", "unsupported_publication_time_format"),
                              ("2027-01-01 08:00 UTC", "unsupported_publication_time_format")):
            with self.assertRaises(news.DetailError) as error:
                news.article_epoch(value)
            self.assertEqual(error.exception.fields, [reason])

    def test_article_links_checked_before_any_read(self):
        links = [f"https://www.ithome.com/0/123/{i}.htm" for i in range(100, 103)]
        for bad in (links[0], links[2] + "?extra", links[2].replace("www.", "other."), None,
                    "https://www.bjnews.com.cn/detail/1798646400123.html"):
            with patch.object(news, "inspect_articles", return_value=dict(links=links[:2] + [bad])):
                read = Mock()
                with self.assertRaisesRegex(ValueError, "invalid_feed"):
                    news.articles("/ithome/it", "list", read)
                read.assert_not_called()

    def test_stop_on_invalid_first_article_date(self):
        links = [f"https://www.ithome.com/0/123/{i}.htm" for i in range(100, 103)]
        for date in ("unknown", "2027-02-30 12:00:00"):
            with patch.object(news, "inspect_articles", side_effect=[dict(links=links), [date]]):
                read = Mock(return_value="page")
                with self.assertRaisesRegex(ValueError, "invalid_feed"):
                    news.articles("/ithome/ranking/24h", "list", read)
                read.assert_called_once_with(links[0])

    def test_plain_flashes_keep_list_order_and_milliseconds(self):
        rows = [dict(itemId=str(i), widgetTitle="Flash", publishTime=1798646400123-i*1000) for i in range(1, 6)]
        body = news.flash_html([dict(templateMaterial=r) for r in rows])
        original, stamps, count = news.flashes(body)
        self.assertEqual(original, body)
        self.assertEqual(count, 5)
        self.assertEqual(list(stamps.items()), [(f"https://www.36kr.com/newsflashes/{i}", 1798646400-i)
                                               for i in range(1, 4)])
        for patch_row in (dict(itemId="1"), dict(itemId="../"), dict(itemId=2**53),
                          dict(widgetTitle=" "), dict(publishTime=1798646400), dict(itemType=0)):
            with self.assertRaisesRegex(ValueError, "invalid_feed"):
                news.flashes(news.flash_html([rows[0], dict(rows[1], **patch_row)]))

    def test_ambiguous_or_encrypted_state_never_reaches_renderer(self):
        for value in ("{}", '{"isEncrypt":true,"state":"x"}', '{"itemList":[],"other":{"itemList":[]}}'):
            with patch.object(news, "render_fixture") as render:
                read = Mock(return_value="window.initialState=" + value)
                with self.assertRaisesRegex(ValueError, "invalid_feed"):
                    news.sample("/36kr/newsflashes", read)
                read.assert_called_once_with("https://www.36kr.com/newsflashes")
                render.assert_not_called()


    def test_wire_uses_milliseconds_and_never_opens_article_identifiers(self):
        rows = [dict(oneline_news_code=str(i), ts="1798646400123", title="Wire", audios={}) for i in range(5)]
        data, stamps, count = news.caixin_wire(payload(list=rows))
        self.assertEqual(count, 5)
        self.assertEqual(data["data"]["list"], rows[:3])
        self.assertEqual(stamps, {f"http://k.caixin.com/web/detail_{i}": 1798646400 for i in range(3)})
        with self.assertRaisesRegex(ValueError, "publisher_not_admitted"):
            news.Reader.page_target(None, urlsplit(next(iter(stamps))))
        for patch in (dict(ts=1798646400), dict(oneline_news_code="../"), dict(oneline_news_code="1"),
                      dict(title=" "), dict(audios=None), dict(oneline_news_code=True)):
            with self.assertRaisesRegex(ValueError, "invalid_feed"):
                news.caixin_wire(payload(list=[dict(rows[0], **patch), rows[1]]))

    def test_detail_challenge_stops_before_the_next_article_and_preserves_only_digest_and_host(self):
        events = [{"binding": {}, "type": "start"}]
        reader = news.Reader(SimpleNamespace(events=events, append=events.append), news.pipe.ORIGIN,
                             resolve=lambda *_: ["1.1.1.1"], connect=Mock())
        reader.context = Mock()
        body = json.dumps(dict(data=dict(hotNews=[dict(contId=i, pubTimeLong=1798646400123) for i in (1, 2)])))
        challenge = b"private captcha content"
        with patch("http.client.HTTPConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.getheaders.return_value = []
            response.getheader.side_effect = lambda name, default=None: default
            response.status = 200
            response.read.return_value = challenge
            with self.assertRaisesRegex(ValueError, "captcha"):
                news.paper("/thepaper/sidebar", body, lambda url: reader.fetch(
                    url, "page", "sample", publisher={"host": "m.thepaper.cn"}))
            connection.return_value.request.assert_called_once()
        self.assertEqual(news.stop_details(events), dict(stopped_host="m.thepaper.cn",
                                                         stopped_response_sha256=news.probe.digest(challenge)))
        self.assertEqual(news.stop_details(events[:-1]), {})

    def test_paper_bounds_selection_and_checks_article_identity(self):
        rows = [dict(contId=str(i), pubTimeLong=1798646400123) for i in range(1, 6)]
        index = [dict(rows[0], link="https://other.example/"), dict(rows[0], contId="../1"),
                 dict(rows[0], cornerLabelDesc="短剧"), rows[0], *rows]
        body = json.dumps(dict(data=dict(hotNews=index)))
        pages = {news.PAPER + str(i): news.paper_html(dict(detailData=dict(
            contentDetail=dict(contId=i, name="Title </script>")))) for i in range(1, 4)}
        selected, actual, stamps, count = news.paper("/thepaper/sidebar", body, pages.__getitem__)
        self.assertEqual(selected["data"]["hotNews"], rows[:3])
        self.assertEqual(actual, pages)
        self.assertEqual(count, len(index))
        self.assertEqual(list(stamps.values()), [1798646400] * 3)
        for page in ("", pages[news.PAPER+"1"] * 2, pages[news.PAPER+"2"], news.paper_html(dict(detailData={}))):
            read = Mock(return_value=page)
            with self.assertRaises(ValueError):
                news.paper("/thepaper/sidebar", body, read)
            read.assert_called_once_with(news.PAPER+"1")

    def test_featured_uses_recommendations_after_main_list(self):
        row = dict(contId=7, pubTimeLong=1798646400123)
        body = news.paper_html(dict(data=dict(list=[]), topData=dict(recommendImg=[row])))
        detail = news.paper_html(dict(detailData=dict(contentDetail=dict(row, shareName="Title"))))
        index, _, stamps, _ = news.paper("/thepaper/featured", body, lambda _: detail)
        self.assertEqual(news.paper_props(index)["data"]["list"], [row])
        self.assertEqual(stamps, {news.PAPER + "7": 1798646400})

    def test_daily_validates_ids_before_reads_and_checks_each_detail_before_continuing(self):
        for keys in ([1, 1], [True], [0], [1, "2"], [], [10**15]):
            read = Mock()
            with self.assertRaises(ValueError):
                news.daily(json.dumps(dict(stories=[dict(id=i) for i in keys])), read)
            read.assert_not_called()
        first = dict(id=1, title="Article", body="Text", publish_time=100, url="https://daily.zhihu.com/story/1")
        for bad in (dict(id=2), dict(id=True), dict(url="https://other.example/1"), dict(publish_time=None),
                    dict(title=" "), dict(body=[])):
            read = Mock(return_value=json.dumps({**first, **bad}))
            with self.assertRaises(news.DetailError) as error:
                news.daily('{"stories":[{"id":1},{"id":2}]}', read)
            self.assertEqual(error.exception.fields, list(bad))
            read.assert_called_once_with(news.DAILY + "1")
        reader = object.__new__(news.Reader)
        self.assertEqual(reader.page_target(urlsplit(news.DAILY + "1")), "/api/4/story/1")
        for extra in ["1?more=1", "1/2", "0", "1#more"]:
            with self.assertRaises(ValueError):
                reader.page_target(urlsplit(news.DAILY + extra))

    def test_popular_samples_three_unique_modern_videos_without_fetching_video_pages(self):
        rows = [dict(title="Video", owner=dict(name="Owner"), bvid=f"BV{i:010}", pubdate=1798646400-i)
                for i in range(5)]
        data, stamps, count = news.popular(json.dumps(dict(code=0, data=dict(list=rows))))
        self.assertEqual(count, 5)
        self.assertEqual(data["data"]["list"], rows[:3])
        self.assertEqual(list(stamps.values()), [1798646400, 1798646399, 1798646398])
        for code, items in [(-412, rows), (False, rows), (0, []), (0, [None]), (0, rows[:1] * 2),
                            (0, [dict(rows[0], bvid="../bad")]), (0, [dict(rows[0], pubdate=True)]),
                            (0, [dict(rows[0], owner=None)]), (0, [dict(rows[0], title=" ")])]:
            read = Mock(return_value=json.dumps(dict(code=code, data=dict(list=items))))
            with self.assertRaises(ValueError):
                news.sample("/bilibili/popular/all", read)
            read.assert_called_once_with(news.TARGETS["/bilibili/popular/all"])

    def test_json_negotiation_and_stop_on_406(self):
        events = [{"binding": {}, "type": "start"}]
        reader = news.Reader(SimpleNamespace(events=events, append=events.append), news.pipe.ORIGIN,
                             resolve=lambda *_: ["1.1.1.1"], connect=Mock())
        target = news.TARGETS["/gelonghui/live"]
        reader.context = Mock()
        with patch("http.client.HTTPConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.getheaders.return_value = []
            response.getheader.side_effect = lambda name, default=None: default
            response.status = 406
            response.read.return_value = b""
            with self.assertRaisesRegex(ValueError, "http_error"):
                reader.fetch(target, "page", "sample", publisher={"host": "www.gelonghui.com"})
            request = connection.return_value.request
            request.assert_called_once()
            self.assertEqual(request.call_args.args, ("GET", "/api/live-channels/all/lives/v4"))
            self.assertEqual(request.call_args.kwargs["headers"]["Accept"], "application/json")
        self.assertEqual([e["status"] for e in events if e["type"] == "response"], [406])
        self.assertIn("text/html", reader.accept_header(urlsplit(news.TARGETS["/baidu/top"])))

    def test_gelonghui_sends_only_three_rows_to_the_handler(self):
        rows = [dict(route=f"https://www.gelonghui.com/live/{i}", createTimestamp=100+i,
                     content="News") for i in range(1, 6)]
        data, stamps = news.gelonghui(json.dumps(dict(result=rows)))
        self.assertEqual(data, dict(result=rows[:3]))
        self.assertEqual(list(stamps.values()), [101, 102, 103])
        for bad in ([], [None], [rows[0]] * 2, [dict(rows[0], createTimestamp=True)],
                    [dict(rows[0], route="https://other.example/live/1")], [dict(rows[0], content=" ")]):
            read = Mock(return_value=json.dumps(dict(result=bad)))
            with self.assertRaises(ValueError):
                news.sample("/gelonghui/live", read)
            read.assert_called_once_with(news.TARGETS["/gelonghui/live"])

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
