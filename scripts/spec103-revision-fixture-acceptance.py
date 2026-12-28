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
    """Run the pinned candidate wheel's transaction on the disposable store."""
    from wag_protection import ledger, source_revision

    return source_revision._record_revision(
        db, prior, target, prior_digest=ledger.json_digest(prior),
        replacement_digest=ledger.json_digest(target), authorization=label, clock=ledger._clock(),
    )


def exercise(baseline, candidate):
    if not os.getgid():
        raise SystemExit("use a nonzero primary group")
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        prepare([baseline, candidate], directory)
        candidate_root = directory / "1"
        sys.path.insert(0, str(candidate_root))
        from wag_protection import ledger, source_revision

        for module in (ledger, source_revision):
            if Path(module.__file__).resolve().parent != candidate_root / "wag_protection":
                raise RuntimeError("unexpected transaction implementation")
        manifests = []
        for index in ("0", "1"):
            doc = json.loads((directory / index / "fixture.json").read_bytes())
            data = json.dumps(doc["registry"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            doc["registry_digest"] = helpers["digest"](data.encode())
            doc.update(
                contract="wag.outbound.v2", schema="wag.protection-artifact.v2",
                root=str(directory / "ledger-0"), mode="synthetic",
                module_root=str(directory / index), shared_gid=os.getgid(),
                allowed_uids=sorted({0, os.getuid()}), distributions={}, wheels={},
                python_executable=str(Path(sys.executable).resolve()),
                python_digest=helpers["digest"](Path(sys.executable).resolve().read_bytes()),
                config_digest=helpers["read"]("protection-artifact.json")["config_digest"],
            )
            doc["artifact_digest"] = ledger.json_digest(
                {key: doc[key] for key in source_revision.ARTIFACT_FIELDS}
            )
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
                if step == 2:
                    try:
                        with db:
                            db.execute("BEGIN IMMEDIATE")
                            revision(db, manifests[a], manifests[b], "fixture:source:1")
                    except ledger.ProtectionError as error:
                        if error.reason != "capability_refused":
                            raise
                    else:
                        raise RuntimeError("accepted reused authorization")
                    if list(db.iterdump()) != before:
                        raise RuntimeError("replay changed ledger")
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
                audit = db.execute(
                    "SELECT authorization, old_registry_digest, new_registry_digest, engines_json "
                    "FROM registry_amendments ORDER BY amendment_id"
                ).fetchall()
                expected = [
                    (f"fixture:source:{n + 1}", manifests[n]["registry_digest"],
                     manifests[1 - n]["registry_digest"], "[]")
                    for n in range(step)
                ]
                if audit != expected:
                    raise RuntimeError("incorrect revision audit")
                print("wheel transaction", a, b, "rollback on fault and retained state verified")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("expected baseline.whl claim.whl")
    exercise(Path(sys.argv[1]), Path(sys.argv[2]))
