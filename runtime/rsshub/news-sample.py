"""Run offline RSSHub fixtures or sample one fixed publisher route."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from feed_fixture import inspect_articles, pipe, probe, render_fixture

API = "https://api-one-wscn.awtmt.com/apiv1/content/"
DAILY = "https://daily.zhihu.com/api/4/story/"
PAPER = "https://m.thepaper.cn/newsDetail_forward_"
TARGETS = {
    "/ifeng/news": "https://news.ifeng.com/",
    "/ithome/it": "https://it.ithome.com/",
    "/ithome/ranking/24h": "https://www.ithome.com/block/rank.html",
    "/bjnews/cat/depth": "https://www.bjnews.com.cn/depth",
    "/36kr/newsflashes": "https://www.36kr.com/newsflashes",
    "/caixin/k": "https://k.caixin.com/app/v1/list?productIdList=8,28&uid&unit=1&name&code&deviceType&device&userTag&p=1&c=20",
    "/thepaper/sidebar": "https://cache.thepaper.cn/contentapi/wwwIndex/rightSidebar",
    "/thepaper/featured": "https://m.thepaper.cn/",
    "/zhihu/daily": "https://daily.zhihu.com/api/4/stories/latest",
    "/bilibili/popular/all": "https://api.bilibili.com/x/web-interface/popular",
    "/gelonghui/live": "https://www.gelonghui.com/api/live-channels/all/lives/v4",
    "/baidu/top": "https://top.baidu.com/board?tab=realtime",
    "/wallstreetcn/live": API + "lives?channel=global-channel&limit=3",
    "/wallstreetcn/news": API + "information-flow?channel=global&accept=article&limit=3",
}
INDEXES = {target.split("?")[0]: target for target in TARGETS.values()}


class Reader(probe.SafeHTTP):
    def accept_header(self, parsed):
        if parsed.hostname in {"k.caixin.com", "api-one-wscn.awtmt.com", "www.gelonghui.com", "api.bilibili.com",
                               "daily.zhihu.com", "cache.thepaper.cn"}:
            return "application/json"
        return super().accept_header(parsed)

    def page_target(self, parsed):
        url = parsed.geturl()
        if url in INDEXES:
            query = urlsplit(INDEXES[url]).query
            return parsed.path + ("?" + query if query else "")
        if re.fullmatch(IFENG_LINK, url) or any(re.fullmatch(pattern, url) for pattern in ARTICLE_ROUTES.values()):
            return parsed.path
        if any(re.fullmatch(re.escape(prefix) + r"[1-9][0-9]{0,14}", url) for prefix in (DAILY, PAPER)):
            return parsed.path
        if re.fullmatch(re.escape(API) + r"(articles|lives)/[1-9][0-9]{0,15}", url):
            return parsed.path + ("?extract=0" if "/articles/" in parsed.path else "")
        raise ValueError("publisher_not_admitted")


def reject_constant(_):
    raise ValueError("invalid_feed")


def parse_object(body):
    try:
        data = json.loads(body, object_pairs_hook=probe.unique_fields, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        raise ValueError("invalid_feed") from None
    if not isinstance(data, dict):
        raise ValueError("invalid_feed")
    return data


def decode(body):
    data = parse_object(body)
    if data.get("code") != 20000 or not isinstance(data.get("data"), dict):
        raise ValueError("invalid_feed")
    return data


class NextData(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        if tag == "script" and ("id", "__NEXT_DATA__") in attrs:
            self.active = True
            self.blocks.append("")

    def handle_data(self, data):
        if self.active:
            self.blocks[-1] += data

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False


def paper_props(html):
    parser = NextData()
    parser.feed(html)
    parser.close()
    if parser.active or len(parser.blocks) != 1:
        raise ValueError("invalid_feed")
    props = parse_object(parser.blocks[0]).get("props")
    if not isinstance(props, dict) or not isinstance(props.get("pageProps"), dict):
        raise ValueError("invalid_feed")
    return props["pageProps"]


def paper_html(props):
    data = json.dumps(dict(props=dict(pageProps=props)), ensure_ascii=False).replace("<", r"\u003c")
    return '<script id="__NEXT_DATA__" type="application/json">' + data + '</script>'


def paper(route, body, read):
    featured = route == "/thepaper/featured"
    try:
        if featured:
            props = paper_props(body)
            rows = props["data"]["list"]
            extra = props["topData"]["recommendImg"]
            if not isinstance(rows, list) or not isinstance(extra, list):
                raise ValueError("invalid_feed")
            rows = rows + extra
        else:
            rows = parse_object(body)["data"]["hotNews"]
    except (KeyError, TypeError) as exc:
        raise ValueError("invalid_feed") from exc
    if not isinstance(rows, list):
        raise ValueError("invalid_feed")
    selected, stamps, pages = [], {}, {}
    for row in rows:
        if not isinstance(row, dict) or row.get("link") or row.get("cornerLabelDesc") == "短剧":
            continue
        key, epoch = str(row.get("contId")), row.get("pubTimeLong")
        if not re.fullmatch(r"[1-9][0-9]{0,14}", key) or PAPER + key in stamps:
            continue
        if type(epoch) is not int or not 10**12 <= epoch < 10**13:
            raise ValueError("invalid_feed")
        stamps[PAPER + key] = epoch // 1000
        selected.append(row)
        if len(selected) == 3:
            break
    if not selected:
        raise ValueError("invalid_feed")
    for url in stamps:
        html = read(url)
        data = paper_props(html).get("detailData")
        detail = data.get("contentDetail") if isinstance(data, dict) else None
        if not isinstance(detail, dict):
            raise DetailError(["contentDetail"])
        if str(detail.get("contId")) != url[len(PAPER):]:
            raise DetailError(["contId"])
        if not any(isinstance(detail.get(k), str) and detail[k].strip() for k in ("name", "shareName")):
            raise DetailError(["name", "shareName"])
        pages[url] = html
    index = (paper_html(dict(data=dict(list=selected), topData=dict(recommendImg=[])))
             if featured else dict(data=dict(hotNews=selected)))
    return index, pages, stamps, len(rows)


class DetailError(ValueError):
    def __init__(self, fields):
        super().__init__("invalid_feed")
        self.fields = fields


def daily(body, read):
    rows = parse_object(body).get("stories")
    if not isinstance(rows, list) or not rows:
        raise ValueError("invalid_feed")
    ids = [row.get("id") if isinstance(row, dict) else None for row in rows[:3]]
    if any(type(key) is not int or not 0 < key < 10**15 for key in ids) or len(ids) != len(set(ids)):
        raise ValueError("invalid_feed")
    pages, stamps = {}, {}
    for key in ids:
        target = DAILY + str(key)
        story = parse_object(read(target))
        link = f"https://daily.zhihu.com/story/{key}"
        stamp = story.get("publish_time")
        checks = {"id": type(story.get("id")) is int and story["id"] == key,
                  "url": story.get("url") == link,
                  "publish_time": type(stamp) is int and 0 < stamp < 10**10}
        for field in ("title", "body"):
            checks[field] = isinstance(story.get(field), str) and bool(story[field].strip())
        if not all(checks.values()):
            raise DetailError([name for name, valid in checks.items() if not valid])
        pages[target] = story
        stamps[link] = stamp
    return dict(stories=rows[:3]), pages, stamps, len(rows)


def popular(body):
    payload = parse_object(body)
    data = payload.get("data")
    rows = data.get("list") if isinstance(data, dict) else None
    if type(payload.get("code")) is not int or payload["code"] != 0 or not isinstance(rows, list) or not rows:
        raise ValueError("invalid_feed")
    stamps = {}
    for row in rows[:3]:
        if not isinstance(row, dict):
            raise ValueError("invalid_feed")
        bvid, stamp = row.get("bvid"), row.get("pubdate")
        owner, title = row.get("owner"), row.get("title")
        if (not isinstance(bvid, str) or not re.fullmatch(r"BV[A-Za-z0-9]{10}", bvid)
                or type(stamp) is not int or not 0x5EC55400 < stamp < 10**10
                or not isinstance(owner, dict) or not isinstance(owner.get("name"), str)
                or not isinstance(title, str) or not title.strip()):
            raise ValueError("invalid_feed")
        link = "https://www.bilibili.com/video/" + bvid
        if link in stamps:
            raise ValueError("invalid_feed")
        stamps[link] = stamp
    return dict(code=0, data=dict(list=rows[:3])), stamps, len(rows)


ARTICLE_ROUTES = {
    "/ithome/it": r"https://www\.ithome\.com/[0-9]{1,4}/[0-9]{1,5}/[0-9]{1,5}\.htm",
    "/ithome/ranking/24h": r"https://www\.ithome\.com/[0-9]{1,4}/[0-9]{1,5}/[0-9]{1,5}\.htm",
    "/bjnews/cat/depth": r"https://www\.bjnews\.com\.cn/detail/[0-9]{10,20}\.html",
}


def article_epoch(value):
    if not value:
        raise DetailError(["missing_publication_time"])
    if not re.fullmatch(r"[0-9]{4}([/-])[0-9]{1,2}\1[0-9]{1,2} [0-9]{1,2}:[0-9]{2}(:[0-9]{2})?", value):
        raise DetailError(["unsupported_publication_time_format"])
    try:
        fmt = "%Y-%m-%d %H:%M" + (":%S" if value.count(":") == 2 else "")
        date = datetime.strptime(value.replace("/", "-"), fmt)
    except ValueError:
        raise DetailError(["invalid_publication_time"]) from None
    return int(date.replace(tzinfo=timezone(timedelta(hours=8))).timestamp())


def articles(route, body, read):
    data = inspect_articles(dict(route=route, list=body))
    links = data["links"]
    if (len(links) != 3 or any(not isinstance(link, str) or not re.fullmatch(ARTICLE_ROUTES[route], link)
                               for link in links) or len(set(links)) != 3):
        raise ValueError("invalid_feed")
    pages, stamps = {}, {}
    for link in links:
        pages[link] = read(link)
        value, = inspect_articles(dict(route=route, pages=[pages[link]]))
        stamps[link] = article_epoch(value)
    return data["list"], pages, stamps, data["count"]


def flashes(body):
    """Replay only a single plain newsflash list. Never evaluate page scripts."""
    matches = re.findall(r"window\.initialState=(\{[^\r\n]*\})", body)
    if len(matches) != 1 or body.count("window.initialState=") != 1:
        raise ValueError("invalid_feed")
    state = parse_object(matches[0])
    if state.get("isEncrypt", False) is not False:
        raise ValueError("invalid_feed")
    pending, lists = [state], []
    while pending:
        obj = pending.pop()
        if isinstance(obj, dict):
            if isinstance(obj.get("itemList"), list):
                lists.append(obj["itemList"])
            pending.extend(obj.values())
        elif isinstance(obj, list):
            pending.extend(obj)
    if len(lists) != 1 or not lists[0]:
        raise ValueError("invalid_feed")
    rows = lists[0]
    stamps = {}
    for row in rows[:3]:
        if not isinstance(row, dict) or row.get("itemType") == 0:
            raise ValueError("invalid_feed")
        item = row.get("templateMaterial", row)
        if not isinstance(item, dict):
            raise ValueError("invalid_feed")
        key, stamp, title = (item.get(k) for k in ("itemId", "publishTime", "widgetTitle"))
        if (not re.fullmatch(r"[1-9][0-9]{0,18}", str(key))
                or (type(key) is int and key > 2**53 - 1)
                or type(stamp) is not int or not 10**12 <= stamp < 10**13
                or not isinstance(title, str) or not title.strip()):
            raise ValueError("invalid_feed")
        link = TARGETS["/36kr/newsflashes"] + "/" + str(key)
        if link in stamps:
            raise ValueError("invalid_feed")
        stamps[link] = stamp // 1000
    return body, stamps, len(rows)


def flash_html(rows):
    return '<html><title>36Kr</title><script>window.initialState=' + json.dumps(
        dict(itemList=rows)).replace("<", "\\u003c") + ';</script></html>'


IFENG_LINK = r"https://news\.ifeng\.com/c/[A-Za-z0-9]{6,24}"


def ifeng(body, read):
    # Mirror the pinned handler's first three rows without evaluating page scripts.
    blocks = re.findall(r'"newsstream":(\[.*?\]),"cooperation"', body)
    if len(blocks) != 1:
        raise ValueError("invalid_feed")
    rows = parse_object('{"rows":' + blocks[0] + '}')["rows"]
    if not isinstance(rows, list) or len(rows) < 3:
        raise ValueError("invalid_feed")
    stamps = {}
    for row in rows[:3]:
        if not isinstance(row, dict):
            raise ValueError("invalid_feed")
        link, stamp = row.get("url"), row.get("newsTime")
        if (not isinstance(link, str) or not re.fullmatch(IFENG_LINK, link) or link in stamps
                or not isinstance(stamp, str) or not isinstance(row.get("title"), str) or not row["title"].strip()
                or not isinstance(row.get("thumbnails"), dict) or not isinstance(row["thumbnails"].get("image"), list)):
            raise ValueError("invalid_feed")
        stamps[link] = article_epoch(stamp)
    pages = {}
    for link in stamps:
        page = read(link)
        if not re.search(r'"editorName":"(.*?)",', page) or not re.search(r'"contentList":(\[.+?\]),', page):
            raise ValueError("invalid_feed")
        pages[link] = page
    return pages, stamps, len(rows)


def caixin_wire(body):
    data = parse_object(body).get("data")
    rows = data.get("list") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError("invalid_feed")
    stamps = {}
    for row in rows[:3]:
        if not isinstance(row, dict):
            raise ValueError("invalid_feed")
        code, epoch = row.get("oneline_news_code"), row.get("ts")
        if (not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", str(code)) or type(code) not in (int, str)
                or not re.fullmatch(r"[1-9][0-9]{12}", str(epoch)) or type(epoch) not in (int, str)
                or not isinstance(row.get("title"), str) or not row["title"].strip()
                or not (row.get("audio_url") or isinstance(row.get("audios"), (dict, list)))):
            raise ValueError("invalid_feed")
        # Match the pinned handler's HTTP identifier only. Never fetch this link.
        link = f"http://k.caixin.com/web/detail_{code}"
        if link in stamps:
            raise ValueError("invalid_feed")
        stamps[link] = int(epoch) // 1000
    return {"data": {"list": rows[:3]}}, stamps, len(rows)


def gelonghui(body):
    rows = parse_object(body).get("result")
    if not isinstance(rows, list) or not rows:
        raise ValueError("invalid_feed")
    stamps = {}
    for row in rows[:3]:
        if not isinstance(row, dict):
            raise ValueError("invalid_feed")
        link, epoch = row.get("route"), row.get("createTimestamp")
        if (not isinstance(link, str) or not re.fullmatch(r"https://www\.gelonghui\.com/live/[0-9]+", link)
                or link in stamps or type(epoch) is not int or not 0 < epoch < 10**10
                or not any(isinstance(s, str) and s.strip() for s in (row.get("title"), row.get("content")))):
            raise ValueError("invalid_feed")
        stamps[link] = epoch
    return {"result": rows[:3]}, stamps


def plan(route, data):
    items = data["data"].get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= 3:
        raise ValueError("invalid_feed")
    pages, stamps = [], {}
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("invalid_feed")
        if route == "/wallstreetcn/news":
            kind = item.get("resource_type")
            if kind == "ad":
                continue
            row = item.get("resource")
            if kind not in ("article", "live") or not isinstance(row, dict):
                raise ValueError("invalid_feed")
            key = row.get("id")
            if type(key) is not int or not 0 < key < 10**16:
                raise ValueError("invalid_feed")
            pages.append(API + kind + "s/" + str(key) + ("?extract=0" if kind == "article" else ""))
        else:
            row = item
            if type(row.get("score")) is not int:
                raise ValueError("invalid_feed")
            if row["score"] < 1:
                continue
        link, stamp = row.get("uri"), row.get("display_time")
        if (not isinstance(link, str) or not link.startswith("https://wallstreetcn.com/") or link in stamps
                or type(stamp) is not int or not 0 < stamp < 10**10):
            raise ValueError("invalid_feed")
        stamps[link] = stamp
    if not stamps or len(pages) != len(set(pages)):
        raise ValueError("invalid_feed")
    return pages, stamps


HTML_ROUTES = {*ARTICLE_ROUTES, "/ifeng/news", "/thepaper/sidebar", "/thepaper/featured"}


def page_date(url, html, retrieved_at):
    # Keep feed claims out of the extractor so they cannot corroborate themselves.
    result = probe.evidence_bridge(dict(operation="evaluate", now=retrieved_at, window="rolling_24h",
                                        html=html, page_url=url, validated_url=url, retrieved_at=retrieved_at))
    evidence = result["evidence"]
    if evidence.get("reason") in ("conflicting_evidence", "mismatched_evidence_url"):
        return "rejected"
    if evidence["precision"] in ("day", "month", "unknown-timezone"):
        return evidence["precision"]
    if (evidence["status"] not in ("verified", "out_of_window")
            or evidence["precision"] != "instant" or not evidence["published_at"]):
        return "unconfirmed"
    instant = datetime.fromisoformat(evidence["published_at"].replace("Z", "+00:00"))
    if instant.tzinfo is None:
        raise ValueError("evidence_unavailable")
    return instant.timestamp()


def sample(route, read, page_times=None):
    if page_times is not None and route not in HTML_ROUTES:
        raise ValueError("invalid_feed")
    target = TARGETS[route]
    body = read(target)
    pages, stamps = {}, {}
    details = {}
    if route == "/ifeng/news":
        pages, stamps, details["list_items"] = ifeng(body, read)
    elif route in ARTICLE_ROUTES:
        body, pages, stamps, details["list_items"] = articles(route, body, read)
    elif route in ("/thepaper/sidebar", "/thepaper/featured"):
        body, pages, stamps, details["list_items"] = paper(route, body, read)
    elif route == "/zhihu/daily":
        body, pages, stamps, details["list_items"] = daily(body, read)
    elif route == "/bilibili/popular/all":
        body, stamps, details["list_items"] = popular(body)
    elif route == "/36kr/newsflashes":
        body, stamps, details["list_items"] = flashes(body)
    elif route == "/caixin/k":
        body, stamps, details["list_items"] = caixin_wire(body)
        details["http_identifiers"] = len(stamps)
    elif route == "/gelonghui/live":
        body, stamps = gelonghui(body)
    elif route != "/baidu/top":
        body = decode(body)
        targets, stamps = plan(route, body)
        for url in targets:
            result = decode(read(url))
            detail = result["data"]
            expected = int(urlsplit(url).path.rsplit("/", 1)[1])
            if "id" in detail and (type(detail["id"]) is not int or detail["id"] != expected):
                raise ValueError("invalid_feed")
            if not any(isinstance(value, str) and value.strip()
                       for value in (detail.get("title"), detail.get("content_text"))):
                raise ValueError("invalid_feed")
            pages[url] = result
    feed = render_fixture(dict(route=route, index=target, list=body, pages=pages))
    links = [item["page_url"] for item in feed["items"]]
    if feed["format"] != "rss" or not 1 <= len(links) <= 3 or len(links) != len(set(links)):
        raise ValueError("invalid_feed")
    if stamps:
        if links != list(stamps):
            raise ValueError("invalid_feed")
        for item in feed["items"]:
            dates = item["feed_dates"]
            if len(dates) != 1:
                raise ValueError("invalid_feed")
            date = parsedate_to_datetime(dates[0]["raw"])
            if date.tzinfo is None or date.timestamp() != stamps[item["page_url"]]:
                raise ValueError("invalid_feed")
    elif not all(link.startswith(("https://www.baidu.com/", "https://m.baidu.com/")) for link in links):
        raise ValueError("invalid_feed")
    if page_times is not None:
        if set(page_times) != set(links):
            raise ValueError("evidence_unavailable")
        exact = sum(page_times[url] == stamps[url] for url in links)
        reasons = Counter(value for value in page_times.values() if isinstance(value, str))
        missing = sum(reasons.values())
        details["page_date_comparison"] = dict(
            reference="article" if route in ARTICLE_ROUTES else "list",
            matched=exact, different=len(links) - exact - missing, no_page_instant=missing,
            missing_reasons=dict(reasons))
    return dict(items=len(links), dated=feed["pubdate_items"], matched_epochs=len(stamps), **details)


def smoke():
    items = [dict(id=i, uri=f"https://wallstreetcn.com/articles/{i}", display_time=1798646400-i,
                  title=f"Story {i}", score=1, content="Story", source_name="Publisher") for i in range(1, 4)]
    board = [dict(word=f"Topic {i}", rawUrl=f"https://www.baidu.com/s?wd={i}") for i in range(3)]
    data = json.dumps(dict(data=dict(curBoardName="Board", cards=[dict(content=board)])))
    inputs = {TARGETS["/baidu/top"]: '<div id="sanRoot"><!--s-data:' + data + '--></div>'}
    anchors = [f'<a href="https://www.ithome.com/0/123/{i}.htm">Story {i}</a>' for i in range(100, 105)]
    inputs[TARGETS["/ithome/it"]] = '<div id="list"><div class="fl"><ul>' + "".join(
        f'<li><div><h2>{a}</h2></div></li>' for a in anchors) + '</ul></div></div>'
    inputs[TARGETS["/ithome/ranking/24h"]] = '<ul id="d-1">' + "".join(f'<li>{a}</li>' for a in anchors) + '</ul>'
    inputs[TARGETS["/bjnews/cat/depth"]] = '<div id="waterfall-container">' + "".join(
        f'<div class="pin_demo"><a href="https://www.bjnews.com.cn/detail/1798646400{i}.html">Story {i}</a></div>'
        for i in range(100, 105)) + '</div>'
    for i in range(100, 103):
        inputs[f"https://www.ithome.com/0/123/{i}.htm"] = (
            '<div id="paragraph">Article</div><span id="pubtime_baidu">2026/12/30 9:30:00</span>')
        inputs[f"https://www.bjnews.com.cn/detail/1798646400{i}.html"] = (
            '<div id="contentStr">Article</div><div class="left-info"><span class="timer">2026-12-30 09:30:00</span></div>')
    headlines = [dict(url=f"https://news.ifeng.com/c/Story00{i}", title=f"News {i}",
                      newsTime=f"2027-01-01 08:00:0{i}", thumbnails=dict(image=[])) for i in range(5)]
    inputs[TARGETS["/ifeng/news"]] = '<title>News</title>"newsstream":' + json.dumps(headlines) + ',"cooperation":{}'
    for headline in headlines[:3]:
        inputs[headline["url"]] = '"editorName":"Editor","contentList":[{"data":"Story"}],"more":0'
    inputs[TARGETS["/36kr/newsflashes"]] = flash_html([
        dict(templateMaterial=dict(itemId=str(i), publishTime=1798646400123-i*1000,
                                   widgetTitle=f"Flash {i}", widgetContent="News")) for i in range(1, 6)])
    inputs[TARGETS["/caixin/k"]] = json.dumps(dict(data=dict(list=[
        dict(oneline_news_code=str(i), title=f"Wire {i}", text="News", ts=1798646400123-i*1000, audios={})
        for i in range(1, 6)])))
    inputs[TARGETS["/zhihu/daily"]] = json.dumps(dict(stories=[dict(id=i) for i in range(1, 6)]))
    stories = [dict(contId=str(i), pubTimeLong=1798646400123-i*1000) for i in range(1, 6)]
    inputs[TARGETS["/thepaper/sidebar"]] = json.dumps(dict(data=dict(hotNews=stories)))
    inputs[TARGETS["/thepaper/featured"]] = paper_html(dict(data=dict(list=stories), topData=dict(recommendImg=[])))
    for story in stories[:3]:
        detail = dict(story, name="Headline " + story["contId"], content="Article")
        inputs[PAPER + story["contId"]] = paper_html(dict(detailData=dict(contentDetail=detail)))
    for i in range(1, 4):
        inputs[DAILY + str(i)] = json.dumps(dict(id=i, url=f"https://daily.zhihu.com/story/{i}",
            publish_time=1798646400-i, title=f"Story {i}", body='<div class="content-inner">Article</div>'))
    videos = [dict(title=f"Video {i}", owner=dict(name="Owner"), aid=i, bvid=f"BV{i:010}",
                   pubdate=1798646400-i, pic="https://example.org/pic", desc="Sample") for i in range(1, 6)]
    inputs[TARGETS["/bilibili/popular/all"]] = json.dumps(dict(code=0, data=dict(list=videos)))
    inputs[TARGETS["/gelonghui/live"]] = json.dumps(dict(result=[
        dict(route=f"https://www.gelonghui.com/live/{i}", createTimestamp=1798646400-i,
             content=f"Update {i}") for i in range(1, 6)]))
    inputs[TARGETS["/wallstreetcn/live"]] = json.dumps(dict(code=20000, data=dict(items=items)))
    news = [dict(resource_type="article", resource=item) for item in items]
    inputs[TARGETS["/wallstreetcn/news"]] = json.dumps(dict(code=20000, data=dict(items=news)))
    for item in items:
        inputs[API + f"articles/{item['id']}?extract=0"] = json.dumps(dict(code=20000, data=item))
    for route in TARGETS:
        result = sample(route, inputs.__getitem__)
        if result["items"] != 3:
            raise ValueError("invalid_feed")
        print(route, result)


def stop_details(events):
    """Keep the failed response digest separate from successfully read pages."""
    if not events or events[-1].get("type") != "stop":
        return {}
    stop = events[-1]
    details = {"stopped_host": stop["host"]}
    if len(events) >= 2 and events[-2].get("type") == "response" and events[-2].get("cause") == stop["cause"]:
        details["stopped_response_sha256"] = events[-2]["sha256"]
    return details


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", choices=TARGETS)
    parser.add_argument("--compare-page-dates", action="store_true",
                        help="Compare HTML publication instants with RSSHub inputs in memory")
    args = parser.parse_args()
    if args.compare_page_dates and args.live not in HTML_ROUTES:
        parser.error("page dates require a live HTML article route")
    page_times = {} if args.compare_page_dates else None
    if not args.live:
        smoke()
        sys.exit(0)
    events = [{"binding": {}, "type": "start"}]
    with_details = (*ARTICLE_ROUTES, "/ifeng/news", "/wallstreetcn/news", "/zhihu/daily", "/thepaper/sidebar", "/thepaper/featured")
    reader = Reader(SimpleNamespace(events=events, append=events.append), pipe.ORIGIN,
                    policy=dict(probe.POLICY, max_requests=4 if args.live in with_details else 1,
                                max_redirects=0))
    report = dict(route=args.live, image=pipe.IMAGE, started_at=probe.iso_now(), reads=[])

    def fetch(target):
        key = target.split("?")[0]
        parsed = urlsplit(key)
        if "https://" + parsed.netloc + reader.page_target(parsed) != target:
            raise ValueError("publisher_not_admitted")
        result = reader.fetch(key, "page", probe.digest(key.encode()), publisher={"host": parsed.hostname})
        if result["final_url"] != key:
            raise ValueError("publisher_not_admitted")
        report["reads"].append(dict(sha256=result["sha256"], retrieved_at=result["retrieved_at"]))
        html = result["body"].decode("utf-8-sig")
        if page_times is not None and target != TARGETS[args.live]:
            page_times[key] = page_date(key, html, result["retrieved_at"])
        return html

    try:
        report.update(sample(args.live, fetch, page_times), status="complete")
    except ValueError as exc:
        report.update(status="stopped", reason=probe.safe_cause(exc), last_http_phase=reader.last_phase,
                      **stop_details(events))
        if isinstance(exc, DetailError):
            report["invalid_detail_fields"] = exc.fields
    report["requests"] = sum(event["type"] == "request" for event in events)
    report["responses"] = [event.get("status") for event in events if event["type"] == "response"]
    print(json.dumps(report, sort_keys=True))
    sys.exit(int(report["status"] != "complete"))
