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


def check_cac(*, outside=False, ambiguous=False):
    links = [gov.CAC_BASE + "/2026-12/02/c_%d.htm" % i for i in range(8)]
    if outside:
        links[-1] = "https://other.example/2026-12/02/c_7.htm"
    home = f'<a href="{gov.CAC_INDEX}">网信发布</a>'.encode()
    if ambiguous:
        home += home.replace(b"A093702", b"A093703")
    listing = ('<title>网信发布</title><div id="loadingInfoPage"><ul>' +
               "".join(f'<li><a href="{link}">Test {i}</a></li>' for i, link in enumerate(links)) +
               '</ul></div>').encode()
    calls = []

    class Fixture:
        def fetch(self, url, kind, attempt_id, *, publisher):
            calls.append(url)
            if url in gov.CAC_REVIEWS:
                return {"final_url": url, "sha256": gov.CAC_REVIEWS[url]}
            if url == gov.CAC_HOME:
                data = home
            elif url == gov.CAC_INDEX:
                data = listing
            elif url in links and not outside:
                data = '<span id="pubtime">2026年12月02日 09:00</span><div class="main-content">Test</div>'.encode()
            else:
                raise AssertionError("unexpected CAC fixture URL")
            return {"final_url": url, "body": data, "content_type": "text/html"}

    reader = gov.Publisher(Fixture(), {}, gov.CAC_ROUTE)
    prefix = [*gov.CAC_REVIEWS, gov.CAC_HOME, gov.CAC_INDEX]
    try:
        status, body = gov.isolated_feed(gov.sha(gov.BRIDGE.read_bytes()), reader.review, reader.request,
                                         route=gov.CAC_ROUTE)
    except ValueError as error:
        if not (outside or ambiguous) or str(error) != "publisher_not_admitted" or calls != (prefix[:-1] if ambiguous else prefix):
            raise
        print(json.dumps({"synthetic": True, "route": gov.CAC_ROUTE, "refusal": str(error),
                          "fixture_reads_including_policy": len(calls), "article_reads": 0}))
        return
    entries = ET.fromstring(body).findall("./channel/item")
    if (outside or ambiguous or status != 200 or calls != prefix + links
            or [url for url, response in reader.articles.items() if response] != links[:3]
            or [entry.findtext("link") for entry in entries] != links
            or not all(entry.findtext("pubDate") for entry in entries)):
        raise AssertionError("unexpected isolated CAC result")
    print(json.dumps({"synthetic": True, "route": gov.CAC_ROUTE, "status": status,
                      "fixture_reads_including_policy": len(calls), "articles": len(entries)}))


def check_qbitai(*, outside=False):
    import spec82_rsshub_qbitai as qb
    links = [qb.BASE + f"/2026/12/{number}.html" for number in range(10)]
    if outside:
        links[-1] = "https://other.example/2026/12/9.html"
    rss = ('<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
           f'<title>资讯</title><atom:link rel="self" href="{qb.FEED.lower()}" type="application/rss+xml"/>' +
           "".join(f'<item><title>Item {i}</title><link>{url}</link>'
                   '<pubDate>Wed, 02 Dec 2026 03:00:00 GMT</pubDate></item>'
                   for i, url in enumerate(links)) + '</channel></rss>').encode()
    calls = []

    class Fixture:
        def fetch(self, url, kind, attempt_id, *, publisher):
            calls.append(url)
            if url in qb.REVIEWS:
                return {"final_url": url, "sha256": qb.REVIEWS[url]}
            if url == qb.FEED:
                return {"final_url": url, "content_type": "application/rss+xml; charset=UTF-8", "body": rss}
            if url not in links or outside:
                raise AssertionError("unexpected QbitAI fixture read")
            return {"final_url": url, "content_type": "text/html", "body": b'<div class="article">OK</div>'}

    reader = qb.Publisher(Fixture(), {})
    prefix = [*qb.REVIEWS, qb.FEED]
    try:
        status, body = gov.isolated_feed(gov.sha(gov.BRIDGE.read_bytes()), reader.review, reader.request,
                                         route=qb.ROUTE)
    except ValueError as error:
        if not outside or str(error) != "publisher_not_admitted" or calls != prefix:
            raise
        print(json.dumps({"synthetic": True, "route": qb.ROUTE, "refusal": str(error), "article_reads": 0}))
        return
    entries = ET.fromstring(body).findall("./channel/item")
    if (outside or status != 200 or calls != prefix + links
            or [url for url, response in reader.articles.items() if response] != links[:3]
            or [entry.findtext("link") for entry in entries] != links
            or not all(entry.findtext("pubDate") for entry in entries)):
        raise AssertionError("unexpected isolated QbitAI result")
    print(json.dumps({"synthetic": True, "route": qb.ROUTE, "status": status,
                      "fixture_reads_including_policy": len(calls), "articles": len(entries)}))


if __name__ == "__main__":
    check(False)
    check(True)
    check_news("/gov/cn/news/bm", "/lianbo/bumen/")
    check_news("/gov/cn/news/yw", "/yaowen/liebiao/")
    check_library()
    check_cac()
    check_cac(outside=True)
    check_cac(ambiguous=True)
    check_qbitai()
    check_qbitai(outside=True)
