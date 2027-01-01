"""Build and score the frozen SPEC82 web_search plan. Never sends a request."""
import argparse
from collections import Counter
import hashlib
import json
import math
import os
import stat
from pathlib import Path
import runpy
import sys
from urllib.parse import urlsplit

from spec82_protection import bind_protection_identity, protection_status

HERE = Path(__file__).resolve().parent
GOLDEN = HERE.parent / "eval/spec82-golden-v2.json"
PIN = "a3b082c2b36045ff79ca05485157dab8147a0cc32aac3910d4b3e0bc9bfcfcfc"
DATES = runpy.run_path(str(HERE / "spec82-date-benchmark.py"))
PROVIDERS = DATES["PROVIDERS"]


def encode(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                       separators=(",", ":")) + "\n").encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def labels():
    raw = GOLDEN.read_bytes()
    if digest(raw) != PIN:
        raise ValueError("changed golden file")
    return json.loads(raw)["queries"]


def make_plan(rows):
    queries = []
    for row in rows:
        category = row["category"]
        args = {"query": row["query"], "language": "zh-CN" if row["language"] == "zh" else "en"}
        if category == "news":
            args.update(categories="news", news_mode="ranked")
        if category == "strict_day":
            args.update(time_range="day", time_window_strict=True, news_mode="verified", news_window=row["window"])
        item = {"id": row["id"], "arguments": args}
        if category == "strict_day":
            item["reference_clock"] = row["reference_clock"]
        queries.append(item)
    return {"schema": "wag.spec82.gateway-plan.v1", "golden_plan_sha256": PIN, "queries": queries}


def provider_outcomes(payload, results, ranked, expected, flags):
    # Route decisions include skipped and cached attempts. Never infer billed calls.
    statuses = DATES["provider_statuses"](payload)
    attribution = {}
    matched = {}
    for result, valid, ranked_url in zip(results[:10], flags[:10], ranked, strict=True):
        if not valid:
            continue
        names = result.get("providers")
        if not isinstance(names, list) or not names or not all(
                name in (*PROVIDERS, "searxng", "gdelt", "local_index") for name in names):
            raise ValueError("missing provider attribution")
        if any(statuses.get(name) not in ("success", "cache_hit") for name in names if name in PROVIDERS):
            raise ValueError("unmatched provider result")
        attribution.setdefault(result["url"], set()).update(names)
        # In strict mode ranked_url is None when this particular publication
        # day misses the label, even if another row matches the same URL.
        if ranked_url in expected:
            matched.setdefault(ranked_url, set()).update(names)
    return {name: {"status": status,
                   "urls_at_10": sum(name in sources for sources in attribution.values()),
                   "expected_at_10": sum(name in sources for sources in matched.values()),
                   "exclusive_expected_at_10": sum(sources == {name} for sources in matched.values())}
            for name, status in statuses.items()}


def complete_response(row):
    return row["status"] in ("returned", "empty") and row["protection"] != "partial"


def provider_summary(rows):
    routed = [r["provider_outcomes"] for r in rows if "provider_outcomes" in r and complete_response(r)]
    excluded = [r["provider_outcomes"] for r in rows if "provider_outcomes" in r and not complete_response(r)]
    summary = {}
    for name in PROVIDERS:
        entries = [route[name] for route in routed if name in route]
        summary[name] = {"decisions": len(entries), "statuses": dict(Counter(e["status"] for e in entries)),
                         "queries_with_url_at_10": sum(e["urls_at_10"] > 0 for e in entries),
                         "queries_with_expected_at_10": sum(e["expected_at_10"] > 0 for e in entries),
                         "queries_with_exclusive_expected_at_10": sum(e["exclusive_expected_at_10"] > 0 for e in entries)}
    return {"responses_with_routing": len(routed),
            "excluded_routing_responses": len(excluded),
            "excluded_statuses": {name: dict(Counter(route[name]["status"] for route in excluded if name in route))
                                  for name in PROVIDERS},
            "providers": summary}


def evaluate(row, planned, attempt, require_protection=True):
    strict = row["category"] == "strict_day"
    outcome = {"id": row["id"], "category": row["category"], "language": row["language"],
               "status": "not_run", "elapsed_ms": None, "result_count": None,
               "recall_at_10": 0, "first_expected": False, "first_expected_rank_at_10": None, "distinct_hosts": None,
               "verified": 0, "nonverified": 0, "protection": None}
    if attempt is None:
        return outcome
    args = planned["arguments"]
    elapsed = attempt["elapsed_ms"]
    if (encode(attempt["arguments"]) != encode(args) or type(elapsed) not in (int, float)
            or not 0 <= elapsed < math.inf or ("response" in attempt) == ("failure" in attempt)):
        raise ValueError("invalid capture")
    outcome["elapsed_ms"] = elapsed
    if "failure" in attempt:
        if attempt["failure"] not in DATES["CAPTURE_FAILURES"]:
            raise ValueError("unknown failure")
        return dict(outcome, status=attempt["failure"])
    response = attempt["response"]
    payload = response.get("structuredContent", {})
    results = payload.get("results", [])
    if not isinstance(results, list) or not all(isinstance(r, dict) for r in results):
        raise ValueError("invalid results")
    outcome["status"] = "tool_error" if response.get("isError") is True else "invalid_response"
    if strict:
        outcome["nonverified"] = len(results)
    # Legacy replays may omit the summary, but cannot override one that exists.
    check_protection = require_protection or "outbound_protection" in payload
    if check_protection:
        outcome["protection"] = protection_status(payload)
    if response.get("isError") is True and payload.get("error", {}).get("kind") == "outbound_protection_refused":
        return dict(outcome, status="refused")
    if check_protection:
        status = outcome["protection"]
        if status is None:
            return outcome
        if status in ("refused", "unfinished"):
            return dict(outcome, status=status)
    if outcome["protection"] == "partial" and not results:
        return outcome
    if (response.get("isError", False) is not False or "error" in payload or "error" in response
            or not DATES["consistent_success"](response, payload) or payload.get("query") != row["query"]
            or "results" not in payload or any(not DATES["publisher_url"](r.get("url")) for r in results)):
        return outcome
    expected = {e["url"] for e in row["expected"]}
    eligible = results
    flags = [True] * len(results)
    ranked = [r["url"] for r in results[:10]]
    if strict:
        clock = DATES["instant"](row["reference_clock"])
        reference = clock, {(e["url"], e["published_on"]) for e in row["expected"]}
        status, verified, leaks, _ = DATES["score_attempt"](args, attempt, reference)
        if status not in ("returned", "empty"):
            return outcome
        outcome.update(verified=verified, nonverified=leaks)
        flags = DATES["verified_flags"](results, row["window"], clock)
        eligible = [r for r, valid in zip(results, flags) if valid]
        # Never promote a lower-ranked relevant result when a leaked row is excluded.
        ranked = [r["url"] if valid and (r["url"], r["published_on"]) in reference[1] else None
                  for r, valid in zip(results[:10], flags)]
    hosts = {urlsplit(r["url"]).hostname.lower().removeprefix("www.") for r in eligible}
    if results:
        outcome["diagnostics"] = DATES["result_diagnostics"](results)
    if "provider_attempts" in payload:
        outcome["provider_outcomes"] = provider_outcomes(payload, results, ranked, expected, flags)
    status = DATES["delivery_status"](payload, outcome["protection"] == "partial")
    outcome.update(status=status, result_count=len(results),
                   distinct_hosts=len(hosts), first_expected=bool(ranked and ranked[0] in expected),
                   first_expected_rank_at_10=next((i for i, url in enumerate(ranked, 1) if url in expected), None),
                   recall_at_10=len(set(ranked) & expected) / len(row["expected"]))
    return outcome


def summarize(rows):
    successful = [r for r in rows if r["status"] in ("returned", "empty")]
    complete = [r for r in successful if complete_response(r)]
    times = sorted(r["elapsed_ms"] for r in rows if r["elapsed_ms"] is not None)
    nonempty = sorted(r["elapsed_ms"] for r in successful if r["status"] == "returned")
    total = len(rows)
    return {"planned": total, "captured": len(times), "successful": len(successful),
            "diagnostics": DATES["diagnostic_summary"](successful),
            "statuses": dict(Counter(r["status"] for r in rows)),
            "protection": dict(Counter(r["protection"] for r in rows if r["protection"])),
            "success_rate": len(successful) / total,
            "partial_responses": len(successful) - len(complete),
            "nonpartial_success_rate": len(complete) / total,
            "nonpartial_zero_rate": (sum(r["status"] == "empty" for r in complete) / len(complete)
                                     if complete else None),
            "p95_ms": times[math.ceil(.95 * len(times)) - 1] if times else None,
            "nonempty_p95_ms": nonempty[math.ceil(.95 * len(nonempty)) - 1] if nonempty else None,
            "zero_rate_among_successes": (sum(r["status"] == "empty" for r in successful) / len(successful)
                                          if successful else None),
            "mean_recall_at_10": sum(r["recall_at_10"] for r in complete) / total,
            "first_expected_rate": sum(r["first_expected"] for r in complete) / total,
            "two_host_rate": sum((r["distinct_hosts"] or 0) >= 2 for r in complete) / total}


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate field")
    return fields


REVIEW_V1 = "wag.spec82.gateway-review.v1"
REVIEW_V2 = "wag.spec82.gateway-review.v2"


def review_template(report, attempts, schema=REVIEW_V2):
    """Keep result text private to reviewers. Never infer relevance from a title match."""
    if schema not in (REVIEW_V1, REVIEW_V2):
        raise ValueError("unknown gateway review schema")
    items = []
    for outcome in report["outcomes"]:
        if outcome["status"] not in ("returned", "degraded") or not outcome["result_count"]:
            continue
        attempt = attempts[outcome["id"]]
        results = attempt["response"]["structuredContent"]["results"]
        items.append({"id": outcome["id"], "query": attempt["arguments"]["query"],
                      **({"reference_clock": outcome["reference_clock"],
                          "news_window": attempt["arguments"]["news_window"]} if "reference_clock" in outcome else {}),
                      "first_relevant": None,
                      "results": [{"rank": i, "url": result["url"], "title": result.get("title"),
                                   **({"snippet": result.get("content"), "engine": result.get("engine")}
                                      if schema == REVIEW_V2 else {}),
                                   "original_publisher": None, "cluster": None}
                                  for i, result in enumerate(results, 1)]})
    return {"schema": schema, "captures_sha256": report["captures_sha256"],
            "mode": report["mode"], "items": items}


def apply_review(report, attempts, rows, review):
    supplied = json.loads(review, object_pairs_hook=unique_fields)
    template = review_template(report, attempts, supplied["schema"])
    if not template["items"] or not isinstance(supplied["items"], list):
        raise ValueError("no reviewable results")
    labels_by_id = {row["id"]: row for row in rows}
    eligible_ids = {row["id"] for row in report["outcomes"] if complete_response(row)}
    decisions = {}
    publisher_by_url = {}
    urls = tuple(dict.fromkeys(slot["url"] for item in template["items"] for slot in item["results"]))
    canonical = DATES["local_urls"](urls)
    if not all(canonical.values()):
        raise ValueError("invalid review URL")
    for item, answer in zip(template["items"], supplied["items"], strict=True):
        if type(answer["first_relevant"]) is not bool or not isinstance(answer["results"], list):
            raise ValueError("missing judgement")
        item["first_relevant"] = answer["first_relevant"]
        label = labels_by_id[item["id"]]
        results = attempts[item["id"]]["response"]["structuredContent"]["results"]
        origins, clusters, publishers, top = {}, {}, set(), Counter()
        first = False
        flags = (DATES["verified_flags"](results, label["window"], DATES["instant"](label["reference_clock"]))
                 if label["category"] == "strict_day" else [True] * len(results))
        for slot, decision, valid in zip(item["results"], answer["results"], flags, strict=True):
            publisher, cluster = decision["original_publisher"], decision["cluster"]
            if any(not isinstance(key, str) or not key or key.strip() != key for key in (publisher, cluster)):
                raise ValueError("missing attribution")
            identity = canonical[slot["url"]]
            if (origins.setdefault(cluster, publisher) != publisher
                    or clusters.setdefault(identity, cluster) != cluster
                    or publisher_by_url.setdefault(identity, publisher) != publisher):
                raise ValueError("inconsistent attribution")
            slot.update(original_publisher=publisher, cluster=cluster)
            if slot["rank"] <= 10:
                top[cluster] += 1
            if not valid:
                continue
            publishers.add(publisher)
            if slot["rank"] == 1:
                first = item["first_relevant"]
        decisions[item["id"]] = {"eligible_for_rates": item["id"] in eligible_ids,
                                 "first_relevant": first, "independent_publishers": len(publishers),
                                 "max_cluster_at_10": max(top.values())}
    if encode(template) != encode(supplied):
        raise ValueError("review does not match captures")
    total = len(rows)
    eligible = [d for d in decisions.values() if d["eligible_for_rates"]]
    report["review"] = {
        "sha256": digest(review), "reviewed_queries": len(decisions),
        "excluded_from_rates": len(decisions) - len(eligible),
        "first_relevant_rate": sum(d["first_relevant"] for d in eligible) / total,
        "two_publisher_rate": sum(d["independent_publishers"] >= 2 for d in eligible) / total,
        "max_cluster_at_10": max(d["max_cluster_at_10"] for d in decisions.values()),
        "cluster_violations": [key for key, d in decisions.items() if d["max_cluster_at_10"] > 2],
        "by_query": decisions,
    }
    report["unmeasured"] = ["date_extraction_accuracy", "monthly_cost"]


def calibration(report, quality):
    """Compare the original SPEC82 proposals without freezing or approving them."""
    checks = {}
    mode = report["mode"]

    def check(name, scope, observed, bound, target, denominator, ready):
        comparable = ready and observed is not None and denominator > 0
        checks[name] = {"scope": scope, "observed": observed if comparable else None,
                        "denominator": denominator, bound: target,
                        "within_proposal": (observed >= target if bound == "min" else observed <= target)
                        if comparable else None}

    current = report["nonhistorical"]
    general = report["categories"]["general"]
    strict = report["categories"]["strict_day"]
    check("gateway_success", mode + "_nonhistorical", current["nonpartial_success_rate"], "min", .99,
          current["captured"], current["capture_complete"])
    for category, group, target in (("general", general, 8000), ("strict", strict, 15000)):
        # Historical local timings never represent gateway latency.
        check(category + "_p95_ms", mode, group["p95_ms"], "max", target, group["captured"],
              group["captured"] == group["planned"])
    for category, target in (("general", .10), ("news", .15)):
        group = report["chinese"][category]
        check("zh_" + category + "_zero", mode, group["zero_rate_among_successes"], "max", target,
              group["successful"], group["captured"] == group["planned"])
    wx = report["wechat"]
    check("wechat_expected_at_10", mode, wx["mean_recall_at_10"], "min", .60,
          wx["captured"], wx["captured"] == wx["planned"])
    historical = report.get("historical_replay")
    dates = historical or report["strict_day"]
    date_scope = historical["mode"] if historical else mode
    count = report["coverage"]["historical_queries"] if historical else strict["captured"]
    check("strict_verified_queries", date_scope, dates["verified_query_rate"], "min", .80,
          count, count == strict["planned"])
    check("strict_nonverified_results", date_scope, dates["nonverified_results"], "max", 0,
          count, count == strict["planned"])
    complete = report["coverage"]["both_slices_captured"] if historical else report["capture_complete"]
    n = current["captured"] + count
    ranking = quality if historical else report["overall"]
    check("recall_at_10", quality["mode"], ranking["mean_recall_at_10"], "min", .70, n, complete)
    review = quality.get("review", {})
    for key, bound, target in (("first_relevant_rate", "min", .80), ("two_publisher_rate", "min", .60),
                               ("max_cluster_at_10", "max", 2)):
        denominator = review.get("reviewed_queries", 0) if key == "max_cluster_at_10" else n
        check(key, quality["mode"], review.get(key), bound, target, denominator, complete and bool(review))
    return {"basis": "spec82_proposed", "checks": checks,
            "requires_separate_evidence": ["date_extraction_accuracy", "monthly_cost"]}


def stopped_inventory(directory, read, plan, intent, marker, raw):
    """Count receipts, never infer dispatch or permission from absent files."""
    ids = {q["id"] for q in plan["queries"] if "reference_clock" not in q}
    names = set(os.listdir(directory)) - {"pending-or-stopped.json"}
    present = {key for key in ids if key + ".intent" in names}
    if names != {key + suffix for key in present for suffix in (".intent", ".json")}:
        raise ValueError("unexpected or unpaired batch files")
    records = [raw]
    size = len(raw)
    for key in sorted(present - {intent["id"]}):
        other = json.loads(read(key + ".intent", 1024), object_pairs_hook=unique_fields)
        data = read(key + ".json", 4 * 1024 * 1024)
        size += len(data)
        if size > 64 * 1024 * 1024:
            raise ValueError("batch too large")
        record = json.loads(data, object_pairs_hook=unique_fields)
        if (other != dict(intent, id=key) or len(record["attempts"]) != 1
                or record["attempts"][0]["id"] != key):
            raise ValueError("mismatched batch record")
        records.append(data)
    result = score(*records)
    if (intent["id"] not in present or read("pending-or-stopped.json", 1024) != marker
            or set(os.listdir(directory)) != names | {"pending-or-stopped.json"}):
        raise ValueError("batch changed during inspection")
    totals = Counter()
    unknown = Counter()
    refusals = Counter()
    missing = 0
    for data in records:
        attempt = json.loads(data)["attempts"][0]
        payload = attempt.get("response", {}).get("structuredContent") or {}
        if not protection_status(payload) or not payload["outbound_protection"]["engines"]:
            missing += 1
            continue
        for entry in payload["outbound_protection"]["engines"]:
            totals["reservations"] += entry["reservations"]
            if entry["status"] == "refused" and entry["reservations"] == 0:
                refusals[entry["reason"]] += 1
            for field in ("connection_attempts", "http_attempts"):
                if entry[field] is None:
                    unknown[field] += 1
                elif entry[field] > entry["reservations"]:
                    raise ValueError("attempts exceed reservations")
                else:
                    totals[field] += entry[field]
    return dict(planned=len(ids), recorded=len(records), without_record=len(ids - present),
                statuses=dict(Counter(row["status"] for row in result["outcomes"] if row["id"] in present)),
                records_without_engine_evidence=missing, zero_reservation_refusals=dict(refusals),
                reservations=totals["reservations"],
                **{field: dict(confirmed=totals[field], unknown_entries=unknown[field])
                   for field in ("connection_attempts", "http_attempts")})


def inspect_stopped(directory, *, inventory=False):
    """Check one stopped batch in place. Never grant permission to resume."""
    if not stat.S_ISDIR(directory.lstat().st_mode):
        raise ValueError("invalid batch directory")

    def read(name, limit):
        path = directory / name
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
            raise ValueError("invalid batch file")
        with open(path, "rb", opener=lambda p, flags: os.open(p, flags | getattr(os, "O_NOFOLLOW", 0))) as stream:
            raw = stream.read(limit + 1)
            if len(raw) != info.st_size or not os.path.samestat(info, os.fstat(stream.fileno())):
                raise ValueError("changed batch file")
            return raw

    marker = read("pending-or-stopped.json", 1024)
    intent = json.loads(marker, object_pairs_hook=unique_fields)
    # The original golden runner replaced the lock with just an ID and
    # stopped=true. It cannot attest to the mode or duplicate the intent.
    legacy = isinstance(intent, dict) and set(intent) == {"id", "stopped"} and intent["stopped"] is True
    current = not legacy and intent["plan_sha256"] == DATES["CURRENT_PIN"]
    raw_plan = DATES["CURRENT_PLAN"].read_bytes() if current else encode(make_plan(labels()))
    plan = json.loads(raw_plan)
    key = intent["id"]
    planned = next((q for q in plan["queries"] if q["id"] == key and "reference_clock" not in q), None)
    if legacy:
        if not planned or read("plan.json", len(raw_plan)) != raw_plan:
            raise ValueError("invalid legacy plan")
        legacy_intent = read(key + ".intent", 1024)
        intent = json.loads(legacy_intent, object_pairs_hook=unique_fields)
    if (not planned or intent["mode"] not in ("live", "synthetic")
            or intent != {"plan_sha256": digest(raw_plan), "mode": intent["mode"], "id": key}):
        raise ValueError("invalid batch marker")
    report = {"schema": "wag.spec82.stopped-batch.v1", **intent, "stopped": True,
              "marker_sha256": digest(marker), "receipt": "missing_intent"}
    report["record_authenticated"] = False
    if legacy:
        report.update(receipt="legacy_marker", intent_sha256=digest(legacy_intent))
    else:
        try:
            intent_copy = read(key + ".intent", 1024)
        except FileNotFoundError:
            pass  # Forensic classification only, without a duplicate intent.
        else:
            if intent_copy != marker:
                raise ValueError("mismatched intent")
            report.update(receipt="missing_record", record_authenticated=True)
    try:
        raw = read(key + ".json", 4 * 1024 * 1024)
    except FileNotFoundError:
        return report
    report["record_sha256"] = digest(raw)
    if not raw:
        if report["record_authenticated"]:
            report["receipt"] = "empty_record"
        else:
            report["record_status"] = "empty_record"
        return report
    batch = json.loads(raw, object_pairs_hook=unique_fields)
    if (batch["mode"] != intent["mode"] or len(batch["attempts"]) != 1
            or batch["attempts"][0]["id"] != key):
        raise ValueError("mismatched receipt")
    scored = DATES["score_strict_bytes"](raw_plan, [raw]) if current else score(raw)
    outcome = next(row for row in scored["outcomes"] if row["id"] == key)
    if report["record_authenticated"]:
        report["receipt"] = "recorded"
    report.update(status=outcome["status"], elapsed_ms=outcome["elapsed_ms"],
                  protection=outcome.get("protection"), protection_identity=scored["protection_identity"])
    if current:
        report.update(verified=outcome["verified"], nonverified=outcome["nonverified"])
        if outcome.get("evaluation_day_mismatch"):
            report["evaluation_day_mismatch"] = True
        if "provider_statuses" in outcome:
            report["provider_statuses"] = outcome["provider_statuses"]
    if "provider_outcomes" in outcome:
        report["provider_statuses"] = {name: entry["status"] for name, entry in outcome["provider_outcomes"].items()}
    payload = batch["attempts"][0].get("response", {}).get("structuredContent") or {}
    if stops := DATES["engine_stops"](payload):
        report["engine_stops"] = stops
    if outcome.get("protection") is not None:
        engines = payload["outbound_protection"]["engines"]
        report["engines"] = [{k: entry[k] for k in ("status", "reason", "outcome", "reservations",
                                                    "connection_attempts", "http_attempts")} for entry in engines]
    if inventory and report["record_authenticated"] and not current:
        report["inventory"] = stopped_inventory(directory, read, plan, intent, marker, raw)
    return report


def audit_date_targets(path, rows, report=None, attempts=None):
    """Compare frozen targets with Chinese queries without filtering by publication evidence."""
    targets, provenance = DATES["read_target_hosts"](path)
    scope = [row for row in rows if row["language"] == "zh" and row["category"] != "strict_day"]

    def distribution(groups):
        counts = Counter()
        for results in groups:
            hosts = {urlsplit(r["url"]).hostname.lower().rstrip(".").removeprefix("www.") for r in results}
            counts.update(hosts)
        ranked = sorted(counts, key=lambda host: (-counts[host], host))[:50]
        return {"distinct_hosts": len(counts), "unseen_targets": sorted(targets - counts.keys()),
                "top_50": [{"host": host, "queries": counts[host], "in_targets": host in targets}
                           for host in ranked]}

    result = {"schema": "wag.spec82.date-target-audit.v1", **provenance, "golden_sha256": PIN,
              "scope": "zh_nonhistorical", "planned": len(scope),
              "golden": distribution(row["expected"] for row in scope)}
    if report is not None:
        if report["mode"] != "live" or not report["nonhistorical"]["capture_complete"]:
            raise ValueError("date target comparison requires the full live slice")
        outcomes = {r["id"]: r for r in report["outcomes"]}
        usable = [row["id"] for row in scope if complete_response(outcomes[row["id"]])]
        result["live"] = {"input_sha256": report["input_sha256"], "usable": len(usable),
                          "excluded": len(scope) - len(usable),
                          **distribution(attempts[key]["response"]["structuredContent"]["results"]
                                         for key in usable)}
    return result


def score(raw, *more, template=False, review=None, local_replay=None, date_targets=None):
    rows = labels()
    plan = make_plan(rows)
    capture = json.loads(raw, object_pairs_hook=unique_fields)
    if not isinstance(capture["attempts"], list):
        raise ValueError("invalid attempts")
    for data in more:
        batch = json.loads(data, object_pairs_hook=unique_fields)
        if (batch["mode"] != capture["mode"] or batch["plan_sha256"] != capture["plan_sha256"]
                or not isinstance(batch["attempts"], list)):
            raise ValueError("incompatible captures")
        capture["attempts"].extend(batch["attempts"])
    attempts = {item["id"]: item for item in capture["attempts"]}
    plan_hash = digest(encode(plan))
    if (capture["plan_sha256"] != plan_hash or len(attempts) != len(capture["attempts"])
            or attempts.keys() - {row["id"] for row in rows}
            or capture["mode"] not in ("live", "replay", "synthetic")):
        raise ValueError("invalid batch")
    if capture["mode"] == "live" and any("reference_clock" in q and q["id"] in attempts for q in plan["queries"]):
        raise ValueError("historical query requires replay")
    outcomes = []
    identity = None
    for row, item in zip(rows, plan["queries"], strict=True):
        attempt = attempts.get(row["id"])
        outcome = evaluate(row, item, attempt, capture["mode"] != "replay")
        outcomes.append(outcome)
        # Only a validated native summary establishes identity. Transport
        # failures stay in the denominator without inventing a descriptor.
        if outcome["protection"] is not None:
            identity = bind_protection_identity(identity, attempt["response"]["structuredContent"])
    strict = [r for r in outcomes if r["category"] == "strict_day"]
    current = [r for r in outcomes if r["category"] != "strict_day"]
    wechat = [r for r, label in zip(outcomes, rows) if any(
        urlsplit(e["url"]).hostname == "mp.weixin.qq.com" for e in label["expected"])]
    report = {"schema": "wag.spec82.gateway-score.v1", "mode": capture["mode"],
            "protection_identity": identity,
            "plan_sha256": plan_hash, "captures_sha256": digest(encode(capture) if more else raw),
            "input_sha256": [digest(data) for data in (raw, *more)], "golden_sha256": PIN,
            "capture_complete": len(attempts) == len(rows), "overall": summarize(outcomes),
            "nonhistorical": {"capture_complete": all(r["status"] != "not_run" for r in current),
                              **summarize(current)},
            "official_api": provider_summary(outcomes),
            "categories": {category: summarize([r for r in outcomes if r["category"] == category])
                           for category in sorted({r["category"] for r in outcomes})},
            "chinese": {category: summarize([r for r in outcomes if r["category"] == category
                                             and r["language"] == "zh"]) for category in ("general", "news")},
            "wechat": summarize(wechat),
            "strict_day": {"verified_query_rate": sum(r["verified"] > 0 for r in strict
                                                       if DATES["earns_verified_credit"](r)) / len(strict),
                           "nonverified_results": sum(r["nonverified"] for r in strict)},
            "unmeasured": ["independent_publishers", "reprint_clusters", "date_extraction_accuracy",
                           "monthly_cost", "human_first_result_relevance"], "outcomes": outcomes}
    if date_targets is not None:
        return audit_date_targets(date_targets, rows, report, attempts)
    review_scope = report
    if local_replay is not None:
        local = attach_local_replay(report, local_replay)
        attempts.update(local)
        review_scope = combined_quality(report, rows, local)
        report["combined_quality"] = review_scope
    if template:
        return review_template(review_scope, attempts)
    if review is not None:
        apply_review(review_scope, attempts, rows, review)
    report["calibration"] = calibration(report, review_scope)
    return report


def read_unstopped_capture(path):
    """Read a capture only when its batch directory is not still stopped."""
    # Resolve aliases first so an unlocked-looking symlink cannot expose a
    # receipt that is physically beside a stop marker.
    path = path.resolve(strict=True)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("capture is not a private regular file")
    marker = path.parent / "pending-or-stopped.json"
    # lexists also rejects a dangling symlink. A marker is deliberately kept
    # after uncertain/failed sampling, so its mere presence quarantines every
    # capture beside it from ordinary scoring.
    if os.path.lexists(marker):
        raise ValueError("capture belongs to a stopped batch")
    raw = path.read_bytes()
    after = path.stat()
    if (not stat.S_ISREG(after.st_mode) or after.st_nlink != 1 or after.st_ino != info.st_ino
            or after.st_dev != info.st_dev or len(raw) != after.st_size):
        raise ValueError("capture changed while reading")
    # Detect a capture operation that created the stop marker during the read.
    if os.path.lexists(marker):
        raise ValueError("capture belongs to a stopped batch")
    return raw


def local_strict_plan():
    queries = [item for item in make_plan(labels())["queries"] if "reference_clock" in item]
    for item in queries:
        del item["arguments"]["language"]
    return {"schema": "wag.spec82.local-strict-plan.v1", "golden_plan_sha256": PIN, "queries": queries}


def attach_local_replay(report, directory):
    """Recompute the historical slice without mixing clocks or latency."""
    if report["mode"] != "live":
        raise ValueError("local replay accompanies only a live gateway capture")
    plan = directory / "plan.json"
    captures = directory / "captures.json"
    expected = encode(local_strict_plan())
    if plan.read_bytes() != expected:
        raise ValueError("unexpected local replay plan")
    replay = DATES["score_strict_queries"](plan, captures, GOLDEN)
    if replay.get("mode") != "local_index_replay" or replay["plan_sha256"] != digest(expected):
        raise ValueError("missing local replay evidence")
    raw = captures.read_bytes()
    if digest(raw) != replay["captures_sha256"]:
        raise ValueError("changed replay captures")
    local = {item["id"]: item for item in json.loads(raw)["attempts"]}
    elapsed = sorted(item["elapsed_ms"] for item in local.values())
    if any(type(value) not in (int, float) or not 0 <= value < math.inf for value in elapsed):
        raise ValueError("invalid replay timing")
    report["historical_replay"] = {**replay, "local_p95_ms": elapsed[math.ceil(.95 * len(elapsed)) - 1] if elapsed else None}
    report["coverage"] = {
        "live_queries": report["nonhistorical"]["captured"], "historical_queries": len(elapsed),
        "planned": report["overall"]["planned"],
        "both_slices_captured": report["nonhistorical"]["capture_complete"] and replay["capture_complete"],
    }
    return local


def combined_quality(report, rows, local):
    """Score ranks across both slices without attributing local runs to the live service."""
    replay = report["historical_replay"]
    plans = {q["id"]: q for q in local_strict_plan()["queries"]}
    outcomes = []
    for row, live in zip(rows, report["outcomes"], strict=True):
        key = row["id"]
        historical = key in plans
        value = evaluate(row, plans[key], local.get(key), require_protection=False) if historical else live
        outcomes.append({**{field: value[field] for field in (
            "id", "status", "protection", "result_count", "recall_at_10", "first_expected", "first_expected_rank_at_10")},
            **({"reference_clock": row["reference_clock"]} if historical else {}),
            "mode": "local_index_replay" if historical else "live"})
    inputs = {"live": report["captures_sha256"], "live_files": report["input_sha256"],
              "local_index_replay": replay["captures_sha256"],
              "golden": report["golden_sha256"]}
    return {"mode": "live_with_local_replay", "captures_sha256": digest(encode(inputs)),
            "inputs": inputs, "planned": len(rows),
            "mean_recall_at_10": sum(r["recall_at_10"] for r in outcomes if complete_response(r)) / len(rows),
            "first_expected_rate": sum(r["first_expected"] for r in outcomes if complete_response(r)) / len(rows),
            "unmeasured": list(report["unmeasured"]), "outcomes": outcomes}


def rank_change(a, b):
    if not all(complete_response(r) for r in (a, b)):
        return "excluded"
    before, after = a["first_expected_rank_at_10"], b["first_expected_rank_at_10"]
    if before == after:
        return "missed_both" if before is None else "same_rank"
    if before is None or after is None:
        return "gained" if before is None else "lost"
    return "moved_up" if after < before else "moved_down"


def paired_summary(pairs):
    # Coverage uses every planned ID. Compare quality only on two usable responses.
    usable = [(a, b) for a, b in pairs if rank_change(a, b) != "excluded"]
    changes = Counter(rank_change(a, b) for a, b in usable)
    gains = [b for a, b in usable if rank_change(a, b) == "gained"]
    return {
        "planned": len(pairs), "paired_successes": len(usable),
        "excluded": len(pairs) - len(usable),
        "expected_at_10": dict(changes),
        "official_api_on_gains": provider_summary(gains),
        "empty_to_returned": sum(a["status"] == "empty" and b["status"] == "returned" for a, b in usable),
        "returned_to_empty": sum(a["status"] == "returned" and b["status"] == "empty" for a, b in usable),
        "baseline_paired": summarize([a for a, _ in usable]) if usable else None,
        "candidate_paired": summarize([b for _, b in usable]) if usable else None,
    }


def compare(baseline, candidate):
    if baseline["mode"] != candidate["mode"]:
        raise ValueError("comparison requires the same capture mode")
    pairs = list(zip(baseline["outcomes"], candidate["outcomes"], strict=True))
    if any(a["id"] != b["id"] for a, b in pairs):
        raise ValueError("comparison requires the same query order")
    fields = ("status", "protection", "first_expected_rank_at_10", "elapsed_ms", "verified", "nonverified", "diagnostics")
    return {
        "schema": "wag.spec82.gateway-comparison.v1", "mode": candidate["mode"],
        "plan_sha256": candidate["plan_sha256"], "golden_sha256": PIN,
        **{name: {k: report[k] for k in ("captures_sha256", "input_sha256", "capture_complete", "protection_identity",
                                         "overall", "nonhistorical", "categories", "chinese", "strict_day", "wechat",
                                         "official_api", "calibration")}
           for name, report in (("baseline", baseline), ("candidate", candidate))},
        "overall": paired_summary(pairs),
        "categories": {key: paired_summary([(a, b) for a, b in pairs if a["category"] == key])
                       for key in candidate["categories"]},
        "chinese": {key: paired_summary([(a, b) for a, b in pairs if a["category"] == key and a["language"] == "zh"])
                    for key in candidate["chinese"]},
        "outcomes": [{"id": a["id"], "expected_at_10": rank_change(a, b),
                      **{side: {k: row[k] for k in (*fields, "provider_outcomes") if k in row}
                         for side, row in (("baseline", a), ("candidate", b))}} for a, b in pairs],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--inspect-stopped", type=Path, help="Audit a private stopped batch without resuming it.")
    parser.add_argument("--inventory", action="store_true",
                        help="Count paired receipts in a stopped golden batch without scoring it for acceptance.")
    mode.add_argument("--captures", type=Path, nargs="+")
    parser.add_argument("--local-replay", type=Path, help="Rescore a separate historical archive beside live captures.")
    judgement = parser.add_mutually_exclusive_group()
    judgement.add_argument("--review-template", action="store_true",
                           help="Emit private review data including untrusted titles, URLs, snippets and engines.")
    judgement.add_argument("--review", type=Path)
    judgement.add_argument("--audit-date-targets", type=Path,
                           help="Privately compare 50 frozen hosts with Chinese golden or live results.")
    judgement.add_argument("--baseline-captures", type=Path, nargs="+",
                           help="Compare candidate captures with the same golden plan in a separate run.")
    args = parser.parse_args()
    if args.inventory and not args.inspect_stopped:
        parser.error("--inventory requires --inspect-stopped")
    if args.audit_date_targets and (args.local_replay or args.inspect_stopped):
        parser.error("date target audit requires --plan or --captures without replay")
    if args.local_replay and (not args.captures or args.baseline_captures):
        parser.error("local replay requires a live score report")
    if not args.captures and (args.review_template or args.review or args.baseline_captures):
        parser.error("review and comparison require captures")
    try:
        if args.inspect_stopped:
            sys.stdout.buffer.write(encode(inspect_stopped(args.inspect_stopped, inventory=args.inventory)))
            sys.exit(0)
        if args.plan and args.audit_date_targets:
            sys.stdout.buffer.write(encode(audit_date_targets(args.audit_date_targets, labels())))
            sys.exit(0)
        result = make_plan(labels()) if args.plan else score(
            *(read_unstopped_capture(p) for p in args.captures), template=args.review_template,
            review=args.review.read_bytes() if args.review else None, local_replay=args.local_replay,
            date_targets=args.audit_date_targets)
        if args.baseline_captures:
            result = compare(score(*(read_unstopped_capture(p) for p in args.baseline_captures)), result)
        sys.stdout.buffer.write(encode(result))
    except (ValueError, OSError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        parser.exit(1, "Gateway benchmark rejected the input.\n")
