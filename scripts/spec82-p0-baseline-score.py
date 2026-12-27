"""Summarize saved protected direct/proxy reports without sending requests."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re


ARMS = ("direct", "proxy")
ENGINES = {"quark", "chinaso news", "yandex", "bing"}
CASES = {"general", "news", "day", "news-day"}
WIRE_COUNTERS = ("reservations", "connection_attempts", "http_attempts")
PARSED = {"ok", "empty"}
RECOGNIZED = PARSED | {"captcha", "challenge_unknown", "access_denied", "forbidden", "rate_limited", "timeout", "error",
                       "parser_error", "response_limit", "unfinished_attempt", "disabled", "aborted", "cooldown",
                       "unsupported_category", "unsupported_time_range", "engine_rate", "domestic_rate", "operator_hold",
                       "lock_busy", "storage_error", "clock_error", "deadline_exceeded", "runtime_error",
                       "runtime_unavailable", "unsafe_interpreter", "request_refused", "redirect_refused",
                       "interrupted", "provenance_error"}


def p95_seconds(values):
    if not values:
        return None
    return round(sorted(values)[math.ceil(0.95 * len(values)) - 1] * 1000, 3)


def wire_counts(row):
    defaults = (row["reserved"], row["attempted"], row["reserved"])
    counts = tuple(row.get(name, 0 if flag is False else None) for name, flag in zip(WIRE_COUNTERS, defaults))
    if any(value is not None and (type(value) is not int or value < 0) for value in counts):
        raise ValueError("invalid wire count")
    reserved, connections, http = counts
    if http == 0 and row["status"] in PARSED:
        raise ValueError("parsed result without an HTTP attempt")
    if http and (connections == 0 or row["attempted"] is False):
        raise ValueError("HTTP attempt without a connection")
    for flag, count in ((row["reserved"], reserved), (row["attempted"], connections)):
        if count is not None and flag is not bool(count):
            raise ValueError("wire count disagrees with arm state")
    if reserved is not None and any(value is not None and value > reserved for value in (connections, http)):
        raise ValueError("attempts exceed reservations")
    return counts


def wire_metrics(rows):
    columns = zip(*(wire_counts(row) for row in rows))
    return {name: {"confirmed": sum(value for value in values if value is not None),
                   "unknown_arms": values.count(None)}
            for name, values in zip(WIRE_COUNTERS, columns)}


def arm_metrics(rows):
    attempted = [row for row in rows if row["attempted"] is True]
    measured = [row for row in attempted if row.get("elapsed") is not None]
    nonempty = [row for row in attempted if row["status"] == "ok"]
    nonempty_times = [row["elapsed"] for row in nonempty if row.get("elapsed") is not None]
    captcha = sum(row["status"] == "captcha" for row in attempted)
    unknown = sum(row["attempted"] is None for row in rows)
    return {"planned": len(rows), "actual_attempted": len(attempted), "not_attempted": len(rows) - len(attempted) - unknown,
            "attempt_unknown": unknown, "parsed": sum(row["status"] in PARSED for row in attempted),
            "wire": wire_metrics(rows),
            "nonempty": len(nonempty), "captcha": captcha,
            "nonempty_rate": len(nonempty) / len(attempted) if attempted else None,
            "captcha_rate": captcha / len(attempted) if attempted else None,
            "elapsed_samples": len(measured), "p95_ms": p95_seconds([row["elapsed"] for row in measured]),
            "nonempty_elapsed_samples": len(nonempty_times), "nonempty_p95_ms": p95_seconds(nonempty_times),
            "observed_elapsed_over_3s": sum(row["elapsed"] > 3 for row in measured),
            "outcomes": dict(sorted(Counter(row["status"] if row["status"] in RECOGNIZED else "other" for row in rows).items()))}


def paired_metrics(pairs):
    complete = [pair for pair in pairs if all(pair[arm]["attempted"] is True for arm in ARMS)]
    outcomes = Counter(tuple(pair[arm]["status"] == "ok" for arm in ARMS) for pair in complete)
    return {"planned_pairs": len(pairs), "both_attempted": len(complete), "not_comparable": len(pairs) - len(complete),
            "both_nonempty": outcomes[True, True], "only_direct_nonempty": outcomes[True, False],
            "only_proxy_nonempty": outcomes[False, True], "neither_nonempty": outcomes[False, False]}


def group_metrics(pairs):
    return {"arms": {arm: arm_metrics([pair[arm] for pair in pairs]) for arm in ARMS}, "pairs": paired_metrics(pairs)}


def paired_rows(samples):
    pairs = defaultdict(dict)
    for row in samples:
        engine, case, sample, arm = (row[key] for key in ("engine", "case", "sample", "arm"))
        if engine not in ENGINES or case not in CASES or type(sample) is not int or not 1 <= sample <= 3 or arm not in ARMS:
            raise ValueError("invalid arm identity")
        pair = pairs[engine, case, sample]
        if arm in pair:
            raise ValueError("duplicate arm")
        for flag in ("attempted", "reserved"):
            if row[flag] is not None and type(row[flag]) is not bool:
                raise ValueError("invalid arm state")
        if row["attempted"] is True and row["reserved"] is not True:
            raise ValueError("attempt has no confirmed reservation")
        status, elapsed, count = row["status"], row.get("elapsed"), row.get("result_count")
        if not isinstance(status, str) or not status:
            raise ValueError("invalid arm outcome")
        if elapsed is not None and (type(elapsed) not in (int, float) or not 0 <= elapsed <= 3600):
            raise ValueError("invalid elapsed seconds")
        if status in PARSED and (row["attempted"] is not True or type(count) is not int
                                or count < 0 or (status == "ok") != (count > 0)):
            raise ValueError("inconsistent parser result")
        pair[arm] = row
    if not pairs or any(pair.keys() != set(ARMS) for pair in pairs.values()):
        raise ValueError("each planned pair must contain both arms")
    return pairs


def provenance_fields(report):
    result = {}
    for engine, identity in report.get("provenance", {}).items():
        if engine not in ENGINES:
            raise ValueError("unknown provenance engine")
        projected = {key: identity[key] for key in ("revision", "artifact_digest", "parser_sha256")}
        for key, value in projected.items():
            size = 40 if key == "revision" else 64
            if not isinstance(value, str) or len(value) != size or not re.fullmatch("[a-f0-9]+", value):
                raise ValueError("invalid provenance digest")
        result[engine] = projected
    return result


def corpus_identity(report):
    samples = report["samples"]
    if "corpus_sha256" not in report and not any("query_id" in row for row in samples):
        return {}
    digest = "cb5465f450cdaf4d19db5a2ac6727a62fd280229d03eea6a6685e94659de77c2"
    if report.get("corpus_sha256") != digest or len(samples) != 2:
        raise ValueError("invalid baseline corpus or pair size")
    query_id = samples[0].get("query_id")
    if not isinstance(query_id, str) or not re.fullmatch(r"q0(?:0[1-9]|[1-3][0-9]|40)", query_id):
        raise ValueError("unsupported baseline query")
    case = "general" if int(query_id[1:]) <= 25 else "news"
    if any(row.get("query_id") != query_id or row["case"] != case or row["sample"] != 1 for row in samples):
        raise ValueError("mismatched baseline pair")
    return {"corpus_sha256": digest, "query_id": query_id}


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate probe report field")
    return fields


def invalid_constant(_):
    raise ValueError("invalid JSON number")


def validated_report(raw):
    report = json.loads(raw, object_pairs_hook=unique_fields, parse_constant=invalid_constant)
    if report.get("schema") != "wag.route-probe.v1" or report.get("mode") not in {"live", "synthetic"}:
        raise ValueError("unsupported report schema or mode")
    samples = report["samples"]
    pairs = paired_rows(samples)
    identity = corpus_identity(report)
    counts = {"planned": len(samples), "reserved": sum(row["reserved"] is True for row in samples),
              "actual_attempted": sum(row["attempted"] is True for row in samples),
              "skipped": sum(row["attempted"] is False for row in samples),
              "unknown": sum(row["attempted"] is None for row in samples)}
    if (report["counts"] != counts or any(type(value) is not int for value in report["counts"].values())
            or type(report["partial"]) is not bool):
        raise ValueError("report counts or partial flag disagree")
    provenance = provenance_fields(report)
    artifacts = {(item["revision"], item["artifact_digest"]) for item in provenance.values()}
    if len(artifacts) > 1 or (report["mode"] == "live" and any(
            row["attempted"] is True and row["engine"] not in provenance for row in samples)):
        raise ValueError("attempted live arms require consistent artifact provenance")
    return report, pairs, identity, counts, provenance


def score(raw):
    report, pairs, identity, counts, provenance = validated_report(raw)
    samples = report["samples"]
    grouped = defaultdict(list)
    for (engine, case, _), pair in pairs.items():
        grouped[engine, case].append(pair)
    limits = ["fixed query per case; repeats do not expand query coverage", "single-parser, no publisher date proof"]
    return {"source_sha256": hashlib.sha256(raw).hexdigest(), "mode": report["mode"], "counts": counts,
            "partial": report["partial"] or bool(report.get("status")) or any(row["status"] not in PARSED for row in samples),
            "provenance": provenance, "limitations": limits, **identity,
            **group_metrics(list(pairs.values())),
            "strata": [{"engine": engine, "case": case, **group_metrics(items)}
                       for (engine, case), items in sorted(grouped.items())]}


def score_batch(inputs):
    """Pool individual protected pairs, never averages of per-file rates or percentiles."""
    modes, artifacts, provenance_presence, seen = set(), set(), set(), set()
    provenance, sources = {}, []
    both_attempted, incomplete = defaultdict(list), []
    grouped, engines = defaultdict(list), defaultdict(list)
    totals = Counter()
    for raw in inputs:
        report, pairs, identity, counts, origins = validated_report(raw)
        if not identity:
            raise ValueError("fixed corpus pair required")
        (engine, case, _), pair = next(iter(pairs.items()))
        key = engine, identity["query_id"]
        if key in seen:
            raise ValueError("duplicate engine/query pair")
        seen.add(key)
        attempts = {arm: pair[arm]["attempted"] for arm in ARMS}
        if all(value is True for value in attempts.values()):
            both_attempted[engine].append(key[1])
        else:
            incomplete.append({"engine": engine, "query_id": key[1], "attempted": attempts})
        modes.add(report["mode"])
        if origins:
            if engine not in origins:
                raise ValueError("sample engine provenance required")
            provenance_presence.add(True)
        else:
            provenance_presence.add(False)
        for name, origin in origins.items():
            artifacts.add((origin["revision"], origin["artifact_digest"]))
            if provenance.setdefault(name, origin) != origin:
                raise ValueError("inconsistent parser provenance")
        if len(modes) > 1 or len(artifacts) > 1 or len(provenance_presence) > 1:
            raise ValueError("mixed report modes or artifacts")
        totals.update(counts)
        grouped[engine, case].append(pair)
        engines[engine].append(pair)
        status = report.get("status")
        if status is not None and (not isinstance(status, str) or not status):
            raise ValueError("invalid report status")
        sources.append({"engine": engine, "query_id": key[1], "source_sha256": hashlib.sha256(raw).hexdigest(),
                        "status": status if status is None or status in RECOGNIZED else "other",
                        "outcomes": {arm: row["status"] if row["status"] in RECOGNIZED else "other"
                                     for arm, row in pair.items()},
                        "partial": report["partial"] or bool(status) or any(
                            row["status"] not in PARSED for row in pair.values())})
    if not sources:
        raise ValueError("empty batch")
    return {"schema": "wag.baseline-batch.v1", "mode": modes.pop(), "corpus_sha256": identity["corpus_sha256"],
            "counts": dict(totals), "provenance": provenance,
            "partial": True, "limitations": ["strict_day excluded; no publisher date proof", "single-parser"],
            "sources": sorted(sources, key=lambda row: (row["engine"], row["query_id"])),
            "coverage": {"general_news_queries_per_engine": {name: sum(
                (name, f"q{i:03}") in seen for i in range(1, 41)) for name in sorted(ENGINES)},
                         "both_attempted_ids": {name: sorted(both_attempted[name]) for name in sorted(ENGINES)},
                         "incomplete_pairs": sorted(incomplete, key=lambda row: (row["engine"], row["query_id"])),
                         "strict_day": {"evaluated": False, "query_ids": [f"q{i:03}" for i in range(41, 51)],
                                        "reason": "fixed historical dates require publisher-page evidence"}},
            "missing_general_news": {name: [f"q{i:03}" for i in range(1, 41) if (name, f"q{i:03}") not in seen]
                                     for name in sorted(ENGINES)},
            "engines": {name: group_metrics(items) for name, items in sorted(engines.items())},
            "strata": [{"engine": name, "case": case, **group_metrics(items)}
                       for (name, case), items in sorted(grouped.items())]}


def score_hourly(inputs):
    """Allow repeated fixed pairs across hours, keeping routes and artifact versions separate."""
    buckets, undated, seen = defaultdict(list), defaultdict(list), set()
    sources = []
    for raw in inputs:
        report, pairs, identity, _, origins = validated_report(raw)
        if not identity:
            raise ValueError("fixed corpus pair required")
        (engine, case, _), pair = next(iter(pairs.items()))
        origin = origins.get(engine, {})
        if origins and not origin:
            raise ValueError("missing parser provenance")
        digest = hashlib.sha256(raw).hexdigest()
        if digest in sources:
            raise ValueError("duplicate report")
        sources.append(digest)
        for arm, row in pair.items():
            key = (report["mode"], engine, case, identity["query_id"], arm,
                   origin.get("revision", ""), origin.get("artifact_digest", ""), origin.get("parser_sha256", ""))
            timestamp = row.get("started_at")
            if timestamp is None:
                undated[key].append(row)
                continue
            started = datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%S.%fZ")
            if started.strftime("%Y-%m-%dT%H:%M:%S.%fZ") != timestamp or (timestamp, key) in seen:
                raise ValueError("invalid or duplicate timestamp")
            seen.add((timestamp, key))
            buckets[started.strftime("%Y-%m-%dT%H:00:00Z"), key].append(row)
    fields = ("mode", "engine", "case", "query_id", "arm", "revision", "artifact_digest", "parser_sha256")
    return {"source_sha256": sorted(sources),
            "hourly": [{"hour": hour, **dict(zip(fields, key)), **arm_metrics(rows)}
                       for (hour, key), rows in sorted(buckets.items())],
            "undated": [{**dict(zip(fields, key)), **arm_metrics(rows)} for key, rows in sorted(undated.items())]}


def read_report(path):
    with path.open("rb") as stream:
        raw = stream.read(1048577)
    if len(raw) > 1048576:
        raise ValueError("saved report exceeds 1 MiB")
    return raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--batch", action="store_true", help="pool distinct fixed corpus pairs")
    mode.add_argument("--hourly", action="store_true", help="group protected fixed pairs by UTC start hour")
    parser.add_argument("reports", type=Path, nargs="+")
    args = parser.parse_args()
    if not (args.batch or args.hourly) and len(args.reports) != 1:
        parser.error("multiple reports require --batch or --hourly")
    try:
        inputs = map(read_report, args.reports)
        result = score_hourly(inputs) if args.hourly else score_batch(inputs) if args.batch else score(next(inputs))
        print(json.dumps(result, indent=2, sort_keys=args.batch or args.hourly))
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, f"Protected probe report could not be scored ({type(error).__name__}).\n")


if __name__ == "__main__":
    main()
