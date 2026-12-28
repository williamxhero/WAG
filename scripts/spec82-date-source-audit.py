"""Count independent Chinese search coverage without exporting hosts, queries or results."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


GOLDEN_SHA256 = "a3b082c2b36045ff79ca05485157dab8147a0cc32aac3910d4b3e0bc9bfcfcfc"


def unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate key")
    return data


def host(url):
    if not isinstance(url, str) or re.search(r"[\x00-\x20\x7f]", url):
        raise ValueError("invalid result URL")
    parsed = urlsplit(url)
    name = (parsed.hostname or "").removesuffix(".").removeprefix("www.")
    if (parsed.scheme not in {"http", "https"} or parsed.username is not None
            or ":" in parsed.netloc or len(parsed.hostname.rstrip(".")) > 253
            or any(c.isspace() or c == "\\" for c in url)
            or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", name)):
        raise ValueError("invalid result origin")
    return name


def audit(golden, reports):
    if hashlib.sha256(golden).hexdigest() != GOLDEN_SHA256:
        raise ValueError("unexpected golden revision")
    queries = [row for row in json.loads(golden)["queries"]
               if row["language"] == "zh" and row["category"] != "strict_day"]
    references = {host(item["url"]) for row in queries for item in row["expected"]}
    digests = set()
    grouped = defaultdict(set)
    searches = empty = excluded = hits = 0
    for raw in reports:
        digest = hashlib.sha256(raw).hexdigest()
        if digest in digests:
            raise ValueError("duplicate report")
        digests.add(digest)
        data = json.loads(raw, object_pairs_hook=unique)
        if (not isinstance(data, dict) or ("searches" in data) == ("search" in data)
                or {"attempts", "stopped", "plan_sha256"} & data.keys()):
            raise ValueError("expected a legacy search report")
        traced = "searches" in data
        entries = data["searches" if traced else "search"]
        if not isinstance(entries, list) or not entries:
            raise ValueError("empty report")
        for row in entries:
            args = row["params" if traced else "args"]
            query = args["query"]
            if not isinstance(query, str) or not query.strip() or not isinstance(row["results"], list):
                raise ValueError("invalid search")
            accepted = (row["query_echo_ok"] is True and row["query"] == query) if traced else row["ok"] is True
            if args["language"] != "zh-CN" or not accepted:
                excluded += 1
                continue
            searches += 1
            hits += len(row["results"])
            empty += not row["results"]
            grouped[" ".join(query.casefold().split())].update(host(r["url"]) for r in row["results"])
    if not grouped:
        raise ValueError("no Chinese observations")
    counts = Counter(h for values in grouped.values() for h in values)
    return {"schema": "wag.spec82.date-source-audit.v1", "golden_sha256": GOLDEN_SHA256,
            "report_sha256": sorted(digests), "golden_zh_queries": len(queries),
            "golden_hosts": len(references), "legacy_zh_searches": searches, "empty_searches": empty,
            "excluded_searches": excluded, "result_rows": hits, "distinct_zh_queries": len(grouped),
            "observed_hosts": len(counts), "observed_hosts_short_of_50": max(0, 50 - len(counts)),
            "hosts_by_distinct_query_count": {str(k): v for k, v in sorted(Counter(counts.values()).items())},
            "overlap_with_golden": len(references.intersection(counts)),
            "observed_wechat_host": "mp.weixin.qq.com" in counts}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--golden", type=Path, required=True)
    parser.add_argument("reports", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.golden.read_bytes(), (p.read_bytes() for p in args.reports)), indent=2))
    except (ValueError, TypeError, KeyError, AttributeError, OSError, RecursionError):
        parser.exit(1, "Cannot verify historical search evidence.\n")
