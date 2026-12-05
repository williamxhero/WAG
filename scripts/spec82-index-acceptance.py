"""Replay a fixed relevance and reprint plan against the read-only SPEC82 index."""

import argparse
from collections import Counter
from contextlib import closing
from datetime import date
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

from spec82_index import clock, timestamp
from spec82_query_expansion import load_expansion


SEARCH = Path(__file__).with_name("spec82-index-search.py")
CATEGORIES = {"general", "news", "strict_day", "long_tail", "platform"}
WINDOWS = {"rolling_24h", "calendar_today"}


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
        if (len(set(urls)) != len(urls)
                or any(not isinstance(url, str) or not url.startswith(("https://", "http://")) for url in urls)):
            raise ValueError("expected result URLs must be distinct HTTP(S) canonical URLs")
        if row["category"] == "strict_day":
            for item in row["expected"]:
                if date.fromisoformat(item["published_on"]).isoformat() != item["published_on"]:
                    raise ValueError("strict labels require ISO reference dates")
        pairs = set()
        for check in row.get("reprints", []):
            pair = tuple(sorted((check["left"], check["right"])))
            if pair[0] == pair[1] or pair in pairs or type(check["together"]) is not bool:
                raise ValueError("invalid or repeated labeled reprint pair")
            pairs.add(pair)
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
        return json.loads(result.stdout)["results"], "completed"
    except subprocess.TimeoutExpired:
        return [], "timeout"
    except (OSError, subprocess.CalledProcessError):
        return [], "failed"


def score_query(query, results, status):
    expected = {item["url"]: item for item in query["expected"]}
    top = {item["url"]: item for item in results[:10]}
    ranks = [rank for rank, url in enumerate(top, 1) if url in expected]
    membership = {member["url"]: index for index, result in enumerate(results) for member in result["members"]}
    reprints = []
    for check in query.get("reprints", []):
        left, right = membership.get(check["left"]), membership.get(check["right"])
        together = left == right if left is not None and right is not None else None
        reprints.append({**check, "observed_together": together})
    strict = query["category"] == "strict_day"
    return {
        "id": query["id"], "category": query["category"], "language": query["language"], "status": status,
        "expected_count": len(expected), "returned_count": len(results),
        "recall_at_10": len(ranks) / len(expected) if expected else None,
        "reciprocal_rank_at_10": 1 / ranks[0] if ranks else 0,
        "first_relevant": ranks[:1] == [1],
        "returned_top10": list(top),
        "strict_verified": strict and any(result["status"] == "verified" for result in results),
        "strict_nonverified": sum(result["status"] != "verified" for result in results) if strict else 0,
        "strict_reference_dates_correct": sum(
            (top[url].get("publication") or {}).get("published_on") == expected[url]["published_on"]
            for url in expected.keys() & top.keys()) if strict else None,
        "reprints": reprints,
    }


def summarize(outcomes):
    positives = [row for row in outcomes if row["expected_count"]]
    strict = [row for row in outcomes if row["category"] == "strict_day"]
    pairs = [pair for row in outcomes for pair in row["reprints"]]
    return {
        "queries": len(outcomes), "completed": sum(row["status"] == "completed" for row in outcomes),
        "categories": dict(Counter(row["category"] for row in outcomes)),
        "languages": dict(Counter(row["language"] for row in outcomes)),
        "positive_queries": len(positives),
        "mean_recall_at_10": sum(row["recall_at_10"] for row in positives) / len(positives) if positives else None,
        "mrr_at_10": sum(row["reciprocal_rank_at_10"] for row in positives) / len(positives) if positives else None,
        "first_relevant_rate": sum(row["first_relevant"] for row in positives) / len(positives) if positives else None,
        "negative_queries_with_results": sum(not row["expected_count"] and row["returned_count"] > 0 for row in outcomes),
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


def evaluate(plan, database, publishers, now, expansion_config=None, convert_chinese=False, han_fallback=False):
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
        if han_fallback:
            expansion_options.append("--han-fallback")
        expansion_digest = None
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
        digest = file_digest(snapshot)
        outcomes = [score_query(query, *run_query(query, snapshot, registry_snapshot, now, expansion_options))
                    for query in queries]
        if file_digest(snapshot) != digest:
            raise ValueError("index snapshot changed during assessment")
    return {"plan_sha256": hashlib.sha256(plan_bytes).hexdigest(), "index_snapshot_sha256": digest,
            "publishers_sha256": hashlib.sha256(registry_bytes).hexdigest(), "now": now,
            "expansion_config_sha256": expansion_digest, "convert_chinese": convert_chinese,
            "han_fallback": han_fallback,
            "summary": summarize(outcomes), "outcomes": outcomes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--publishers", required=True, type=Path)
    parser.add_argument("--now", required=True, help="Fixed time with an explicit timezone.")
    parser.add_argument("--expansion-config", type=Path)
    parser.add_argument("--convert-chinese", action="store_true")
    parser.add_argument("--han-fallback", action="store_true")
    args = parser.parse_args()
    try:
        report = evaluate(args.plan, args.database, args.publishers, timestamp(clock(args.now)),
                          args.expansion_config, args.convert_chinese, args.han_fallback)
    except (AttributeError, KeyError, OSError, TypeError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"Local index assessment failed ({type(error).__name__}).\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
