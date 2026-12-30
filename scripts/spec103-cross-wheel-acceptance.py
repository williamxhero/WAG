"""Offline SPEC103 cross-wheel refusal test. Run with Python 3.12 on Linux.

Pass the archived production wheel and claim wheel, in that order. Only
disposable synthetic ledgers are opened. No service or installation checks.
"""
import hashlib
import io
import json
import os
import sqlite3
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile


CONFIG = Path(__file__).resolve().parents[1] / "config" / "searxng"


def read(name):
    return json.loads((CONFIG / name).read_bytes())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def prepare(wheels, directory):
    baseline = read("protection-artifact.json")
    claim = read("claim-ci-artifact.json")
    review = read("claim-engine-review.json")
    if (review["fork_commit"] != claim["fork_commit"]
            or review["baseline_registry_digest"] != baseline["registry_digest"]):
        raise ValueError("stale review")
    old = baseline["registry"]
    canonical = json.dumps(old, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    if digest(canonical.encode()) != baseline["registry_digest"]:
        raise ValueError("baseline registry mismatch")
    if set(review["sources"]) != {row["module"] for row in old}:
        raise ValueError("engine review mismatch")
    new = [dict(row, source_digest=review["sources"][row["module"]]) for row in old]
    if not any(row["engine"] == "quark" and row["profile"]["live_hold"] is True for row in old):
        raise ValueError("missing quark hold")
    for index, wheel in enumerate(wheels):
        expected = baseline["wheels"].get(wheel.name) if index == 0 else claim["wheel_sha256"]
        payload = wheel.read_bytes()
        if not wheel.name.startswith("searxng-") or digest(payload) != expected:
            raise ValueError("unapproved wheel")
        target = directory / str(index)
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            for name in archive.namelist():
                if name.startswith(("searx/", "wag_protection/")) and not name.endswith("/"):
                    archive.extract(name, target)
        files = {p.relative_to(target).as_posix(): digest(p.read_bytes())
                 for p in target.rglob("*") if p.is_file()}
        if index == 0:
            for name, value in baseline["files"].items():
                if name.startswith(("searx/", "wag_protection/")) and files.get(name) != value:
                    raise ValueError("baseline source mismatch")
        files = {name: value for name, value in files.items()
                 if name in baseline["files"] or name.startswith("wag_protection/")}
        data = dict(files=files, registry=(old, new)[index],
                    fork_commit=(baseline, claim)[index]["fork_commit"])
        (target / "fixture.json").write_text(json.dumps(data), encoding="utf8")


def seed_history(root, ledger, manifest):
    """Exercise retained restrictions and accounting only on a newly created fixture."""
    now = ledger._clock()
    mono = now["mono"]
    with sqlite3.connect(root / "ledger.sqlite") as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("INSERT INTO pauses VALUES (?, ?, ?)", ("quark", 3, now["wall"] + 3600))
        db.execute(
            "INSERT INTO attempts (dispatch_id, engine, domestic, stamp, outcome, "
            "reserved_mono, finished_mono, account_boot, account_mono, caller, phase, "
            "connection_attempted, http_attempted, elapsed, source) "
            "VALUES ('fixture', 'bing', 0, ?, 'rate_limited', ?, ?, ?, ?, "
            "'native_search', 'engine_http', 1, 1, 0, 'v2')",
            (now["wall"], mono, mono, now["boot"], mono),
        )
        db.execute("INSERT INTO poison VALUES (?)", ("clock_error",))
        db.execute(
            "INSERT INTO release_checks VALUES (?, ?, ?, ?, ?, ?, 'unknown', 1, NULL, NULL)",
            ("a" * 32, manifest["artifact_digest"], manifest["config_digest"],
             now["boot"], mono, mono + 60),
        )
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise RuntimeError("fixture integrity failed")


def retained(root):
    with sqlite3.connect((root / "ledger.sqlite").as_uri() + "?mode=ro", uri=True) as db:
        return {table: db.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
                for table in ("state", "attempts", "pauses", "poison", "release_checks",
                              "recoveries", "recovery_attempts", "recovery_pauses", "aliases")}


def check(directory, owner, reader, *, expect_open=False, initialize=True):
    target = directory / reader
    sys.path.insert(0, str(target))
    from wag_protection import ledger, contract

    if Path(ledger.__file__).resolve() != target / "wag_protection/ledger.py":
        raise RuntimeError("wrong module")
    root = directory / ("ledger-" + owner)
    manifest = json.loads((target / "fixture.json").read_bytes())
    python = Path(sys.executable).resolve()
    manifest.update(schema="wag.protection-artifact.v2", mode="synthetic",
                    contract=contract.CONTRACT, root=str(root), module_root=str(target),
                    registry_digest=contract.json_digest(manifest["registry"]),
                    config_digest=read("protection-artifact.json")["config_digest"],
                    python_executable=str(python), python_digest=digest(python.read_bytes()),
                    shared_gid=os.getgid(), allowed_uids=sorted({0, os.getuid()}),
                    distributions={}, wheels={})
    manifest["artifact_digest"] = contract.json_digest(
        {key: manifest[key] for key in contract.ARTIFACT_FIELDS})
    if initialize and not root.exists() and reader == owner:
        ledger.initialize_fixture(root, registry=manifest["registry"], clock=ledger._clock)
        seed_history(root, ledger, manifest)

    def snapshot():
        return {p.name: digest(p.read_bytes()) for p in [*root.iterdir(), root.with_suffix(".identity")]}

    before = snapshot()
    contract.validate_manifest(manifest, root, "synthetic")
    result = ledger.open_store(root, manifest=manifest, mode="synthetic", readonly=True)
    if expect_open or reader == owner:
        if not isinstance(result, ledger.Store):
            raise RuntimeError(repr(result))
    else:
        if not isinstance(result, ledger.Refusal) or result.reason != "schema_error":
            raise RuntimeError(repr(result))
        prior = json.loads((directory / owner / "fixture.json").read_bytes())["registry"]
        selected = tuple(sorted(row["engine"] for row in prior if row["engine"] != "quark"))
        try:
            ledger._validate_registry_amendment(prior, manifest["registry"], selected)
        except contract.ProtectionError as error:
            if error.reason != "provenance_error":
                raise
        else:
            raise RuntimeError("hold amendment accepted source changes")
    if snapshot() != before:
        raise RuntimeError("read changed fixture")
    print(owner, reader, getattr(result, "reason", "ok"), flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 3:
        if not os.getgid():
            raise SystemExit("run with a nonzero primary group for synthetic manifests")
        with tempfile.TemporaryDirectory() as temp:
            prepare(list(map(Path, sys.argv[1:])), Path(temp))
            for a, b in [("0", "1"), ("1", "0")]:
                history = None
                for version in (a, b, a):
                    subprocess.run([sys.executable, "-IB", __file__, temp, a, version], check=True)
                    current = retained(Path(temp) / ("ledger-" + a))
                    if history is None:
                        history = current
                        if not all(history[key] for key in ("attempts", "pauses", "poison", "release_checks")):
                            raise RuntimeError("missing retained evidence")
                    elif history != current:
                        raise RuntimeError("history changed between processes")
    elif len(sys.argv) == 4 and sys.argv[2] in ("0", "1") and sys.argv[3] in ("0", "1"):
        check(Path(sys.argv[1]), *sys.argv[2:])
    else:
        raise SystemExit("expected baseline.whl claim.whl")
