"""Render a bounded CCTV sample with the pinned RSSHub handler. Offline by default."""
import argparse
from datetime import datetime
import importlib
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
index = importlib.import_module("cctv-index")
from feed_fixture import render_fixture

probe = index.probe
API = "https://api.cntv.cn"
PATH = "/Article/getXinwenNextArticleInfo"


class Reader(probe.SafeHTTP):
    def page_target(self, parsed):
        if parsed.geturl() in index.INDEXES.values():
            return parsed.path
        # Keep the request identity query-free in SafeHTTP. Only this fixed
        # API can receive an ID extracted from an admitted article path.
        if parsed.scheme == "https" and parsed.netloc == "api.cntv.cn" and not parsed.query and not parsed.fragment:
            match = re.fullmatch(PATH + r"/(ARTI[A-Za-z0-9]{1,80})", parsed.path)
            if match:
                return PATH + "?serviceId=sjnews&id=" + match[1] + "&t=json"
        raise ValueError("publisher_not_admitted")


def select(category, body):
    source = index.list_rows(category, body)
    stats, links = index.inspect_rows(source)
    rows = []
    ids = set()
    for row in source:
        if row["url"] not in links:
            continue
        article_id = Path(urlsplit(row["url"]).path).stem
        stamp = row.get("focus_date")
        if article_id in ids or not isinstance(stamp, str):
            raise ValueError("invalid_feed")
        try:
            if datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").isoformat(" ") != stamp:
                raise ValueError()
        except ValueError:
            raise ValueError("invalid_feed") from None
        ids.add(article_id)
        rows.append({field: row[field] for field in ("url", "title", "focus_date")})
    if not rows:
        raise ValueError("empty_feed")
    return stats, rows


def render(category, rows, pages):
    # The handler maps the entire list before applying the output limit.
    if not 1 <= len(rows) <= 3 or len(pages) != len(rows):
        raise ValueError("invalid_feed")
    data = category + "(" + json.dumps({"data": {"list": rows}}) + ")"
    feed = render_fixture(dict(route="/cctv/" + category, index=index.INDEXES[category], list=data, pages=pages))
    if (feed["format"] != "rss" or feed["pubdate_items"] != len(rows)
            or [item["page_url"] for item in feed["items"]] != [row["url"] for row in rows]):
        raise ValueError("invalid_feed")
    return feed


def observe(category, client, receipt):
    def read(url):
        result = client.fetch(url, "page", probe.digest(url.encode()), publisher={"host": urlsplit(url).hostname})
        if result["final_url"] != url:
            raise ValueError("publisher_not_admitted")
        receipt["reads"].append(dict(sha256=result["sha256"], retrieved_at=result["retrieved_at"]))
        return result["body"]

    stats, rows = select(category, read(index.INDEXES[category]))
    receipt.update(stats)
    pages = {}
    for row in rows:
        key = API + PATH + "/" + Path(urlsplit(row["url"]).path).stem
        target = API + client.page_target(urlsplit(key))
        body = read(key)
        try:
            data = json.loads(body.decode("utf-8-sig"), object_pairs_hook=probe.unique_fields,
                              parse_constant=index.reject_constant)
        except (RecursionError, ValueError):
            raise ValueError("invalid_feed") from None
        if (not isinstance(data, dict) or not isinstance(data.get("article_content"), str)
                or not data["article_content"].strip()):
            raise ValueError("invalid_feed")
        pages[target] = {"article_content": data["article_content"]}
    feed = render(category, rows, pages)
    receipt.update(item_count=feed["item_count"], pubdate_items=feed["pubdate_items"])


def smoke():
    for category in index.INDEXES:
        source = [dict(url=f"https://news.cctv.com/2026/12/31/ARTI{i}.shtml", title=f"Article {i}",
                       focus_date="2026-12-31 08:00:00") for i in range(80)]
        _, rows = select(category, (category + "(" + json.dumps({"data": {"list": source}}) + ");").encode())
        pages = {API + PATH + f"?serviceId=sjnews&id=ARTI{i}&t=json": {"article_content": "<p>Text</p>"}
                 for i in range(3)}
        render(category, rows, pages)
        print(category, "80 list entries, 3 content lookups, 3 dated RSS items")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", choices=index.INDEXES)
    args = parser.parse_args()
    if not args.live:
        smoke()
        sys.exit(0)
    events = [{"binding": {}, "type": "start"}]
    reader = Reader(SimpleNamespace(events=events, append=events.append), index.pipe.ORIGIN,
                    policy=dict(probe.POLICY, max_requests=4, max_redirects=0))
    report = dict(route="/cctv/" + args.live, scope="bounded_rss_sample", image=index.pipe.IMAGE,
                  reads=[], started_at=probe.iso_now())
    try:
        observe(args.live, reader, report)
        report["status"] = "complete"
    except ValueError as exc:
        report.update(status="stopped", reason=probe.safe_cause(exc), last_http_phase=reader.last_phase)
    report["requests"] = sum(event["type"] == "request" for event in events)
    report["responses"] = [event.get("status") for event in events if event["type"] == "response"]
    print(json.dumps(report, sort_keys=True))
    sys.exit(int(report["status"] != "complete"))
