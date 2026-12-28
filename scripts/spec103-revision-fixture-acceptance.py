"""Disposable SQLite experiment for SPEC103. No production or external ledger input.

Run with the same two pinned wheels as spec103-cross-wheel-acceptance.py.
Tests data compatibility only. Does not authorize a maintenance operation.
"""
import json
import os
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
import tempfile

helpers = runpy.run_path(str(Path(__file__).with_name("spec103-cross-wheel-acceptance.py")))
prepare = helpers["prepare"]
retained = helpers["retained"]


def revision(db, prior, target, label):
    # A source revision has no live-hold changes. The audit records the full
    # registry pair and uses an empty list for the set of released holds.
    if prior["registry_digest"] == target["registry_digest"]:
        raise ValueError("unchanged registry")
    if db.execute("SELECT registry_digest FROM contract_meta").fetchall() != [(prior["registry_digest"],)]:
        raise ValueError("wrong starting version")
    if db.execute("SELECT 1 FROM registry_amendments WHERE authorization=?", (label,)).fetchone():
        raise ValueError("duplicate revision")
    for old, new in zip(prior["registry"], target["registry"], strict=True):
        if dict(old, source_digest=new["source_digest"]) != new:
            raise ValueError("changed engine policy")
        cursor = db.execute(
            "UPDATE engine_identities SET source_digest=? WHERE engine=? AND source_digest=?",
            (new["source_digest"], old["engine"], old["source_digest"]),
        )
        if cursor.rowcount != 1:
            raise ValueError("missing engine")
    db.execute("UPDATE contract_meta SET registry_digest=? WHERE singleton=1", (target["registry_digest"],))
    db.execute(
        "INSERT INTO registry_amendments VALUES (NULL, ?, ?, ?, '[]', 100, 101, 'fixture')",
        (label, prior["registry_digest"], target["registry_digest"]),
    )


def exercise(baseline, candidate):
    if not os.getgid():
        raise SystemExit("use a nonzero primary group")
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        prepare([baseline, candidate], directory)
        manifests = []
        for index in ("0", "1"):
            doc = json.loads((directory / index / "fixture.json").read_bytes())
            data = json.dumps(doc["registry"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            doc["registry_digest"] = helpers["digest"](data.encode())
            manifests.append(doc)
        root = directory / "ledger-0"

        def reopen(version):
            # The original harness names the root after its owner. Keep the
            # physical root fixed across versions and require a successful open.
            subprocess.run(
                [sys.executable, "-IB", "-c",
                 "import runpy,sys,pathlib; "
                 "runpy.run_path(sys.argv[1])['check'](pathlib.Path(sys.argv[2]), '0', sys.argv[3], "
                 "expect_open=True, initialize=sys.argv[4]=='create')",
                 helpers["__file__"], tmp, version, "create" if not history else "reopen"],
                check=True,
            )

        history = {}
        reopen("0")
        history = retained(root)
        identities = [root / "identity", root.with_suffix(".identity")]
        anchors = [p.read_bytes() for p in identities]
        path = root / "ledger.sqlite"
        with sqlite3.connect(path) as db:
            db.execute("PRAGMA foreign_keys=ON")
            for step, (a, b) in enumerate(((0, 1), (1, 0)), 1):
                label = "fixture:source:" + str(step)
                before = list(db.iterdump())
                db.execute("CREATE TEMP TRIGGER fail_audit BEFORE INSERT ON registry_amendments "
                           "BEGIN SELECT RAISE(ABORT, 'fixture interruption'); END")
                try:
                    with db:
                        db.execute("BEGIN IMMEDIATE")
                        revision(db, manifests[a], manifests[b], label)
                except sqlite3.IntegrityError as error:
                    if str(error) != "fixture interruption":
                        raise
                else:
                    raise RuntimeError("fault did not fire")
                db.execute("DROP TRIGGER fail_audit")
                if before != list(db.iterdump()):
                    raise RuntimeError("failed transaction changed data")
                reopen(str(a))
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    revision(db, manifests[a], manifests[b], label)
                reopen(str(b))
                if history != retained(root) or [p.read_bytes() for p in identities] != anchors:
                    raise RuntimeError("retained state changed")
                if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute(
                        "PRAGMA foreign_key_check").fetchall():
                    raise RuntimeError("integrity failure")
                if db.execute("SELECT count(*) FROM registry_amendments").fetchone() != (step,):
                    raise RuntimeError("missing revision history")
                print("fixture revision", a, b, "rollback on fault and retained state verified")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("expected baseline.whl claim.whl")
    exercise(Path(sys.argv[1]), Path(sys.argv[2]))
