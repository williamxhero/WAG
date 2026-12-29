"""Read the local SPEC82 index, fuse ranked publishers, and apply the strict window."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

from spec82_index import (GATEWAY, NODE, OfflineIndex, ascii_words, check_source, clock, han_bigrams,
                          interleave, timestamp, validate_publishers)
from spec82_query_expansion import MAX_TERM_LENGTH, expand_query_forms, load_expansion


def source_article(row, registry):
    source = row["source_id"]
    publisher = registry[source]
    check_source(registry, source, row["source_tier"], row.get("registered_publisher", publisher["publisher"]))
    return {"source": source, "publisher": publisher["publisher"], "tier": publisher["tier"]}, {
        "document_id": row["document_id"], "url": row["canonical_url"],
        "title": row["title"], "body": row["body"], "pageEvidence": row["page"],
        **({"cluster_title": row["cluster_title"]} if "cluster_title" in row else {}),
    }


def ranked_sources(candidates, registry):
    groups = {}
    for row in candidates:
        metadata, article = source_article(row, registry)
        groups.setdefault(metadata["source"], {**metadata, "results": []})["results"].append(article)
    return list(groups.values())


def english_expansions(index, variants, now, source):
    # Dropping the Han part of a mixed alias would discard the user's qualifiers.
    ranked = [index.ascii_fallback(variant, now, source) for variant in variants if variant.isascii()]
    return interleave(ranked)


def recall_stages(index, args, queries, now, projects=None, conversions=()):
    if args.release_lookup:
        releases = index.github_release(args.query, now, args.source, projects=projects)
        if releases is not None:
            yield releases, "github_release" if releases else "github_release_missing"
            return
    by_document = {}
    for query in queries:
        for row in index.candidates(query, now):
            by_document.setdefault(row["document_id"], row)
    candidates = [row for row in by_document.values() if args.source is None or row["source_id"] == args.source]
    if candidates:
        yield candidates, "phrase"
    if args.ascii_fallback:
        candidates = index.ascii_fallback(args.query, now, args.source)
        if candidates:
            yield candidates, "ascii_fallback"
        if args.strict:
            topics = re.sub(r"\b(?:posted|published|released|updated)\s+today\b", " ", args.query, flags=re.I)
            if topics != args.query:
                candidates = index.ascii_fallback(topics, now, args.source)
                if candidates:
                    yield candidates, "ascii_fallback"
        else:
            expanded = english_expansions(index, queries[1:], now, args.source)
            if expanded:
                yield expanded, "ascii_fallback"
    if args.han_fallback:
        candidates = index.han_fallback(args.query, now, args.source,
                                        conversions=() if args.strict else conversions)
        if candidates:
            if args.strict and args.corpus_rank:
                # Retain the coverage shortlist. Common date and publisher
                # phrases should not outweigh distinctive topic pairs.
                candidates.sort(key=lambda row: row["raw_score"])
            yield candidates, "han_fallback"
    if args.strict and getattr(args, "field_fallback", False):
        fields = index.field_fallback(args.query, now, args.source, variants=queries[1:])
        if fields:
            yield fields, "field_fallback"
    if args.strict and args.ascii_fallback:
        expanded = english_expansions(index, queries[1:], now, args.source)
        if expanded:
            yield expanded, "ascii_fallback"


def recall(index, args, queries, now, projects=None, conversions=()):
    return next(recall_stages(index, args, queries, now, projects, conversions), ([], "empty"))


def dominant_field_match(rows):
    # FTS5 scores are negative, with lower values indicating better matches.
    return len(rows) >= 2 and rows[0]["raw_score"] < 2 * rows[1]["raw_score"]


# An explicit reporting period in a query is a relevance signal only. It
# supplies no publication date and carries no weight in strict searches.
REPORTING_PERIOD = re.compile(
    r"(?<![0-9])((?:19|20)[0-9]{2})年(0?[1-9]|1[0-2])月(?:份|([上中下]旬))?"
)


def single_period(text):
    period = REPORTING_PERIOD.search(text)
    if not period or REPORTING_PERIOD.search(text, period.end()):
        return None
    # Don't reduce an explicit day or a range to the first month it mentions.
    if re.match(r"\s*(?:[0-9]|[一二三四五六七八九十廿]{1,3}[日号]|[至到~～—–-])", text[period.end():]):
        return None
    return period


def period_title_preference(query, candidates, fields):
    # A detached year can qualify a leading month, e.g. "3月上旬货运统计 2025".
    detached = re.fullmatch(r"([0-9]{1,2}月[^0-9]+)\s+([0-9]{4})", query.strip())
    if detached:
        query = detached[2] + "年" + detached[1]
    period = single_period(query)
    if not period:
        return None
    topic = query[:period.start()] + " " + query[period.end():]
    if re.search(r"[0-9]", topic):
        return None
    pairs = han_bigrams(topic)
    if len(pairs) < 2:
        return None
    qualifiers = ascii_words(topic)
    year, month, part = period.groups()
    winner = fields[0]
    if not any(row["document_id"] == winner["document_id"] for row in candidates):
        return None

    def supported(row):
        title, body = row["title"], row["body"]
        match = single_period(title)
        if not match or (match[1], int(match[2]), match[3]) != (year, int(month), part):
            return False
        positions = [position for term, position in pairs.items() if term in title or term in body]
        return (len(positions) >= 2 and max(positions) - min(positions) >= 2
                and (not qualifiers or qualifiers <= ascii_words(title) | ascii_words(body)))

    if supported(winner) and not any(supported(row) for row in [*candidates, *fields]
                                     if row["document_id"] != winner["document_id"]):
        return winner["canonical_url"]
    return None


def script_title_preference(queries, conversions, candidates, fields):
    # Interleaving puts the original spelling first. Break that tie only
    # when joint field ranking and a unique title/body match agree.
    if (not conversions or queries != [queries[0], *conversions]
            or any(not re.fullmatch(r"[㐀-鿿\s]+", query) for query in queries)):
        return None
    winner = fields[0]
    if not any(row["document_id"] == winner["document_id"] for row in candidates):
        return None
    forms = [han_bigrams(query) for query in queries]

    def supported(row):
        for pairs in forms:
            title = [pos for term, pos in pairs.items() if term in row["title"]]
            body = [pos for term, pos in pairs.items() if term in row["body"]]
            if title and body and (max(body) - min(title) >= 2 or max(title) - min(body) >= 2):
                return True
        return False

    if supported(winner) and not any(supported(row) for row in [*candidates, *fields]
                                     if row["document_id"] != winner["document_id"]):
        return winner["canonical_url"]
    return None


def refine_field_recall(index, args, queries, candidates, mode, now, *, conversions=()):
    if not args.field_fallback or mode == "phrase" or mode.startswith("github_release") or (args.strict and candidates):
        return candidates, mode, None
    fields = index.field_fallback(args.query, now, args.source, variants=queries[1:])
    if not fields:
        return candidates, mode, None
    dominant = dominant_field_match(fields)
    if not dominant and len(queries) > 1 and not args.strict:
        original = index.field_fallback(args.query, now, args.source)
        # Keep a clear original lead when the variants agree on its winner.
        dominant = dominant_field_match(original) and original[0]["document_id"] == fields[0]["document_id"]
    preferred = fields[0]["canonical_url"] if dominant and not args.strict else None
    if not candidates:
        return fields, "field_fallback", preferred
    if preferred:
        merged = {row["document_id"]: row for row in [*fields, *candidates]}
        return list(merged.values()), "field_fallback", preferred
    if mode == "han_fallback" and not args.strict:
        if queries == [args.query, *conversions]:
            period_url = period_title_preference(args.query, candidates, fields)
            if period_url:
                return candidates, mode, period_url
        return candidates, mode, script_title_preference(queries, conversions, candidates, fields)
    return candidates, mode, None


def begin_query(index, path, cutoff, gateway):
    # BEGIN is deferred. Pin the SQLite snapshot before reading the registry:
    # an approved source is registered before its first documents are committed.
    index.db.execute("BEGIN")
    if gateway:
        index.db.execute("SELECT arm FROM metadata").fetchone()
    registry = json.loads(path.read_text(encoding="utf-8"))
    if gateway:
        validate_publishers(registry)
        index.check_publishers(registry, cutoff)
    return registry


def gateway_results(report, request):
    # A retained witness can be the original publisher. Use its own text and
    # observation, never the first ranked copy's metadata.
    by_url = {row["url"]: row for source in request["sources"] for row in source["results"]}
    by_url.update({item["result"]["url"]: item["result"] for item in request["witnesses"]})
    for cluster in report["results"]:
        row = by_url[cluster["url"]]
        proof = cluster["publication"]
        if cluster["status"] != "verified" or proof["status"] != "verified":
            raise ValueError("unverified local result")
        yield {"url": cluster["url"], "title": row["title"][:500], "content": row["body"][:1500],
               "retrieved_at": row["pageEvidence"]["retrieved_at"], "publisher": cluster["representative_publisher"],
               "source_tier": cluster["representative_tier"], "reprint_count": cluster["reprint_count"],
               "publication": {key: proof[key] for key in ("status", "source", "evidence_level", "published_at",
                                                            "published_on", "precision", "evidence_url", "conflict_count")}}


def evaluate_candidates(index, args, registry, now, candidates, recall_mode, preferred=None, stages=None):
    witnesses = []
    if args.strict and candidates:
        matched = {row["document_id"] for row in candidates}
        for row in index.retained_documents(now):
            if row["document_id"] not in matched:
                metadata, article = source_article(row, registry)
                witnesses.append({**metadata, "result": article})
    request = {"sources": ranked_sources(candidates, registry), "now": now,
               "window": args.window, "strict": args.strict, "limit": args.limit, "witnesses": witnesses}
    if args.gateway:
        request["gateway"] = True
    if stages:
        request["stages"] = stages
        request["candidateOrder"] = [row["document_id"] for row in candidates]
        request["corpusRank"] = args.corpus_rank
    elif args.corpus_rank or recall_mode == "field_fallback":
        request["corpusOrder"] = [row["canonical_url"] for row in candidates]
    if preferred:
        request["preferredUrl"] = preferred
    result = subprocess.run(
        [NODE, str(GATEWAY / "spec82-index-search.mjs")],
        input=json.dumps(request, ensure_ascii=False), text=True, encoding="utf-8", capture_output=True,
        timeout=60, check=True,
    )
    report = json.loads(result.stdout)
    if stages:
        recall_mode = stages[report.pop("stage")]["mode"]
    if args.gateway:
        report["results"] = list(gateway_results(report, request))
    if args.ascii_fallback or args.han_fallback or args.release_lookup or args.portal_ranking or args.field_fallback:
        report["recall_mode"] = recall_mode
    return report


def strict_search(index, args, registry, now, queries, projects, conversions):
    # A raw match may disappear only after checking the earliest publication
    # in its cluster. Keep earlier candidates and all witnesses in the same
    # SQLite snapshot, stopping at the first stage with a verified result.
    candidates = {}
    stages = []
    for rows, mode in recall_stages(index, args, queries, now, projects, conversions):
        previous = len(candidates)
        for row in rows:
            candidates.setdefault(row["document_id"], row)
        if stages and len(candidates) == previous:
            continue
        stages.append({"mode": mode, "count": len(candidates)})
    # Pass the archive once. A later candidate is still a date witness in
    # earlier stages, but earns no ranking credit until its own stage.
    return evaluate_candidates(index, args, registry, now, list(candidates.values()),
                               stages[0]["mode"] if stages else "empty",
                               stages=stages if len(stages) > 1 else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--publishers", required=True, type=Path,
                        help="JSON mapping source IDs to independently registered publisher IDs and tiers.")
    query = parser.add_mutually_exclusive_group(required=True)
    query.add_argument("--query")
    query.add_argument("--gateway", action="store_true", help="Read a strict query as a JSON string on stdin.")
    parser.add_argument("--expansion-config", type=Path,
                        help="Optional JSON with entity aliases, English technology queries and GitHub project names.")
    parser.add_argument("--expansion-sha256", help="Pin the gateway index directory's expansion.json.")
    parser.add_argument("--convert-chinese", action="store_true",
                        help="Include simplified and traditional forms using the optional OpenCC Python package.")
    parser.add_argument("--source", help="Restrict ranked candidates to one registered source ID.")
    parser.add_argument("--han-fallback", action="store_true",
                        help="Try nonoverlapping Han phrases if exact and configured variant recall is empty.")
    parser.add_argument("--ascii-fallback", action="store_true",
                        help="Try distinctive ASCII query words when exact and configured variant recall is empty.")
    parser.add_argument("--corpus-rank", action="store_true",
                        help="Add the shared SQLite candidate rank to publisher-based rank fusion.")
    parser.add_argument("--release-lookup", action="store_true",
                        help="Resolve explicit GitHub release queries by repository and exact version.")
    parser.add_argument("--portal-ranking", action="store_true",
                        help="Promote a uniquely identified retained homepage for explicitly navigational queries.")
    parser.add_argument("--field-fallback", action="store_true",
                        help="Try mixed-language word and phrase recall ranked by title and body relevance.")
    parser.add_argument("--now", help="Override the UTC clock for an isolated replay.")
    parser.add_argument("--window", choices=["rolling_24h", "calendar_today"], default="rolling_24h")
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--limit", type=int, choices=range(1, 21), default=10)
    args = parser.parse_args()
    try:
        if args.expansion_sha256 is not None:
            if not args.gateway or args.expansion_config is not None:
                raise ValueError("invalid expansion binding")
            args.expansion_config = args.database.with_name("expansion.json")
        if args.gateway:
            if args.expansion_config is not None and (args.expansion_sha256 is None
                    or args.expansion_config.is_symlink() or not args.expansion_config.is_file()):
                raise ValueError("invalid gateway expansion input")
            for path in (args.database, args.publishers):
                if not path.is_absolute() or path.resolve() != path or not path.is_file():
                    raise ValueError("invalid local index input")
            args.query = json.loads(sys.stdin.buffer.read(4097))
            if not args.strict or not isinstance(args.query, str) or not 0 < len(args.query) <= 500:
                raise ValueError("invalid local gateway request")
        now = clock(args.now) if args.now is not None else datetime.now(timezone.utc)
        if args.gateway and len(args.query) > MAX_TERM_LENGTH:
            # The MCP contract accepts 500 characters. Keep longer queries literal.
            if args.expansion_config:
                load_expansion(args.expansion_config, args.expansion_sha256)
            queries, projects, conversions = [args.query], {}, []
        else:
            queries, projects, conversions = expand_query_forms(
                args.query, args.expansion_config, convert_chinese=args.convert_chinese,
                expected_digest=args.expansion_sha256)
        with closing(OfflineIndex(args.database, "pretokenized", read_only=True)) as index:
            registry = begin_query(index, args.publishers, timestamp(now), args.gateway)
            if args.source is not None and args.source not in registry:
                raise ValueError("unknown source ID")
            if args.strict:
                report = strict_search(index, args, registry, timestamp(now), queries, projects, conversions)
            else:
                candidates, recall_mode = recall(index, args, queries, timestamp(now), projects, conversions)
                candidates, recall_mode, preferred = refine_field_recall(
                    index, args, queries, candidates, recall_mode, timestamp(now), conversions=conversions)
                portal = None
                if args.portal_ranking and not recall_mode.startswith("github_release"):
                    portal = index.official_portal(args.query, timestamp(now), registry, args.source)
                    if portal and all(row["document_id"] != portal["document_id"] for row in candidates):
                        candidates.append(portal)
                report = evaluate_candidates(index, args, registry, timestamp(now), candidates, recall_mode,
                                             portal["canonical_url"] if portal else preferred)
                if portal and report["results"] and report["results"][0]["url"] == portal["canonical_url"]:
                    report["preferred_portal"] = portal["canonical_url"]
    except ImportError:
        parser.exit(1, "Chinese conversion requires the OpenCC Python package.\n")
    except (OSError, TypeError, ValueError, KeyError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as error:
        parser.exit(1, f"Local index query failed ({type(error).__name__}).\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
