"""Build private SPEC142 date targets from a pinned Tranco list without exporting ranks."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit


INVENTORY_SCHEMA = "wag.spec82.rsshub.handler-host-inventory.v1"
RECEIPT_SCHEMA = "wag.spec142.ranked-host-sample.v1"
HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
                  r"(?:[a-z]{2,63}|xn--[a-z0-9](?:[a-z0-9-]{0,57}[a-z0-9])?)\Z")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def decode(raw):
    def unique(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("duplicate JSON key")
        return value
    return json.loads(raw, object_pairs_hook=unique)


def publisher_host(value):
    if not isinstance(value, str) or not value or any(c.isspace() for c in value):
        raise ValueError("invalid publisher host")
    parsed = urlsplit(value if "://" in value else "//" + value)
    host = (parsed.hostname or "").lower().removesuffix(".").removeprefix("www.")
    if (parsed.username is not None or parsed.password is not None or ":" in parsed.netloc or parsed.scheme not in ("", "http", "https")
            or not HOST.fullmatch(host)):
        raise ValueError("invalid publisher host")
    return host


def candidate_hosts(inventory):
    if (not isinstance(inventory, dict) or inventory.get("schema") != INVENTORY_SCHEMA
            or not isinstance(inventory.get("routes"), list)
            or inventory.get("route_count") != len(inventory["routes"])):
        raise ValueError("invalid pinned publisher inventory")
    routes = set()
    hosts = {}
    for row in inventory["routes"]:
        if not isinstance(row, dict) or not isinstance(row.get("route"), str):
            raise ValueError("invalid publisher inventory row")
        route = row["route"]
        if not route.startswith("/") or route in routes:
            raise ValueError("duplicate or invalid publisher route")
        routes.add(route)
        host = publisher_host(row.get("publisher_url"))
        hosts.setdefault(host, set()).add(route)
    return routes, hosts


INVENTORY_SHA = "8c8e837f14b432eb48cfd85363950229c422d7af0f3da92f58aac39b7dcec5ab"
RANKING_SHA = "979519fc3eea1f1f42606e97da383dfff8457267c6c965f03ac700078d19beab"
PLACEHOLDERS = {"_wildcard_.ws", "_wildcard_.xn--fiqs8s"}


def select(inventory_raw, ranking_raw):
    routes, hosts = candidate_hosts(decode(inventory_raw))
    matched = []
    seen = set()
    for rank, row in enumerate(csv.reader(ranking_raw.decode("utf-8").splitlines(), strict=True), 1):
        if len(row) != 2 or row[0] != str(rank) or row[1] in seen:
            raise ValueError("invalid ranking sequence")
        name = row[1]
        seen.add(name)
        if name in PLACEHOLDERS:
            continue
        if not HOST.fullmatch(name):
            raise ValueError("invalid ranking domain")
        if name in hosts and name != "mp.weixin.qq.com":
            matched.append(name)
    if len(matched) < 50:
        raise ValueError("insufficient ranked publishers")
    # Preserve cohort membership without exporting the ranking order.
    targets = (json.dumps(sorted(matched[:50]), indent=2) + "\n").encode()
    return targets, {
        "schema": RECEIPT_SCHEMA,
        "inventory_lf_sha256": digest(inventory_raw),
        "inventory_route_count": len(routes),
        "candidate_host_count": len(hosts),
        "eligible_ranked_candidates": len(matched),
        "ranking_rows": len(seen),
        "excluded_placeholders": len(seen & PLACEHOLDERS),
        "target_count": 50,
        "target_hosts_sha256": digest(targets),
        "rank_source_sha256": digest(ranking_raw),
    }


def build(inventory, ranking, output):
    inventory_raw = inventory.read_bytes().replace(b"\r\n", b"\n")
    ranking_raw = ranking.read_bytes()
    if digest(inventory_raw) != INVENTORY_SHA or digest(ranking_raw) != RANKING_SHA:
        raise ValueError("unexpected sample input")
    targets, receipt = select(inventory_raw, ranking_raw)
    with os.fdopen(os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
                           0o600), "wb") as stream:
        stream.write(targets)
    return dict(receipt, rank_list_id="X8LJN", rank_list_date="2026-12-27",
                rank_source_url="https://tranco-list.eu/download/X8LJN/1000000")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ranking", type=Path, required=True)
    parser.add_argument("--private-targets", type=Path, required=True)
    args = parser.parse_args()
    inventory = Path(__file__).resolve().parents[1] / "docs/spec82-rsshub-handler-host-inventory-20261228.json"
    try:
        print(json.dumps(build(inventory, args.ranking, args.private_targets), indent=2))
    except (ValueError, OSError, csv.Error):
        parser.exit(1, "Cannot verify ranked host selection or create private targets.\n")
