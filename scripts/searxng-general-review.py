"""Summarize historical general search evidence for manual review.

Pass a fork checkout and local JSON arrays as for searxng-inventory.py.
This offline report never selects or enables providers. Separate observations
can describe the same query. Local latency excludes gateway overhead.
"""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import runpy

inventory = runpy.run_path(str(Path(__file__).with_name("searxng-inventory.py")))["inventory"]


def review(checkout, batches):
    report = inventory(checkout, batches)
    history = defaultdict(list)
    for batch in batches:
        for sample in batch:
            history[sample["engine"]].append(sample)
    rows = []
    for entry in report["engines"]:
        if "general" not in (entry["categories"] or []):
            continue
        name = entry["engine"]
        counts = entry["observations"]
        attributed = []
        for sample in history[name]:
            count = sample.get("results")
            if ("error" not in sample and sample.get("unresponsive") == []
                    and type(sample.get("status")) is int and sample["status"] == 200
                    and type(count) is int and count > 0 and sample.get("sources") == [name]):
                attributed.append(sample)
        times = [sample.get("elapsed") for sample in attributed]
        measured = [t for t in times if type(t) in (int, float) and 0 <= t < math.inf]
        ranking = entry.get("top10_local_elapsed") or {}
        if counts.get("suspended"):
            group = "suspension_recorded"
        elif any(key != "nonempty" for key in counts):
            group = "adverse_or_unattributed"
        elif not counts:
            group = "unobserved"
        elif len(attributed) != len(history[name]):
            group = "missing_http_or_source"
        elif any(t >= 3 for t in measured):
            group = "reached_time_limit"
        elif len(measured) < len(attributed):
            group = "missing_elapsed"
        elif not ranking.get("below_3s"):
            group = "no_documented_fast_top10_hit"
        else:
            group = "review_history"
        rows.append(dict(engine=name, group=group, api_key_hint=entry["api_key_hint"],
                         observations=counts, attributed_nonempty=len(attributed),
                         measured=len(measured), slowest_local_seconds=max(measured, default=None),
                         fast_top10_hits=ranking.get("below_3s", 0)))
    groups = defaultdict(list)
    for row in sorted(rows, key=lambda item: (-item["attributed_nonempty"], item["engine"])):
        groups[row["group"]].append(row)
    return dict(general_definitions=len(rows), groups=dict(groups))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("receipts", type=Path, nargs="+")
    args = parser.parse_args()
    files = [path.resolve(strict=True) for path in args.receipts]
    if len(files) != len(set(files)):
        parser.error("duplicate receipt path")
    print(json.dumps(review(args.checkout, [json.loads(file.read_bytes()) for file in files]),
                     ensure_ascii=False, indent=2, sort_keys=True))
