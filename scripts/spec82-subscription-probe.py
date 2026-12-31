"""SPEC82 isolated subscription validation; never a production subscription list."""
import argparse
from collections import Counter
from contextlib import ExitStack, closing
import datetime
import hashlib
import http.client
import ipaddress
import json
import os
import re
import shutil
import subprocess
import socket
import ssl
import sys
import threading
import time
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit
import xml.etree.ElementTree as ET
from pathlib import Path

from spec82_index import CALENDAR_ZONE, GATEWAY, NODE, clock, publication_in_window
from spec82_snapshot_batch import (SnapshotBatch, permitted, private_directory, read_policy,
                                   unique_fields, validate_source_identities)
from spec82_subscription_health import SubscriptionHealth


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(value).hexdigest()


ROOT = Path(__file__).resolve().parents[1]


def evidence_bridge(request, node=None):
    executable = node or shutil.which(NODE)
    if not executable:
        raise ValueError("evidence_unavailable")
    try:
        result = subprocess.run([executable, str(GATEWAY / "spec82-subscription-evidence.mjs")], input=canonical(request), capture_output=True, timeout=15, check=True)
        if len(result.stdout) > 65536:
            raise ValueError("evidence_unavailable")
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        raise ValueError("evidence_unavailable") from None


SOURCE_FIELDS = ("name", "tier", "group", "route", "source_line", "note")


def load_catalog(path):
    return parse_catalog(Path(path).read_bytes())


def parse_catalog(content):
    data = json.loads(content.decode("utf-8"), object_pairs_hook=unique_fields)
    rows = [{key: row[key] for key in SOURCE_FIELDS} for row in data["rows"]]
    if data.get("count") != 91 or len(rows) != 91 or len({row["route"] for row in rows}) != 91:
        raise ValueError("invalid_catalog")
    for row in rows:
        if any(not isinstance(row[key], str) for key in SOURCE_FIELDS if key != "source_line") or not isinstance(row["source_line"], int):
            raise ValueError("invalid_catalog")
        if not row["route"].startswith("/") or row["route"].startswith("//") or any(char in row["route"] for char in "?#\\\\\r\n"):
            raise ValueError("invalid_catalog")
    return rows


def raw_date(value):
    value = str(value or "").strip()
    # Date-like characters only; never retain arbitrary XML/HTML text or credentials.
    if len(value) > 128 or not re.fullmatch(r"[0-9A-Za-z ,:+./年年月日时分秒\\-]+", value) or not re.search(r"\d{4}", value):
        return None
    if re.search(r"secret|token|password|bearer|api.?key", value, re.I):
        return None
    return value


def parse_feed(body, *, sitemap=False):
    if len(body) > 1048576 or b'\x00' in body or re.search(br"<!DOCTYPE|<!ENTITY", body, re.I):
        raise ValueError("invalid_feed")
    try:
        root = ET.fromstring(body)
    except (ET.ParseError, LookupError, ValueError):
        raise ValueError("invalid_feed") from None
    if sitemap:
        ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
        if root.tag != ns + "urlset":
            raise ValueError("not_feed")
        items = []
        for entry in root.findall(ns + "url"):
            locations = entry.findall(ns + "loc")
            url = (locations[0].text or "").strip() if len(locations) == 1 and not len(locations[0]) else ""
            modified = raw_date(entry.findtext(ns + "lastmod", ""))
            dates = [{"source": "sitemap.lastmod", "raw": modified}] if modified else []
            items.append({"page_url": url, "feed_dates": dates})
        if not items:
            raise ValueError("empty_feed")
        return {"format": "sitemap", "item_count": len(items), "items": items}
    atom = "{http://www.w3.org/2005/Atom}"
    if root.tag == "rss" and root.find("channel") is not None:
        entries = root.findall("./channel/item")
        form, prefix = "rss", ""
    elif root.tag == atom + "feed":
        entries = root.findall(atom + "entry")
        form, prefix = "atom", atom
    else:
        raise ValueError("not_feed")
    entries = [entry for entry in entries if len(entry)]
    if not entries:
        raise ValueError("empty_feed")
    items = []
    for entry in entries:
        if prefix:
            links = entry.findall(prefix + "link")
            url = next((link.get("href", "") for link in links if link.get("rel", "alternate") == "alternate"), "")
        else:
            url = entry.findtext("link", "").strip()
        dates = []
        for field in (["published", "updated"] if prefix else ["pubDate"]):
            raw = raw_date(entry.findtext(prefix + field, ""))
            if raw:
                dates.append({"source": "feed.item." + field, "raw": raw})
        # Titles, summaries, GUIDs and feed-level dates are not page proof or durable data.
        items.append({"page_url": url, "feed_dates": dates})
    parsed = {"format": form, "item_count": len(entries), "items": items}
    if form == "rss":
        # Count before URL filtering, deduplication or the three-page sample.
        parsed["pubdate_items"] = sum(bool(entry.findtext("pubDate", "").strip()) for entry in entries)
    return parsed


POLICY = {"version": 1, "timeout": 10, "max_bytes": 1048576, "max_redirects": 2,
          "max_requests": 364, "global_per_minute": 30, "host_per_minute": 6}


POLICY_ROUTE = "/gov/zhengce/zuixin"
LIBRARY_ROUTE = "/gov/zhengce/zhengceku/bmwj"
CAC_ROUTE = "/gov/cac/wxzw/wxfb"
QBITAI_ROUTE = "/qbitai/category/资讯"
NEWS_ROUTES = frozenset({"/gov/cn/news/bm", "/gov/cn/news/yw"})
ISOLATED_ROUTES = NEWS_ROUTES | {LIBRARY_ROUTE, CAC_ROUTE, QBITAI_ROUTE}
DIGEST_ROUTE = "/ifanr/digest"
# The pinned government handler needs sorted=false before article reads.
# The digest handler instead forwards limit to its API and slices locally.
COVERAGE_QUERIES = {POLICY_ROUTE: "sorted=false&limit=3", DIGEST_ROUTE: "limit=3",
                    **{route: "sorted=false" for route in ISOLATED_ROUTES}}
REGISTRY = Path(__file__).with_name("spec82-rsshub-registry.json")
# The pinned router matches both paths, but it never runs the handler during
# registry discovery. Recheck these against rank.ts and daily.ts on image changes.
INFOQ_ROUTE = "/infoq/recommend"
INVALID_RANK = "/163/news/rank/whole/click/day"
DAILY_REDIRECT = "/nbd/daily"
# Reviewed entry paths with a matching robots exclusion. Re-evaluate when
# either the pinned handler or the publisher's rules change. Other routes
# still require the ordinary approval process.
ROBOTS_HOLDS = frozenset({
    "/weibo/search/hot", "/zhihu/hot", "/zhihu/daily", "/eeo/kuaixun",
    "/bilibili/hot-search", "/bilibili/popular/all", "/xueqiu/hots", "/huxiu/article",
})
# The pinned 36Kr hot-list handler invokes RSSHub's WAF challenge path. Keep
# the route out of automated sampling until an operator reviews that behavior.
WAF_HOLDS = frozenset({"/36kr/hot-list"})
# See the 2026-12-28 terms review and the 2026-12-29 follow-up for Xinhua.
TERMS_HOLDS = frozenset({
    "/sspai/index", "/stcn/article/list/yw", "/stcn/article/list/kx",
    "/stcn/article/rank/yw", "/chinanews", "/news/xhsxw",
})
# Carry explicit host stops from the review into the first pass, even when
# the review and the selection have different journals. A stop covers the
# observed host only. GeekPark's handler starts at a different API host.
REVIEW_STOPS = {
    "www.pingwest.com": "captcha",
    "www.ndrc.gov.cn": "http_403",
    "www.nmpa.gov.cn": "http_403",
    "www.geekpark.net": "http_403",
}
STOPPED_ENTRIES = {
    "/pingwest/status": "www.pingwest.com",
    "/gov/ndrc/xwdt": "www.ndrc.gov.cn",
    "/gov/nmpa/xxgk/ggtg": "www.nmpa.gov.cn",
}


def review_stopped(host):
    return (host or "").lower().rstrip(".") in REVIEW_STOPS


HANDLER_NOTES = {
    INFOQ_ROUTE: ["dynamic_content_url_hold", "parallel_detail_posts", "aggregation_permission_unconfirmed"],
    **{route: ["robots_review_hold"] for route in ROBOTS_HOLDS},
    **{route: ["waf_challenge_hold"] for route in WAF_HOLDS},
    **{route: ["publisher_terms_hold"] for route in TERMS_HOLDS},
    **{route: ["host_stopped", REVIEW_STOPS[host]] for route, host in STOPPED_ENTRIES.items()},
    **{route: ["written_use_permission_unconfirmed", "conditional_list_apis", "article_helper"]
       for route in ("/jiemian/lists/800", "/jiemian/lists/801", "/jiemian/lists/65")},
    "/guancha/headline": ["reuse_permission_unconfirmed", "full_article_helper"],
    "/geekpark": ["homepage_review_http_403", "separate_list_and_article_api"],
    QBITAI_ROUTE: ["article_reads_before_feed", "all_feed_items", "article_concurrency_3"],
    "/ithome/ranking/24h": ["article_reads_before_feed", "all_ranked_items", "article_concurrency_3"],
    INVALID_RANK: ["unsupported_rank_category"],
    DAILY_REDIRECT: ["redirect_to_nbd_332", "policy_bound_feed_redirect_forbidden", "unsafe_feed_redirect"],
    POLICY_ROUTE: ["article_reads_before_feed", "limit_alone_does_not_bound_reads"],
    DIGEST_ROUTE: ["api_then_digest_index", "full_descriptions", "attribution_and_terms_review"],
    "/gov/zhengce/wenjian": ["http_index", "article_reads_before_feed", "upstream_may_ignore_limit"],
    LIBRARY_ROUTE: ["http_index", "non_utf8_index_refetch"],
    CAC_ROUTE: ["homepage_channel_discovery", "article_reads_before_feed", "all_channel_items",
                "no_handler_concurrency_cap"],
    **{route: ["article_reads_before_feed", "limit_alone_does_not_bound_reads",
               "first_20_entries", "article_concurrency_3"] for route in NEWS_ROUTES},
    "/gov/npc/c12435": ["http_index", "article_reads_before_feed", "limit_alone_does_not_bound_reads",
                        "pdf_enclosure_only", "article_concurrency_3"],
    "/gov/moe/newest_file": ["article_reads_before_feed", "limit_alone_does_not_bound_reads",
                             "no_handler_concurrency_cap"],
}


def static_refusal(row, *, direct=False, policy_bound=False):
    """Return the first known dispatch refusal. Absence never grants permission."""
    if row["note"] == "走代理":
        return "proxy_required"
    if direct:
        return "host_stopped" if review_stopped(urlsplit(row["route"]).hostname) else None
    route = row["route"]
    if route in STOPPED_ENTRIES:
        return "host_stopped"
    if route in ROBOTS_HOLDS:
        return "robots_review_hold"
    if route in WAF_HOLDS:
        return "waf_challenge_hold"
    if route in TERMS_HOLDS:
        return "publisher_terms_hold"
    if route == INFOQ_ROUTE:
        return "dynamic_content_url_hold"
    if route == INVALID_RANK:
        return "unsupported_rank_category"
    if route == DAILY_REDIRECT:
        return "policy_bound_feed_redirect_forbidden" if policy_bound else "unsafe_feed_redirect"
    return None


def reviewed_registry(rows):
    registry = json.loads(REGISTRY.read_bytes(), object_pairs_hook=unique_fields)
    if set(registry["routes"]) != {row["route"] for row in rows}:
        raise ValueError("unmatched RSSHub registry")
    return registry


def preflight(catalog):
    """Inventory static constraints without evaluating a policy or opening a run."""
    content = catalog.read_bytes()
    rows = parse_catalog(content)
    registry = reviewed_registry(rows)
    counts = Counter()
    sources = []
    for row in rows:
        route = row["route"]
        refusal = static_refusal(row)
        counts[refusal or "review_required"] += 1
        sources.append({"route": route, "source_line": row["source_line"],
                        "pattern": registry["routes"][route]["pattern"], "note": row["note"],
                        "handler_notes": HANDLER_NOTES.get(route, []), "refusal": refusal})
    return {"schema": "wag.spec82.subscription-preflight.v1", "image": registry["image"],
            "catalog_sha256": digest(content), "registry_sha256": digest(canonical(registry)),
            "route_count": len(rows), "sample_slots": 3 * len(rows),
            "counts": dict(counts), "sources": sources}


def coverage_options(routes, retain, origin=None):
    options = {}
    for route, source in routes.items():
        if "rsshub_article_limit" not in source:
            continue
        limit = source["rsshub_article_limit"]
        if retain or route not in {POLICY_ROUTE, DIGEST_ROUTE} or type(limit) is not int or limit != 3:
            raise ValueError("unsupported RSSHub article limit")
        options[route] = COVERAGE_QUERIES[route]
    result = {"rsshub_queries": options} if options else {}
    if any("rsshub_transport" in source for source in routes.values()):
        # Only the isolated operator checkout ships this reader and its bridge.
        import spec82_rsshub_government as government
        image = json.loads(REGISTRY.read_bytes(), object_pairs_hook=unique_fields)["image"]
        route = next(iter(routes))
        if route == QBITAI_ROUTE:
            import spec82_rsshub_qbitai as qbitai
            result["rsshub_transport"] = qbitai.options(routes, retain, origin, image)
        else:
            result["rsshub_transport"] = government.options(routes, retain, origin, image)
        if route in ISOLATED_ROUTES:
            result["rsshub_queries"] = {route: COVERAGE_QUERIES[route]}
    return result


def bounded_feed_urls(binding):
    if "rsshub_queries" not in binding:
        return {}
    queries = binding["rsshub_queries"]
    if (not binding.get("coverage_policy_sha256") or "snapshot_policy_sha256" in binding
            or not isinstance(queries, dict) or not queries
            or any(route not in COVERAGE_QUERIES or query != COVERAGE_QUERIES[route]
                   for route, query in queries.items())):
        raise ValueError("invalid RSSHub query binding")
    if queries.keys() & ISOLATED_ROUTES:
        import spec82_rsshub_government as government
        transport = binding.get("rsshub_transport")
        route = next(iter(queries))
        if len(queries) != 1 or not isinstance(transport, dict) or binding.get("origin") != government.ORIGIN:
            raise ValueError("invalid RSSHub query binding")
        if route == QBITAI_ROUTE:
            import spec82_rsshub_qbitai as qbitai
            expected = dict(mode=qbitai.MODE, index=qbitai.FEED, review_sha256=qbitai.REVIEWS,
                            max_article_reads=qbitai.LIMIT, max_redirects=0)
        elif route == CAC_ROUTE:
            expected = dict(mode=government.CAC_MODE, index=government.CAC_INDEX, homepage=government.CAC_HOME,
                            review_sha256=government.CAC_REVIEWS)
        elif route == LIBRARY_ROUTE:
            expected = dict(mode=government.LIBRARY_MODE, index=government.LIBRARY_INDEX,
                            handler_input=government.LIBRARY_INPUT)
        else:
            expected = dict(mode=government.NEWS_MODE, index=government.NEWS_INDEX[route])
        if any(transport.get(k) != v for k, v in expected.items()):
            raise ValueError("invalid RSSHub query binding")
    return {route: binding["origin"] + quote(route, safe="/") + "?" + query for route, query in queries.items()}


def valid_feed_query(value, parsed, binding):
    bounded = bounded_feed_urls(binding)
    if "rsshub_transport" in binding:
        return value in bounded.values()
    if parsed.path in bounded:
        return value == bounded[parsed.path]
    return not parsed.query


def iso_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def isolated_origin(value):
    try:
        url = urlsplit(value)
        if url.scheme != "http" or url.hostname != "127.0.0.1" or url.username or url.password or url.path or url.query or url.fragment:
            raise ValueError()
        if url.port is None or not 1024 <= url.port <= 65535 or url.port in {8000, 8080, 8317}:
            raise ValueError()
        return f"http://127.0.0.1:{url.port}"
    except ValueError:
        raise ValueError("invalid_isolated_origin") from None


def publisher_url(value):
    try:
        if not isinstance(value, str) or len(value) > 2048 or any(ord(char) <= 32 for char in value) or "\\" in value:
            raise ValueError()
        url = urlsplit(value)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError()
        if url.port not in {None, 80 if url.scheme == "http" else 443} or "%" in url.hostname:
            raise ValueError()
        host = url.hostname.encode("idna").decode("ascii").lower()
        try:
            literal = ipaddress.ip_address(host)
        except ValueError:
            literal = None
        if literal is not None and not public_address(host):
            raise ValueError()
        decoded = unquote(url.path)
        # No secret-shaped/control path accepted; preserve encoded slash identity.
        if re.search(r"secret|token|password|api[_-]?key|bearer", decoded, re.I) or any(ord(char) < 32 for char in decoded) or re.search(r"%(?![0-9a-fA-F]{2})", url.path):
            raise ValueError()
        authority = f"[{host}]" if ":" in host else host
        return urlunsplit((url.scheme, authority, quote(url.path or "/", safe="/%:@-._~!$&'()*+,;="), "", ""))
    except (ValueError, UnicodeError):
        raise ValueError("unsafe_publisher_url") from None


def public_address(value):
    try:
        address = ipaddress.ip_address(value)
        return address.is_global and not (address.is_multicast or address.is_reserved or address.is_unspecified) and not (
            isinstance(address, ipaddress.IPv6Address) and (address.ipv4_mapped or address.sixtofour or address.teredo or address.scope_id))
    except ValueError:
        return False


def resolve_addresses(host, timeout):
    # A process bounds libc DNS too; no orphan DNS threads or connection-time second lookup.
    code = "import socket,json,sys; print(json.dumps(sorted({r[4][0] for r in socket.getaddrinfo(sys.argv[1],None,type=socket.SOCK_STREAM)})))"
    try:
        result = subprocess.run([sys.executable, "-c", code, host], capture_output=True, timeout=timeout, check=True)
        if len(result.stdout) > 8192:
            raise ValueError()
        return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ValueError("dns_failed") from None


def connect_address(address, port, timeout):
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    connection = socket.socket(family, socket.SOCK_STREAM)
    try:
        connection.settimeout(timeout)
        connection.connect((address, port))
        return connection
    except Exception:
        connection.close()
        raise


class BoundedResponse(http.client.HTTPResponse):
    def begin(self):
        stream = self.fp
        class HeaderReader:
            remaining = 16384
            def readline(self, limit=-1):
                value = stream.readline(min(limit, self.remaining + 1) if limit >= 0 else self.remaining + 1)
                self.remaining -= len(value)
                if self.remaining < 0:
                    raise ValueError("header_cap")
                return value
        self.fp = HeaderReader()
        try:
            super().begin()
        finally:
            self.fp = stream


class SafeHTTP:
    """Direct, serial, pinned HTTP(S); trusted offline seams are never CLI options."""
    def __init__(self, journal, origin, policy=None, *, resolve=resolve_addresses, connect=connect_address,
                 context=None, clock=time.time, monotonic=time.monotonic, sleep=time.sleep):
        self.journal = journal
        self.origin = isolated_origin(origin)
        self.policy = dict(POLICY if policy is None else policy)
        if self.policy.keys() != POLICY.keys() or self.policy['version'] != 1 or any(
                type(self.policy[key]) not in ({int, float} if key == 'timeout' else {int})
                or (self.policy[key] == 0 and key != 'max_redirects')
                or not 0 <= self.policy[key] <= upper for key, upper in POLICY.items()):
            raise ValueError("invalid_policy")
        self.resolve, self.connect = resolve, connect
        self.context = context or ssl.create_default_context()
        if not self.context.check_hostname or self.context.verify_mode != ssl.CERT_REQUIRED:
            raise ValueError("unsafe_tls_context")
        self.clock, self.monotonic, self.sleep = clock, monotonic, sleep
        self.last_phase = None

    def stopped(self):
        requests = {event["id"]: event for event in self.journal.events if event["type"] == "request"}
        finished = {event["request_id"] for event in self.journal.events if event["type"] == "response"}
        hosts = {event["host"]: event["cause"] for event in self.journal.events if event["type"] == "stop"}
        for key, event in requests.items():
            if key not in finished:
                hosts[event["host"]] = "interrupted_request"
        return hosts

    def reserve(self, host):
        while True:
            now = self.clock()
            requests = [event for event in self.journal.events if event["type"] == "request"]
            if len(requests) >= self.policy["max_requests"]:
                raise ValueError("request_cap")
            if any(event["at"] > now for event in requests):
                raise ValueError("clock_rollback")
            active = [event for event in requests if now - event["at"] < 60]
            local = [event for event in active if event["host"] == host]
            waits = []
            for records, cap in [(active, self.policy["global_per_minute"]), (local, self.policy["host_per_minute"])]:
                if len(records) >= cap:
                    waits.append(records[-int(cap)]["at"] + 60 - now)
            if not waits:
                return now
            self.sleep(max(waits) + 0.001)

    def page_target(self, parsed):
        return parsed.path or "/"

    def accept_header(self, parsed):
        return "application/rss+xml, application/atom+xml, application/xml, text/html"

    def fetch(self, value, kind, attempt_id, *, publisher=None):
        self.last_phase = "validation"
        if kind not in {"feed", "publisher_feed", "page"} or any(event.get("id") == attempt_id and event["type"] == "attempt" for event in self.journal.events):
            raise ValueError("already_attempted")
        if kind == "feed":
            parsed = urlsplit(value)
            if (value[:len(self.origin)] != self.origin or f"{parsed.scheme}://{parsed.netloc}" != self.origin
                    or parsed.fragment or not valid_feed_query(value, parsed, self.journal.events[0]["binding"])):
                raise ValueError("unsafe_feed_url")
            url = value
        else:
            url = publisher_url(value)
            if kind == "publisher_feed" and (publisher is None or url != publisher.get("discovery_url")):
                raise ValueError("publisher_not_admitted")
            if publisher is not None and not permitted(url, publisher):
                raise ValueError("publisher_not_admitted")
        self.journal.append({"type": "attempt", "id": attempt_id, "kind": kind, "url": url})
        visited = {event["url"] for event in self.journal.events if event["type"] == "request" and event["kind"] != "feed"}
        hops = 0
        while True:
            parsed = urlsplit(url)
            host = parsed.hostname
            if kind == "page" and digest(url.encode()) in self.journal.events[0]["binding"].get("discovery_url_hashes", ()):
                raise ValueError("publisher_not_admitted")
            if review_stopped(host) or host in self.stopped():
                raise ValueError("host_stopped")
            if kind != "feed" and url in visited:
                raise ValueError("page_already_requested")
            target = self.page_target(parsed) if kind == "page" else parsed.path or "/"
            if kind == "feed" and parsed.query:
                target += "?" + COVERAGE_QUERIES[unquote(parsed.path)]
            # Rate waits occur before the per-fetch network deadline begins.
            self.reserve(host)
            deadline = self.monotonic() + self.policy["timeout"] if hops == 0 else deadline
            if self.monotonic() >= deadline:
                raise ValueError("timeout")
            if kind == "feed":
                addresses = ["127.0.0.1"]
            else:
                self.last_phase = "dns"
                addresses = self.resolve(host, deadline - self.monotonic())
                if not isinstance(addresses, list) or not addresses or len(addresses) > 32 or any(not public_address(address) for address in addresses):
                    raise ValueError("non_public_address")
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            request_id = f"{attempt_id}:{hops}"
            self.journal.append({"type": "request", "id": request_id, "attempt_id": attempt_id,
                                 "kind": kind, "url": url, "host": host, "address": addresses[0], "at": self.clock()})
            visited.add(url)
            connection = None
            sock = None
            timer = None
            try:
                remaining = deadline - self.monotonic()
                if remaining <= 0:
                    raise TimeoutError()
                self.last_phase = "connect"
                sock = self.connect(addresses[0], port, remaining)
                def expire():
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    sock.close()
                timer = threading.Timer(max(0.001, deadline - self.monotonic()), expire)
                timer.daemon = True
                timer.start()
                if parsed.scheme == "https":
                    self.last_phase = "tls"
                    sock = self.context.wrap_socket(sock, server_hostname=host)
                connection = http.client.HTTPConnection(host, port, timeout=remaining)
                connection.sock = sock
                connection.response_class = BoundedResponse
                self.last_phase = "request"
                connection.request("GET", target, headers={"Host": parsed.netloc, "User-Agent": "WAG-SPEC82-Isolated-Probe/1",
                    "Accept-Encoding": "identity", "Accept": self.accept_header(parsed), "Connection": "close"})
                self.last_phase = "headers"
                response = connection.getresponse()
                headers = response.getheaders()
                if sum(len(key) + len(item) for key, item in headers) > 16384:
                    raise ValueError("header_cap")
                status = response.status
                location = response.getheader("Location")
                if status in {403, 429}:
                    body = b""
                    cause = f"http_{status}"
                elif response.getheader("Content-Encoding", "identity").lower() != "identity":
                    raise ValueError("unsupported_encoding")
                else:
                    length = response.getheader("Content-Length")
                    if length is not None and (not length.isdecimal() or int(length) > self.policy["max_bytes"]):
                        raise ValueError("byte_cap")
                    self.last_phase = "body"
                    body = response.read(int(self.policy["max_bytes"]) + 1)
                    if len(body) > self.policy["max_bytes"]:
                        raise ValueError("byte_cap")
                    if length is not None and len(body) != int(length):
                        raise ValueError("transport_error")
                    cause = None
                    if re.search(r"captcha|verify.{0,20}(?:human|browser)|cf-chl-|cloudflare|验证码|人机验证", body[:65536].decode("utf-8", errors="replace"), re.I):
                        cause = "captcha"
                    elif kind != "page" and re.search(br"<!doctype\s+html|<html\b", body[:8192], re.I):
                        cause = "html_not_feed"
                if self.monotonic() >= deadline:
                    raise TimeoutError()
                self.journal.append({"type": "response", "request_id": request_id, "status": status,
                                     "sha256": digest(body), "retrieved_at": iso_now(), "cause": cause})
                if cause:
                    self.journal.append({"type": "stop", "host": host, "cause": cause})
                    raise ValueError(cause)
                if status in {301, 302, 303, 307, 308}:
                    if hops >= self.policy["max_redirects"] or not location:
                        raise ValueError("redirect_cap")
                    # A same-origin RSSHub path can invoke a different publisher handler.
                    if kind != "page":
                        raise ValueError("unsafe_feed_redirect")
                    target = publisher_url(urljoin(url, location))
                    if publisher is not None and not permitted(target, publisher):
                        raise ValueError("publisher_not_admitted")
                    url, hops = target, hops + 1
                    continue
                if status != 200:
                    raise ValueError("http_error")
                self.last_phase = "complete"
                return {"body": body, "final_url": url, "sha256": digest(body),
                        "content_type": response.getheader("Content-Type"),
                        "retrieved_at": self.journal.events[-1]["retrieved_at"]}
            except (OSError, http.client.HTTPException) as error:
                cause = "timeout" if isinstance(error, TimeoutError) or self.monotonic() >= deadline else "tls_failed" if isinstance(error, ssl.SSLError) else "transport_error"
                self.journal.append({"type": "response", "request_id": request_id, "cause": cause})
                raise ValueError(cause) from None
            except ValueError as error:
                cause = safe_cause(error)
                if not any(event.get("request_id") == request_id and event["type"] == "response" for event in self.journal.events):
                    self.journal.append({"type": "response", "request_id": request_id, "cause": cause})
                raise ValueError(cause) from None
            finally:
                if timer:
                    timer.cancel()
                if connection:
                    connection.close()
                elif sock:
                    sock.close()


SAFE_CAUSES = {"already_attempted", "host_stopped", "page_already_requested", "request_cap", "clock_rollback",
               "timeout", "dns_failed", "non_public_address", "unsafe_publisher_url", "unsafe_feed_redirect",
               "header_cap", "byte_cap", "unsupported_encoding", "transport_error", "tls_failed", "http_403", "http_429",
               "waf_challenge_hold", "dynamic_content_url_hold",
               "captcha", "html_not_feed", "redirect_cap", "http_error", "invalid_feed", "not_feed", "empty_feed",
               "interrupted_attempt", "evidence_unavailable", "invalid_html_encoding", "publisher_not_admitted",
               "subscription_disabled", "proxy_required", "unsupported_rank_category",
               "policy_bound_feed_redirect_forbidden", "robots_review_hold", "publisher_terms_hold",
               "publisher_policy_changed",
               "invalid_bridge_message", "bridge_changed", "bridge_unavailable", "article_not_in_memory"}


def safe_cause(error):
    return str(error) if type(error) is ValueError and str(error) in SAFE_CAUSES else "probe_error"


class IsolatedHTTP:
    """An isolated feed and its authorized pages share a single audit trail."""
    def __init__(self, http, publisher, binding, route):
        import spec82_rsshub_government as government
        self.origin = http.origin
        self.http = http
        self.journal = http.journal
        self.route = route
        self.feed = bounded_feed_urls(binding).get(route)
        if route == QBITAI_ROUTE:
            import spec82_rsshub_qbitai as qbitai
            self.publisher = qbitai.Publisher(http, publisher)
        else:
            self.publisher = government.Publisher(http, publisher, route)
        self.bridge = binding["rsshub_transport"]["bridge_sha256"]
        if (not self.feed or self.origin != government.ORIGIN or binding["origin"] != self.origin
                or binding.get("catalog_kind") or "snapshot_policy_sha256" in binding
                or any(not re.fullmatch("[0-9a-f]{64}", binding.get(key, ""))
                       for key in ("coverage_policy_sha256", "selection_sha256"))):
            raise ValueError("invalid RSSHub transport binding")
        maximum = binding["rsshub_transport"]["max_requests_including_loopback"]
        http.policy = {**http.policy, "max_redirects": 0, "max_requests": min(http.policy["max_requests"], maximum)}

    def fetch(self, value, kind, attempt_id, *, publisher):
        import spec82_rsshub_government as government
        if kind == "page":
            return self.publisher.page(value)
        if kind != "feed" or value != self.feed or len(self.journal.events) != 1:
            raise ValueError("interrupted_attempt")
        self.journal.append({"type": "attempt", "id": attempt_id, "kind": "feed", "url": value})
        request_id = attempt_id + ":0"
        started = False

        def start():
            nonlocal started
            self.publisher.review()
            self.http.reserve("127.0.0.1")
            self.journal.append({"type": "request", "id": request_id, "attempt_id": attempt_id,
                                 "kind": "feed", "url": value, "host": "127.0.0.1",
                                 "address": "127.0.0.1", "at": self.http.clock()})
            started = True

        try:
            status, body = government.isolated_feed(self.bridge, start, self.publisher.request, route=self.route)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            cause = safe_cause(error) if isinstance(error, ValueError) else "bridge_unavailable"
            if started:
                self.journal.append({"type": "response", "request_id": request_id, "cause": cause})
            raise ValueError(cause) from None
        cause = None if status == 200 else f"http_{status}" if status in {403, 429} else "http_error"
        if status == 200 and re.search(br"<!doctype\s+html|<html\b", body[:8192], re.I):
            cause = "html_not_feed"
        metadata = {"sha256": digest(body), "retrieved_at": iso_now()}
        self.journal.append({"type": "response", "request_id": request_id, "status": status,
                             **metadata, "cause": cause})
        if cause:
            raise ValueError(cause)
        return {"body": body, "final_url": value, **metadata}


def run_probe(catalog, journal, http, *, node=None, snapshots=None, coverage_routes=None, health=None,
              select_pages=None):
    if snapshots is not None and coverage_routes is not None:
        raise ValueError("conflicting_retention_modes")
    routes = snapshots.routes if snapshots is not None else coverage_routes
    if routes is not None and any(not isinstance(routes.get(row["route"]), dict) for row in catalog):
        raise ValueError("unapproved_route")
    if routes is not None:
        check_direct_selection(catalog, routes)
    feeds = {event["source"]["route"]: event for event in journal.events if event["type"] == "feed"}
    pages = {event["page_url"]: event for event in journal.events if event["type"] == "page"}
    for page in list(pages.values()):
        if page.get("final_url"):
            pages.setdefault(page["final_url"], page)
    samples = {(event["route"], event["page_url"]) for event in journal.events if event["type"] == "sample"}
    binding = journal.events[0]["binding"]
    options = coverage_options(routes or {}, snapshots is not None, binding.get("origin"))
    if binding.get("rsshub_queries") != options.get("rsshub_queries"):
        raise ValueError("invalid RSSHub query binding")
    bounded = bounded_feed_urls(binding)
    if binding.get("rsshub_transport") != options.get("rsshub_transport"):
        raise ValueError("invalid RSSHub transport binding")
    if "rsshub_transport" in options:
        if catalog != binding["catalog"] or [row["route"] for row in catalog] != list(routes) or select_pages:
            raise ValueError("invalid RSSHub transport binding")
        route = next(iter(routes))
        http = IsolatedHTTP(http, routes[route], binding, route)
    discovery_urls = set(binding.get("discovery_url_hashes", ()))
    for row in catalog:
        publisher = routes[row["route"]] if routes is not None else None
        direct = binding.get("catalog_kind") == "publisher_xml"
        source_url = row["route"] if direct else http.origin + quote(row["route"], safe="/")
        if row["route"] in bounded:
            source_url = bounded[row["route"]]
        feed_id = "feed:" + digest(row["route"].encode())
        feed = feeds.get(row["route"])
        refusal = static_refusal(row, direct=direct, policy_bound=publisher is not None)
        if refusal:
            # Keep the full denominator and never resume page reads for an old feed.
            if feed is None:
                journal.append({"type": "feed", "source": row, "source_url": source_url,
                                "status": "blocked", "cause": refusal, "no_request": True, "items": []})
            continue
        if health and not health.check(row["route"], publisher):
            if feed is None:
                journal.append({"type": "feed", "source": row, "source_url": source_url,
                                "status": "blocked", "cause": "subscription_disabled", "no_request": True, "items": []})
            continue
        if feed is None:
            attempted = any(event.get("id") == feed_id and event["type"] == "attempt" for event in journal.events)
            try:
                if attempted:
                    raise ValueError("interrupted_attempt")
                response = http.fetch(source_url, "publisher_feed" if direct else "feed", feed_id, publisher=publisher)
                parsed = parse_feed(response["body"], sitemap=direct and row["group"] == "sitemap")
                if "rsshub_transport" in options:
                    http.publisher.accept_feed(parsed)
                items, rejected, links = [], 0, set()
                for item in parsed["items"]:
                    try:
                        url = publisher_url(item["page_url"])
                        if (publisher is not None and not permitted(url, publisher)) or (
                                direct and digest(url.encode()) in discovery_urls):
                            raise ValueError("publisher_not_admitted")
                    except ValueError:
                        rejected += 1
                        continue
                    if url not in links:
                        links.add(url)
                        items.append({**item, "page_url": url})
                selected = select_pages(row["route"], items) if select_pages else items[:3]
                feed = {"type": "feed", "source": row, "source_url": source_url, "status": "ok", "cause": None,
                        "final_url": response["final_url"], "sha256": response["sha256"], "retrieved_at": response["retrieved_at"],
                        "format": parsed["format"], "item_count": parsed["item_count"], "rejected_urls": rejected, "items": selected}
                if "pubdate_items" in parsed:
                    feed["pubdate_items"] = parsed["pubdate_items"]
            except ValueError as error:
                cause = safe_cause(error)
                feed = {"type": "feed", "source": row, "source_url": source_url, "status": "blocked" if cause in {"http_403", "http_429", "captcha", "html_not_feed", "host_stopped", "request_cap", "interrupted_attempt"} else "failed",
                        "cause": cause, "no_request": not any(event.get("attempt_id") == feed_id for event in journal.events), "items": []}
            if health and not feed.get("no_request") and feed["cause"] != "interrupted_attempt":
                if not health.check(row["route"], publisher, links if feed["status"] == "ok" else []):
                    raise ValueError("subscription_disabled")
            journal.append(feed)
            feeds[row["route"]] = feed
        for item in feed["items"]:
            url = item["page_url"]
            if (row["route"], url) in samples:
                continue
            page_id = "page:" + digest(url.encode())
            page = pages.get(url)
            if page is None:
                attempted = any(event.get("id") == page_id and event["type"] == "attempt" for event in journal.events)
                try:
                    if attempted:
                        raise ValueError("interrupted_attempt")
                    response = http.fetch(url, "page", page_id, publisher=publisher)
                    try:
                        html = response["body"].decode("utf-8-sig")
                    except UnicodeError:
                        raise ValueError("invalid_html_encoding") from None
                    evidence = evidence_bridge({"operation": "evaluate", "now": binding["now"], "window": binding["window"]["window"],
                        "html": html, "page_url": response["final_url"], "validated_url": response["final_url"],
                        "retrieved_at": response["retrieved_at"],
                        "feed_dates": [] if feed["format"] == "sitemap" else item["feed_dates"]}, node)
                    page = {"type": "page", "id": page_id, "page_url": url, "status": "ok", "cause": None,
                            **{key: response[key] for key in ("final_url", "sha256", "retrieved_at")}, **evidence}
                except ValueError as error:
                    if "rsshub_transport" in options:
                        http.publisher.pending.clear()
                    page = {"type": "page", "id": page_id, "page_url": url, "status": "blocked", "cause": safe_cause(error),
                            "classification": "unknown", "no_request": not any(
                                event["type"] == "request" and event["url"] == url for event in journal.events)}
                if snapshots is not None and page["status"] == "ok" and evidence["evidence"].get("reason") != "mismatched_evidence_url":
                    snapshots.save(response)
                journal.append(page)
                pages[url] = page
                if page.get("final_url"):
                    pages.setdefault(page["final_url"], page)
            journal.append({"type": "sample", "route": row["route"], "source_url": source_url, "page_url": url,
                            "page_id": page["id"], "feed_dates": item["feed_dates"]})
            samples.add((row["route"], url))
    return aggregate(journal.events, catalog)


def page_date_hit(page):
    proof = page.get("evidence")
    if (not isinstance(proof, dict) or proof.get("evidence_level") not in ("E1", "E2")
            or proof.get("status") != page["classification"] or proof.get("reason") is not None
            or type(proof.get("conflict_count")) is not int or proof["conflict_count"] != 0
            or proof.get("conflicts") != [] or proof.get("evidence_url") != page["final_url"]):
        return None
    # A calendar date can be extracted even when rolling_24h needs an instant.
    try:
        captured = clock(page["retrieved_at"])
        evaluated = clock(page["window"]["evaluated_at"])
        if clock(proof["checked_at"]) != captured:
            return None
        cutoff = min(captured, evaluated)
        day = datetime.date.fromisoformat(proof["published_on"])
        if day.isoformat() != proof["published_on"]:
            return None
        if proof["precision"] == "instant" and page["classification"] in ("verified", "out_of_window"):
            published = clock(proof["published_at"])
            if published <= cutoff and published.date() == day:
                return proof["evidence_level"]
        if (proof["precision"] == "day" and day <= cutoff.astimezone(CALENDAR_ZONE).date() and proof.get("published_at") is None
                and page["classification"] in ("unknown", "verified", "out_of_window")):
            return proof["evidence_level"]
    except (AttributeError, KeyError, OverflowError, TypeError, ValueError):
        return None
    return None


def aggregate(events, catalog):
    pages = {event["id"]: event for event in events if event["type"] == "page"}
    feeds = {event["source"]["route"]: event for event in events if event["type"] == "feed"}
    reports = []
    for row in catalog:
        observed, classifications, seen = 0, {}, set()
        causes = Counter()
        sampled = 0
        levels = {"E1": 0, "E2": 0}
        for event in events:
            if event["type"] != "sample" or event["route"] != row["route"]:
                continue
            page = pages[event["page_id"]]
            final = page.get("final_url")
            sampled += 1
            if page["status"] != "ok":
                causes["page_" + (page["cause"] or page["status"])] += 1
                continue
            if not final or final in seen:
                causes["duplicate_final_url" if final else "missing_final_url"] += 1
                continue
            seen.add(final)
            observed += 1
            label = page["classification"]
            level = page_date_hit(page)
            if level:
                levels[level] += 1
            # Verify the saved label against the run window, independently of extraction coverage.
            if label == "verified":
                window = page.get("window")
                bound = events[0]["binding"].get("window", window)
                if (not level or window != bound or window.get("window") not in ("calendar_today", "rolling_24h")
                        or not publication_in_window(page["evidence"], window["window"], clock(window["evaluated_at"]))):
                    label = "unknown"
            classifications[label] = classifications.get(label, 0) + 1
        feed = feeds.get(row["route"], {})
        remaining = 3 - sampled
        if remaining:
            if not feed:
                causes["feed_not_checked"] += remaining
            elif feed["status"] != "ok":
                causes["feed_" + (feed["cause"] or feed["status"])] += remaining
            else:
                pending = len(feed["items"]) - sampled
                if pending:
                    causes["sample_not_recorded"] += pending
                if remaining > pending:
                    causes["no_selected_link"] += remaining - pending
        reports.append({"source": row, "short_sample_causes": dict(causes), "feed_status": feed.get("status", "not_checked"), "cause": feed.get("cause"),
                        "format": feed.get("format"), "item_count": feed.get("item_count"),
                        "pubdate_items": feed.get("pubdate_items"), "rejected_urls": feed.get("rejected_urls"),
                        "page_date_hits": levels, "page_date_hit_rate": sum(levels.values()) / 3,
                        "sample_denominator": 3, "observed_unique_pages": observed, "short_samples": max(0, 3 - observed),
                        "classifications": classifications, "verified_coverage": classifications.get("verified", 0) / 3,
                        "accuracy": None})
    counts = {kind: sum(event["type"] == kind for event in events) for kind in ("attempt", "request", "response", "feed", "page", "sample", "stop")}
    return {"kind": "coverage_only_not_accuracy", "synthetic": bool(events) and events[0]["binding"].get("synthetic", False),
            "sources": reports, "sample_denominator": 3 * len(catalog), "raw_event_counts": counts,
            "observed_unique_pages": len({page["final_url"] for page in pages.values() if page["status"] == "ok"}),
            "observed_source_samples": sum(row["observed_unique_pages"] for row in reports),
            "verified_pages": sum(row["classifications"].get("verified", 0) for row in reports), "accuracy": None}


def validate_event(event, events):
    if not isinstance(event, dict):
        raise ValueError("journal_schema")
    kind = event.get("type")
    required = {
        "run": {"type", "binding"}, "attempt": {"type", "id", "kind", "url"},
        "request": {"type", "id", "attempt_id", "kind", "url", "host", "address", "at"},
        "response": {"type", "request_id", "cause"}, "stop": {"type", "host", "cause"},
        "feed": {"type", "source", "source_url", "status", "cause", "items"},
        "page": {"type", "id", "page_url", "status", "cause", "classification"},
        "sample": {"type", "route", "source_url", "page_url", "page_id", "feed_dates"},
    }
    optional = {"response": {"status", "sha256", "retrieved_at"},
                "feed": {"final_url", "sha256", "retrieved_at", "format", "item_count", "pubdate_items", "rejected_urls", "no_request"},
                "page": {"final_url", "sha256", "retrieved_at", "window", "evidence", "raw_fields", "feed_dates", "no_request"}}
    if kind not in required or not required[kind] <= event.keys() or not event.keys() <= required[kind] | optional.get(kind, set()):
        raise ValueError("journal_schema")
    if (not events) != (kind == "run"):
        raise ValueError("journal_state")
    if kind == "run":
        if not isinstance(event["binding"], dict):
            raise ValueError("journal_schema")
        return
    if "cause" in event and event["cause"] is not None and event["cause"] not in SAFE_CAUSES | {"probe_error"}:
        raise ValueError("journal_schema")
    for key in {"id", "request_id", "attempt_id", "host", "url", "route", "source_url", "page_url", "page_id"} & event.keys():
        if not isinstance(event[key], str) or not event[key] or len(event[key]) > 2048:
            raise ValueError("journal_schema")
    if kind in {"attempt", "request", "page"} and any(old["type"] == kind and old["id"] == event["id"] for old in events):
        raise ValueError("journal_state")
    if kind in {"attempt", "request"}:
        if event["kind"] not in {"feed", "publisher_feed", "page"}:
            raise ValueError("journal_schema")
        if event["kind"] != "feed" and publisher_url(event["url"]) != event["url"]:
            raise ValueError("journal_schema")
        if event["kind"] == "publisher_feed":
            binding = events[0]["binding"]
            if (binding.get("catalog_kind") != "publisher_xml" or not event["url"].startswith("https://")
                    or event["url"] not in {row["route"] for row in binding["catalog"]}):
                raise ValueError("journal_schema")
        if event["kind"] == "feed":
            url = urlsplit(event["url"])
            isolated_origin(f"{url.scheme}://{url.netloc}")
            if url.fragment or not valid_feed_query(event["url"], url, events[0]["binding"]):
                raise ValueError("journal_schema")
    if kind == "request":
        attempts = [old for old in events if old["type"] == "attempt" and old["id"] == event["attempt_id"]]
        if not attempts or attempts[0]["kind"] != event["kind"] or event["host"] != urlsplit(event["url"]).hostname:
            raise ValueError("journal_state")
        if type(event["at"]) not in {int, float} or not 0 <= event["at"] < 1e12:
            raise ValueError("journal_schema")
        if event["kind"] != "feed" and not public_address(event["address"]):
            raise ValueError("journal_schema")
        if event["kind"] == "feed" and event["address"] != "127.0.0.1":
            raise ValueError("journal_schema")
    if kind == "response":
        if not any(old["type"] == "request" and old["id"] == event["request_id"] for old in events) or any(old["type"] == "response" and old["request_id"] == event["request_id"] for old in events):
            raise ValueError("journal_state")
    if kind == "feed":
        if "pubdate_items" in event and (
                event.get("format") != "rss" or event.get("status") != "ok"
                or type(event.get("item_count")) is not int or type(event["pubdate_items"]) is not int
                or not 0 <= event["pubdate_items"] <= event["item_count"]):
            raise ValueError("journal_schema")
        if not isinstance(event["source"], dict) or set(event["source"]) != set(SOURCE_FIELDS) or not isinstance(event["items"], list) or len(event["items"]) > 3:
            raise ValueError("journal_schema")
        if any(old["type"] == "feed" and old["source"]["route"] == event["source"]["route"] for old in events):
            raise ValueError("journal_state")
        for item in event["items"]:
            if set(item) != {"page_url", "feed_dates"} or publisher_url(item["page_url"]) != item["page_url"]:
                raise ValueError("journal_schema")
    if kind == "page":
        if publisher_url(event["page_url"]) != event["page_url"] or event["classification"] not in {"verified", "claimed", "unknown", "conflicting", "out_of_window"}:
            raise ValueError("journal_schema")
    if kind in {"feed", "page"} and event["status"] not in {"ok", "blocked", "failed"}:
        raise ValueError("journal_schema")
    if kind in {"feed", "page"} and event["status"] == "ok" and "rsshub_transport" in events[0]["binding"]:
        # A cached page must be traceable to a successful upstream read. A
        # rehashed but unrelated page or synthetic feed cannot prove coverage.
        if kind == "feed":
            route = event["source"]["route"]
            attempt = "feed:" + digest(route.encode())
            url = bounded_feed_urls(events[0]["binding"]).get(route)
            if not url or event["source_url"] != url or event["source"] not in events[0]["binding"]["catalog"]:
                raise ValueError("journal_state")
            if route in ISOLATED_ROUTES:
                import spec82_rsshub_government as government
                if route == LIBRARY_ROUTE:
                    government.validate_library_feed(event, events)
                elif route == CAC_ROUTE:
                    government.validate_cac_feed(event, events)
                elif route == QBITAI_ROUTE:
                    import spec82_rsshub_qbitai as qbitai
                    qbitai.validate_feed(event, events)
                else:
                    government.validate_news_feed(event, events)
        else:
            url = event["page_url"]
            attempt = "upstream:" + digest(url.encode())
            if LIBRARY_ROUTE in events[0]["binding"].get("rsshub_queries", {}):
                import spec82_rsshub_government as government
                government.validate_library_page(event, events)
        if event.get("final_url") != url or not any(
                old["type"] == "request" and old["url"] == url and old["id"] == attempt + ":0"
                and old["attempt_id"] == attempt for old in events) or not any(
                old["type"] == "response" and old["request_id"] == attempt + ":0"
                and old["cause"] is None and old.get("status") == 200
                and old.get("sha256") == event.get("sha256") and old.get("retrieved_at") == event.get("retrieved_at")
                for old in events):
            raise ValueError("journal_state")
    if kind == "sample":
        feed = next((old for old in events if old["type"] == "feed" and old["source"]["route"] == event["route"]), None)
        prior = [old for old in events if old["type"] == "sample" and old["route"] == event["route"]]
        page = next((old for old in events if old["type"] == "page" and old["id"] == event["page_id"]), None)
        if (not feed or len(prior) >= 3 or any(old["page_url"] == event["page_url"] for old in prior)
                or not page or event["page_url"] not in (page["page_url"], page.get("final_url"))):
            raise ValueError("journal_state")
        if {"page_url": event["page_url"], "feed_dates": event["feed_dates"]} not in feed["items"] or event["source_url"] != feed["source_url"]:
            raise ValueError("journal_state")


class Journal:
    """One writer; incomplete lines or changed run identity never permit more requests."""
    def __init__(self, path, binding, *, readonly=False):
        self.path = Path(path)
        self.events = []
        self.previous = "0" * 64
        self.lock = None
        self.file = None
        try:
            if self.path.is_symlink() or self.path.with_suffix(".lock").is_symlink():
                raise ValueError("unsafe_artifact")
            self.lock = self.path.with_suffix(".lock").open("rb" if readonly else "a+b")
            self.lock.seek(0)
            if os.name == "nt":
                import msvcrt
                if self.lock.read(1) == b"":
                    if readonly:
                        raise ValueError("missing_lock_byte")
                    self.lock.write(b"0")
                    self.lock.flush()
                self.lock.seek(0)
                msvcrt.locking(self.lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if self.path.exists():
                if self.path.stat().st_size > 16 * 1024 * 1024:
                    raise ValueError("journal_too_large")
                with self.path.open("rb") as stored:
                    for line in stored:
                        if not line.endswith(b"\n"):
                            raise ValueError("journal_corrupt")
                        envelope = json.loads(line, object_pairs_hook=unique_fields)
                        event = envelope["event"]
                        expected = digest(canonical({"seq": len(self.events), "previous": self.previous, "event": event}))
                        if envelope != {"seq": len(self.events), "previous": self.previous, "event": event, "hash": expected}:
                            raise ValueError("journal_corrupt")
                        validate_event(event, self.events)
                        self.events.append(event)
                        self.previous = expected
                if not self.events or self.events[0] != {"type": "run", "binding": binding}:
                    raise ValueError("resume_mismatch")
                if not readonly:
                    self.file = self.path.open("ab")
            elif readonly:
                raise ValueError("missing_artifact")
            else:
                self.file = self.path.open("xb")
                self.append({"type": "run", "binding": binding})
        except Exception:
            self.close()
            raise ValueError("journal_unavailable_or_mismatch") from None

    def append(self, event):
        if self.file is None:
            raise ValueError("journal_closed")
        validate_event(event, self.events)
        if len(self.events) >= 3000:
            raise ValueError("journal_event_cap")
        payload = {"seq": len(self.events), "previous": self.previous, "event": event}
        checksum = digest(canonical(payload))
        line = canonical({**payload, "hash": checksum}) + b"\n"
        if len(line) > 512 * 1024:
            raise ValueError("event_too_large")
        try:
            self.file.write(line)
            self.file.flush()
            os.fsync(self.file.fileno())
        except BaseException:
            self.close()
            raise ValueError("journal_write_failed") from None
        self.events.append(event)
        self.previous = checksum

    def close(self):
        if self.file:
            self.file.close()
            self.file = None
        if self.lock:
            self.lock.close()
            self.lock = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def make_binding(catalog_path, origin, now, window, *, publisher_rows=None):
    content = Path(catalog_path).read_bytes()
    rows = parse_catalog(content) if publisher_rows is None else publisher_rows
    resolved = evidence_bridge({"operation": "window", "now": now, "window": window})
    implementation = ["scripts/spec82-subscription-probe.py", "scripts/spec82_snapshot_batch.py", "scripts/spec82_index.py",
                      "scripts/spec82_subscription_health.py", "scripts/spec82-rsshub-registry.json",
                      "gateway/spec82-subscription-evidence.mjs",
                      "gateway/spec82-page-identity.mjs",
                      "gateway/evidence-metadata.mjs", "gateway/spec82-evidence.mjs", "gateway/news-verified.mjs"]
    return {"version": 1, "synthetic": False, "catalog_sha256": digest(content),
            **({"catalog_kind": "publisher_xml"} if publisher_rows is not None else {}),
            "catalog": rows, "origin": isolated_origin(origin), "now": resolved["evaluated_at"], "window": resolved,
            "policy": POLICY, "implementation": {
                path: digest((GATEWAY / Path(path).name if path.startswith("gateway/") else ROOT / path).read_bytes())
                for path in implementation},
            "operator_robots_terms_approved": True}


def check_direct_selection(rows, routes):
    # Legacy one-shot policies express approval by inclusion. Explicit scheduling
    # restrictions still apply when the same policy is used for a manual sample.
    for row in rows:
        entry = routes.get(row["route"])
        if entry is None:
            continue
        if (entry.get("enabled", True) is not True or entry.get("proxy", False) is not False
                or row["note"] == "走代理"):
            raise ValueError("source unavailable for direct sampling")


def preview(catalog, origin, policy, retain):
    content = catalog.read_bytes()
    rows = parse_catalog(content)
    origin = isolated_origin(origin)
    checksum = digest(content)
    routes, _, approval = read_policy(policy, rows, origin=origin, catalog_sha256=checksum)
    check_direct_selection(rows, routes)
    return selection_report(rows, origin, checksum, routes, approval, retain)


def selection_report(rows, origin, checksum, routes, approval, retain):
    selected = [{"route": row["route"], "source_id": entry["source_id"], "host": entry["host"],
                 "tier": entry["tier"], "catalog_tier": row["tier"], "publisher": entry["publisher"]}
                for row in rows if (entry := routes.get(row["route"]))]
    registry = reviewed_registry(rows)
    reference = {"image": registry["image"], "routes": {
        route: {**registry["routes"][route], "handler_notes": HANDLER_NOTES.get(route, [])}
        for route in routes}}
    report = {"schema": "wag.spec82.subscription-preview.v1", "origin": origin, "catalog_sha256": checksum,
              "offline_registry": reference,
              "policy_sha256": approval, "retain_html": retain, "routes": selected,
              "feed_count": len(selected), "sample_slots": 3 * len(selected),
              "probe_limits": POLICY, "upstream_requests": None, **coverage_options(routes, retain, origin)}
    if "rsshub_transport" in report:
        maximum = report["rsshub_transport"]["max_requests_including_loopback"]
        report.update(probe_limits={**POLICY, "max_redirects": 0, "max_requests": maximum},
                      upstream_requests=maximum - 1)
    return {**report, "selection_sha256": digest(canonical(report))}


def bind_selection(binding, path, policy_path, retain, selection, direct):
    if os.name != "posix":
        raise ValueError("snapshot handoff requires a private POSIX spool")
    private_directory(path.parent)
    routes, sources, approval = read_policy(policy_path, binding["catalog"], origin=binding["origin"],
                                             catalog_sha256=binding["catalog_sha256"])
    binding.update(coverage_options(routes, retain, binding["origin"]))
    if "rsshub_transport" in binding and not selection:
        raise ValueError("selection required for isolated RSSHub")
    if direct:
        check_direct_selection(binding["catalog"], routes)
    if selection is not None:
        report = selection_report(binding["catalog"], binding["origin"], binding["catalog_sha256"],
                                  routes, approval, retain)
        if report["selection_sha256"] != selection:
            raise ValueError("selection changed")
        if "rsshub_transport" in binding:
            if binding["rsshub_transport"] != report["rsshub_transport"]:
                raise ValueError("selection changed")
            binding.update(selection_sha256=selection, policy=report["probe_limits"])
    binding["snapshot_policy_sha256" if retain else "coverage_policy_sha256"] = approval
    binding["catalog"] = [row for row in binding["catalog"] if row["route"] in routes]
    return routes, sources


def first_pass_part(journal, binding, routes, selection, retain):
    pages = set()
    for event in journal.events:
        if event["type"] == "feed" and event["source"] not in binding["catalog"]:
            raise ValueError("unselected feed")
        if event["type"] == "page" and event["status"] == "ok":
            pages.add(event["final_url"])
    receipt = {"journal_head": journal.previous, "selection_sha256": selection,
               "retain_html": retain, "now": binding["now"], "routes": sorted(routes)}
    return routes, receipt, aggregate(journal.events, binding["catalog"]), pages


def first_pass_parts(args, checksum):
    for retain, batches in ((False, args.coverage_batch), (True, args.snapshot_batch)):
        for artifact, policy, now, selection in batches:
            path = Path(artifact).absolute()
            if path.suffix != ".jsonl" or not path.is_file() or path.resolve().is_relative_to(ROOT.resolve()):
                raise ValueError("invalid_artifact")
            binding = make_binding(args.catalog, args.origin, now, args.window)
            if binding["catalog_sha256"] != checksum:
                raise ValueError("catalog changed")
            routes, _ = bind_selection(binding, path, policy, retain, selection, True)
            with Journal(path, binding, readonly=True) as journal:
                part = first_pass_part(journal, binding, routes, selection, retain)
            yield part


def first_pass(args):
    """Recompute disjoint selections, keeping the complete catalog denominator."""
    content = args.catalog.read_bytes()
    catalog, checksum = parse_catalog(content), digest(content)
    return summarize_first_pass(catalog, checksum, first_pass_parts(args, checksum))


def summarize_first_pass(catalog, checksum, parts):
    report = aggregate([], catalog)
    by_route = {row["source"]["route"]: row for row in report["sources"]}
    selected, pages, receipts = {}, set(), []
    for routes, receipt, subset, urls in parts:
        if selected.keys() & routes.keys():
            raise ValueError("repeated first-pass route")
        selected.update(routes)
        validate_source_identities(selected)
        pages.update(urls)
        receipts.append(receipt)
        for row in subset["sources"]:
            by_route[row["source"]["route"]].update(row)
        for key, count in subset["raw_event_counts"].items():
            report["raw_event_counts"][key] += count
        for key in ("observed_source_samples", "verified_pages"):
            report[key] += subset[key]
    hits = {level: sum(row["page_date_hits"][level] for row in report["sources"]) for level in ("E1", "E2")}
    causes = Counter()
    for row in report["sources"]:
        causes.update(row["short_sample_causes"])
    if sum(causes.values()) + report["observed_source_samples"] != report["sample_denominator"]:
        raise ValueError("inconsistent sample accounting")
    report.update(schema="wag.spec82.subscription-first-pass.v1", catalog_sha256=checksum,
                  short_sample_causes=dict(causes),
                  page_date_hits=hits, page_date_hit_rate=sum(hits.values()) / report["sample_denominator"],
                  batches=receipts, selected_routes=len(selected), observed_unique_pages=len(pages),
                  unchecked_routes=[route for route, row in by_route.items() if row["feed_status"] == "not_checked"])
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="Isolated SPEC82 coverage only; no retries, no accuracy claim.")
    parser.add_argument("operation", choices=["run", "aggregate", "preview", "first-pass", "preflight"])
    for mode in ("coverage", "snapshot"):
        parser.add_argument("--" + mode + "-batch", action="append", default=[], nargs=4,
                            metavar=("JOURNAL", "POLICY", "NOW", "SELECTION_SHA256"))
    parser.add_argument("--artifact")
    parser.add_argument("--origin", help="Required for every operation except offline preflight.")
    parser.add_argument("--now", help="Fixed ISO clock; reuse exactly on resume.")
    parser.add_argument("--window", choices=["rolling_24h", "calendar_today"])
    parser.add_argument("--operator-approved", action="store_true", help="Explicit isolated-origin ownership and robots/terms approval.")
    parser.add_argument("--catalog", type=Path, default=ROOT / "docs/subscription-validation-20261013.json")
    parser.add_argument("--selection-sha256", help="Require this exact reviewed preview before opening the journal.")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--snapshot-policy", type=Path, help="Admitted routes and publishers for a private index batch.")
    selection.add_argument("--coverage-policy", type=Path, help="Admitted routes and publishers without HTML retention.")
    args = parser.parse_args(argv)
    try:
        policy_path = args.snapshot_policy or args.coverage_policy
        if args.operation == "preflight":
            if (args.origin is not None or policy_path or args.window is not None
                    or args.now is not None or args.artifact is not None
                    or args.selection_sha256 is not None or args.operator_approved
                    or args.coverage_batch or args.snapshot_batch):
                raise ValueError("preflight accepts only the catalog")
            sys.stdout.buffer.write(canonical(preflight(args.catalog)) + b"\n")
            return 0
        if not args.origin:
            parser.error("--origin is required")
        args.window = args.window or "rolling_24h"
        if args.operation == "first-pass" or args.coverage_batch or args.snapshot_batch:
            if (args.operation != "first-pass" or not (args.coverage_batch or args.snapshot_batch)
                    or policy_path or args.artifact or args.operator_approved or args.now or args.selection_sha256):
                raise ValueError("invalid first-pass arguments")
            sys.stdout.buffer.write(canonical(first_pass(args)) + b"\n")
            return 0
        if args.selection_sha256 is not None and (not policy_path or args.operation == "preview"):
            raise ValueError("selection digest needs a policy-bound run or aggregate")
        if args.operation == "preview":
            if not policy_path or args.artifact or args.now or args.operator_approved:
                raise ValueError("preview requires only source configuration")
            report = preview(args.catalog, args.origin, policy_path, bool(args.snapshot_policy))
            sys.stdout.buffer.write(canonical(report) + b"\n")
            return 0
        if not args.artifact or not args.now:
            raise ValueError("missing run binding")
        path = Path(args.artifact).absolute()
        if path.suffix != ".jsonl" or not path.parent.is_dir() or path.resolve().is_relative_to(ROOT.resolve()):
            raise ValueError("invalid_artifact")
        if args.operation == "run" and not args.operator_approved:
            raise ValueError("operator_approval_required")
        if args.operation == "aggregate" and not path.is_file():
            raise ValueError("missing_artifact")
        binding = make_binding(args.catalog, args.origin, args.now, args.window)
        snapshots = None
        if policy_path:
            routes, sources = bind_selection(binding, path, policy_path, bool(args.snapshot_policy),
                                             args.selection_sha256, args.operation == "run")
        with Journal(path, binding, readonly=args.operation == "aggregate") as journal, ExitStack() as stack:
            if args.operation == "run":
                health = stack.enter_context(closing(SubscriptionHealth(path.parent))) if policy_path else None
                if args.snapshot_policy:
                    snapshots = SnapshotBatch(path, routes, sources)
                report = run_probe(binding["catalog"], journal, SafeHTTP(journal, binding["origin"]), snapshots=snapshots,
                                   coverage_routes=routes if args.coverage_policy else None, health=health)
                if snapshots is not None:
                    report["snapshot_batch"] = snapshots.export(journal.events, lambda html, url, source: evidence_bridge({
                        "operation": "snapshot_article", "now": binding["now"], "window": args.window,
                        "html": html, "url": url, "selector": source.get("body_selector", "article, main"),
                        "title_selector": source.get("title_selector"),
                        "cluster_title_selector": source.get("cluster_title_selector")}))
            else:
                report = aggregate(journal.events, binding["catalog"])
        sys.stdout.buffer.write(canonical(report) + b"\n")
        return 0
    except KeyboardInterrupt:
        sys.stderr.write("subscription_probe_interrupted_resume_same_binding\n")
        return 130
    except Exception:
        # Never echo CLI URLs, raw exception causes, response headers or HTML.
        sys.stderr.write("subscription_probe_failed_closed\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
