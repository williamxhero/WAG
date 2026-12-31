"""Check one CCTV list. Optionally verify up to three same-host article pages."""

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


def list_rows(category, body):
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
    return rows


def inspect_list(category, body):
    return inspect_rows(list_rows(category, body))


def inspect_rows(rows):
    seen = set()
    dated = 0
    articles = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("title"), str) or not row["title"].strip():
            raise ValueError("invalid_feed")
        url = row.get("url")
        if not isinstance(url, str) or not url or url in seen:
            raise ValueError("invalid_feed")
        seen.add(url)
        if re.fullmatch(r"https://news\.cctv\.com/[0-9]{4}/[0-9]{2}/[0-9]{2}/ARTI[A-Za-z0-9]{1,80}\.shtml", url):
            articles.append(url)
        try:
            datetime.strptime(row.get("focus_date"), "%Y-%m-%d %H:%M:%S")
            dated += 1
        except (ValueError, TypeError):
            pass
    return dict(items=len(rows), civil_timestamps=dated, same_host_articles=len(articles)), articles[:3]


def observe(category, client, *, samples=None):
    url = INDEXES[category]
    result = client.fetch(url, "page", probe.digest(url.encode()), publisher={"host": "news.cctv.com"})
    if result["final_url"] != url:
        raise ValueError("publisher_not_admitted")
    stats, articles = inspect_list(category, result["body"])
    if samples is not None:
        for link in articles:
            key = probe.digest(link.encode())
            response = client.fetch(link, "page", key, publisher={"host": "news.cctv.com"})
            media = (response["content_type"] or "").split(";")[0].strip().lower()
            if response["final_url"] != link or media not in ("text/html", "application/xhtml+xml"):
                raise ValueError("publisher_not_admitted")
            # The list's civil dates are never supplied as independent page evidence.
            page = probe.evidence_bridge(dict(operation="evaluate", window="rolling_24h", now=probe.iso_now(),
                                              html=response["body"].decode("utf-8-sig"), page_url=link,
                                              validated_url=link, retrieved_at=response["retrieved_at"]))
            proof = page["evidence"]
            samples.append(dict(url_sha256=key, sha256=response["sha256"], retrieved_at=response["retrieved_at"],
                                classification=page["classification"], reason=proof["reason"],
                                published_at=proof["published_at"], published_on=proof["published_on"]))
            if proof["reason"] == "mismatched_evidence_url":
                raise ValueError("publisher_not_admitted")
    return dict(stats, sha256=result["sha256"], retrieved_at=result["retrieved_at"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", choices=INDEXES, required=True)
    parser.add_argument("--articles", action="store_true")
    args = parser.parse_args()
    events = [{"binding": {}, "type": "start"}]
    reader = probe.SafeHTTP(SimpleNamespace(events=events, append=events.append), pipe.ORIGIN,
                            policy=dict(probe.POLICY, max_requests=4 if args.articles else 1, max_redirects=0))
    receipt = dict(route="/cctv/" + args.live, started_at=probe.iso_now(),
                   scope="article_sample" if args.articles else "index_only")
    if args.articles:
        receipt["samples"] = []
    try:
        receipt.update(observe(args.live, reader, samples=receipt.get("samples")), status="complete")
    except ValueError as exc:
        receipt.update(status="stopped", reason=probe.safe_cause(exc), last_http_phase=reader.last_phase)
    receipt["requests"] = sum(event["type"] == "request" for event in events)
    receipt["responses"] = [event.get("status") for event in events if event["type"] == "response"]
    print(json.dumps(receipt, sort_keys=True))
    sys.exit(int(receipt["status"] != "complete"))
