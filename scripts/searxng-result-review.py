"""Read one protected SearXNG JSON response from stdin without making requests.

Pass the expected engine and a new private output path in a restricted directory.
Only counts and a receipt digest appear on stdout. Exit 2 means stop for review.
An exact phrase match is diagnostic only and never establishes relevance.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

from spec82_protection import protection_status


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("ambiguous response")
    return obj


def needs_link_review(url):
    try:
        link = urlsplit(url)
        return (link.scheme not in ("http", "https") or not link.hostname
                or (link.hostname in ("google.com", "www.google.com") and link.path == "/url"))
    except ValueError:
        return True


def record(raw, engine, path):
    body = json.loads(raw, object_pairs_hook=unique)
    query = body["query"]
    if not isinstance(query, str) or not query.strip() or not isinstance(body["results"], list):
        raise ValueError("invalid response")
    status = protection_status(body)
    entries = body["outbound_protection"]["engines"]
    if (not status or len(entries) != 1 or entries[0]["engine"] != engine
            or entries[0]["category"] != "general"):
        raise ValueError("not a single protected general engine")
    rows = []
    for rank, item in enumerate(body["results"], 1):
        row = {key: item.get(key) for key in ("url", "title", "content", "engine")}
        if (not all(v is None or isinstance(v, str) for v in row.values())
                or not row["url"] or row["engine"] != engine
                or ("engines" in item and item["engines"] != [engine])):
            raise ValueError("ambiguous attribution")
        rows.append(dict(row, rank=rank, relevant=None))
    receipt = {"schema": "wag.searxng.private-review.v1", "response_sha256": hashlib.sha256(raw).hexdigest(),
               "query": query, "results": rows, "outbound_protection": body["outbound_protection"]}
    data = json.dumps(receipt, ensure_ascii=False, allow_nan=False).encode()
    with open(path, "xb", opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    titles = sum(query in (row["title"] or "") for row in rows)
    snippets = sum(query in (row["content"] or "") for row in rows)
    entry = entries[0]
    stop = (status != "complete" or entry["outcome"] != "ok" or entry["deadline_exceeded"]
            or body.get("unresponsive_engines") != [] or not titles
            or not entry["http_attempts"] or entry["http_attempts"] > entry["reservations"]
            or not entry["result_count"] or any(needs_link_review(row["url"]) for row in rows))
    return dict(results=len(rows), title_matches=titles, snippet_matches=snippets, stop=stop,
                review_sha256=hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        limit = 4 * 1024 * 1024
        payload = sys.stdin.buffer.read(limit + 1)
        if len(payload) > limit:
            raise ValueError("oversize response")
        summary = record(payload, args.engine, args.output)
    except (AttributeError, KeyError, OSError, OverflowError, RecursionError, TypeError, ValueError):
        parser.exit(2, "Stopped. Cannot record a private single-engine review.\n")
    print(json.dumps(summary))
    sys.exit(2 if summary["stop"] else 0)
