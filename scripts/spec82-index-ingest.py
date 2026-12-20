"""Index a local snapshot batch and remove expired documents in the same transaction."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess

from spec82_index import OfflineIndex, clock, timestamp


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


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=("Supply a version 1 JSON manifest with a documents array. Each record needs document_id, "
                "canonical_url, title, body, source_id, source_tier, snapshot (relative HTML path), "
                "sha256 and retrieved_at. An empty documents array runs expiry only."),
    )
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--now", help="Override the UTC clock for an isolated replay.")
    args = parser.parse_args()
    try:
        now = clock(args.now) if args.now is not None else datetime.now(timezone.utc)
        manifest = args.manifest.resolve()
        manifest_bytes = manifest.read_bytes()
        documents = list(read_batch(manifest, manifest_bytes, now))
        with closing(OfflineIndex(args.database, "pretokenized")) as index:
            removed = index.ingest(documents, timestamp(now), prune=True)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, subprocess.SubprocessError) as error:
        parser.exit(1, f"Index batch failed ({type(error).__name__}).\n")
    print(json.dumps({"run_at": timestamp(now), "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
                      "processed": len(documents), "removed": removed}))


if __name__ == "__main__":
    main()
