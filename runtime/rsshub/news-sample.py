"""Run three offline RSSHub fixtures or sample one fixed publisher route."""
import argparse
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from feed_fixture import pipe, probe, render_fixture

API = "https://api-one-wscn.awtmt.com/apiv1/content/"
TARGETS = {
    "/baidu/top": "https://top.baidu.com/board?tab=realtime",
    "/wallstreetcn/live": API + "lives?channel=global-channel&limit=3",
    "/wallstreetcn/news": API + "information-flow?channel=global&accept=article&limit=3",
}
INDEXES = {target.split("?")[0]: target for target in TARGETS.values()}


class Reader(probe.SafeHTTP):
    def page_target(self, parsed):
        url = parsed.geturl()
        if url in INDEXES:
            return parsed.path + "?" + urlsplit(INDEXES[url]).query
        if re.fullmatch(re.escape(API) + r"(articles|lives)/[1-9][0-9]{0,15}", url):
            return parsed.path + ("?extract=0" if "/articles/" in parsed.path else "")
        raise ValueError("publisher_not_admitted")


def reject_constant(_):
    raise ValueError("invalid_feed")


def decode(body):
    try:
        data = json.loads(body, object_pairs_hook=probe.unique_fields, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        raise ValueError("invalid_feed") from None
    if not isinstance(data, dict) or data.get("code") != 20000 or not isinstance(data.get("data"), dict):
        raise ValueError("invalid_feed")
    return data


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


def sample(route, read):
    target = TARGETS[route]
    body = read(target)
    pages, stamps = {}, {}
    if route != "/baidu/top":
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
    return dict(items=len(links), dated=feed["pubdate_items"], matched_epochs=len(stamps))


def smoke():
    items = [dict(id=i, uri=f"https://wallstreetcn.com/articles/{i}", display_time=1798646400-i,
                  title=f"Story {i}", score=1, content="Story", source_name="Publisher") for i in range(1, 4)]
    board = [dict(word=f"Topic {i}", rawUrl=f"https://www.baidu.com/s?wd={i}") for i in range(3)]
    data = json.dumps(dict(data=dict(curBoardName="Board", cards=[dict(content=board)])))
    inputs = {TARGETS["/baidu/top"]: '<div id="sanRoot"><!--s-data:' + data + '--></div>'}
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", choices=TARGETS)
    args = parser.parse_args()
    if not args.live:
        smoke()
        sys.exit(0)
    events = [{"binding": {}, "type": "start"}]
    reader = Reader(SimpleNamespace(events=events, append=events.append), pipe.ORIGIN,
                    policy=dict(probe.POLICY, max_requests=4, max_redirects=0))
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
        return result["body"].decode("utf-8-sig")

    try:
        report.update(sample(args.live, fetch), status="complete")
    except ValueError as exc:
        report.update(status="stopped", reason=probe.safe_cause(exc), last_http_phase=reader.last_phase)
    report["requests"] = sum(event["type"] == "request" for event in events)
    report["responses"] = [event.get("status") for event in events if event["type"] == "response"]
    print(json.dumps(report, sort_keys=True))
    sys.exit(int(report["status"] != "complete"))
