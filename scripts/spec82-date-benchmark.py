"""Score SPEC82 page dates and strict day MCP results from saved evidence."""

import argparse
from collections import Counter
from functools import lru_cache
from datetime import date, datetime, timezone
import hashlib
import json
import math
import re
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import urlsplit


from spec82_index import CALENDAR_ZONE, GATEWAY, NODE, instant, publication_in_window
from spec82_protection import bind_protection_identity, protection_status

CURRENT_PLAN = Path(__file__).resolve().parent.parent / "eval/spec82-current-strict-v1.json"
CURRENT_PIN = "a36ea892bdb91e393204de0e23d0efe4f727c1007668096758e1581f4d3f6265"
BRIDGE = GATEWAY / "spec82-subscription-evidence.mjs"
MAX_HTML_BYTES = 1048576
DATE_FIELDS = ("published_on", "published_at", "precision")
STATUSES = {"verified", "claimed", "unknown", "out_of_window"}
FAIL_CLOSED_REASONS = {"conflicting_evidence", "mismatched_evidence_url"}
# Capture timing can disqualify a correctly extracted publisher date.
UNKNOWN_REASONS = FAIL_CLOSED_REASONS | {"publication_after_capture", "invalid_snapshot_time"}
WINDOWS = {"calendar_today", "rolling_24h"}
PRECISIONS = {"day", "instant", "month", "unknown-timezone"}
CAPTURE_FAILURES = {"connection", "timeout", "refused", "upstream_error", "invalid_response"}


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate field")
    return fields


def read_snapshot(directory, sample):
    path = (directory / sample["snapshot"]).resolve()
    if not path.is_relative_to(directory) or not path.is_file():
        raise ValueError("snapshot path outside manifest directory")
    with path.open("rb") as stream:
        body = stream.read(MAX_HTML_BYTES + 1)
    if len(body) > MAX_HTML_BYTES or hashlib.sha256(body).hexdigest() != sample["sha256"]:
        raise ValueError("snapshot size or digest mismatch")
    return body.decode("utf-8-sig")


def evaluate(node, sample, html):
    request = {
        "operation": "evaluate",
        "html": html,
        "page_url": sample["url"],
        "validated_url": sample["url"],
        "retrieved_at": sample["retrieved_at"],
        "now": sample["now"],
        "window": sample["window"],
    }
    result = subprocess.run(
        [node, str(BRIDGE)], input=json.dumps(request, ensure_ascii=False).encode(),
        capture_output=True, timeout=20, check=True,
    )
    return json.loads(result.stdout)["evidence"]


def validate_label(sample):
    expected = sample["expected"]
    if expected["status"] not in STATUSES or sample["window"] not in WINDOWS:
        raise ValueError("invalid window or expected status")
    reason = expected.get("reason")
    if reason is not None and (reason not in UNKNOWN_REASONS or expected["status"] != "unknown"):
        raise ValueError("invalid expected fail-closed reason")
    publication = expected["publication"]
    if publication is not None and (
        set(publication) != set(DATE_FIELDS)
        or publication["precision"] not in PRECISIONS
        or not isinstance(publication["published_on"], str)
        or (publication["precision"] == "instant") != isinstance(publication["published_at"], str)
        or (publication["precision"] != "instant" and publication["published_at"] is not None)
    ):
        raise ValueError("invalid expected publication date")
    if expected["status"] in ("verified", "out_of_window") and publication is None:
        raise ValueError("window verdict requires a publication date")
    if publication is not None:
        day = publication["published_on"] + ("-01" if publication["precision"] == "month" else "")
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError("expected a canonical publication date")
        if publication["precision"] == "instant":
            stamp = instant(publication["published_at"])
            if (stamp is None or stamp.date().isoformat() != day
                    or stamp.isoformat(timespec="milliseconds").replace("+00:00", "Z") != publication["published_at"]):
                raise ValueError("expected a UTC timestamp with milliseconds")
        if expected["status"] in ("verified", "out_of_window"):
            evaluated = instant(sample.get("now"))
            captured = instant(sample.get("retrieved_at"))
            if evaluated is None or captured is None:
                raise ValueError("window verdict requires evaluation and capture times")
            cutoff = min(evaluated, captured)
            if publication["precision"] == "day" and sample["window"] == "calendar_today":
                future = day > cutoff.astimezone(CALENDAR_ZONE).date().isoformat()
            elif publication["precision"] == "instant":
                future = stamp > cutoff
            else:
                raise ValueError("publication precision cannot establish this window")
            if future or publication_in_window(publication, sample["window"], evaluated) != (expected["status"] == "verified"):
                raise ValueError("label contradicts the capture or evaluation window")
    return expected


def label_template(batch):
    raw = batch.read_bytes()
    data = json.loads(raw, object_pairs_hook=unique_fields)
    if type(data["version"]) is not int or data["version"] != 1 or not data["documents"]:
        raise ValueError("expected a nonempty snapshot batch")
    samples = []
    seen = set()
    pages = tuple(document["page_url"] for document in data["documents"])
    canonical = local_urls(pages)
    for document in data["documents"]:
        url = document["canonical_url"]
        stamp = document["retrieved_at"]
        if (not publisher_url(url) or urlsplit(url).scheme != "https" or urlsplit(url).query
                or urlsplit(url).fragment or not publisher_url(document["page_url"])
                or urlsplit(document["page_url"]).query or canonical[document["page_url"]] != url
                or document["document_id"] != hashlib.sha256(url.encode()).hexdigest()
                or url in seen or instant(stamp) is None or Path(document["snapshot"]).is_absolute()):
            raise ValueError("invalid snapshot identity")
        seen.add(url)
        read_snapshot(batch.parent, document)
        samples.append({"id": document["document_id"], "url": url, "snapshot": document["snapshot"],
                        "sha256": document["sha256"], "retrieved_at": stamp, "now": stamp,
                        "window": "calendar_today", "expected": {"status": None, "publication": None}})
    return {"batch_sha256": hashlib.sha256(raw).hexdigest(), "samples": samples}


def read_target_hosts(path):
    raw = path.read_bytes()
    names = json.loads(raw, object_pairs_hook=unique_fields)
    source = {}
    if isinstance(names, dict):
        counts = names["searches"]
        total = names["observed_searches"]
        if (names["schema"] != "wag.spec82.date-targets.v1"
                or not re.fullmatch(r"[0-9a-f]{64}", names["audit_sha256"])
                or not re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", names["utc_month"])
                or names["utc_month"] >= datetime.now(timezone.utc).strftime("%Y-%m")
                or type(total) is not int or type(names["distinct_hosts"]) is not int
                or names["distinct_hosts"] < 50 or not isinstance(counts, list) or len(counts) != 50
                or any(type(n) is not int or not 0 < n <= total for n in counts)):
            raise ValueError("invalid publisher audit")
        source = {key: names[key] for key in ("audit_sha256", "utc_month", "observed_searches", "distinct_hosts")}
        names = names["hosts"]
    if not isinstance(names, list) or len(names) != 50:
        raise ValueError("expected 50 target hosts")
    if source:
        order = [(-count, host) for count, host in zip(counts, names)]
        if order != sorted(order):
            raise ValueError("invalid publisher order")
    targets = {name.lower().removesuffix(".").removeprefix("www.") for name in names}
    if len(targets) != 50 or any(len(name) > 253 or not re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}", name) for name in targets):
        raise ValueError("invalid or duplicate target hosts")
    return targets, {"target_hosts_sha256": hashlib.sha256(raw).hexdigest(),
                     **({"target_host_audit": source} if source else {})}


def host_coverage(path, hosts):
    targets, provenance = read_target_hosts(path)
    missing = sorted(name for name in targets if not hosts.get(name, {}).get("dated"))
    coverage = {**provenance, "dated_target_hosts": 50 - len(missing), "missing_dated_target_hosts": missing}
    # Subscription inventory callers have coverage counts only, without scored pages.
    if any(not {"pages", "dated", "correct"} <= stats.keys() for stats in hosts.values()):
        return coverage
    selected = [stats for host, stats in hosts.items() if host in targets]
    pages = sum(stats["pages"] for stats in selected)
    dated = sum(stats["dated"] for stats in selected)
    correct = sum(stats["correct"] for stats in selected)
    return {**coverage,
            "target_sample": {
                "pages": pages, "excluded_pages": sum(stats["pages"] for stats in hosts.values()) - pages,
                "date_denominator": dated, "dates_correct": correct,
                "date_accuracy": correct / dated if dated else None,
                "date_accuracy_at_least_95_percent": dated > 0 and 20 * correct >= 19 * dated,
            }}


def reviewed_samples(manifest, batch):
    manifest_bytes = manifest.read_bytes()
    labels = json.loads(manifest_bytes, object_pairs_hook=unique_fields)
    samples = labels["samples"]
    if "batches" in labels or any("batch_sha256" in sample for sample in samples):
        raise ValueError("pooled labels require the original batch set")
    if batch or "batch_sha256" in labels:
        if not batch or batch.parent != manifest.parent:
            raise ValueError("supply original batch beside labels")
        template = label_template(batch)
        blank = [dict(row, expected={"status": None, "publication": None}) for row in samples]
        if labels.get("batch_sha256") != template["batch_sha256"] or blank != template["samples"]:
            raise ValueError("labels do not match the snapshot batch")
    ids = [row["id"] for row in samples]
    urls = [row["url"] for row in samples]
    if not samples or len(ids) != len(set(ids)) or len(urls) != len(set(urls)):
        raise ValueError("manifest needs unique sample IDs and page URLs")
    for sample in samples:
        validate_label(sample)
    return samples, {
        **({"batch_sha256": labels["batch_sha256"]} if batch else {}),
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
    }


def score(manifest, node, batch=None, target_hosts=None):
    samples, provenance = reviewed_samples(manifest, batch)
    return score_pages([(manifest.parent, sample, None) for sample in samples], node, target_hosts, provenance)


def select_pages(inputs):
    """Choose the earliest capture before extraction, independent of input order."""
    pages = {}
    receipts = {}
    reviews = {}
    for directory, samples, receipt in inputs:
        digest = receipt["batch_sha256"]
        if digest in receipts:
            raise ValueError("duplicate batch")
        receipts[digest] = {**receipt, "captured": len(samples), "selected": 0}
        for sample in samples:
            key = sample["id"]
            stamp = instant(sample["retrieved_at"])
            review = (sample["sha256"], sample["expected"])
            if reviews.setdefault((key, stamp), review) != review:
                raise ValueError("conflicting reviews at the same capture time")
            prior = pages.get(key)
            if not prior or (stamp, digest) < (instant(prior[1]["retrieved_at"]), prior[2]):
                pages[key] = (directory, sample, digest)
    if not pages:
        raise ValueError("no reviewed snapshots")
    for _, _, digest in pages.values():
        receipts[digest]["selected"] += 1
    return [pages[key] for key in sorted(pages)], {
        "batches": [receipts[key] for key in sorted(receipts)],
        "repeat_captures": sum(item["captured"] for item in receipts.values()) - len(pages),
    }


def score_batches(pairs, node, target_hosts=None):
    pages, provenance = select_pages((manifest.resolve().parent, *reviewed_samples(manifest.resolve(), batch.resolve()))
                                     for batch, manifest in pairs)
    for receipt in provenance["batches"]:
        receipt["reviewed"] = receipt.pop("captured")
    return score_pages(pages, node, target_hosts, provenance)


def page_scope(url):
    page = urlsplit(url)
    host = page.hostname.lower().rstrip(".").removeprefix("www.")
    wechat = (page.scheme == "https" and page.netloc == "mp.weixin.qq.com"
              and bool(re.fullmatch(r"/s/[A-Za-z0-9_-]+", page.path)))
    return host, wechat


def pool_batches(batches, target_hosts, manifest=None, node=None):
    def inputs():
        for path in batches:
            batch = path.resolve()
            template = label_template(batch)
            yield batch.parent, template["samples"], {"batch_sha256": template["batch_sha256"]}

    pages, provenance = select_pages(inputs())
    targets, audit = read_target_hosts(target_hosts)
    scopes = [page_scope(sample["url"]) for _, sample, _ in pages]
    hosts = Counter(host for host, _ in scopes)
    template = {"schema": "wag.spec82.date-review.v1", **provenance, **audit,
                "coverage_before_review": {
                    "pages": len(pages), "pages_short_of_200": max(0, 200 - len(pages)),
                    "unique_snapshots": len({sample["sha256"] for _, sample, _ in pages}),
                    "wechat_articles": sum(article for _, article in scopes),
                    "target_pages": {host: hosts[host] for host in sorted(targets)},
                    "missing_targets": sorted(targets - hosts.keys())},
                "samples": [dict(sample, batch_sha256=digest) for _, sample, digest in pages]}
    if manifest is None:
        return template
    raw = manifest.read_bytes()
    labels = json.loads(raw, object_pairs_hook=unique_fields)
    expected = [sample["expected"] for sample in labels["samples"]]
    labels["samples"] = [dict(sample, expected={"status": None, "publication": None})
                         for sample in labels["samples"]]
    if json.dumps(labels, sort_keys=True, allow_nan=False) != json.dumps(template, sort_keys=True):
        raise ValueError("review changed the frozen snapshot selection")
    for (_, sample, _), verdict in zip(pages, expected, strict=True):
        sample["expected"] = verdict
        validate_label(sample)
    report = score_pages(pages, node, target_hosts, {
        **provenance, "manifest_sha256": hashlib.sha256(raw).hexdigest(), "reviewed_pages": len(pages)})
    if report["coverage"]["target_hosts_sha256"] != audit["target_hosts_sha256"]:
        raise ValueError("target list changed while scoring")
    return report


def score_pages(pages, node, target_hosts, provenance):
    outcomes = []
    evidence_urls = set()
    hosts = {}
    bodies = {}
    wechat_articles = 0
    wechat_correct = 0
    mismatches = Counter()
    for directory, sample, digest in pages:
        expected = sample["expected"]
        result = evaluate(node, sample, read_snapshot(directory, sample))
        if result["evidence_url"] in evidence_urls:
            raise ValueError("duplicate normalized page URL")
        evidence_urls.add(result["evidence_url"])
        host, wechat = page_scope(result["evidence_url"])
        stats = hosts.setdefault(host, {"pages": 0, "dated": 0, "correct": 0})
        stats["pages"] += 1
        bodies.setdefault(sample["sha256"], []).append((sample["id"], expected["publication"]))
        actual = {key: result[key] for key in DATE_FIELDS}
        publication = expected["publication"]
        reason = result.get("reason")
        if publication is None:
            extraction = "unscored"
        elif reason in FAIL_CLOSED_REASONS:
            extraction = "rejected"
        elif actual["published_on"] is None:
            extraction = "missing"
        else:
            extraction = "correct" if actual == publication else "mismatch"
        # Assign one primary difference per incorrect tuple. A matching
        # publication day alone cannot establish a verified instant.
        mismatch = None
        if extraction == "mismatch":
            mismatch = next(key for key in ("published_on", "precision", "published_at")
                            if actual[key] != publication[key])
            mismatches[mismatch] += 1
        date_match = extraction == "correct" if publication is not None else None
        if date_match is not None:
            stats["dated"] += 1
            stats["correct"] += int(date_match)
            # Match the publisher byline scope before grouping www aliases for host coverage.
            if wechat:
                wechat_articles += 1
                wechat_correct += int(date_match)
        outcomes.append({
            **({"batch_sha256": digest} if digest else {}),
            "id": sample["id"], "date_match": date_match, "extraction": extraction,
            **({"mismatch_field": mismatch} if mismatch else {}),
            "expected_status": expected["status"], "status": result["status"],
            "reason": reason, "publication": actual,
            **({"expected_reason": expected["reason"], "reason_match": reason == expected["reason"]}
               if "reason" in expected else {}),
        })

    date_samples = [row for row in outcomes if row["date_match"] is not None]
    dates_correct = sum(row["date_match"] for row in date_samples)
    extraction_counts = Counter(row["extraction"] for row in outcomes)
    duplicates = [{"sample_ids": [key for key, _ in group],
                   "publication_labels_differ": any(label != group[0][1] for _, label in group)}
                  for group in bodies.values() if len(group) > 1]
    return {
        **provenance,
        "page_count": len(outcomes),
        "coverage": {
            **(host_coverage(target_hosts, hosts) if target_hosts else {}),
            "pages_short_of_200": max(0, 200 - len(outcomes)),
            "unique_snapshots": len(bodies),
            "duplicate_snapshots": duplicates,
            "unique_dated_snapshots": sum(any(label is not None for _, label in group) for group in bodies.values()),
            "hosts": len(hosts),
            "dated_hosts": sum(stats["dated"] > 0 for stats in hosts.values()),
            "wechat_dated_pages": hosts.get("mp.weixin.qq.com", {}).get("dated", 0),
            "wechat_dated_articles": wechat_articles,
            "wechat_dates_correct": wechat_correct,
            "by_host": dict(sorted(hosts.items())),
        },
        "date_denominator": len(date_samples),
        "dates_correct": dates_correct,
        "dates_missing": extraction_counts["missing"],
        "dates_mismatched": extraction_counts["mismatch"],
        "mismatches_by_field": {key: mismatches[key] for key in DATE_FIELDS},
        "dates_rejected": extraction_counts["rejected"],
        "unscored_publications": extraction_counts["unscored"],
        "verified_without_reference_date": sum(row["status"] == "verified" and row["date_match"] is None
                                                for row in outcomes),
        "date_accuracy": dates_correct / len(date_samples) if date_samples else None,
        "date_accuracy_at_least_95_percent": bool(date_samples) and 20 * dates_correct >= 19 * len(date_samples),
        "status_correct": sum(row["status"] == row["expected_status"] for row in outcomes),
        "reason_denominator": sum("reason_match" in row for row in outcomes),
        "reasons_correct": sum(row.get("reason_match", False) for row in outcomes),
        "false_verified": sum(row["status"] == "verified" and row["expected_status"] != "verified" for row in outcomes),
        "outcomes": outcomes,
    }


def publisher_url(url):
    if not isinstance(url, str) or not url:
        return False
    try:
        parsed = urlsplit(url)
        _ = parsed.port
        return (parsed.scheme in {"http", "https"} and bool(parsed.hostname) and parsed.username is None
                and not any(c.isspace() or c == "\\" for c in url))
    except ValueError:
        return False


@lru_cache(maxsize=64)
def local_urls(urls):
    if not urls:
        return {}
    request = json.dumps({"operation": "local_urls", "urls": urls}).encode()
    # A complete 150-query review may exceed the evidence bridge's input cap.
    if len(request) > 1_100_000:
        if len(urls) == 1:
            raise ValueError("oversized publisher URL")
        middle = len(urls) // 2
        return {**local_urls(urls[:middle]), **local_urls(urls[middle:])}
    try:
        result = subprocess.run([NODE, str(BRIDGE)], input=request, capture_output=True, timeout=20, check=True)
    except subprocess.SubprocessError as error:
        raise ValueError("local URL normalization failed") from error
    return dict(zip(urls, json.loads(result.stdout), strict=True))


@lru_cache(maxsize=64)
def publication_levels(sources):
    """Use the extractor's selector rules once per distinct batch of sources."""
    if not sources:
        return {}
    request = json.dumps({"operation": "publication_levels", "sources": sources}).encode()
    try:
        result = subprocess.run([NODE, str(BRIDGE)], input=request, capture_output=True, timeout=20, check=True)
    except subprocess.SubprocessError as error:
        raise ValueError("publication selector validation failed") from error
    return dict(zip(sources, json.loads(result.stdout), strict=True))


def verified_flags(rows, window, evaluated_at):
    urls = []
    sources = set()
    for row in rows:
        proof = row.get("spec82_evidence")
        if isinstance(proof, dict) and isinstance(proof.get("source"), str):
            sources.add(proof["source"])
        raw = proof.get("evidence_url") if isinstance(proof, dict) else None
        if row.get("provider") == "local_index" and raw != row.get("url") and publisher_url(raw):
            urls.append(raw)
    normalized = local_urls(tuple(dict.fromkeys(urls)))
    levels = publication_levels(tuple(sorted(sources)))
    return [verified_result(row, window, evaluated_at, normalized, levels) for row in rows]


def verified_result(row, window, evaluated_at, normalized=None, levels=None):
    evidence = row.get("spec82_evidence") or {}
    news = row.get("news_evidence") or {}
    if not isinstance(evidence, dict) or not isinstance(news, dict):
        return False
    source = evidence.get("source")
    url = row.get("url")
    raw = evidence.get("evidence_url")
    if not publisher_url(url) or not publisher_url(raw) or raw != news.get("evidence_url"):
        return False
    if ("final_url" in row and row["final_url"] != url) or (
            "source" in row and (not isinstance(row["source"], dict) or row["source"].get("url") != url)):
        return False
    origin = row.get("source")
    if (raw != url or row.get("provider") == "local_index" or row.get("engine") == "local_index"
            or (isinstance(origin, dict) and origin.get("search_engine") == "local_index")):
        if (row.get("provider") != "local_index" or row.get("engine") != "local_index"
                or not isinstance(origin, dict) or origin.get("url") != url
                or origin.get("search_engine") != "local_index"):
            return False
        if raw != url and (normalized if normalized is not None else local_urls((raw,))).get(raw) != url:
            return False
        # An archive may be newer than the replay clock, but cannot prove a later publication.
        retrieved = row.get("retrieved_at")
        observed = instant(retrieved)
        if observed is None or evidence.get("checked_at") != retrieved or news.get("checked_at") != retrieved:
            return False
        if row.get("precision") == "day":
            try:
                captured_day = observed.astimezone(CALENDAR_ZONE).date().isoformat()
            except OverflowError:
                return False
            if not isinstance(row.get("published_on"), str) or row["published_on"] > captured_day:
                return False
        elif (published := instant(row.get("published_at"))) is None or published > observed:
            return False
    return (
        row.get("state") == "verified"
        and row.get("policy") == "spec82_page_only"
        and row.get("time_range_status") == "within"
        and evidence.get("status") == "verified"
        and evidence.get("evidence_level") in ("E1", "E2")
        and row.get("date_level") == evidence["evidence_level"]
        and type(evidence.get("conflict_count")) is int and evidence["conflict_count"] == 0
        and evidence.get("conflicts", []) == [] and evidence.get("reason") is None
        and news.get("status") == "verified"
        and news.get("verified_eligible") is True
        and news.get("source_kind") == "page_publisher"
        and type(news.get("conflict_count")) is int and news["conflict_count"] == 0
        and news.get("conflicts", []) == [] and news.get("reason") is None
        and isinstance(source, str) and news.get("source") == source
        and (levels if levels is not None else publication_levels((source,))).get(source) == evidence["evidence_level"]
        and all(row.get(key) == evidence.get(key) == news.get(key) for key in DATE_FIELDS)
        and publication_in_window(row, window, evaluated_at)
    )


PROVIDER_BATCH_STOPS = {"rate_limited", "budget_storage_error", "budget_clock_invalid",
                        "budget_clock_regression", "budget_period_changed"}


PROVIDERS = ("baidu", "aliyun", "tencent")
PROVIDER_STATUSES = {
    "success", "empty", "cache_hit", "timeout", "provider_unconfigured", "provider_configuration_error",
    "provider_capacity_exhausted", "verification_budget_exhausted", "budget_exhausted", "authentication",
    *PROVIDER_BATCH_STOPS,
    "upstream_error", "invalid_response", "transport_error", "response_too_large", "provider_version_mismatch",
}


def provider_statuses(payload):
    statuses = {}
    attempts = payload["provider_attempts"]
    if not isinstance(attempts, list):
        raise ValueError("invalid routing decisions")
    for item in attempts:
        name = item["provider"]
        if name not in PROVIDERS or name in statuses or item["status"] not in PROVIDER_STATUSES:
            raise ValueError("invalid provider or status")
        statuses[name] = item["status"]
    return statuses


# Match the capture stop signals in gateway/engine-health.mjs even when a
# historical response omitted or undercounted its failure_classes summary.
ENGINE_LIMIT = re.compile(
    r"频繁|限流|too many requests|rate[\s_-]?limit|^429$|"
    r"\b(?:http(?:/\d(?:\.\d)?)?|status(?: code)?)[:\s=]+429\b", re.I | re.ASCII)
ENGINE_FORBIDDEN = re.compile(r"拒绝访问|forbidden|access denied|blocked", re.I | re.ASCII)


def engine_stops(payload):
    counts = payload.get("failure_classes") or {}
    stops = {key for key in ("captcha", "access_denied", "forbidden", "rate_limited")
             if isinstance(counts, dict) and counts.get(key)}
    reason = payload.get("reason")
    if reason in ("captcha", "access_denied", "rate_limited", "challenge_unknown",
                  "outbound_protection_refused", "lock_busy"):
        stops.add(reason)
    elif reason in ("upstream_rate_limited", "token_rate_limit"):
        stops.add("rate_limited")
    failures = payload.get("unresponsive_engines")
    for entry in failures if isinstance(failures, list) else []:
        if not isinstance(entry, list) or len(entry) < 2 or not isinstance(entry[1], str):
            continue
        text = entry[1].strip()
        if "验证码" in text or "captcha" in text.lower():
            stops.add("captcha")
        elif ENGINE_LIMIT.search(text):
            stops.add("rate_limited")
        elif ENGINE_FORBIDDEN.search(text):
            stops.add("access_denied")
    return sorted(stops)


def delivery_status(payload, partial):
    attempts = payload.get("provider_attempts", [])
    if not isinstance(attempts, list) or any(not isinstance(item, dict) for item in attempts):
        raise ValueError("invalid provider attempts")
    stopped = any(item["status"] in PROVIDER_BATCH_STOPS for item in attempts)
    if not partial and (stopped or engine_stops(payload) or payload.get("degraded") is True or payload.get("retryable") is False):
        return "degraded"
    return "returned" if payload["results"] else "empty"


def earns_verified_credit(row):
    return row["status"] == "returned" and row.get("protection") != "partial"


def consistent_success(response, payload):
    """Check both WAG representations when present. Older fixtures only kept structuredContent."""
    if any(type(payload[key]) is not bool for key in ("retryable", "degraded") if key in payload):
        return False
    codes = [payload[key] for key in ("http_status", "status") if key in payload]
    if (payload.get("blocked_reason") is not None or
            any(type(code) is not int or not 200 <= code < 300 or code != codes[0] for code in codes)):
        return False
    if "content" not in response:
        return True
    content = response["content"]
    if (not isinstance(content, list) or len(content) != 1 or not isinstance(content[0], dict)
            or content[0].get("type") != "text" or not isinstance(content[0].get("text"), str)):
        return False
    try:
        value = json.loads(content[0]["text"], object_pairs_hook=unique_fields)
        # Plain dict equality conflates booleans with numeric values.
        return json.dumps(value, sort_keys=True, allow_nan=False) == json.dumps(payload, sort_keys=True, allow_nan=False)
    except (ValueError, RecursionError):
        return False


def score_attempt(arguments, attempt, reference=None):
    if attempt is None:
        return "not_run", 0, 0, 0
    if json.dumps(attempt["arguments"], sort_keys=True, allow_nan=False) != json.dumps(arguments, sort_keys=True, allow_nan=False):
        raise ValueError("capture arguments do not match the frozen query")
    if "failure" in attempt:
        if attempt["failure"] not in CAPTURE_FAILURES or "response" in attempt:
            raise ValueError("invalid capture failure")
        return attempt["failure"], 0, 0, 0
    response = attempt["response"]
    payload = response.get("structuredContent") or {}
    rows = payload.get("results", [])
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("invalid result list in strict query capture")
    if "outbound_protection" in payload:
        protection = payload["outbound_protection"]
        status = protection.get("status") if isinstance(protection, dict) else None
        if status in ("refused", "unfinished"):
            return status, 0, len(rows), 0
        if status not in ("complete", "partial"):
            return "invalid_response", 0, len(rows), 0
        if status == "partial" and not rows and response.get("isError") is not True:
            return "invalid_response", 0, 0, 0
    if response.get("isError") is True and (payload.get("error") or {}).get("kind") == "outbound_protection_refused":
        return "refused", 0, len(rows), 0
    if response.get("isError") is True or "error" in payload or "error" in response:
        return "tool_error", 0, len(rows), 0
    if response.get("isError", False) is not False or not consistent_success(response, payload):
        return "invalid_response", 0, len(rows), 0
    window = arguments["news_window"]
    verification = payload.get("news_verification") or {}
    evaluated_at = instant(verification.get("evaluated_at"))
    if (payload.get("query") != arguments["query"]
            or payload.get("time_range") != "day"
            or payload.get("time_range_applied") is not True
            or payload.get("time_window_strict") is not True
            or payload.get("evidence_policy") != "spec82_page_only"
            or verification.get("window") != window or evaluated_at is None
            or (reference is not None and evaluated_at != reference[0])
            or "results" not in payload):
        return "invalid_response", 0, len(rows), 0
    verified = [row for row, valid in zip(rows, verified_flags(rows, window, evaluated_at)) if valid]
    expected = sum((row["url"], row["published_on"]) in reference[1] for row in verified) if reference else 0
    return ("returned" if rows else "empty"), len(verified), len(rows) - len(verified), expected


def golden_references(golden, plan, queries):
    golden_bytes = golden.read_bytes()
    digest = hashlib.sha256(golden_bytes).hexdigest()
    if plan.get("golden_plan_sha256") != digest:
        raise ValueError("strict plan does not match the golden file digest")
    labels = [label for label in json.loads(golden_bytes, object_pairs_hook=unique_fields)["queries"] if label["category"] == "strict_day"]
    by_id = {label["id"]: label for label in labels}
    if len(by_id) != len(labels) or by_id.keys() != {row["id"] for row in queries}:
        raise ValueError("strict plan must cover all golden strict-day query IDs")
    references = {}
    for row in queries:
        label = by_id[row["id"]]
        arguments = row["arguments"]
        if arguments["query"] != label["query"] or arguments["news_window"] != label["window"]:
            raise ValueError("strict plan query or window does not match the golden label")
        clock = instant(label["reference_clock"])
        if plan.get("schema") == "wag.spec82.local-strict-plan.v1" and (
                row.get("reference_clock") != label["reference_clock"] or
                set(arguments) != {"query", "news_window", "news_mode", "time_range", "time_window_strict"}):
            raise ValueError("local replay requires the exact golden reference clock and local arguments")
        targets = {(target["url"], date.fromisoformat(target["published_on"]).isoformat()) for target in label["expected"]}
        if clock is None or not targets or not all(publisher_url(url) for url, _ in targets):
            raise ValueError("golden label requires a reference clock and publisher URLs")
        references[row["id"]] = (clock, targets)
    return digest, references


def result_diagnostics(results):
    """Check the public diagnostics independently of relevance and date verification."""
    issues = {}
    for rank, row in enumerate(results, 1):
        invalid = []
        provider = row.get("provider")
        level = row.get("date_level")
        state = row.get("state")
        representative = row.get("cluster_representative")
        if provider not in ("searxng", "gdelt", "local_index", "baidu", "aliyun", "tencent"):
            invalid.append("provider")
        if level not in ("E1", "E2", "E3", "E4", "E5"):
            invalid.append("date_level")
        if state not in ("verified", "claimed", "unknown", "out_of_window", "read_failure"):
            invalid.append("state")
        elif ((state in ("verified", "out_of_window") and level not in ("E1", "E2"))
              or (state == "claimed" and level != "E4")):
            invalid.append("state_level_mismatch")
        if type(representative) is not bool:
            invalid.append("cluster_representative")
        proof = row.get("spec82_evidence")
        proof = proof if isinstance(proof, dict) else {}
        if provider == "local_index":
            if not isinstance(proof.get("publisher"), str) or not proof["publisher"].strip():
                invalid.append("publisher")
        if provider == "local_index" or "source_tier" in proof:
            if proof.get("source_tier") not in ("T1", "T2", "T3", "T4", "T5"):
                invalid.append("source_tier")
        if provider == "local_index" or representative is True or "reprint_count" in proof:
            copies = proof.get("reprint_count")
            if type(copies) is not int or not 0 <= copies < 2**53:
                invalid.append("reprint_count")
            elif type(representative) is bool and representative != (copies > 0):
                invalid.append("cluster_count_mismatch")
        if invalid:
            issues[str(rank)] = invalid
    return {"results": len(results), "invalid_by_rank": issues}


def diagnostic_summary(outcomes):
    checked = [row["diagnostics"] for row in outcomes if "diagnostics" in row]
    total = sum(item["results"] for item in checked)
    invalid = sum(len(item["invalid_by_rank"]) for item in checked)
    counts = Counter(field for item in checked for fields in item["invalid_by_rank"].values() for field in fields)
    return {"results": total, "invalid_results": invalid, "issues": dict(counts),
            "complete_rate": (total - invalid) / total if total else None}


def validate_local_capture(attempt, reference):
    payload = attempt["response"]["structuredContent"]
    verification = payload["news_verification"]
    counters = (payload["attempts"], verification["read_attempts"])
    if ("outbound_protection" in payload or any(type(n) is not int or n != 0 for n in counters)
            or payload["provider_attempts"] != []
            or verification["source"] != "local_index" or instant(verification["evaluated_at"]) != reference[0]
            or any(row.get("provider") != "local_index" or row.get("engine") != "local_index"
                   or row.get("providers") != ["local_index"] or row["source"]["search_engine"] != "local_index"
                   or row["source"]["url"] != row["url"] for row in payload["results"])):
        raise ValueError("not an isolated local replay")


def score_strict_queries(plan, captures, golden=None):
    paths = captures if isinstance(captures, list) else [captures]
    return score_strict_bytes(plan.read_bytes(), [p.read_bytes() for p in paths], golden)


def score_strict_bytes(plan_bytes, records, golden=None):
    plan_digest = hashlib.sha256(plan_bytes).hexdigest()
    plan_data = json.loads(plan_bytes, object_pairs_hook=unique_fields)
    queries = plan_data["queries"]
    hashes = [hashlib.sha256(raw).hexdigest() for raw in records]
    capture = json.loads(records[0], object_pairs_hook=unique_fields)
    current = plan_data.get("schema") == "wag.spec82.current-strict-plan.v1"
    if current and (plan_digest != CURRENT_PIN or golden or capture.get("mode") not in ("live", "synthetic")):
        raise ValueError("invalid current strict plan or capture mode")
    if not isinstance(capture["attempts"], list) or (len(records) > 1 and not current):
        raise ValueError("invalid strict capture set")
    for raw in records[1:]:
        batch = json.loads(raw, object_pairs_hook=unique_fields)
        if (batch["plan_sha256"] != plan_digest or batch["mode"] != capture["mode"]
                or not isinstance(batch["attempts"], list)):
            raise ValueError("incompatible strict captures")
        capture["attempts"].extend(batch["attempts"])
    mode = capture.get("mode", "unspecified")
    if mode not in ("local_index_replay", "live", "synthetic", "replay", "unspecified"):
        raise ValueError("unknown strict capture mode")
    local = mode == "local_index_replay"
    identity = None
    if mode == "live" and (golden or any("reference_clock" in row for row in queries)):
        raise ValueError("historical queries require replay")
    if local or plan_data.get("schema") == "wag.spec82.local-strict-plan.v1":
        if (not local or plan_data.get("schema") != "wag.spec82.local-strict-plan.v1" or not golden
                or not all(re.fullmatch("[0-9a-f]{64}", capture[key]) for key in ("index_sha256", "publishers_sha256"))):
            raise ValueError("missing local replay provenance or golden labels")
    if capture["plan_sha256"] != plan_digest:
        raise ValueError("capture does not match the frozen query plan digest")
    attempts = {row["id"]: row for row in capture["attempts"]}
    ids = {row["id"] for row in queries}
    if (not queries or len(ids) != len(queries) or len(attempts) != len(capture["attempts"])
            or attempts.keys() - ids):
        raise ValueError("strict plan and captures require unique, matching query IDs")

    golden_digest, references = golden_references(golden, plan_data, queries) if golden else (None, {})
    seen = set()
    timings = []
    outcomes = []
    for row in queries:
        arguments = row["arguments"]
        query_key = " ".join(arguments["query"].casefold().split())
        if (not query_key or query_key in seen or arguments.get("news_mode") != "verified"
                or arguments.get("time_range") != "day" or arguments.get("time_window_strict") is not True
                or arguments.get("news_window") not in WINDOWS):
            raise ValueError("plan requires distinct strict day queries with explicit news windows")
        seen.add(query_key)
        attempt = attempts.get(row["id"])
        if local and attempt is not None:
            validate_local_capture(attempt, references[row["id"]])
        status, verified, nonverified, expected = score_attempt(arguments, attempt, references.get(row["id"]))
        protection = None
        payload = {}
        if attempt is not None and "response" in attempt:
            payload = attempt["response"].get("structuredContent") or {}
            protection = protection_status(payload)
            if protection is not None:
                identity = bind_protection_identity(identity, payload)
            elif status in ("returned", "empty") and (current or mode == "live"
                    or "outbound_protection" in payload and payload["outbound_protection"]["status"] == "complete"):
                # A legacy partial still records page evidence without earning credit.
                # A purported complete response needs a valid native summary.
                status, verified, nonverified, expected = "invalid_response", 0, len(payload["results"]), 0
        if local and status not in ("returned", "empty", "not_run"):
            raise ValueError("failed local replay")
        outcome = {"id": row["id"], "status": status, "verified": verified, "nonverified": nonverified}
        if current and attempt is not None:
            started, finished = instant(attempt["started_at"]), instant(attempt["finished_at"])
            if started is None or finished is None or finished < started:
                raise ValueError("invalid observation interval")
            if status in ("returned", "empty"):
                evaluated = instant(payload["news_verification"]["evaluated_at"])
                day = evaluated.astimezone(CALENDAR_ZONE).date()
                if not started.astimezone(CALENDAR_ZONE).date() <= day <= finished.astimezone(CALENDAR_ZONE).date():
                    status = "invalid_response"
                    outcome.update(status=status, verified=0, nonverified=len(payload["results"]),
                                   evaluation_day_mismatch=True)
            elapsed = attempt["elapsed_ms"]
            if (type(elapsed) not in (float, int) or not 0 <= elapsed < math.inf
                    or "reference_clock" in attempt):
                raise ValueError("invalid current timing")
            if "response" in attempt and "provider_attempts" in payload:
                outcome["provider_statuses"] = provider_statuses(payload)
            timings.append(elapsed)
            outcome.update(elapsed_ms=elapsed, started_at=attempt["started_at"], finished_at=attempt["finished_at"])
        if protection is not None:
            outcome["protection"] = protection
        if status in ("returned", "empty"):
            payload = attempts[row["id"]]["response"]["structuredContent"]
            if status == "returned":
                outcome["diagnostics"] = result_diagnostics(payload["results"])
            if payload.get("outbound_protection", {}).get("status") == "partial":
                outcome["protection"] = "partial"
            outcome["status"] = delivery_status(payload, outcome.get("protection") == "partial")
        if golden_digest:
            outcome["verified_expected"] = expected
        outcomes.append(outcome)
    count = len(outcomes)
    # Preserve per-result diagnostics and all leaks, but only credit complete responses.
    with_verified = sum(row["verified"] > 0 for row in outcomes if earns_verified_credit(row))
    nonverified = sum(row["nonverified"] for row in outcomes)
    complete = all(row["status"] != "not_run" for row in outcomes)
    result = {
        "plan_sha256": plan_digest,
        "captures_sha256": hashes[0] if len(hashes) == 1 else hashlib.sha256("".join(hashes).encode()).hexdigest(),
        "queries": count,
        "queries_with_verified": with_verified,
        "verified_query_rate": with_verified / count,
        "nonverified_results": nonverified,
        "capture_complete": complete,
        "thresholds_met": complete and 5 * with_verified >= 4 * count and nonverified == 0,
        "diagnostics": diagnostic_summary(outcomes),
        "outcomes": outcomes,
    }
    if golden_digest:
        expected_queries = sum(row["verified_expected"] > 0 for row in outcomes if earns_verified_credit(row))
        result.update(golden_sha256=golden_digest, queries_with_verified_expected=expected_queries,
                      verified_expected_query_rate=expected_queries / count)
    result["mode"] = mode
    if current or mode == "live" or identity is not None:
        result["protection_identity"] = identity
    if current:
        # Include failures in the nearest-rank P95, independent of date credit.
        def nearest_p95(values):
            return sorted(values)[math.ceil(.95 * len(values)) - 1] if values else None

        p95 = nearest_p95(timings)
        nonempty = [row["elapsed_ms"] for row in outcomes if row["status"] == "returned"]
        verified_times = [row["elapsed_ms"] for row in outcomes
                          if earns_verified_credit(row) and row["verified"] > 0]
        comparable = complete and mode == "live" and any(
            row["status"] in ("returned", "empty") and row.get("protection") == "complete" for row in outcomes)
        result.update(input_sha256=hashes, scope="current_strict_day",
                      statuses=dict(Counter(row["status"] for row in outcomes)),
                      latency={"timed": len(timings), "p95_ms": p95, "max_ms": 15000,
                               "nonempty_timed": len(nonempty), "nonempty_p95_ms": nearest_p95(nonempty),
                               "verified_timed": len(verified_times), "verified_p95_ms": nearest_p95(verified_times),
                               "within_proposal": p95 <= 15000 if comparable else None})
    if local:
        result.update({key: capture[key] for key in ("index_sha256", "publishers_sha256")})
        if "expansion_sha256" in capture or "convert_chinese" in capture:
            vocabulary = capture.get("expansion_sha256")
            if ("expansion_sha256" not in capture or type(capture.get("convert_chinese")) is not bool
                    or (vocabulary is not None and (not isinstance(vocabulary, str)
                        or not re.fullmatch("[0-9a-f]{64}", vocabulary)))):
                raise ValueError("invalid local replay expansion metadata")
            result.update(expansion_sha256=vocabulary, convert_chinese=capture["convert_chinese"])
    return result


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=(
            "Each sample supplies id, url, snapshot, sha256, retrieved_at, now, window, "
            "and expected (status plus a nullable publication object). Publication uses "
            "published_on (ISO calendar date or month), published_at (UTC ISO timestamp "
            "with milliseconds for instant precision only), and precision."
        ),
    )
    parser.add_argument("manifest", nargs="?", type=Path,
                        help="JSON with a samples array and relative HTML snapshot paths.")
    parser.add_argument("--batch", type=Path, help="Prepare blank labels or validate labels against the original snapshot batch.")
    parser.add_argument("--pool-batch", type=Path, action="append", metavar="BATCH",
                        help="Repeat with --target-hosts to prepare or score one review per canonical page.")
    parser.add_argument("--reviewed-batch", nargs=2, metavar=("BATCH", "LABELS"), type=Path, action="append",
                        help="Repeat to score the earliest reviewed capture of each page across batches.")
    parser.add_argument("--target-hosts", type=Path, help="Frozen array of 50 hostnames or monthly date-targets report.")
    parser.add_argument("--strict-plan", type=Path, help="Frozen JSON query plan for strict day scoring.")
    parser.add_argument("--strict-captures", type=Path, action="append",
                        help="Saved MCP envelopes. Repeat for current-day records.")
    parser.add_argument("--strict-golden", type=Path, help="Golden file for strict-day reference clocks and expected publisher matches.")
    args = parser.parse_args()
    prepare = (args.batch or args.pool_batch) and not args.manifest
    scoring = args.manifest or args.reviewed_batch
    if (bool(args.strict_plan) != bool(args.strict_captures) or not (scoring or args.strict_plan or prepare)
            or (args.reviewed_batch and (args.batch or args.manifest))
            or (args.pool_batch and (args.batch or args.reviewed_batch or not args.target_hosts))
            or (prepare and args.strict_plan) or (args.target_hosts and not scoring and not args.pool_batch)
            or (args.strict_golden and not args.strict_plan)):
        parser.error("supply a page manifest, both strict query files, or both inputs")
    node = shutil.which(NODE) if scoring else None
    if scoring and not node:
        parser.exit(1, "Node is required to run the existing SPEC82 evidence bridge.\n")
    try:
        batch = args.batch.resolve() if args.batch else None
        result = label_template(batch) if batch and prepare else {}
        if args.pool_batch:
            result = pool_batches(args.pool_batch, args.target_hosts, args.manifest, node)
        elif args.manifest:
            result = score(args.manifest.resolve(), node, batch, args.target_hosts)
        if args.reviewed_batch:
            result = score_batches(args.reviewed_batch, node, args.target_hosts)
        if args.strict_plan:
            result["strict_day"] = score_strict_queries(args.strict_plan, args.strict_captures, args.strict_golden)
    except (AttributeError, KeyError, OSError, ValueError, OverflowError, TypeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Date benchmark could not be evaluated ({type(error).__name__}).\n")
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
