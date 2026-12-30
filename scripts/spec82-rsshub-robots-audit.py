#!/usr/bin/env python3
"""Collect bounded host-root robots observations for the pinned RSSHub queue.

This command reads only ``/robots.txt`` and never invokes an RSSHub route,
article URL, or feed. Its output is evidence for review, not source permission
or admission. Redirects are recorded without following them.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
QUEUE_PATH = ROOT / "docs/spec82-rsshub-unobserved-handler-hosts-20261228.json"
MAP_PATH = ROOT / "docs/spec82-rsshub-source-map-20261228.json"
USER_AGENT = "WAG-Source-Review/0.1"
MAX_BODY_BYTES = 1_000_000
HOST_RE = re.compile(r"^(?=.{1,253}$)[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$", re.I)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def canonical_digest(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def parse_groups(text):
    groups = []
    agents = []
    rules = []

    def finish():
        nonlocal agents, rules
        if agents:
            groups.append({"agents": agents, "rules": rules})
        agents, rules = [], []

    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if rules:
                finish()
            if value:
                agents.append(value)
        elif key in ("allow", "disallow") and agents:
            rules.append({"directive": key, "value": value})
    finish()
    return groups


def _read_response(response):
    body = response.read(MAX_BODY_BYTES + 1)
    if len(body) > MAX_BODY_BYTES:
        return body[:MAX_BODY_BYTES], True
    return body, False


def fetch_robots(host, opener=None, timeout=10):
    if not isinstance(host, str) or not HOST_RE.fullmatch(host) or ".." in host:
        return {"status": None, "outcome": "invalid_host", "redirect_location": None,
                "bytes": 0, "robots_sha256": None, "groups": [], "error": "invalid_host"}
    opener = opener or build_opener(NoRedirect())
    request = Request(f"https://{host}/robots.txt", headers={"User-Agent": USER_AGENT})
    response = None
    try:
        response = opener.open(request, timeout=timeout)
        status = response.getcode()
        headers = response.headers
    except HTTPError as error:
        response = error
        status = error.code
        headers = error.headers
    except (URLError, TimeoutError, OSError) as error:
        return {"status": None, "outcome": "transport_error_unresolved", "redirect_location": None,
                "bytes": 0, "robots_sha256": None, "groups": [],
                "error": type(error).__name__}

    try:
        body, truncated = _read_response(response)
    finally:
        response.close()
    location = headers.get("Location") if headers else None
    result = {
        "status": status,
        "outcome": ("redirect_not_followed" if 300 <= status < 400 else
                    "rules_retrieved_route_path_not_assessed" if status == 200 else
                    "robots_not_found_no_permission_inferred" if status == 404 else
                    "http_error_unresolved"),
        "redirect_location": location,
        "bytes": len(body),
        "robots_sha256": hashlib.sha256(body).hexdigest() if body else None,
        "groups": parse_groups(body.decode("utf-8", "replace")) if status == 200 else [],
    }
    if truncated:
        result["body_truncated"] = True
        result["outcome"] = "body_too_large_unresolved"
        result["groups"] = []
    content_type = headers.get("Content-Type") if headers else None
    if content_type:
        result["content_type"] = content_type
    return result


def build_report(queue, source_map, start_index=0, limit=None, delay_seconds=1.0,
                 fetch=fetch_robots, sleep=time.sleep):
    if queue.get("source_map_sha256") != canonical_digest(MAP_PATH):
        raise ValueError("review queue is not bound to the current source map")
    hosts = [row for row in queue["hosts"] if row.get("review_class") == "publisher_or_upstream_host"]
    selected = hosts[start_index:] if limit is None else hosts[start_index:start_index + limit]
    observations = []
    for index, row in enumerate(selected):
        observed = fetch(row["host"])
        observations.append({
            **observed,
            "publisher_host": row["host"],
            "routes": row["routes"],
            "handler_sources": row["handler_sources"],
            "route_path_decision": "not_assessed_actual_handler_source_urls_required",
            "terms_status": "not_reviewed",
            "admission_status": "disabled",
            "policy_scope": "publisher_host_root_only",
        })
        if index + 1 < len(selected) and delay_seconds > 0:
            sleep(delay_seconds)
    return {
        "schema": "wag.spec82.rsshub.handler-robots-audit.v1",
        "reviewed_on_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_commit": queue["source_commit"],
        "source_map_sha256": queue["source_map_sha256"],
        "source_map_rsshub_commit": source_map["rsshub_commit"],
        "queue_host_count": len(hosts),
        "selected_start_index": start_index,
        "selected_host_count": len(selected),
        "request_scope": "One serial HTTPS GET /robots.txt per selected literal handler host. Redirects are not followed. No feed, article, RSSHub route, production service or shared proxy is contacted.",
        "request_user_agent": USER_AGENT,
        "all_routes_remain_disabled": True,
        "permission_status": "robots_observations_only_no_terms_decision_no_source_admitted",
        "hosts": observations,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-index", type=int, default=0)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--delay-seconds", type=float, default=1.0)
    parser.add_argument("--timeout-seconds", type=float, default=10.0)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if args.start_index < 0 or args.limit is not None and args.limit < 0:
        parser.error("start index and limit must be non-negative")
    if args.delay_seconds < 0 or args.timeout_seconds <= 0:
        parser.error("delay must be non-negative and timeout must be positive")
    queue = json.loads(QUEUE_PATH.read_text(encoding="utf-8"))
    source_map = json.loads(MAP_PATH.read_text(encoding="utf-8"))
    report = build_report(queue, source_map, args.start_index, args.limit,
                          args.delay_seconds,
                          fetch=lambda host: fetch_robots(host, timeout=args.timeout_seconds))
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
