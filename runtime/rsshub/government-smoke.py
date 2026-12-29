"""Exercise the one-shot pipe with the pinned HTTP app and synthetic bytes only."""
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import spec82_rsshub_government as gov


def check(use_json):
    links = [gov.BASE + "/zhengce/content/202612/content_%d.htm" % i for i in range(8)]
    subdirectory = gov.INDEX + "archive/"
    listing = subdirectory + "list.json"
    header = b'<title>Fixture</title><img class="wordlogo" src="/logo"><link rel="icon" href="/icon">'
    calls = []

    class Fixture:
        def fetch(self, url, kind, attempt_id, *, publisher):
            calls.append(url)
            if url in gov.REVIEWS:
                return {"final_url": url, "sha256": gov.REVIEWS[url]}
            if url == gov.INDEX and use_json:
                data = b'<script>window.location.href = "./archive/"</script>'
            elif url == gov.INDEX:
                data = header + "".join(f'<h4><a href="{link}">Test</a></h4>' for link in links).encode()
            elif url == subdirectory and use_json:
                data = header + b'<script>load({url: "./list.json"})</script>'
            elif url == listing and use_json:
                data = json.dumps([{"TITLE": "Test", "URL": link} for link in links]).encode()
            elif url in links:
                data = (b'<meta name="firstpublishedtime" content="2026-12-01-09:00:00">'
                        b'<meta name="lastmodifiedtime" content="2026-12-02-10:00:00">'
                        b'<meta name="manuscriptId" content="%d"><div id="UCAP-CONTENT">Test</div>' % links.index(url))
            else:
                raise AssertionError("unexpected fixture URL")
            return {"final_url": url, "body": data, "sha256": gov.sha(data)}

    reader = gov.Publisher(Fixture(), {})
    status, body = gov.isolated_feed(gov.sha(gov.BRIDGE.read_bytes()), reader.review, reader.request)
    expected = [*gov.REVIEWS, gov.INDEX] + ([subdirectory, listing] if use_json else []) + links[:3]
    entries = ET.fromstring(body).findall("./channel/item")
    if (status != 200 or calls != expected or list(reader.articles) != links[:3]
            or [entry.findtext("link") for entry in entries] != links[:3]
            or not all(entry.findtext("pubDate") for entry in entries)):
        raise AssertionError("unexpected isolated government route result")
    print(json.dumps({"synthetic": True, "json_discovery": use_json, "status": status,
                      "fixture_reads_including_policy": len(calls), "articles": len(entries)}))


def check_news(route, directory):
    links = [gov.BASE + directory + "202612/content_%d.htm" % i for i in range(24)]
    listing = gov.NEWS_INDEX[route]
    calls = []

    class Fixture:
        def fetch(self, url, kind, attempt_id, *, publisher):
            calls.append(url)
            if url in gov.REVIEWS:
                return {"final_url": url, "sha256": gov.REVIEWS[url]}
            if url == listing:
                data = json.dumps([{"TITLE": "Item %d" % i, "URL": link.removeprefix(gov.BASE),
                                    "DOCRELPUBTIME": "2026-12-01 08:00:00"}
                                   for i, link in enumerate(links)]).encode()
            elif url in links:
                data = (b'<meta name="firstpublishedtime" content="2026-12-01-09:00:00">'
                        b'<div id="UCAP-CONTENT">Fixture %d</div>' % links.index(url))
            else:
                raise AssertionError("unexpected fixture URL")
            return {"final_url": url, "body": data, "sha256": gov.sha(data)}

    reader = gov.Publisher(Fixture(), {}, route)
    status, body = gov.isolated_feed(gov.sha(gov.BRIDGE.read_bytes()), reader.review, reader.request, route=route)
    entries = ET.fromstring(body).findall("./channel/item")
    if (status != 200 or calls != [*gov.REVIEWS, listing, *links[:20]]
            or [key for key, item in reader.articles.items() if item] != links[:3]
            or [entry.findtext("link") for entry in entries] != links[:20]
            or not all(entry.findtext("pubDate") for entry in entries)):
        raise AssertionError("unexpected isolated government news result")
    print(json.dumps({"synthetic": True, "route": route, "status": status,
                      "fixture_reads_including_policy": len(calls), "articles": len(entries)}))


def check_library():
    links = [gov.BASE + "/zhengce/zhengceku/202612/content_%d.htm" % i for i in range(8)]
    listing = ('<title>Fixture</title><div class="news_box"><div class="list"><ul>' +
               "".join(f'<li><h4><a href="{link}">Test {i}</a><span class="date">2026-12-01</span></h4></li>'
                       for i, link in enumerate(links)) + '</ul></div></div>').encode()
    calls = []

    class Fixture:
        def fetch(self, url, kind, attempt_id, *, publisher):
            calls.append(url)
            if url in gov.REVIEWS:
                return {"final_url": url, "sha256": gov.REVIEWS[url]}
            if url != gov.LIBRARY_INDEX:
                raise AssertionError("unexpected fixture URL")
            return {"final_url": url, "body": listing, "content_type": "text/html; charset=utf-8"}

    reader = gov.Publisher(Fixture(), {"prior_article_sha256": ["%064x" % i for i in range(3)]}, gov.LIBRARY_ROUTE)
    status, body = gov.isolated_feed(gov.sha(gov.BRIDGE.read_bytes()), reader.review, reader.request,
                                     route=gov.LIBRARY_ROUTE)
    entries = ET.fromstring(body).findall("./channel/item")
    if (status != 200 or calls != [*gov.REVIEWS, gov.LIBRARY_INDEX]
            or [entry.findtext("link") for entry in entries] != links
            or not all(entry.findtext("pubDate") for entry in entries)):
        raise AssertionError("unexpected isolated library result")
    reader.accept_feed({"format": "rss", "items": [{"page_url": e.findtext("link")} for e in entries]})
    if reader.pending != links[:3] or reader.articles:
        raise AssertionError("unexpected sample selection")
    print(json.dumps({"synthetic": True, "route": gov.LIBRARY_ROUTE, "status": status,
                      "fixture_reads_including_policy": len(calls), "articles": len(entries)}))


if __name__ == "__main__":
    check(False)
    check(True)
    check_news("/gov/cn/news/bm", "/lianbo/bumen/")
    check_news("/gov/cn/news/yw", "/yaowen/liebiao/")
    check_library()
