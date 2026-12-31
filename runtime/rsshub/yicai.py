"""First-pass Yicai diagnostics. Defaults to a networkless fixture run."""
import argparse
import importlib
import json
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
probe = importlib.import_module("spec82-subscription-probe")
pipe = importlib.import_module("spec82_rsshub_government")
BASE = "https://www.yicai.com"
TARGETS = {"brief": "/api/ajax/getbrieflist?type=0&page=1&pagesize=3",
           "latest": "/api/ajax/getlatest?page=1&pagesize=3"}
ARTICLE = re.compile(r"/(?:news|brief)/[0-9]{1,16}\.html")


class Reader(probe.SafeHTTP):
    def page_target(self, parsed):
        if parsed.scheme != "https" or parsed.netloc != "www.yicai.com" or parsed.query or parsed.fragment:
            raise ValueError("publisher_not_admitted")
        for target in TARGETS.values():
            if parsed.path == target.split("?")[0]:
                return target
        if not ARTICLE.fullmatch(parsed.path):
            raise ValueError("publisher_not_admitted")
        return parsed.path


def links(data):
    if not isinstance(data, list) or not 1 <= len(data) <= 3:
        raise ValueError("invalid_feed")
    urls = []
    for item in data:
        path = item.get("url") if isinstance(item, dict) else None
        if not isinstance(path, str) or not ARTICLE.fullmatch(path) or item.get("AppID") == 0:
            raise ValueError("publisher_not_admitted")
        urls.append(BASE + path)
    if len(set(urls)) != len(urls):
        raise ValueError("invalid_feed")
    return urls


def render_fixture(request):
    source = (HERE / "yicai-fixture.mjs").read_text(encoding="utf-8")
    command = ["docker", "run", "--rm", "-i", "--pull", "never", "--network", "none",
               "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
               "--log-driver", "none", "--user", "65534:65534", "--pids-limit", "128", "--memory", "768m",
               "--env", "PORT=18081", "--env", "LISTEN_INADDR_ANY=false", "--env", "CACHE_TYPE=memory",
               "--entrypoint", "node", pipe.IMAGE, "--input-type=module", "-e", source]
    try:
        result = subprocess.run(command, input=probe.canonical(request), capture_output=True, timeout=30, check=True)
    except (OSError, subprocess.SubprocessError):
        raise ValueError("bridge_unavailable") from None
    return probe.parse_feed(result.stdout)


def render(kind, data, pages):
    feed = render_fixture({"route": "/yicai/" + kind, "index": BASE + TARGETS[kind], "list": data,
                           "pages": pages if kind == "latest" else {}})
    if feed["format"] != "rss" or [item["page_url"] for item in feed["items"]] != links(data):
        raise ValueError("invalid_feed")
    return feed


def observe(kind, http, report, node=None):
    def read(url, media):
        response = http.fetch(url, "page", probe.digest(url.encode()), publisher={"host": "www.yicai.com"})
        if response["final_url"] != url or (response["content_type"] or "").split(";")[0].lower() not in media:
            raise ValueError("publisher_not_admitted")
        report["reads"].append({"sha256": response["sha256"], "retrieved_at": response["retrieved_at"]})
        return response

    index = read(BASE + TARGETS[kind].split("?")[0], {"application/json", "text/json", "text/plain"})
    try:
        data = json.loads(index["body"].decode("utf-8-sig"), object_pairs_hook=probe.unique_fields)
    except (ValueError, RecursionError):
        raise ValueError("invalid_feed") from None
    urls = links(data)
    pages = {}
    if kind == "brief":
        feed = render(kind, data, {})
        report.update(item_count=feed["item_count"], pubdate_items=feed["pubdate_items"])
    for url in urls:
        response = read(url, {"text/html", "application/xhtml+xml"})
        pages[url] = response["body"].decode("utf-8-sig")
    if kind == "latest":
        feed = render(kind, data, pages)
        report.update(item_count=feed["item_count"], pubdate_items=feed["pubdate_items"])
    now = probe.iso_now()
    for item, record in zip(feed["items"], report["reads"][1:], strict=True):
        url = item["page_url"]
        page = probe.evidence_bridge({"operation": "evaluate", "window": "rolling_24h", "now": now,
                                      "html": pages[url], "page_url": url, "validated_url": url,
                                      "retrieved_at": record["retrieved_at"], "feed_dates": item["feed_dates"]}, node)
        hit = probe.page_date_hit(dict(page, final_url=url, retrieved_at=record["retrieved_at"]))
        report["samples"].append({"url_sha256": probe.digest(url.encode()), "hit": hit,
                                  "classification": page["classification"]})


def smoke():
    for kind in TARGETS:
        data = [{"url": f"/news/{n}.html", "NewsTitle": f"News {n}", "indexTitle": f"Brief {n}",
                 "CreateDate": "2026-12-20 12:00:00", "LiveContent": "fixture", "AppID": 1} for n in (1, 2, 3)]
        pages = {url: '<html><div class="txt">sample</div></html>' for url in links(data)}
        feed = render(kind, data, pages)
        if feed["item_count"] != 3 or feed["pubdate_items"] != 3:
            raise ValueError("invalid_feed")
    print("Both offline Yicai handlers returned three dated items.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", choices=TARGETS)
    args = parser.parse_args()
    if not args.live:
        smoke()
        sys.exit(0)
    events = [{"binding": {}, "type": "start"}]
    client = Reader(SimpleNamespace(events=events, append=events.append), pipe.ORIGIN,
                    policy=dict(probe.POLICY, max_requests=4, max_redirects=0))
    receipt = {"route": "/yicai/" + args.live, "index": BASE + TARGETS[args.live],
               "image": pipe.IMAGE, "reads": [], "samples": [], "started_at": probe.iso_now()}
    try:
        observe(args.live, client, receipt)
        receipt["status"] = "complete"
    except ValueError as exc:
        receipt.update(status="stopped", reason=probe.safe_cause(exc), last_http_phase=client.last_phase)
    receipt["requests"] = sum(e["type"] == "request" for e in events)
    receipt["responses"] = [e.get("status") for e in events if e["type"] == "response"]
    print(json.dumps(receipt, sort_keys=True))
    sys.exit(int(receipt["status"] != "complete"))
