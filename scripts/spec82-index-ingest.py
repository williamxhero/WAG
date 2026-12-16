"""Index a local snapshot batch and remove expired documents in the same transaction."""

import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess

from spec82_index import OfflineIndex, clock, timestamp, validate_document
from spec82_snapshot_batch import private_directory, publish


MAX_SNAPSHOT_BYTES = 1048576
REQUIRED_DOCUMENT_FIELDS = ("document_id", "canonical_url", "title", "body", "source_id", "source_tier")
OPTIONAL_DOCUMENT_FIELDS = ("page_url", "language", "source_name", "route", "cluster_title")


def read_batch(manifest, manifest_bytes, now):
    batch = json.loads(manifest_bytes)
    if batch["version"] != 1 or not isinstance(batch["documents"], list):
        raise ValueError("invalid snapshot manifest")
    for row in batch["documents"]:
        snapshot = (manifest.parent / row["snapshot"]).resolve()
        if not snapshot.is_relative_to(manifest.parent):
            raise ValueError("snapshot is outside the manifest directory")
        with snapshot.open("rb") as stream:
            payload = stream.read(MAX_SNAPSHOT_BYTES + 1)
        if len(payload) > MAX_SNAPSHOT_BYTES or hashlib.sha256(payload).hexdigest() != row["sha256"]:
            raise ValueError("snapshot size or digest mismatch")
        observed = clock(row["retrieved_at"])
        if observed > now:
            raise ValueError("snapshot observation is after the indexing clock")
        document = {key: row[key] for key in REQUIRED_DOCUMENT_FIELDS}
        document.update({key: row[key] for key in OPTIONAL_DOCUMENT_FIELDS if key in row})
        yield {**document, "html": payload.decode("utf-8-sig"), "observed_at": timestamp(observed),
               "snapshot_sha256": row["sha256"]}


@contextmanager
def locked_inbox(directory):
    if os.name != "posix":
        raise ValueError("managed inbox requires a private POSIX directory")
    import fcntl

    private_directory(directory)
    directory = directory.resolve()
    lock = directory / ".index-inbox.lock"
    with os.fdopen(os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600), "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError("inbox lock must be private")
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield directory / "current.json"


def read_inbox_manifest(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError("inbox manifest must be private")
        return handle.read()


def publish_inbox(current, batch, database, now):
    if batch.parent.resolve() != current.parent or batch.name == current.name:
        raise ValueError("incoming batch must be in the same private inbox")
    payload = read_inbox_manifest(batch)
    digest = hashlib.sha256(payload).hexdigest()
    current_payload = read_inbox_manifest(current) if current.exists() or current.is_symlink() else None
    if current_payload == payload:
        return {"publication": "already_current", "manifest_sha256": digest}
    if current_payload is not None:
        previous = hashlib.sha256(current_payload).hexdigest()
        if not database.exists():
            raise ValueError("inbox has an unacknowledged batch")
        with closing(OfflineIndex(database, "pretokenized", read_only=True)) as index:
            if index.acknowledged_inbox(str(current), digest):
                return {"publication": "already_acknowledged", "manifest_sha256": digest}
            if not index.acknowledged_inbox(str(current), previous):
                raise ValueError("inbox has an unacknowledged batch")
    for document in read_batch(batch.resolve(), payload, now):
        validate_document(document)
    publish(current, payload)
    return {"publication": "published", "manifest_sha256": digest}


def ingest_manifest(manifest, database, now, *, managed=False):
    payload = read_inbox_manifest(manifest) if managed else manifest.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    receipt = (str(manifest), digest) if managed else None
    if receipt and database.exists():
        with closing(OfflineIndex(database, "pretokenized", read_only=True)) as index:
            acknowledged = index.acknowledged_inbox(*receipt)
    else:
        acknowledged = False
    documents = [] if acknowledged else list(read_batch(manifest, payload, now))
    with closing(OfflineIndex(database, "pretokenized")) as index:
        removed = index.retention(timestamp(now)) if acknowledged else index.ingest(
            documents, timestamp(now), prune=True, inbox_receipt=receipt)
    return {"run_at": timestamp(now), "manifest_sha256": digest, "processed": len(documents), "removed": removed}


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=("Supply a version 1 JSON manifest with a documents array. Each record needs document_id, "
                "canonical_url, title, body, source_id, source_tier, snapshot (relative HTML path), "
                "sha256 and retrieved_at. An empty documents array runs expiry only."),
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--manifest", type=Path)
    mode.add_argument("--inbox", type=Path, help="Manage the private directory containing current.json.")
    parser.add_argument("--publish-batch", type=Path, help="Publish an explicit batch already in the same inbox.")
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--now", help="Override the UTC clock for an isolated replay.")
    args = parser.parse_args()
    if args.publish_batch and not args.inbox:
        parser.error("--publish-batch requires --inbox")
    try:
        now = clock(args.now) if args.now is not None else datetime.now(timezone.utc)
        if args.inbox:
            database = args.database.resolve()
            with locked_inbox(args.inbox) as current:
                if args.publish_batch:
                    result = publish_inbox(current, args.publish_batch, database, now)
                else:
                    result = ingest_manifest(current, database, now, managed=True)
        else:
            result = ingest_manifest(args.manifest.resolve(), args.database, now)
    except BlockingIOError:
        parser.exit(75, "Index inbox already running.\n")
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, subprocess.SubprocessError) as error:
        parser.exit(1, f"Index batch failed ({type(error).__name__}).\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
