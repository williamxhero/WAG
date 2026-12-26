"""Rank verified publisher hosts for operator review. Never edits a subscription."""
import argparse
from contextlib import closing
import sqlite3
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

from spec82_snapshot_batch import validate_source_identities
from spec82_subscription_health import SubscriptionHealth


def normalize(host):
    host = host.lower().removesuffix(".").removeprefix("www.")
    if (len(host) > 253 or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}", host)
            or host.split(".")[-1] in {"local", "internal", "localhost", "invalid", "test", "example", "onion"}):
        raise ValueError("invalid publisher")
    return host


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate field")
    return result


def candidates(stream, month, policy, minimum):
    if minimum < 2:
        raise ValueError("minimum")
    # Use the actual subscription registry, not the disabled candidate catalog.
    raw_policy = policy.read_bytes()
    data = json.loads(raw_policy, object_pairs_hook=unique)
    routes = data["routes"]
    if type(data["version"]) is not int or data["version"] != 1 or not isinstance(routes, dict) or len(routes) > 300:
        raise ValueError("invalid registry")
    policy_hash = hashlib.sha256(raw_policy).hexdigest()
    validate_source_identities(routes)
    subscribed = {normalize(row["host"]) for row in routes.values()}
    counts, searches, audit_digest = publisher_counts(stream, month)
    ranked = sorted(((host, hits) for host, hits in counts.items() if host not in subscribed and hits >= minimum),
                    key=lambda row: (-row[1], row[0]))
    room = 300 - len(routes)
    return {"schema": "wag.spec82.subscription-candidates.v1", "utc_month": month,
            "audit_sha256": audit_digest, "subscriptions_sha256": policy_hash,
            "observed_searches": searches, "minimum_searches": minimum, "subscriptions": len(routes),
            "available_slots": room, "omitted_for_capacity": max(0, len(ranked) - room),
            "requires_confirmation": True,
            "candidates": [{"host": host, "searches": hits} for host, hits in ranked[:room]]}


def publisher_counts(stream, month):
    if (not re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", month)
            or month >= datetime.now(timezone.utc).strftime("%Y-%m")):
        raise ValueError("invalid or open month")
    counts = Counter()
    traces = {}
    digest = hashlib.sha256()
    for raw in stream:
        digest.update(raw)
        if not raw.strip() or not raw.lstrip().startswith(b"{"):
            continue
        event = json.loads(raw, object_pairs_hook=unique)
        if event.get("tool") != "web_search" or event.get("outcome") != "ok":
            continue
        sample = event.get("verified_sources")
        if sample is None or sample["month"] != month:
            continue
        trace = event["trace_id"]
        hosts = sample["hosts"]
        if (not isinstance(trace, str) or not re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", trace)
                or not isinstance(hosts, list)):
            raise ValueError("invalid audit row")
        distinct = frozenset(normalize(host) for host in hosts)
        if trace in traces:
            if distinct != traces[trace]:
                raise ValueError("conflicting audit rows")
            continue
        traces[trace] = distinct
        counts.update(distinct)
    if not traces:
        raise ValueError("no monthly audit evidence")
    return counts, len(traces), digest.hexdigest()


def date_targets(stream, month):
    counts, searches, digest = publisher_counts(stream, month)
    ranked = sorted(counts, key=lambda host: (-counts[host], host))
    if len(ranked) < 50:
        raise ValueError("fewer than 50 observed publishers")
    return {"schema": "wag.spec82.date-targets.v1", "utc_month": month,
            "audit_sha256": digest, "observed_searches": searches,
            "distinct_hosts": len(counts), "hosts": ranked[:50],
            "searches": [counts[host] for host in ranked[:50]]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path)
    parser.add_argument("--date-targets", action="store_true",
                        help="Rank the 50 most frequent verified hosts, including existing subscriptions.")
    parser.add_argument("--subscriptions", type=Path)
    parser.add_argument("--health-directory", type=Path)
    parser.add_argument("--month", required=True)
    parser.add_argument("--minimum-searches", type=int)
    args = parser.parse_args()
    try:
        report = {"schema": "wag.spec82.subscription-health.v1", "utc_month": args.month}
        if args.date_targets:
            if not args.audit or args.subscriptions or args.minimum_searches is not None or args.health_directory:
                raise ValueError("date targets require only month and audit")
            with args.audit.open("rb") as stream:
                report = date_targets(stream, args.month)
        elif args.audit or args.subscriptions or args.minimum_searches is not None:
            if not (args.audit and args.subscriptions and args.minimum_searches):
                raise ValueError("incomplete audit arguments")
            with args.audit.open("rb") as stream:
                report = candidates(stream, args.month, args.subscriptions, args.minimum_searches)
        elif not args.health_directory:
            raise ValueError("missing evidence")
        if args.health_directory:
            if not re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", args.month) or args.month >= datetime.now(timezone.utc).strftime("%Y-%m"):
                raise ValueError("invalid or open month")
            with closing(SubscriptionHealth(args.health_directory, readonly=True)) as health:
                report["auto_disabled"] = health.monthly(args.month)
        print(json.dumps(report))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, sqlite3.Error):
        parser.exit(1, "Cannot verify monthly audit or subscription registry.\n")
