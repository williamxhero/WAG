"""One approved networkless RSSHub route. Only SafeHTTP can contact the publisher."""
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import threading
from urllib.parse import urljoin

from spec82_snapshot_batch import unique_fields

MODE = "isolated_gov_v1"
NEWS_MODE = "isolated_gov_news_v1"
ORIGIN = "http://127.0.0.1:18081"
ROUTE = "/gov/zhengce/zuixin"
FEED = ORIGIN + ROUTE + "?sorted=false&limit=3"
IMAGE = "ghcr.io/diygod/rsshub@sha256:f22e220382555e9963dea224b7e70c80e0ca73dce26dc5c6ea1705a976113efa"
BRIDGE = Path(__file__).resolve().parents[1] / "runtime/rsshub/government-bridge.mjs"
BASE = "https://www.gov.cn"
INDEX = BASE + "/zhengce/zuixin/"
NEWS_INDEX = {
    "/gov/cn/news/bm": BASE + "/lianbo/YAOWENLIEBIAO.json",
    "/gov/cn/news/yw": BASE + "/yaowen/liebiao/YAOWENLIEBIAO.json",
}
NEWS_ARTICLE = re.compile(re.escape(BASE) +
    r"/(?:yaowen/liebiao|lianbo/(?:bumen|difang))/[0-9]{4}(?:0[1-9]|1[0-2])/content_[0-9]{1,16}\.htm")
NEWS_LIMIT = 20
# These checks guard against policy drift. Operator approval is still required.
REVIEWS = {
    BASE + "/robots.txt": "5291b88da747d0481465f4c92e13eb5dbc8dccb981bcb47ab7f2db66275bd375",
    BASE + "/home/2014-02/23/content_5046258.htm": "35a655fb198ed41eb643c2c25ec6fbdd45943e637bba662dbcffea0b176733d4",
}
MAX_BYTES = 1048576
MAX_LINE = 4 * ((MAX_BYTES + 2) // 3) + 64


def sha(data):
    return hashlib.sha256(data).hexdigest()


def options(routes, retain, origin, image):
    fields = {"source_id", "publisher", "tier", "host", "robots_terms_approved",
              "rsshub_transport"}
    route = next(iter(routes), None)
    news = route in NEWS_INDEX
    source = routes.get(route, {})
    if not news:
        fields.add("rsshub_article_limit")
    elif "prior_article_sha256" in source:
        fields.add("prior_article_sha256")
        prior = source["prior_article_sha256"]
        if (not isinstance(prior, list) or not 1 <= len(prior) <= NEWS_LIMIT
                or not all(isinstance(key, str) and re.fullmatch("[0-9a-f]{64}", key) for key in prior)
                or prior != sorted(set(prior))):
            raise ValueError("invalid previous article binding")
    if (retain or len(routes) != 1 or (not news and route != ROUTE) or set(source) != fields or origin != ORIGIN
            or image != IMAGE or source["rsshub_transport"] != (NEWS_MODE if news else MODE)
            or source["host"] != "www.gov.cn" or source["tier"] != "T1"
            or source["robots_terms_approved"] is not True
            or (not news and (type(source["rsshub_article_limit"]) is not int or source["rsshub_article_limit"] != 3))):
        raise ValueError("unsupported RSSHub transport")
    discovery, articles = (1, NEWS_LIMIT) if news else (3, 3)
    return {"mode": source["rsshub_transport"], "image": IMAGE, "bridge_sha256": sha(BRIDGE.read_bytes()),
            "reader_sha256": sha(Path(__file__).read_bytes()), "review_sha256": dict(REVIEWS),
            **({"index": NEWS_INDEX[route]} if news else {}),
            **({"prior_article_sha256": list(source["prior_article_sha256"])} if "prior_article_sha256" in source else {}),
            "max_review_reads": len(REVIEWS), "max_discovery_reads": discovery, "max_article_reads": articles,
            "max_redirects": 0, "max_requests_including_loopback": len(REVIEWS) + discovery + articles + 1}


def news_urls(data, index, prior=()):
    """Validate the handler's whole candidate prefix before any detail read."""
    if index not in NEWS_INDEX.values():
        raise ValueError("publisher_not_admitted")

    def reject_constant(_):
        raise ValueError("invalid_feed")

    try:
        items = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_fields, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        raise ValueError("invalid_feed") from None
    if not isinstance(items, list) or not items:
        raise ValueError("invalid_feed")
    urls = []
    for item in items[:NEWS_LIMIT]:
        value = item.get("URL") if isinstance(item, dict) else None
        if (not isinstance(value, str) or len(value) > 2048
                or not re.fullmatch(r"(?:https://www\.gov\.cn/|/(?!/)|(?:\.\.?/){0,2})[a-z0-9_/]+\.htm", value)):
            raise ValueError("publisher_not_admitted")
        url = urljoin(index, value)
        if not NEWS_ARTICLE.fullmatch(url) or url in urls:
            raise ValueError("publisher_not_admitted")
        if sha(url.encode()) in prior:
            raise ValueError("page_already_requested")
        urls.append(url)
    return urls


def validate_news_feed(event, events):
    """A successful stored feed must still match the reviewed, ordered upstream reads."""
    transport = events[0]["binding"]["rsshub_transport"]
    requests = [e for e in events if e["type"] == "request" and e["kind"] != "feed"]
    responses = {e["request_id"]: e for e in events if e["type"] == "response"}
    urls = [e["url"] for e in requests]
    prefix = [*REVIEWS, NEWS_INDEX[event["source"]["route"]]]
    details = urls[len(prefix):]
    if (urls[:len(prefix)] != prefix or not 1 <= len(details) <= NEWS_LIMIT
            or len(set(details)) != len(details)
            or any(not NEWS_ARTICLE.fullmatch(url) or sha(url.encode()) in transport.get("prior_article_sha256", ())
                   for url in details)
            or event.get("format") != "rss" or event.get("rejected_urls") != 0
            or event.get("item_count") != len(details)
            or [item["page_url"] for item in event["items"]] != details[:3]):
        raise ValueError("journal_state")
    for request in requests:
        url = request["url"]
        response = responses.get(request["id"], {})
        if (request["id"] != "upstream:" + sha(url.encode()) + ":0" or request["kind"] != "page"
                or response.get("status") != 200 or response.get("cause") is not None
                or (url in REVIEWS and response.get("sha256") != REVIEWS[url])):
            raise ValueError("journal_state")


class Publisher:
    """Enforce the pinned handler's phases and reuse its exact article bytes."""
    def __init__(self, http, source, route=ROUTE):
        if route != ROUTE and route not in NEWS_INDEX:
            raise ValueError("unsupported RSSHub transport")
        self.news_index = NEWS_INDEX.get(route)
        self.news_links = None
        self.http = http
        self.source = source
        self.directory = None
        self.listed = False
        self.articles = {}
        self.reviewed = False

    def read(self, url):
        response = self.http.fetch(url, "page", "upstream:" + sha(url.encode()), publisher=self.source)
        if response["final_url"] != url:
            raise ValueError("publisher_not_admitted")
        return response

    def review(self):
        for url, expected in REVIEWS.items():
            if self.read(url)["sha256"] != expected:
                raise ValueError("publisher_policy_changed")
        self.reviewed = True

    def request(self, url, kind):
        if not self.reviewed or not isinstance(url, str) or len(url) > 2048:
            raise ValueError("publisher_not_admitted")
        if self.news_index:
            if self.news_links is None and url == self.news_index and kind == "json":
                body = self.read(url)["body"]
                self.news_links = news_urls(body, url, self.source.get("prior_article_sha256", ()))
                return body
            position = len(self.articles)
            if (kind != "html" or not self.news_links or position >= len(self.news_links)
                    or url != self.news_links[position]):
                raise ValueError("publisher_not_admitted")
            response = self.read(url)
            # Keep the handler's complete ordering, but only three bodies for the WAG review.
            self.articles[url] = response if position < 3 else None
            return response["body"]
        if self.directory is None and kind == "html" and url == INDEX:
            self.directory = INDEX
        elif (self.directory == INDEX and not self.listed and not self.articles
              and kind == "html" and re.fullmatch(re.escape(INDEX) + r"[a-zA-Z0-9_-]{1,64}/", url)):
            self.directory = url
        elif (self.directory and not self.listed and not self.articles and kind == "json"
              and re.fullmatch(re.escape(self.directory) + r"[a-zA-Z0-9_-]{1,96}\.json", url)):
            self.listed = True
        elif (self.directory and kind == "html" and len(self.articles) < 3 and url not in self.articles
              and re.fullmatch(re.escape(BASE) + r"/zhengce/(?:content/)?[0-9]{6}/content_[0-9]{1,16}\.htm", url)):
            self.articles[url] = self.read(url)
            return self.articles[url]["body"]
        else:
            raise ValueError("publisher_not_admitted")
        return self.read(url)["body"]


def docker_command(config, expected, route=ROUTE):
    if route != ROUTE and route not in NEWS_INDEX:
        raise ValueError("unsupported RSSHub transport")
    source = BRIDGE.read_bytes()
    if sha(source) != expected:
        raise ValueError("bridge_changed")
    return ["docker", "--config", config, "run", "--rm", "-i", "--pull", "never",
            "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--log-driver", "none", "--user", "65534:65534", "--pids-limit", "128", "--memory", "768m",
            "--env", "PORT=18081", "--env", "LISTEN_INADDR_ANY=false", "--env", "CACHE_TYPE=memory",
            "--entrypoint", "node", IMAGE, "--input-type=module", "-e", source.decode("utf-8"), route]


def exchange(reader, writer, start, request, *, route=ROUTE):
    def receive(limit):
        line = reader.readline(limit + 1)
        if not line.endswith(b"\n") or len(line) > limit:
            raise ValueError("invalid_bridge_message")
        message = json.loads(line, object_pairs_hook=unique_fields)
        if not isinstance(message, dict):
            raise ValueError("invalid_bridge_message")
        return message

    message = receive(64)
    if set(message) != {"ready"} or message["ready"] is not True:
        raise ValueError("invalid_bridge_message")
    start()
    writer.write(b"start\n")
    writer.flush()
    max_reads = 1 + NEWS_LIMIT if route in NEWS_INDEX else 6
    for turn in range(max_reads + 1):
        message = receive(MAX_LINE)
        if set(message) == {"feed", "status"}:
            if type(message["status"]) is not int or not 100 <= message["status"] <= 599:
                raise ValueError("invalid_bridge_message")
            if not isinstance(message["feed"], str):
                raise ValueError("invalid_bridge_message")
            data = base64.b64decode(message["feed"], validate=True)
            if len(data) > MAX_BYTES:
                raise ValueError("byte_cap")
            return message["status"], data
        if turn >= max_reads or set(message) != {"get", "kind"}:
            raise ValueError("invalid_bridge_message")
        body = request(message["get"], message["kind"])
        if len(body) > MAX_BYTES:
            raise ValueError("byte_cap")
        writer.write(base64.b64encode(body) + b"\n")
        writer.flush()
    raise ValueError("invalid_bridge_message")


def isolated_feed(expected, start, request, *, route=ROUTE):
    # A private empty client config also prevents Docker's automatic proxy injection.
    with tempfile.TemporaryDirectory(prefix="wag141-docker-") as config:
        command = docker_command(config, expected, route)
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as child:
            timer = threading.Timer(455 if route in NEWS_INDEX else 185, child.kill)
            timer.daemon = True
            timer.start()
            try:
                result = exchange(child.stdout, child.stdin, start, request, route=route)
                if child.stdout.read(1) or child.wait(timeout=5) != 0:
                    raise ValueError("invalid_bridge_message")
                return result
            finally:
                timer.cancel()
                child.stdin.close()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
