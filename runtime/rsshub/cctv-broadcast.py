"""Use the isolated RSSHub calendar parser to plan three CCTV broadcast reads."""
import argparse
from datetime import datetime, timedelta
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from feed_fixture import pipe, probe, render_fixture

ROUTE = "/cctv/tv/lm/xwlb"
INDEX = "https://tv.cctv.com/lm/xwlb/"
DAY = re.compile(re.escape(INDEX) + r"day/([0-9]{8})\.shtml")


class Headline(HTMLParser):
    found = False
    in_item = False

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            self.in_item = True
        if self.in_item and tag == "a":
            fields = dict(attrs)
            if all((fields.get(key) or "").strip() for key in ("title", "href")):
                self.found = True

    def handle_endtag(self, tag):
        if tag == "li":
            self.in_item = False


def validate(feed):
    links = [item["page_url"] for item in feed["items"]]
    if feed["format"] != "rss" or feed["pubdate_items"] != 3 or len(links) != 3:
        raise ValueError("invalid_feed")
    dates = []
    for link in links:
        match = DAY.fullmatch(link)
        if not match:
            raise ValueError("publisher_not_admitted")
        try:
            day = datetime.strptime(match[1], "%Y%m%d").date()
        except ValueError:
            raise ValueError("invalid_feed") from None
        if dates and dates[-1] - day != timedelta(days=1):
            raise ValueError("invalid_feed")
        dates.append(day)
    return links


def sample(read):
    calendar = read(INDEX)
    request = dict(route=ROUTE, index=INDEX, list=calendar)
    # The preview has no article content. Use only its validated target list.
    links = validate(render_fixture(dict(request, pages={}, preview=True)))
    pages = {}
    for link in links:
        html = read(link)
        parser = Headline()
        parser.feed(html)
        parser.close()
        if not parser.found:
            raise ValueError("invalid_feed")
        pages[link] = html
    rendered = validate(render_fixture(dict(request, pages=pages)))
    if rendered != links:
        raise ValueError("invalid_feed")
    return links


def smoke():
    for populated in (True, False):
        def read(url):
            if url == INDEX:
                return '<div class="rilititle"><p>2026-12-31</p></div>' + (
                    '<ul id="content"><li>Today</li></ul>' if populated else '')
            return '<ul><li><a href="https://tv.cctv.com/" title="Headline">Headline</a><span>12</span></li></ul>'
        links = sample(read)
        expected = "20261231" if populated else "20261230"
        if links[0] != INDEX + "day/" + expected + ".shtml":
            raise ValueError("invalid_feed")
    print("Populated and empty calendar fixtures each produced three consecutive broadcasts.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    if not parser.parse_args().live:
        smoke()
        sys.exit(0)
    events = [{"binding": {}, "type": "start"}]
    client = probe.SafeHTTP(SimpleNamespace(events=events, append=events.append), pipe.ORIGIN,
                            policy=dict(probe.POLICY, max_requests=4, max_redirects=0))
    report = dict(route=ROUTE, started_at=probe.iso_now(), image=pipe.IMAGE, reads=[])

    def fetch(url):
        if url != INDEX and not DAY.fullmatch(url):
            raise ValueError("publisher_not_admitted")
        result = client.fetch(url, "page", probe.digest(url.encode()), publisher={"host": "tv.cctv.com"})
        if result["final_url"] != url or (result["content_type"] or "").split(";")[0].lower() != "text/html":
            raise ValueError("publisher_not_admitted")
        report["reads"].append(dict(sha256=result["sha256"], retrieved_at=result["retrieved_at"]))
        return result["body"].decode("utf-8-sig")

    try:
        links = sample(fetch)
        report.update(status="complete", broadcasts=[DAY.fullmatch(url)[1] for url in links],
                      date_source="broadcast_schedule")
    except ValueError as exc:
        report.update(status="stopped", reason=probe.safe_cause(exc), last_http_phase=client.last_phase)
    report["requests"] = sum(event["type"] == "request" for event in events)
    report["responses"] = [event.get("status") for event in events if event["type"] == "response"]
    print(json.dumps(report, sort_keys=True))
    sys.exit(int(report["status"] != "complete"))
