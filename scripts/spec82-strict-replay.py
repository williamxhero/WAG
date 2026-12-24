"""Score the historical golden days using a private snapshot of a local WAG index."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import runpy
import sqlite3
import subprocess
import tempfile

from spec82_index import GATEWAY, NODE, validate_publishers


BENCH = runpy.run_path(str(Path(__file__).with_name("spec82-gateway-benchmark.py")))
encode = BENCH["encode"]
digest = BENCH["digest"]


def strict_plan():
    plan = BENCH["make_plan"](BENCH["labels"]())
    queries = [item for item in plan["queries"] if "reference_clock" in item]
    for item in queries:
        # The local route does not implement provider-side language filtering.
        del item["arguments"]["language"]
    return {"schema": "wag.spec82.local-strict-plan.v1", "golden_plan_sha256": BENCH["PIN"], "queries": queries}


def replay(index, output):
    if output.exists() or output.is_symlink():
        raise ValueError("output exists")
    plan = encode(strict_plan())
    registry = (index / "publishers.json").read_bytes()
    validate_publishers(json.loads(registry, object_pairs_hook=BENCH["unique_fields"]))
    with tempfile.TemporaryDirectory(prefix="wag-strict-") as tmp:
        directory = Path(tmp).resolve()
        database = directory / "index.sqlite"
        location = (index / "index.sqlite").resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(location, uri=True)) as source, closing(sqlite3.connect(database)) as target:
            source.backup(target)
            if not target.execute("SELECT 1 FROM documents LIMIT 1").fetchone():
                raise ValueError("empty index")
        with database.open("rb") as stream:
            snapshot_hash = hashlib.file_digest(stream, "sha256").hexdigest()
        (directory / "publishers.json").write_bytes(registry)
        result = subprocess.run([NODE, GATEWAY / "spec82-strict-replay.mjs", directory],
                                input=plan, capture_output=True, check=True, timeout=360)
        attempts = json.loads(result.stdout, object_pairs_hook=BENCH["unique_fields"])
        provenance = {"mode": "local_index_replay", "index_sha256": snapshot_hash,
                      "publishers_sha256": digest(registry)}
        captures = encode({**provenance, "plan_sha256": digest(plan), "attempts": attempts})
        frozen = directory / "plan.json"
        records = directory / "captures.json"
        frozen.write_bytes(plan)
        records.write_bytes(captures)
        report = BENCH["DATES"]["score_strict_queries"](frozen, records, BENCH["GOLDEN"])
        if not report["capture_complete"]:
            raise ValueError("incomplete replay")
    output.mkdir(mode=0o700)
    for name, data in (("plan.json", plan), ("captures.json", captures), ("score.json", encode(report))):
        with os.fdopen(os.open(output / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
            stream.write(data)
    return {k: v for k, v in report.items() if k != "outcomes"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(replay(args.index, args.output)))
    except (OSError, sqlite3.Error, subprocess.SubprocessError, KeyError, TypeError, AttributeError, ValueError):
        parser.exit(1, "Strict replay unavailable. Check the local snapshot and unused output directory.\n")
