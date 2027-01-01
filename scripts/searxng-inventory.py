"""Compare upstream engine definitions with local probe receipts, without loading engine code.

Run with the SearXNG checkout followed by zero or more JSON arrays of local
observations. The report describes discovery coverage only. Configuration,
admission, result quality and production availability are separate checks.
"""
import argparse
import ast
from collections import Counter
import json
import math
from pathlib import Path
import re

import yaml


def module_defaults(path):
    """Only read literal declarations. Leave computed categories unresolved."""
    if not path.is_file():
        return {"categories": None}
    defaults = {"categories": ["general"]}
    for node in ast.parse(path.read_bytes()).body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
        elif isinstance(node, ast.ImportFrom):
            for item in node.names:
                if (item.asname or item.name) == "categories":
                    defaults["categories"] = None
            continue
        else:
            continue
        for target in targets:
            # A module can declare an API key even when settings omit it.
            # Retain only the declaration, never the assigned value.
            if isinstance(target, ast.Name) and target.id == "api_key":
                defaults["declares_api_key"] = True
            if isinstance(target, ast.Name) and target.id in {"categories", "disabled", "inactive", "about"}:
                try:
                    if target.id == "about" and isinstance(node.value, ast.Dict):
                        for key, value in zip(node.value.keys, node.value.values):
                            if isinstance(key, ast.Constant) and key.value == "require_api_key":
                                defaults["key"] = ast.literal_eval(value)
                    elif target.id != "about":
                        defaults[target.id] = ast.literal_eval(node.value)
                except (ValueError, TypeError):
                    defaults[target.id] = None
    return defaults


REASONS = {
    "access denied": "denied", "too many requests": "rate_limited", "CAPTCHA": "captcha",
    "parsing error": "parse", "timeout": "timeout", "unexpected crash": "crash",
    "HTTP error": "http", "server API error": "api",
}


def failure_reason(row, name):
    """Keep only known categories, never raw messages, URLs or exception data."""
    if "error" in row:
        if row["error"] == "ConnectTimeout":
            return "connect_timeout"
        return "connect" if row["error"] == "ConnectError" else "unknown"
    status = row.get("status", 200)
    if type(status) is not int:
        return "unknown"
    failures = row.get("unresponsive")
    if isinstance(failures, list) and [name, "CAPTCHA"] in failures:
        return "captcha"
    if status != 200:
        return {403: "denied", 429: "rate_limited"}.get(status, "http" if 100 <= status <= 599 else "unknown")
    if isinstance(failures, list):
        for item in failures:
            if isinstance(item, list) and len(item) == 2 and item[0] == name and isinstance(item[1], str):
                return REASONS.get(item[1].removeprefix("Suspended: "), "unknown")
    return "unknown"


def observations(receipts):
    evidence = {}
    reasons = {}
    domains = {}
    rankings = {}
    hit_times = {}
    seen_attempts = set()
    for batch in receipts:
        if not isinstance(batch, list):
            raise ValueError("expected a list of local observations")
        for row in batch:
            name = row.get("engine") if isinstance(row, dict) else None
            if not isinstance(name, str) or not name.strip():
                raise ValueError("invalid engine identity")
            # Copies of a timed discovery receipt can occur in separate files.
            # Preserve legacy samples without a timestamp and repeated bodies
            # from distinct attempts (including identical empty responses).
            stamp = row.get("utc")
            if isinstance(stamp, str) and stamp.strip():
                identity = (name, stamp.strip())
                if identity in seen_attempts:
                    raise ValueError("duplicate engine observation at the same UTC timestamp")
                seen_attempts.add(identity)
            count = row.get("results")
            failures = row.get("unresponsive")
            if row.get("stage", "search") not in ("setup", "search"):
                raise ValueError("invalid observation stage")
            if row.get("stage") == "setup":
                if any(key in row for key in ("results", "sources", "domain_hits", "domain_ranks")):
                    raise ValueError("setup cannot include search results")
                outcome = "setup_only"
            elif isinstance(failures, list) and any(
                    isinstance(item, list) and len(item) == 2 and item[0] == name
                    and str(item[1]).startswith("Suspended:") for item in failures):
                outcome = "suspended"
            elif ("error" in row or row.get("status", 200) != 200 or failures != []
                    or type(count) is not int or count < 0):
                outcome = "failed_or_unknown"
            elif count == 0:
                outcome = "empty"
            elif row.get("sources", [name]) != [name]:
                outcome = "unattributed"
            else:
                outcome = "nonempty"
            evidence.setdefault(name, Counter())[outcome] += 1
            # Count searches, not URLs. Only explicit measurements on clean
            # responses establish a hit or miss. Never infer hits from titles.
            if "domain_hits" in row and outcome in ("nonempty", "empty"):
                hits = row["domain_hits"]
                if type(hits) is not int or not 0 <= hits <= count:
                    raise ValueError("invalid target domain count")
                # Legacy discovery can omit HTTP status or source attribution.
                # Require both for the narrower domain measurement.
                if type(row.get("status")) is not int or row["status"] != 200 or row.get("sources") != ([name] if count else []):
                    continue
                counts = domains.setdefault(name, dict(hit=0, nonempty_miss=0, empty=0))
                counts["hit" if hits else "nonempty_miss" if count else "empty"] += 1
                # A positive count alone cannot establish a top-ten hit.
                ranks = row.get("domain_ranks")
                if "domain_ranks" in row and (
                        not isinstance(ranks, list) or len(ranks) != hits
                        or any(type(rank) is not int or not 1 <= rank <= count for rank in ranks)
                        or ranks != sorted(set(ranks))):
                    raise ValueError("invalid target domain ranks")
                ranking = rankings.setdefault(name, dict(top10=0, later_only=0, no_hit=0, unknown=0))
                if not hits:
                    ranking["no_hit"] += 1
                elif ranks is None:
                    ranking["unknown"] += 1
                else:
                    ranking["top10" if ranks[0] <= 10 else "later_only"] += 1
                    if ranks[0] <= 10:
                        # Compare the same response with the native search ceiling.
                        # Even a faster local GET may exceed the remaining shared budget.
                        times = hit_times.setdefault(name, dict(below_3s=0, at_or_above_3s=0, unknown=0))
                        elapsed = row.get("elapsed")
                        if elapsed is None:
                            times["unknown"] += 1
                        elif type(elapsed) not in (int, float) or elapsed < 0 or not math.isfinite(elapsed):
                            raise ValueError("invalid elapsed seconds")
                        else:
                            times["below_3s" if elapsed < 3 else "at_or_above_3s"] += 1
            if outcome in ("suspended", "failed_or_unknown", "setup_only"):
                reasons.setdefault((name, outcome), Counter())[failure_reason(row, name)] += 1
    return evidence, reasons, domains, rankings, hit_times


def inventory(checkout, receipts):
    searx = checkout / "searx"
    configs = yaml.safe_load((searx / "settings.yml").read_bytes())["engines"]
    evidence, reasons, domains, rankings, hit_times = observations(receipts)
    modules = {}
    seen = set()
    rows = []
    for entry in configs:
        name, module = entry["name"], entry["engine"]
        if not isinstance(name, str) or not name.strip() or name in seen or not re.fullmatch(r"\w+", module):
            raise ValueError("invalid or duplicate engine definition")
        seen.add(name)
        if module not in modules:
            modules[module] = module_defaults(searx / "engines" / (module + ".py"))
        defaults = modules[module]
        categories = entry.get("categories", defaults["categories"])
        if isinstance(categories, str):
            categories = [item.strip() for item in categories.split(",")]
        if not isinstance(categories, (list, tuple)) or not all(isinstance(c, str) for c in categories):
            categories = None
        about = entry.get("about", {})
        key_hint = ("api_key" in entry or defaults.get("declares_api_key", False)
                    or about.get("require_api_key", defaults.get("key")) is True)
        rows.append(dict(engine=name, module=module, categories=categories, api_key_hint=key_hint,
                         disabled=entry.get("disabled", defaults.get("disabled", False)),
                         inactive=entry.get("inactive", defaults.get("inactive", False)),
                         observations=dict(evidence.get(name, {})),
                         target_domain_queries=domains.get(name),
                         target_domain_ranking=rankings.get(name),
                         top10_local_elapsed=hit_times.get(name),
                         failure_reasons=dict(reasons.get((name, "failed_or_unknown"), {})),
                         setup_reasons=dict(reasons.get((name, "setup_only"), {})),
                         suspension_reasons=dict(reasons.get((name, "suspended"), {}))))
    missing = [row for row in rows if not row["observations"]]
    outcomes = Counter()
    categories = {}
    for row in rows:
        counts = row["observations"]
        outcome = next(iter(counts)) if len(counts) == 1 else "mixed" if counts else "unobserved"
        if counts:
            outcomes[outcome] += 1
        for group in sorted(set(row["categories"] or [])):
            categories.setdefault(group, Counter())[outcome] += 1
    return dict(definitions=len(rows), observed=len(rows) - len(missing),
                category_counts={group: dict(counts) for group, counts in categories.items()},
                outcome_counts=dict(outcomes),
                suspended_only=sorted(row["engine"] for row in rows if set(row["observations"]) == {"suspended"}),
                unmatched_receipt_count=len(evidence.keys() - seen),
                unresolved_categories=[row["engine"] for row in rows if row["categories"] is None],
                unobserved={group: sorted(row["engine"] for row in missing if group in (row["categories"] or []))
                            for group in sorted(set(categories) | {"general", "news", "images"})},
                unobserved_without_category=sorted(row["engine"] for row in missing if not row["categories"]),
                engines=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("receipts", nargs="*", type=Path)
    args = parser.parse_args()
    print(json.dumps(inventory(args.checkout, [json.loads(p.read_bytes()) for p in args.receipts]),
                     sort_keys=True, ensure_ascii=False))
