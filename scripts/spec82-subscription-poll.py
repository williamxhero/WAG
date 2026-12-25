"""One Task Center tick for approved private RSSHub and publisher XML snapshots."""
from contextlib import closing
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid

from spec82_index import OfflineIndex, check_source, clock as parse_time, timestamp, validate_publishers
from spec82_snapshot_batch import SnapshotBatch, private_directory, publish, read_policy, unique_fields
from spec82_subscription_health import SubscriptionHealth


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


probe = load("spec82-subscription-probe")
index = load("spec82-index-ingest")


class ScheduledJournal(probe.Journal):
    def append(self, event):
        super().append(event)
        if event["type"] == "stop" or event.get("cause") in {
                "clock_rollback", "request_cap", "unsafe_feed_redirect", "publisher_not_admitted",
                "non_public_address", "unsafe_publisher_url", "interrupted_attempt", "host_stopped"}:
            raise RuntimeError("subscription polling suspended")


class PageQueue:
    """Keep feed discovery separate from page attempts and acknowledged index writes."""

    MAX_AGE = 7 * 86400

    def __init__(self, db, started, policy_digest):
        self.db = db
        self.started = started
        self.policy = policy_digest
        self.deferred = 0
        self.cached = 0
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS page_attempts (
                page TEXT PRIMARY KEY, dates TEXT NOT NULL, attempted REAL NOT NULL, indexed INTEGER NOT NULL
            ) WITHOUT ROWID""")
            if "release_at" not in {row[1] for row in db.execute("PRAGMA table_info(page_attempts)")}:
                db.execute("ALTER TABLE page_attempts ADD COLUMN release_at REAL")
            if db.execute("SELECT 1 FROM page_attempts WHERE attempted > ? LIMIT 1", (started,)).fetchone():
                raise RuntimeError("page clock rollback")
            db.execute("DELETE FROM page_attempts WHERE attempted <= ?", (started - self.MAX_AGE,))

    def key(self, route, item):
        return probe.digest(probe.canonical([self.policy, route, item["page_url"]]))

    def select(self, route, items):
        released, fresh, changed, retries = [], [], [], []
        for item in items:
            row = self.db.execute("SELECT dates, attempted, indexed, release_at FROM page_attempts WHERE page=?",
                                  (self.key(route, item),)).fetchone()
            if not row:
                fresh.append(item)
            elif row[3] is not None and row[3] <= self.started:
                released.append(item)
            elif row[0] != probe.digest(probe.canonical(item["feed_dates"])):
                changed.append(item)
            elif not row[2]:
                retries.append((row[1], item))
            else:
                self.cached += 1
        pending = released + fresh + changed + [item for _, item in sorted(retries, key=lambda pair: pair[0])]
        self.deferred += max(0, len(pending) - 3)
        return pending[:3]

    @staticmethod
    def future_release(page):
        proof = page.get("evidence") or {}
        if (proof.get("evidence_level") not in ("E1", "E2")
                or proof.get("reason") not in (None, "publication_after_capture")):
            return None
        if proof.get("precision") == "instant" and proof.get("published_at"):
            release = parse_time(proof["published_at"])
        elif proof.get("precision") == "day" and proof.get("published_on"):
            release = parse_time(proof["published_on"] + "T00:00:00+08:00")
        else:
            return None
        return release.timestamp() if release > parse_time(page["retrieved_at"]) else None

    def acknowledge(self, events, manifest, digest):
        raw = index.read_inbox_manifest(manifest)
        if probe.digest(raw) != digest:
            raise RuntimeError("changed poll batch")
        indexed = {(doc["route"], doc["page_url"]) for doc in json.loads(raw)["documents"]}
        pages = {e["id"]: e for e in events if e["type"] == "page"}
        with self.db:
            for item in events:
                if item["type"] != "sample":
                    continue
                route = item["route"]
                page = pages[item["page_id"]]
                accepted = (route, page.get("final_url")) in indexed
                self.db.execute("INSERT OR REPLACE INTO page_attempts VALUES(?,?,?,?,?)", (
                    self.key(route, item), probe.digest(probe.canonical(item["feed_dates"])), self.started,
                    int(accepted), self.future_release(page) if accepted else None))


def publisher_catalog(data):
    if "kind" not in data:
        return None
    rows = data["rows"]
    if (data["kind"] != "publisher_xml" or type(data["count"]) is not int
            or not isinstance(rows, list) or not 1 <= len(rows) <= 300
            or data["count"] != len(rows) or len({row["route"] for row in rows}) != len(rows)):
        raise ValueError("invalid publisher catalog")
    for row in rows:
        if (set(row) != set(probe.SOURCE_FIELDS) or type(row["source_line"]) is not int
                or any(not isinstance(row[key], str) for key in probe.SOURCE_FIELDS if key != "source_line")
                or row["group"] not in {"feed", "sitemap"} or row["note"] != ""
                or not row["route"].startswith("https://") or probe.publisher_url(row["route"]) != row["route"]):
            raise ValueError("invalid publisher discovery route")
    return rows


def budget_routes(due, last, policy):
    # One discovery request (no redirects), then up to three page redirect chains.
    cost = 1 + 3 * (1 + policy["max_redirects"])
    limit = policy["max_requests"] // cost
    if not limit:
        raise ValueError("insufficient discovery budget")
    if len(due) <= limit:
        return due
    order = sorted(due, key=lambda route: last.get(route, float("-inf")))
    return {route: due[route] for route in order[:limit]}


def remember_batch(db, artifact, digest, completed, days, events):
    hashes = sorted({event["sha256"] for event in events if event["type"] == "page"
                     and event["status"] == "ok" and event["evidence"]["reason"] != "mismatched_evidence_url"})
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS spool_expiry (
            batch TEXT PRIMARY KEY, digest TEXT NOT NULL, expires REAL NOT NULL, hashes TEXT NOT NULL
        ) WITHOUT ROWID""")
        db.execute("CREATE INDEX IF NOT EXISTS spool_deadlines ON spool_expiry(expires)")
        db.execute("INSERT INTO spool_expiry VALUES(?,?,?,?)",
                   (artifact.stem, digest, completed + days * 86400, json.dumps(hashes)))


def expire_batches(ledger, current, database, started):
    """Under the inbox lock, retire only explicitly tracked, acknowledged payloads."""
    import fcntl
    if not ledger.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='spool_expiry'").fetchone():
        return 0
    rows = ledger.execute("SELECT * FROM spool_expiry WHERE expires < ? ORDER BY expires LIMIT 256",
                          (started,)).fetchall()
    if not rows:
        return 0
    payload = index.read_inbox_manifest(current)
    active = probe.digest(payload)
    referenced = {(current.parent / row["snapshot"]).resolve().parent for row in json.loads(payload)["documents"]}
    with closing(OfflineIndex(database, "pretokenized")) as db:
        if not db.acknowledged_inbox(str(current), active):
            raise ValueError("pending inbox")
        for stem, digest, _, hashes in rows:
            if not re.fullmatch(r"poll-[a-f0-9]{32}", stem) or not db.acknowledged_inbox(str(current), digest):
                raise ValueError("unknown expired poll")
            manifest = current.parent / (stem + ".batch.json")
            directory = current.parent / (stem + "-snapshots")
            if active != digest and directory in referenced:
                raise ValueError("expired snapshot still referenced")
            lock = current.parent / (stem + ".lock")
            with os.fdopen(os.open(lock, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                files = []
                # Missing entries are safe on restart after an interrupted unlink.
                if manifest.exists() or manifest.is_symlink():
                    if probe.digest(index.read_inbox_manifest(manifest)) != digest:
                        raise ValueError("changed expired manifest")
                    files.append(manifest)
                if directory.exists() or directory.is_symlink():
                    private_directory(directory)
                    expected = {value + ".html": value for value in json.loads(hashes)}
                    for path in directory.iterdir():
                        if path.name not in expected or probe.digest(index.read_inbox_manifest(path)) != expected[path.name]:
                            raise ValueError("unexpected expired snapshot")
                        files.append(path)
                if active == digest and referenced:
                    # A repeated empty batch may have left an older nonempty handoff current.
                    empty = json.dumps({"version": 1, "documents": []}, sort_keys=True).encode()
                    active = probe.digest(empty)
                    db.ingest([], timestamp(datetime.fromtimestamp(started, timezone.utc)),
                              inbox_receipt=(str(current), active))
                    publish(current, empty)
                    referenced.clear()
                for path in files:
                    path.unlink()
                if directory.exists():
                    directory.rmdir()
                with ledger:
                    ledger.execute("DELETE FROM spool_expiry WHERE batch=?", (stem,))
    return len(rows)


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
        catalog_data = json.loads(catalog_bytes, object_pairs_hook=unique_fields)
        rows = catalog_data["rows"]
        direct = publisher_catalog(catalog_data)
        binding = probe.make_binding(catalog, origin, now.isoformat(), "rolling_24h", publisher_rows=direct)
        if (probe.digest(catalog_bytes) != binding["catalog_sha256"]
                or binding["catalog"] != [{k: row[k] for k in probe.SOURCE_FIELDS} for row in rows]):
            raise ValueError("catalog changed")
        routes, sources, approval = read_policy(policy, binding["catalog"], origin=binding["origin"],
                                                catalog_sha256=binding["catalog_sha256"])
        probe.coverage_options(routes, retain=True)
        raw = policy.read_bytes()
        config = json.loads(raw, object_pairs_hook=unique_fields)
        days = config.get("spool_retention_days")
        if "spool_retention_days" in config and (type(days) is not int or not 1 <= days <= 90):
            raise ValueError("invalid spool retention")
        if (config.get("scheduled_snapshots_approved") is not True or config.get("origin") != binding["origin"]
                or config.get("catalog_sha256") != binding["catalog_sha256"]
                or probe.digest(raw) != approval):
            raise ValueError("scheduled snapshot approval required")
        if direct is not None:
            for row in direct:
                route = row["route"]
                if route not in routes:
                    continue
                source = routes[route]
                if (source.get("robots_terms_approved") is not True or source.get("discovery_url") != route
                        or source.get("discovery_format") != row["group"] or source["tier"] != row["tier"]
                        or not probe.permitted(route, source)):
                    raise ValueError("publisher discovery approval required")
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
        cleanup = {}
        if previous is not None and not (inbox / "subscription-health.sqlite").is_file():
            raise ValueError("missing subscription health ledger")
        if days and previous is not None:
            with closing(SubscriptionHealth(inbox, clock=clock)) as health:
                cleanup["expired_batches"] = expire_batches(health.db, current, database, started)
        if not due:
            expired = 0
            if database.exists():
                with closing(OfflineIndex(database, "pretokenized")) as db:
                    expired = len(db.retention(timestamp(now)))
            return {"status": "not_due", "expired": expired, **cleanup}
        eligible = len(due)
        due = budget_routes(due, last, binding["policy"])
        artifact = inbox / ("poll-" + uuid.uuid4().hex + ".jsonl")
        binding["catalog"] = [row for row in binding["catalog"] if row["route"] in due]
        if direct is not None:
            binding["discovery_url_hashes"] = [probe.digest(row["route"].encode()) for row in direct]
        binding["snapshot_policy_sha256"] = approval
        binding["implementation"]["scripts/spec82-subscription-poll.py"] = probe.digest(Path(__file__).read_bytes())
        receipt = {"status": "pending", "artifact": artifact.name, "last": last,
                   "started_at": started, "policy_sha256": approval}
        publish(state, probe.canonical(receipt))
        snapshots = SnapshotBatch(artifact, due, sources)
        with closing(SubscriptionHealth(inbox, clock=clock)) as health:
            queue = PageQueue(health.db, started, approval)
            with ScheduledJournal(artifact, binding) as journal:
                report = probe.run_probe(binding["catalog"], journal, probe.SafeHTTP(journal, binding["origin"]),
                                         snapshots=snapshots, health=health, select_pages=queue.select)
            batch = snapshots.export(journal.events, lambda html, url, source: probe.evidence_bridge({
                "operation": "snapshot_article", "now": binding["now"], "window": "rolling_24h",
                "html": html, "url": url, "selector": source.get("body_selector", "article, main"),
                "title_selector": source.get("title_selector"),
                "cluster_title_selector": source.get("cluster_title_selector")}))
            observed = datetime.fromtimestamp(clock(), timezone.utc)
            manifest = inbox / batch["manifest"]
            handoff = index.publish_inbox(current, manifest, database, observed, publishers)
            result = index.ingest_manifest(current, database, observed, managed=True, publishers=publishers)
            if (handoff["manifest_sha256"] != batch["manifest_sha256"]
                    or (handoff["publication"] != "already_acknowledged"
                        and result["manifest_sha256"] != batch["manifest_sha256"])):
                raise ValueError("poll receipt mismatch")
            queue.acknowledge(journal.events, manifest, batch["manifest_sha256"])
            completed = clock()
            if completed < started:
                raise ValueError("clock rollback")
            if days:
                remember_batch(health.db, artifact, batch["manifest_sha256"], completed, days, journal.events)
        last.update(dict.fromkeys(due, completed))
        receipt.update(status="complete", completed_at=completed, due=len(due), handoff=handoff,
                       deferred_routes=eligible - len(due),
                       cached_pages=queue.cached, deferred_pages=queue.deferred,
                       requests=report["raw_event_counts"]["request"], **cleanup, **result)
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
