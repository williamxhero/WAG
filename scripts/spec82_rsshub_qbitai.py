"""One private QbitAI category observation through the pinned, disconnected RSSHub app."""
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import spec82_rsshub_government as pipe

ROUTE = pipe.QBITAI_ROUTE
MODE = "isolated_qbitai_v1"
HOST = "www.qbitai.com"
BASE = "https://" + HOST
FEED = BASE + "/category/%E8%B5%84%E8%AE%AF/feed"
REVIEWS = {BASE + "/robots.txt": "81957330d19c27f928a67509d12934cb0672748517780a81325301f47a973237"}
ARTICLE = re.compile(re.escape(BASE) + r"/20[0-9]{2}/(?:0[1-9]|1[0-2])/[0-9]{1,12}\.html")
LIMIT = pipe.QBITAI_LIMIT


def options(routes, retain, origin, image):
    source = routes.get(ROUTE, {})
    fields = {"source_id", "publisher", "tier", "host", "robots_terms_approved", "rsshub_transport"}
    if (retain or list(routes) != [ROUTE] or origin != pipe.ORIGIN or image != pipe.IMAGE
            or set(source) != fields or source["host"] != HOST or source["tier"] != "T3"
            or source["robots_terms_approved"] is not True or source["rsshub_transport"] != MODE):
        raise ValueError("unsupported RSSHub transport")
    return {"mode": MODE, "image": image, "index": FEED, "review_sha256": dict(REVIEWS),
            "bridge_sha256": pipe.sha(pipe.BRIDGE.read_bytes()), "reader_sha256": pipe.sha(Path(pipe.__file__).read_bytes()),
            "adapter_sha256": pipe.sha(Path(__file__).read_bytes()), "max_review_reads": 1, "max_discovery_reads": 1,
            "max_article_reads": LIMIT, "max_redirects": 0, "max_requests_including_loopback": LIMIT + 3}


def check_urls(urls):
    if (not 1 <= len(urls) <= LIMIT or any(not isinstance(url, str) or not ARTICLE.fullmatch(url) for url in urls)
            or len(set(urls)) != len(urls)):
        raise ValueError("publisher_not_admitted")


def native_links(response):
    """Reject the entire native list before the handler starts loading articles."""
    body = response["body"]
    if (len(body) > pipe.MAX_BYTES or b"\x00" in body or re.search(br"<!DOCTYPE|<!ENTITY", body, re.I)
            or not re.fullmatch(r'(?:application/rss\+xml|application/xml|text/xml)(?:\s*;\s*charset\s*=\s*(?:utf-8|"utf-8"))?',
                                response.get("content_type") or "", re.I)):
        raise ValueError("invalid_feed")
    try:
        text = body.decode("utf-8-sig")
        root = ET.fromstring(text)
    except (UnicodeError, ET.ParseError, ValueError):
        raise ValueError("invalid_feed") from None
    channels = root.findall("channel")
    if root.tag != "rss" or len(channels) != 1:
        raise ValueError("invalid_feed")
    channel = channels[0]
    # The category page advertises lowercase percent escapes. RSSHub uses
    # encodeURI and therefore uppercase escapes. No other URL is admitted.
    self_links = [link.get("href") for link in channel.findall("{http://www.w3.org/2005/Atom}link")
                  if link.get("rel") == "self"]
    if len(self_links) != 1 or self_links[0] not in {FEED, FEED.lower()}:
        raise ValueError("publisher_not_admitted")
    urls = []
    for item in channel.findall("item"):
        links = item.findall("link")
        if len(links) != 1 or len(links[0]):
            raise ValueError("publisher_not_admitted")
        urls.append(links[0].text)
    check_urls(urls)
    return urls


class Publisher:
    def __init__(self, http, source):
        self.http, self.source = http, source
        self.reviewed = False
        self.links = None
        self.approved = False
        self.articles = {}

    def read(self, url):
        record = self.http.fetch(url, "page", "upstream:" + pipe.sha(url.encode()), publisher=self.source)
        if record["final_url"] != url:
            raise ValueError("publisher_not_admitted")
        return record

    def review(self):
        if self.reviewed:
            raise ValueError("already_attempted")
        for url, expected in REVIEWS.items():
            if self.read(url)["sha256"] != expected:
                raise ValueError("publisher_policy_changed")
        self.reviewed = True

    def request(self, url, kind):
        if kind == "rss_links" and self.reviewed and self.links and not self.approved and url == self.links:
            self.approved = True
            return b"approved"
        if not self.reviewed or not isinstance(url, str):
            raise ValueError("publisher_not_admitted")
        if self.links is None and url == FEED and kind == "rss":
            response = self.read(url)
            self.links = native_links(response)
            return response["body"]
        pos = len(self.articles)
        if kind != "article" or not self.approved or pos >= len(self.links) or url != self.links[pos]:
            raise ValueError("publisher_not_admitted")
        response = self.read(url)
        body = pipe.checked_html(response)
        self.articles[url] = response if pos < 3 else None
        return body

    def accept_feed(self, parsed):
        if (not self.links or list(self.articles) != self.links or parsed["format"] != "rss"
                or parsed["item_count"] != len(self.links)
                or [item["page_url"] for item in parsed["items"]] != self.links):
            raise ValueError("invalid_feed")

    def page(self, url):
        if not self.articles.get(url):
            raise ValueError("article_not_in_memory")
        return self.articles.pop(url)


def validate_feed(event, events):
    requests = [e for e in events if e["type"] == "request" and e["kind"] != "feed"]
    urls = [e["url"] for e in requests]
    details = urls[2:]
    try:
        check_urls(details)
    except ValueError:
        raise ValueError("journal_state") from None
    if (urls[:2] != [*REVIEWS, FEED] or event.get("format") != "rss" or event.get("rejected_urls") != 0
            or event.get("item_count") != len(details) or "pubdate_items" not in event
            or [item["page_url"] for item in event["items"]] != details[:3]):
        raise ValueError("journal_state")
    pipe.validate_reads(requests, events, reviews=REVIEWS)
