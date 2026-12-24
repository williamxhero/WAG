"""One Task Center tick for explicitly approved private RSSHub snapshots."""
from contextlib import closing
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import sys
import time
import uuid

from spec82_index import OfflineIndex, check_source, timestamp, validate_publishers
from spec82_snapshot_batch import SnapshotBatch, publish, read_policy
from spec82_subscription_health import SubscriptionHealth


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


probe = load("spec82-subscription-probe")
index = load("spec82-index-ingest")


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate configuration field")
    return fields


class ScheduledJournal(probe.Journal):
    def append(self, event):
        super().append(event)
        if event["type"] == "stop" or event.get("cause") in {
                "clock_rollback", "request_cap", "unsafe_feed_redirect", "publisher_not_admitted",
                "non_public_address", "unsafe_publisher_url", "interrupted_attempt", "host_stopped"}:
            raise RuntimeError("subscription polling suspended")


def tick(catalog, policy, origin, inbox, database, *, clock=time.time):
    if (inbox.resolve() != inbox or inbox.is_relative_to(probe.ROOT) or database.resolve() != database
            or database.name != "index.sqlite" or database.is_relative_to(probe.ROOT)):
        raise ValueError("invalid private paths")
    with index.locked_inbox(inbox) as current:
        state = inbox / "subscription-poll.json"
        initialized = state.exists() or state.is_symlink()
        previous = json.loads(index.read_inbox_manifest(state), object_pairs_hook=unique_fields) if initialized else None
        if (initialized and previous["status"] != "complete") or (not initialized and any(inbox.glob("poll-*.jsonl"))):
            raise ValueError("previous poll requires review")
        started = clock()
        now = datetime.fromtimestamp(started, timezone.utc)
        catalog_bytes = catalog.read_bytes()
        rows = json.loads(catalog_bytes, object_pairs_hook=unique_fields)["rows"]
        binding = probe.make_binding(catalog, origin, now.isoformat(), "rolling_24h")
        if (probe.digest(catalog_bytes) != binding["catalog_sha256"]
                or binding["catalog"] != [{k: row[k] for k in probe.SOURCE_FIELDS} for row in rows]):
            raise ValueError("catalog changed")
        routes, sources, approval = read_policy(policy, binding["catalog"])
        raw = policy.read_bytes()
        config = json.loads(raw, object_pairs_hook=unique_fields)
        if (config.get("scheduled_snapshots_approved") is not True or config.get("origin") != binding["origin"]
                or config.get("catalog_sha256") != binding["catalog_sha256"]
                or probe.digest(raw) != approval):
            raise ValueError("scheduled snapshot approval required")
        registry = database.with_name("publishers.json")
        if registry.is_symlink():
            raise ValueError("invalid registry")
        publishers = json.loads(registry.read_bytes(), object_pairs_hook=unique_fields)
        validate_publishers(publishers)
        for source, entry in sources.items():
            check_source(publishers, source, entry["tier"], entry["publisher"])
        if database.exists():
            with closing(OfflineIndex(database, "pretokenized", read_only=True)) as db:
                db.check_publishers(publishers, timestamp(now))
        last = {}
        if previous is not None:
            if started < previous["completed_at"]:
                raise ValueError("clock rollback")
            if started - previous["completed_at"] < 60:
                return {"status": "cooling"}
            last = previous["last"]
        due = {}
        for route, source in routes.items():
            interval = source["interval_minutes"]
            if (type(interval) is not int or interval not in (10, 15, 30, 120)
                    or source.get("enabled") is not True or source.get("proxy") is not False):
                raise ValueError("invalid direct schedule")
            if route not in last or started - last[route] >= interval * 60:
                due[route] = source
        if any(row["note"] == "走代理" and row["route"] in routes for row in binding["catalog"]):
            raise ValueError("proxy schedule unsupported")
        if previous is not None and not current.is_file():
            raise ValueError("missing prior handoff")
        if current.exists() or current.is_symlink():
            # Never issue a new fetch while a previous handoff is still pending.
            prior = probe.digest(index.read_inbox_manifest(current))
            if not database.exists():
                raise ValueError("pending inbox")
            with closing(OfflineIndex(database, "pretokenized", read_only=True)) as db:
                if not db.acknowledged_inbox(str(current), prior):
                    raise ValueError("pending inbox")
        if not due:
            return {"status": "not_due"}
        artifact = inbox / ("poll-" + uuid.uuid4().hex + ".jsonl")
        binding["catalog"] = [row for row in binding["catalog"] if row["route"] in due]
        binding["snapshot_policy_sha256"] = approval
        binding["implementation"]["scripts/spec82-subscription-poll.py"] = probe.digest(Path(__file__).read_bytes())
        receipt = {"status": "pending", "artifact": artifact.name, "last": last,
                   "started_at": started, "policy_sha256": approval}
        publish(state, probe.canonical(receipt))
        snapshots = SnapshotBatch(artifact, due, sources)
        with ScheduledJournal(artifact, binding) as journal, closing(SubscriptionHealth(inbox, clock=clock)) as health:
            report = probe.run_probe(binding["catalog"], journal, probe.SafeHTTP(journal, binding["origin"]),
                                     snapshots=snapshots, health=health)
            batch = snapshots.export(journal.events, lambda html, url, source: probe.evidence_bridge({
                "operation": "snapshot_article", "now": binding["now"], "window": "rolling_24h",
                "html": html, "url": url, "selector": source.get("body_selector", "article, main"),
                "title_selector": source.get("title_selector"),
                "cluster_title_selector": source.get("cluster_title_selector")}))
        observed = datetime.fromtimestamp(clock(), timezone.utc)
        handoff = index.publish_inbox(current, inbox / batch["manifest"], database, observed, publishers)
        result = index.ingest_manifest(current, database, observed, managed=True, publishers=publishers)
        completed = clock()
        # A repeated empty batch may already be acknowledged while another batch is current.
        if (completed < started or handoff["manifest_sha256"] != batch["manifest_sha256"]
                or (handoff["publication"] != "already_acknowledged"
                    and result["manifest_sha256"] != batch["manifest_sha256"])):
            raise ValueError("poll receipt mismatch")
        last.update(dict.fromkeys(due, completed))
        receipt.update(status="complete", completed_at=completed, due=len(due), handoff=handoff,
                       requests=report["raw_event_counts"]["request"], **result)
        publish(state, probe.canonical(receipt))
        return {k: v for k, v in receipt.items() if k != "last"}


if __name__ == "__main__":
    os.umask(0o077)
    try:
        catalog, policy, origin, inbox, database = sys.argv[1:]
        print(json.dumps(tick(Path(catalog), Path(policy), origin, Path(inbox), Path(database))))
    except BlockingIOError:
        sys.exit(75)
    except Exception:
        sys.exit("Subscription poll stopped. Review the private inbox before resuming.")
