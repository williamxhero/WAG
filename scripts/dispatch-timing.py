"""Inspect recent native reservations without sending traffic or exposing queries.

Intervals measure reservation boundaries, including local and TLS work. They
cannot isolate network latency or prove which peer caused a timeout.
"""

import argparse
from contextlib import closing
from itertools import groupby
import json
import math
from pathlib import Path
import sqlite3


def summarize(rows):
    first, last = rows[0], rows[-1]
    phases = [row["phase"] for row in rows]
    result = dict(engine=first["engine"], last_attempt=last["attempt_id"],
                  reservations=len(rows), phases=phases, outcome=last["outcome"])
    if any(row["outcome"] is None for row in rows):
        return dict(result, outcome="pending")
    if phases not in (["engine_http"], ["proxy_connect"], ["proxy_connect", "engine_http"]):
        return result
    if any(row[key] != first[key] for row in rows
           for key in ("engine", "outcome", "account_boot", "finished_mono", "elapsed")):
        raise ValueError("inconsistent dispatch")
    if first["outcome"] == "unknown_terminated":
        return result
    times = [row["reserved_mono"] for row in rows] + [last["finished_mono"]]
    if not all(isinstance(t, (float, int)) and math.isfinite(t) and t >= 0
               for t in [*times, last["elapsed"]]) or times != sorted(times):
        raise ValueError("invalid reservation timestamps")
    result["elapsed_ms"] = round(last["elapsed"] * 1000)
    if len(rows) == 2:
        result["before_http_reservation_ms"] = round((times[1] - times[0]) * 1000)
    if phases[-1] == "engine_http":
        result["after_http_reservation_ms"] = round((times[-1] - times[-2]) * 1000)
    return result


def report(path, limit):
    if not 1 <= limit <= 1000:
        raise ValueError("expected 1 to 1000 dispatches")
    with closing(sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        rows = db.execute("""
            WITH recent AS (
                SELECT dispatch_id, MAX(attempt_id) AS latest FROM attempts
                GROUP BY dispatch_id ORDER BY latest DESC LIMIT ?
            )
            SELECT dispatch_id, attempt_id, engine, phase, outcome, account_boot,
                   reserved_mono, finished_mono, elapsed
            FROM attempts JOIN recent USING (dispatch_id)
            ORDER BY latest DESC, attempt_id
        """, (limit,))
        return [summarize(list(group)) for _, group in groupby(rows, lambda r: r["dispatch_id"])]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    print(json.dumps(report(args.ledger, args.limit), allow_nan=False))
