"""One reviewed RSSHub route per process. Only SafeHTTP can contact the publisher."""
import base64
from datetime import date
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
LIBRARY_MODE = "isolated_gov_library_v1"
CAC_MODE = "isolated_cac_releases_v1"
ORIGIN = "http://127.0.0.1:18081"
ROUTE = "/gov/zhengce/zuixin"
FEED = ORIGIN + ROUTE + "?sorted=false&limit=3"
IMAGE = "ghcr.io/diygod/rsshub@sha256:f22e220382555e9963dea224b7e70c80e0ca73dce26dc5c6ea1705a976113efa"
BRIDGE = Path(__file__).resolve().parents[1] / "runtime/rsshub/government-bridge.mjs"
BASE = "https://www.gov.cn"
INDEX = BASE + "/zhengce/zuixin/"
LIBRARY_ROUTE = "/gov/zhengce/zhengceku/bmwj"
LIBRARY_INDEX = BASE + "/zhengce/zhengceku/bmwj/"
LIBRARY_INPUT = LIBRARY_INDEX.replace("https://", "http://", 1)
LIBRARY_ARTICLE = re.compile(re.escape(BASE) +
    r"/zhengce/(?:(?:content|zhengceku)/)?[0-9]{4}(?:0[1-9]|1[0-2])/content_[0-9]{1,16}\.htm")
NEWS_INDEX = {
    "/gov/cn/news/bm": BASE + "/lianbo/YAOWENLIEBIAO.json",
    "/gov/cn/news/yw": BASE + "/yaowen/liebiao/YAOWENLIEBIAO.json",
}
NEWS_ARTICLE = re.compile(re.escape(BASE) +
    r"/(?:yaowen/liebiao|lianbo/(?:bumen|difang))/[0-9]{4}(?:0[1-9]|1[0-2])/content_[0-9]{1,16}\.htm")
NEWS_LIMIT = 20
CAC_ROUTE = "/gov/cac/wxzw/wxfb"
CAC_BASE = "https://www.cac.gov.cn"
CAC_HOME = CAC_BASE + "/index.htm"
CAC_INDEX = CAC_BASE + "/wxzw/wxfb/A093702index_1.htm"
CAC_LIMIT = 30
QBITAI_ROUTE = "/qbitai/category/资讯"
QBITAI_LIMIT = 20
CAC_ARTICLE = re.compile(r"(?:(?:https?:)?//www\.cac\.gov\.cn/|/|\.\./\.\./)"
                         r"(20[0-9]{2})-([0-9]{2})/([0-9]{2})/c_[0-9]{1,20}\.htm")
CAC_REVIEWS = {
    CAC_BASE + "/robots.txt": "e59e36f55fdc744014ac903ba4ef473b69dd0864f0ba0cc9f1613ab445602a40",
}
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
    library = route == LIBRARY_ROUTE
    cac = route == CAC_ROUTE
    source = routes.get(route, {})
    if route == ROUTE:
        fields.add("rsshub_article_limit")
    elif library or (news and "prior_article_sha256" in source):
        fields.add("prior_article_sha256")
        prior = source.get("prior_article_sha256")
        if (not isinstance(prior, list) or not 1 <= len(prior) <= NEWS_LIMIT or (library and len(prior) != 3)
                or not all(isinstance(key, str) and re.fullmatch("[0-9a-f]{64}", key) for key in prior)
                or prior != sorted(set(prior))):
            raise ValueError("invalid previous article binding")
    mode = CAC_MODE if cac else LIBRARY_MODE if library else NEWS_MODE if news else MODE
    if (retain or len(routes) != 1 or (not news and not library and not cac and route != ROUTE)
            or set(source) != fields or origin != ORIGIN or image != IMAGE or source["rsshub_transport"] != mode
            or source["host"] != ("www.cac.gov.cn" if cac else "www.gov.cn") or source["tier"] != "T1"
            or source["robots_terms_approved"] is not True
            or (route == ROUTE and (type(source["rsshub_article_limit"]) is not int or source["rsshub_article_limit"] != 3))):
        raise ValueError("unsupported RSSHub transport")
    discovery = 3 if route == ROUTE else 2 if cac else 1
    articles = CAC_LIMIT if cac else NEWS_LIMIT if news else 3
    reviews = CAC_REVIEWS if cac else REVIEWS
    return {"mode": source["rsshub_transport"], "image": IMAGE, "bridge_sha256": sha(BRIDGE.read_bytes()),
            "reader_sha256": sha(Path(__file__).read_bytes()), "review_sha256": dict(reviews),
            **({"homepage": CAC_HOME, "index": CAC_INDEX} if cac else {}),
            **({"index": NEWS_INDEX[route]} if news else {}),
            **({"index": LIBRARY_INDEX, "handler_input": LIBRARY_INPUT} if library else {}),
            **({"prior_article_sha256": list(source["prior_article_sha256"])} if "prior_article_sha256" in source else {}),
            "max_review_reads": len(reviews), "max_discovery_reads": discovery, "max_article_reads": articles,
            "max_redirects": 0, "max_requests_including_loopback": len(reviews) + discovery + articles + 1}


def checked_html(response):
    body = response["body"]
    if not re.fullmatch(r'text/html(?:\s*;\s*charset\s*=\s*(?:utf-8|"utf-8"))?',
                        response.get("content_type") or "", re.I):
        raise ValueError("invalid_html_encoding")
    try:
        body.decode("utf-8-sig")
    except UnicodeError:
        raise ValueError("invalid_html_encoding") from None
    return body


def cac_urls(hrefs):
    """Require the entire column to fit the reviewed budget before any article request."""
    if not isinstance(hrefs, list) or not 1 <= len(hrefs) <= CAC_LIMIT:
        raise ValueError("publisher_not_admitted")
    approved = {}
    for href in hrefs:
        match = CAC_ARTICLE.fullmatch(href) if isinstance(href, str) else None
        if not match:
            raise ValueError("publisher_not_admitted")
        try:
            date(*map(int, match.groups()))
        except ValueError:
            raise ValueError("publisher_not_admitted") from None
        original = urljoin(CAC_INDEX, href)
        target = original.replace("http://", "https://", 1)
        if target in approved.values():
            raise ValueError("page_already_requested")
        approved[original] = target
    return approved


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


def library_urls(items, prior):
    """Admit an ordered prefix, without substituting lower-ranked entries."""
    if len(items) != 3:
        raise ValueError("invalid_feed")
    urls = []
    for item in items:
        value = item["page_url"]
        if (not isinstance(value, str) or len(value) > 2048
                or not re.fullmatch(r"(?:https?://www\.gov\.cn/|/(?!/)|(?:\.\./){1,2})[a-z0-9_/]+\.htm", value)):
            raise ValueError("publisher_not_admitted")
        url = urljoin(LIBRARY_INDEX, value).replace("http://", "https://", 1)
        if not LIBRARY_ARTICLE.fullmatch(url) or url in urls:
            raise ValueError("publisher_not_admitted")
        if sha(url.encode()) in prior:
            raise ValueError("page_already_requested")
        urls.append(url)
    return urls


def validate_library_feed(event, events):
    transport = events[0]["binding"]["rsshub_transport"]
    requests = [e for e in events if e["type"] == "request" and e["kind"] != "feed"]
    try:
        urls = library_urls(event["items"], transport["prior_article_sha256"])
    except (ValueError, KeyError):
        raise ValueError("journal_state") from None
    if ([e["url"] for e in requests] != [*REVIEWS, LIBRARY_INDEX]
            or event.get("format") != "rss" or event.get("rejected_urls") != 0
            or type(event.get("item_count")) is not int or event["item_count"] < 3
            or "pubdate_items" not in event or urls != [item["page_url"] for item in event["items"]]):
        raise ValueError("journal_state")
    validate_reads(requests, events)


def validate_library_page(event, events):
    feed = next((e for e in events if e["type"] == "feed" and e["status"] == "ok"), None)
    if not feed:
        raise ValueError("journal_state")
    after_feed = events[events.index(feed) + 1:]
    previous = [e for e in after_feed if e["type"] == "page"]
    reads = [e for e in after_feed if e["type"] == "request"]
    expected = [item["page_url"] for item in feed["items"][:len(previous) + 1]]
    if (len(previous) >= len(feed["items"]) or any(e["status"] != "ok" for e in previous)
            or [request["url"] for request in reads] != expected or event["page_url"] != expected[-1]
            or event["id"] != "page:" + sha(event["page_url"].encode())):
        raise ValueError("journal_state")
    validate_reads(reads, after_feed)


def validate_news_feed(event, events):
    """A successful stored feed must still match the reviewed, ordered upstream reads."""
    transport = events[0]["binding"]["rsshub_transport"]
    requests = [e for e in events if e["type"] == "request" and e["kind"] != "feed"]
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
    validate_reads(requests, events)


def validate_cac_feed(event, events):
    requests = [e for e in events if e["type"] == "request" and e["kind"] != "feed"]
    urls = [e["url"] for e in requests]
    prefix = [*CAC_REVIEWS, CAC_HOME, CAC_INDEX]
    details = urls[len(prefix):]
    try:
        approved = cac_urls(details)
    except ValueError:
        raise ValueError("journal_state") from None
    if (urls[:len(prefix)] != prefix or list(approved.values()) != details
            or event.get("format") != "rss" or event.get("rejected_urls") != 0
            or event.get("item_count") != len(details) or "pubdate_items" not in event
            or [item["page_url"] for item in event["items"]] != details[:3]):
        raise ValueError("journal_state")
    validate_reads(requests, events, reviews=CAC_REVIEWS)


def validate_reads(requests, events, *, reviews=None):
    if reviews is None:
        reviews = REVIEWS
    responses = {e["request_id"]: e for e in events if e["type"] == "response"}
    for request in requests:
        url = request["url"]
        response = responses.get(request["id"], {})
        if (request["attempt_id"] != "upstream:" + sha(url.encode())
                or request["id"] != request["attempt_id"] + ":0" or request["kind"] != "page"
                or response.get("status") != 200 or response.get("cause") is not None
                or not re.fullmatch("[0-9a-f]{64}", response.get("sha256") or "")
                or (url in reviews and response.get("sha256") != reviews[url])):
            raise ValueError("journal_state")


class Publisher:
    """Enforce the pinned handler's phases and reuse its exact article bytes."""
    def __init__(self, http, source, route=ROUTE):
        if route not in {ROUTE, LIBRARY_ROUTE, CAC_ROUTE} and route not in NEWS_INDEX:
            raise ValueError("unsupported RSSHub transport")
        self.cac = route == CAC_ROUTE
        self.cac_channel = False
        self.cac_links = None
        self.library = route == LIBRARY_ROUTE
        self.pending = []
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
        for url, expected in (CAC_REVIEWS if self.cac else REVIEWS).items():
            if self.read(url)["sha256"] != expected:
                raise ValueError("publisher_policy_changed")
        self.reviewed = True

    def request(self, url, kind):
        if self.cac and self.reviewed and kind == "cac_channels" and self.directory == CAC_HOME:
            if self.cac_channel or url != [CAC_INDEX]:
                raise ValueError("publisher_not_admitted")
            self.cac_channel = True
            return b"approved"
        if self.cac and self.reviewed and kind == "cac_links" and self.directory == CAC_INDEX and self.cac_links is None:
            self.cac_links = cac_urls(url)
            return b"approved"
        if not self.reviewed or not isinstance(url, str) or len(url) > 2048:
            raise ValueError("publisher_not_admitted")
        if self.cac:
            if kind != "html":
                raise ValueError("publisher_not_admitted")
            if ((self.directory is None and url == CAC_HOME) or
                    (self.directory == CAC_HOME and self.cac_channel and url == CAC_INDEX)):
                body = checked_html(self.read(url))
                self.directory = url
                return body
            position = len(self.articles)
            if (not self.cac_links or position >= len(self.cac_links) or url != list(self.cac_links)[position]):
                raise ValueError("publisher_not_admitted")
            target = self.cac_links[url]
            response = self.read(target)
            body = checked_html(response)
            self.articles[target] = response if position < 3 else None
            return body
        if self.library:
            if kind != "library" or url != LIBRARY_INPUT or self.directory is not None:
                raise ValueError("publisher_not_admitted")
            self.directory = LIBRARY_INDEX
            body = checked_html(self.read(LIBRARY_INDEX))
            self.listed = True
            return body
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

    def accept_feed(self, parsed):
        if parsed["format"] != "rss":
            raise ValueError("invalid_feed")
        if self.cac:
            if (not self.cac_links or list(self.cac_links.values()) != list(self.articles)
                    or [item["page_url"] for item in parsed["items"]] != list(self.cac_links)):
                raise ValueError("invalid_feed")
            for item in parsed["items"]:
                item["page_url"] = self.cac_links[item["page_url"]]
        elif self.library:
            if not self.listed or self.pending:
                raise ValueError("invalid_feed")
            items = parsed["items"][:3]
            self.pending = library_urls(items, self.source["prior_article_sha256"])
            # Keep full item and pubDate totals. Never promote an item from outside the prefix.
            parsed["items"] = [{**item, "page_url": url} for item, url in zip(items, self.pending)]
        elif ((self.news_index and self.news_links != list(self.articles)) or
              [item["page_url"] for item in parsed["items"]] != list(self.articles)):
            raise ValueError("invalid_feed")

    def page(self, url):
        if self.library and self.pending:
            if self.pending[0] != url:
                raise ValueError("publisher_not_admitted")
            self.pending.pop(0)
            return self.read(url)
        if not self.articles.get(url):
            raise ValueError("article_not_in_memory")
        return self.articles.pop(url)


def docker_command(config, expected, route=ROUTE):
    if route not in {ROUTE, LIBRARY_ROUTE, CAC_ROUTE, QBITAI_ROUTE} and route not in NEWS_INDEX:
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
    max_reads = 1 if route == LIBRARY_ROUTE else 1 + NEWS_LIMIT if route in NEWS_INDEX else 6
    if route == CAC_ROUTE:
        max_reads = 4 + CAC_LIMIT  # Two index reads and their local link reviews.
    if route == QBITAI_ROUTE:
        max_reads = 2 + QBITAI_LIMIT  # One native feed, local order check, then every detail.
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
            timeout = 695 if route == CAC_ROUTE else 455 if route in NEWS_INDEX or route == QBITAI_ROUTE else 185
            timer = threading.Timer(timeout, child.kill)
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
