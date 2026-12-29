"""Replay a fixed relevance and reprint plan against the read-only SPEC82 index."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, timedelta, timezone
import hashlib
import json
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from urllib.parse import urlsplit

from spec82_index import OfflineIndex, clock, timestamp
from spec82_query_expansion import expand_query_forms, load_expansion


SEARCH = Path(__file__).with_name("spec82-index-search.py")
CATEGORIES = {"general", "news", "strict_day", "long_tail", "platform"}
WINDOWS = {"rolling_24h", "calendar_today"}
CLUSTER_STATUSES = {"verified", "claimed", "unknown", "out_of_window"}
# Matches the calendar_today civil day in gateway/news-verified.mjs.
CALENDAR_ZONE = timezone(timedelta(hours=8))


def is_http_url(value):
    if not isinstance(value, str) or any(char.isspace() for char in value):
        return False
    try:
        url = urlsplit(value)
        return url.scheme in ("http", "https") and bool(url.hostname) and url.username is None
    except ValueError:
        return False


def labelled_reprint_groups(checks):
    """Use only the plan's positive labels to link known reprints."""
    parents = {}

    def representative(url):
        while url != parents[url]:
            parents[url] = parents[parents[url]]
            url = parents[url]
        return url

    for check in checks:
        if not check["together"]:
            continue
        left, right = check["left"], check["right"]
        for url in (left, right):
            parents.setdefault(url, url)
        parents[representative(right)] = representative(left)
    groups = {url: representative(url) for url in parents}
    if any(not check["together"] and check["left"] in groups
           and groups[check["left"]] == groups.get(check["right"]) for check in checks):
        raise ValueError("contradictory reprint labels")
    return groups


def validate_plan(queries):
    ids = set()
    texts = set()
    for row in queries:
        query = " ".join(row["query"].casefold().split())
        strict_window = row.get("window", "rolling_24h") if row["category"] == "strict_day" else None
        query_key = (query, strict_window, row.get("source"))
        identity = row["id"]
        if not isinstance(identity, str) or not identity or identity in ids or not query or query_key in texts:
            raise ValueError("query IDs and effective queries must be distinct")
        ids.add(identity)
        texts.add(query_key)
        if row["category"] not in CATEGORIES or row.get("window", "rolling_24h") not in WINDOWS:
            raise ValueError("unknown query category or date window")
        if not isinstance(row["language"], str) or not row["language"].strip():
            raise ValueError("query language is required")
        if not isinstance(row["expected"], list):
            raise ValueError("relevance labels must be a list")
        urls = [item["url"] for item in row["expected"]]
        if not all(map(is_http_url, urls)) or len(set(urls)) != len(urls):
            raise ValueError("expected result URLs must be distinct HTTP(S) canonical URLs")
        if row["category"] == "strict_day":
            for item in row["expected"]:
                if date.fromisoformat(item["published_on"]).isoformat() != item["published_on"]:
                    raise ValueError("strict labels require ISO reference dates")
        if "reference_clock" in row:
            if strict_window != "calendar_today" or not isinstance(row["reference_clock"], str):
                raise ValueError("reference_clock requires a strict calendar_today query")
            reference_date = clock(row["reference_clock"]).astimezone(CALENDAR_ZONE).date().isoformat()
            if any(item["published_on"] != reference_date for item in row["expected"]):
                raise ValueError("strict labels must match the reference clock's civil day")
        pairs = set()
        for check in row.get("reprints", []):
            if not is_http_url(check["left"]) or not is_http_url(check["right"]):
                raise ValueError("reprint labels require HTTP(S) URLs")
            pair = tuple(sorted((check["left"], check["right"])))
            if pair[0] == pair[1] or pair in pairs or type(check["together"]) is not bool:
                raise ValueError("invalid or repeated labeled reprint pair")
            pairs.add(pair)
        labelled_reprint_groups(row.get("reprints", []))
    if not ids:
        raise ValueError("the plan must contain queries")


def run_query(query, database, publishers, now, expansion_options):
    command = [sys.executable, str(SEARCH), "--database", str(database), "--publishers", str(publishers),
               "--now", now, "--window", query.get("window", "rolling_24h"), "--limit", "20",
               "--query=" + query["query"], *expansion_options]
    if query["category"] == "strict_day":
        command.append("--strict")
    if "source" in query:
        command.extend(["--source", query["source"]])
    try:
        result = subprocess.run(command, capture_output=True, timeout=75, check=True)
    except subprocess.TimeoutExpired:
        return [], "timeout"
    except (OSError, subprocess.CalledProcessError):
        return [], "failed"
    try:
        results = json.loads(result.stdout)["results"]
        if not isinstance(results, list) or len(results) > 20 or any(
            not is_http_url(item["url"]) or item["status"] not in CLUSTER_STATUSES
            or not isinstance(item["representative_publisher"], str) or not item["representative_publisher"]
            or not isinstance(item["members"], list)
            or any(not is_http_url(member["url"]) for member in item["members"])
            or (item.get("publication") is not None and not isinstance(item["publication"], dict))
            or (item["status"] == "verified" and (item.get("publication") or {}).get("status") != "verified")
            for item in results
        ):
            return [], "invalid_response"
    except (ValueError, TypeError, KeyError):
        return [], "invalid_response"
    return results, "completed"


def representative_count(results, labels):
    publishers = set()
    seen_groups = set()
    for item in results:
        group = labels.get(item["url"], item["url"])
        if group not in seen_groups:
            publishers.add(item["representative_publisher"])
            seen_groups.add(group)
    return len(publishers)


def score_query(query, results, status):
    expected = {item["url"]: item for item in query["expected"]}
    displayed = results[:10]
    first_match = {}
    for rank, item in enumerate(displayed, 1):
        first_match.setdefault(item["url"], (rank, item))
    ranks = [rank for url, (rank, _) in first_match.items() if url in expected]
    membership = defaultdict(set)
    for index, result in enumerate(results):
        for member in result["members"]:
            membership[member["url"]].add(index)
    checks = query.get("reprints", [])
    labels = labelled_reprint_groups(checks)
    labelled_display_counts = Counter(labels[item["url"]] for item in displayed if item["url"] in labels)
    reprints = []
    for check in checks:
        left, right = membership[check["left"]], membership[check["right"]]
        together = left == right if len(left) == len(right) == 1 else None
        reprints.append({**check, "observed_together": together})
    strict = query["category"] == "strict_day"
    return {
        "id": query["id"], "category": query["category"], "language": query["language"], "status": status,
        "expected_count": len(expected), "returned_count": len(results),
        "recall_at_10": len(ranks) / len(expected) if expected else None,
        "reciprocal_rank_at_10": 1 / ranks[0] if ranks else 0,
        "first_relevant": ranks[:1] == [1],
        "returned_top10": [item["url"] for item in displayed],
        "top10_distinct_representative_publishers": representative_count(displayed, labels),
        "top10_labelled_reprint_max": max(labelled_display_counts.values(), default=None),
        "strict_verified": strict and any(result["status"] == "verified" for result in results),
        "strict_nonverified": sum(result["status"] != "verified" for result in results) if strict else 0,
        "strict_reference_dates_correct": sum(
            item["status"] == "verified" and (item.get("publication") or {}).get("published_on") == expected[url]["published_on"]
            for url, (_, item) in first_match.items() if url in expected) if strict else None,
        "reprints": reprints,
    }


def summarize(outcomes):
    positives = [row for row in outcomes if row["expected_count"]]
    retained = [row for row in positives if row.get("expected_retained_count")]
    strict = [row for row in outcomes if row["category"] == "strict_day"]
    pairs = [pair for row in outcomes for pair in row["reprints"]]
    observed_clusters = [row["top10_labelled_reprint_max"] for row in outcomes if row["top10_labelled_reprint_max"] is not None]
    return {
        "queries": len(outcomes), "completed": sum(row["status"] == "completed" for row in outcomes),
        "query_statuses": dict(Counter(row["status"] for row in outcomes)),
        "categories": dict(Counter(row["category"] for row in outcomes)),
        "languages": dict(Counter(row["language"] for row in outcomes)),
        "positive_queries": len(positives),
        "queries_with_retained_expected": len(retained),
        "expected_retained_urls": sum(row["expected_retained_count"] for row in retained),
        "mean_recall_at_10_when_retained": (
            sum(row["recall_at_10_when_retained"] for row in retained) / len(retained) if retained else None
        ),
        "mean_recall_at_10": sum(row["recall_at_10"] for row in positives) / len(positives) if positives else None,
        "mrr_at_10": sum(row["reciprocal_rank_at_10"] for row in positives) / len(positives) if positives else None,
        "first_relevant_rate": sum(row["first_relevant"] for row in positives) / len(positives) if positives else None,
        "negative_queries_with_results": sum(not row["expected_count"] and row["returned_count"] > 0 for row in outcomes),
        "queries_with_two_top10_representative_publishers": sum(row["top10_distinct_representative_publishers"] >= 2 for row in outcomes),
        "queries_with_labelled_reprints_in_top10": len(observed_clusters),
        "queries_over_labelled_reprint_top10_cap": sum(count > 2 for count in observed_clusters),
        "strict_queries": len(strict), "strict_with_verified": sum(row["strict_verified"] for row in strict),
        "strict_nonverified_results": sum(row["strict_nonverified"] for row in strict),
        "strict_reference_dates": sum(row["expected_count"] for row in strict),
        "strict_reference_dates_correct": sum(row["strict_reference_dates_correct"] for row in strict),
        "reprint_pairs": len(pairs), "reprint_unobserved": sum(pair["observed_together"] is None for pair in pairs),
        "reprint_correct": sum(pair["observed_together"] is pair["together"] for pair in pairs),
        "reprint_false_merges": sum(pair["observed_together"] is True and not pair["together"] for pair in pairs),
        "reprint_false_splits": sum(pair["observed_together"] is False and pair["together"] for pair in pairs),
    }


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def audit_supply(search, index, registry, query, now, expansion, convert_chinese, options):
    """Compare the available publishers before and after fusion, without changing the scored query."""
    args = SimpleNamespace(query=query["query"], strict=query["category"] == "strict_day",
                           source=query.get("source"), gateway=False, limit=20,
                           window=query.get("window", "rolling_24h"), **options)
    forms, projects, conversions = expand_query_forms(args.query, expansion, convert_chinese=convert_chinese)
    stages = list(search["recall_stages"](index, args, forms, now, projects, conversions))
    candidates = {}

    def include(rows):
        for row in rows:
            candidates.setdefault(row["document_id"], row)

    # Strict stages already include field recall. Exact release lookup is terminal,
    # including a missing release. Never add generic keyword hits for another version.
    rows, mode = stages[0] if stages else ([], "empty")
    if not args.strict and not mode.startswith("github_release"):
        initial, _, _ = search["refine_field_recall"](index, args, forms, list(rows), mode, now,
                                                      conversions=conversions)
        include(initial)
        if args.portal_ranking:
            portal = index.official_portal(args.query, now, registry, args.source)
            if portal:
                include([portal])
        if args.field_fallback:
            stages.append((index.field_fallback(args.query, now, args.source, variants=forms[1:]), "field_fallback"))
    for rows, _ in stages:
        include(rows)
    matched = list(candidates.values())
    results = search["evaluate_candidates"](index, args, registry, now, matched, "union")["results"]
    if args.strict and any(row["status"] != "verified" for row in results):
        raise ValueError("unverified strict result in supply audit")
    labels = labelled_reprint_groups(query.get("reprints", []))
    return {"id": query["id"], "category": query["category"],
            "candidates": len(matched), "candidate_publishers": len({
                registry[row["source_id"]]["publisher"] for row in matched}),
            "returned": len(results), "top10_publishers": representative_count(results[:10], labels),
            "top20_publishers": representative_count(results, labels)}


def evaluate(plan, database, publishers, now, expansion_config=None, convert_chinese=False, han_fallback=False,
             ascii_fallback=False, corpus_rank=False, release_lookup=False, portal_ranking=False, field_fallback=False,
             audit_publishers=False):
    plan_bytes = plan.read_bytes()
    queries = json.loads(plan_bytes)["queries"]
    validate_plan(queries)
    registry_bytes = publishers.read_bytes()
    registry = json.loads(registry_bytes)
    if any("source" in query and query["source"] not in registry for query in queries):
        raise ValueError("source filter does not name a registered source")
    with tempfile.TemporaryDirectory(prefix="spec82-index-acceptance-") as directory:
        snapshot = Path(directory) / "snapshot.sqlite"
        registry_snapshot = Path(directory) / "publishers.json"
        registry_snapshot.write_bytes(registry_bytes)
        expansion_options = ["--convert-chinese"] if convert_chinese else []
        options = dict(han_fallback=han_fallback, ascii_fallback=ascii_fallback, corpus_rank=corpus_rank,
                       release_lookup=release_lookup, portal_ranking=portal_ranking, field_fallback=field_fallback)
        expansion_options.extend("--" + name.replace("_", "-") for name, enabled in options.items() if enabled)
        expansion_digest = None
        config_snapshot = None
        if expansion_config is not None:
            config_snapshot = Path(directory) / "expansion.json"
            with expansion_config.open("rb") as stream:
                config_snapshot.write_bytes(stream.read(65537))
            load_expansion(config_snapshot)
            expansion_digest = file_digest(config_snapshot)
            expansion_options.extend(["--expansion-config", str(config_snapshot)])
        location = database.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(location, uri=True)) as source, closing(sqlite3.connect(snapshot)) as target:
            source.backup(target)
            indexed = {url: (expiry, source_id) for url, expiry, source_id in target.execute("""
                SELECT canonical_url, expires_at, json_extract(payload, '$.source_id') FROM documents
            """)}
        digest = file_digest(snapshot)
        outcomes = []
        audits = []
        if audit_publishers:
            search = runpy.run_path(str(SEARCH))
        for query in queries:
            evaluated_at = timestamp(clock(query["reference_clock"])) if "reference_clock" in query else now
            outcome = score_query(query, *run_query(query, snapshot, registry_snapshot, evaluated_at, expansion_options))
            if audit_publishers and outcome["status"] == "completed" and outcome["top10_distinct_representative_publishers"] < 2:
                with closing(OfflineIndex(snapshot, "pretokenized", read_only=True)) as index:
                    audits.append(audit_supply(search, index, registry, query, evaluated_at, config_snapshot,
                                               convert_chinese, options))
            available = {item["url"] for item in query["expected"]} & indexed.keys()
            retained = {url for url in available if indexed[url][0] >= evaluated_at
                        and ("source" not in query or indexed[url][1] == query["source"])}
            outcomes.append({
                **outcome, "evaluated_at": evaluated_at,
                "expected_indexed_count": len(available), "expected_retained_count": len(retained),
                "recall_at_10_when_retained": len(retained.intersection(outcome["returned_top10"])) / len(retained)
                if retained else None,
            })
        if file_digest(snapshot) != digest:
            raise ValueError("index snapshot changed during assessment")
    return {"plan_sha256": hashlib.sha256(plan_bytes).hexdigest(), "index_snapshot_sha256": digest,
            "publishers_sha256": hashlib.sha256(registry_bytes).hexdigest(), "now": now,
            "expansion_config_sha256": expansion_digest, "convert_chinese": convert_chinese,
            "han_fallback": han_fallback, "ascii_fallback": ascii_fallback, "corpus_rank": corpus_rank,
            "release_lookup": release_lookup, "portal_ranking": portal_ranking, "field_fallback": field_fallback,
            "summary": summarize(outcomes), "outcomes": outcomes,
            **({"publisher_audit": audits} if audit_publishers else {})}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--publishers", required=True, type=Path)
    parser.add_argument("--now", required=True, help="Fixed time with an explicit timezone.")
    parser.add_argument("--expansion-config", type=Path)
    parser.add_argument("--convert-chinese", action="store_true")
    parser.add_argument("--han-fallback", action="store_true")
    parser.add_argument("--ascii-fallback", action="store_true")
    parser.add_argument("--corpus-rank", action="store_true")
    parser.add_argument("--release-lookup", action="store_true")
    parser.add_argument("--portal-ranking", action="store_true")
    parser.add_argument("--field-fallback", action="store_true")
    parser.add_argument("--audit-publishers", action="store_true",
                        help="For completed queries below two publishers, count the union of enabled recall stages separately.")
    args = parser.parse_args()
    try:
        report = evaluate(args.plan, args.database, args.publishers, timestamp(clock(args.now)),
                          args.expansion_config, args.convert_chinese, args.han_fallback, args.ascii_fallback,
                          args.corpus_rank, args.release_lookup, args.portal_ranking, args.field_fallback,
                          args.audit_publishers)
    except (AttributeError, ImportError, KeyError, OSError, TypeError, ValueError, sqlite3.Error,
            subprocess.SubprocessError) as error:
        parser.exit(1, f"Local index assessment failed ({type(error).__name__}).\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
