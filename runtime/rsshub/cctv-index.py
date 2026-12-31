"""Check one CCTV list without executing JSONP or requesting any linked article."""

import argparse
from datetime import datetime
import importlib
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
probe = importlib.import_module("spec82-subscription-probe")
pipe = importlib.import_module("spec82_rsshub_government")
INDEXES = {name: f"https://news.cctv.com/2019/07/gaiban/cmsdatainterface/page/{name}_1.jsonp"
           for name in ("china", "world", "tech")}


def reject_constant(_value):
    raise ValueError("invalid_feed")


def inspect_list(category, body):
    text = body.decode("utf-8-sig").strip().removesuffix(";").rstrip()
    prefix = category + "("
    if not text.startswith(prefix) or not text.endswith(")"):
        raise ValueError("invalid_feed")
    try:
        data = json.loads(text[len(prefix):-1], object_pairs_hook=probe.unique_fields,
                          parse_constant=reject_constant)
        rows = data["data"]["list"]
    except (KeyError, TypeError, RecursionError, ValueError):
        raise ValueError("invalid_feed") from None
    if not isinstance(rows, list) or not rows:
        raise ValueError("invalid_feed")
    seen = set()
    dated = articles = 0
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("title"), str) or not row["title"].strip():
            raise ValueError("invalid_feed")
        url = row.get("url")
        if not isinstance(url, str) or not url or url in seen:
            raise ValueError("invalid_feed")
        seen.add(url)
        articles += bool(re.fullmatch(r"https://news\.cctv\.com/\d{4}/\d{2}/\d{2}/ARTI[A-Za-z0-9]+\.shtml", url))
        try:
            datetime.strptime(row.get("focus_date"), "%Y-%m-%d %H:%M:%S")
            dated += 1
        except (ValueError, TypeError):
            pass
    return dict(items=len(rows), civil_timestamps=dated, same_host_articles=articles)


def observe(category, client):
    url = INDEXES[category]
    result = client.fetch(url, "page", probe.digest(url.encode()), publisher={"host": "news.cctv.com"})
    if result["final_url"] != url:
        raise ValueError("publisher_not_admitted")
    return dict(inspect_list(category, result["body"]), sha256=result["sha256"], retrieved_at=result["retrieved_at"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", choices=INDEXES, required=True)
    args = parser.parse_args()
    events = [{"binding": {}, "type": "start"}]
    reader = probe.SafeHTTP(SimpleNamespace(events=events, append=events.append), pipe.ORIGIN,
                            policy=dict(probe.POLICY, max_requests=1, max_redirects=0))
    receipt = dict(route="/cctv/" + args.live, started_at=probe.iso_now(), scope="index_only")
    try:
        receipt.update(observe(args.live, reader), status="complete")
    except ValueError as exc:
        receipt.update(status="stopped", reason=probe.safe_cause(exc), last_http_phase=reader.last_phase)
    receipt["requests"] = sum(event["type"] == "request" for event in events)
    receipt["responses"] = [event.get("status") for event in events if event["type"] == "response"]
    print(json.dumps(receipt, sort_keys=True))
    sys.exit(int(receipt["status"] != "complete"))
