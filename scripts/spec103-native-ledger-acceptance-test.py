"""Run real ledger migration and access checks on a disposable, isolated store."""

from argparse import ArgumentParser
from hashlib import file_digest
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import zipfile


HERE = Path(__file__).resolve().parent
GROUP = 24151
READER, WRITER, DENIED = 24152, 24153, 24154


def require_loopback():
    if not sys.flags.isolated or {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("native ledger acceptance requires isolated Python and loopback-only networking")


def digest(file):
    with file.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def git_head(repo, revision="HEAD"):
    return subprocess.check_output(["git", "-c", f"safe.directory={repo}", "-C", str(repo), "rev-parse", revision],
                                   text=True, timeout=5).strip()


def history(db):
    return db.execute("SELECT dispatch_id,engine,domestic,stamp,outcome FROM attempts WHERE phase='legacy' ORDER BY attempt_id").fetchall()


def seed(root):
    from wag_protection.ledger import LEGACY_SCHEMA, _clock

    root.mkdir(mode=0o700)
    identity = b"1" * 32
    for path, body in ((root / "identity", identity), (root.with_suffix(".identity"), identity),
                       (root / "lock", b""), (root / "ledger.sqlite", b"")):
        path.write_bytes(body)
        path.chmod(0o600)
    clock = _clock()
    stamp = max(0, clock["mono"] - 90)
    spacing = min(1, (clock["mono"] - stamp) / 3)
    rows = [(7, "chinaso news", 1, stamp, "ok"), (19, "chinaso news", 1, stamp + spacing, "ok"),
            (41, "quark", 1, stamp + 2 * spacing, "captcha")]
    pause = ("quark", 1, clock["mono"] + 1800)
    with sqlite3.connect(root / "ledger.sqlite") as db:
        db.executescript(LEGACY_SCHEMA)
        db.execute("INSERT INTO state VALUES (?,?,?)", (identity.decode(), str(root), json.dumps(clock)))
        db.executemany("INSERT INTO attempts(rowid,engine,domestic,stamp,outcome) VALUES (?,?,?,?,?)", rows)
        db.execute("INSERT INTO pauses VALUES (?,?,?)", pause)
    return [(f"legacy:{i}", *data) for i, *data in rows], pause


def as_uid(uid, script, *args, gid=GROUP):
    result = subprocess.run(["setpriv", "--reuid", str(uid), "--regid", str(gid), "--clear-groups", "--no-new-privs",
                             sys.executable, "-I", "-B", str(script), *map(str, args)],
                            capture_output=True, check=False, text=True, timeout=10)
    if result.returncode != 0:
        raise RuntimeError(f"ledger worker {uid} failed: {result.stderr[-1200:]}")
    return json.loads(result.stdout)


def worker(role, manifest_path):
    import wag_protection

    def prohibit_connect(event, _):
        if event == "socket.connect":
            raise RuntimeError("the migration fixture must not send requests")

    sys.addaudithook(prohibit_connect)
    os.umask(0o007)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    store = wag_protection.open_store(manifest["root"], manifest=manifest, mode="synthetic", readonly=role == "read")
    result = {"uid": os.getuid(), "gid": os.getgid()}
    if isinstance(store, wag_protection.Refusal):
        return {**result, "status": store.reason}
    if role == "read":
        snapshot = store.public_snapshot(manifest["artifact_digest"], manifest["config_digest"])
        return {**result, "status": "read", "public_snapshot": snapshot.reason}
    build_calls = []

    def reserve(engine):
        return store.run_engine(engine, caller="probe", deadline_mono=time.monotonic() + 3,
                                build=lambda: build_calls.append(engine), send=lambda *_: None, parse=lambda _: [])

    bing = reserve("bing")
    if isinstance(bing, wag_protection.Refusal):
        return {**result, "status": bing.reason}
    quark = reserve("quark")
    return {**result, "status": bing.outcome, "paused_status": quark.reason, "build_calls": build_calls}


def run(fork, wheel):
    if os.getuid() != 0 or os.geteuid() != 0:
        raise RuntimeError("real ownership transitions require a root fixture coordinator")
    pinned = json.loads((HERE.parent / "config/searxng/native-ci-artifact.json").read_text(encoding="utf-8"))
    if (git_head(fork) != pinned["fork_commit"] or git_head(fork, "HEAD^{tree}") != pinned["fork_tree"]
            or digest(fork / "requirements-protection.lock") != pinned["dependency_lock_sha256"]):
        raise RuntimeError("migration fixture requires the pinned fork checkout")
    verified = runpy.run_path(str(HERE / "spec103-wheel.py"))["verify_wheel"](wheel, pinned["wheel_sha256"])
    import wag_protection
    from wag_protection import contract

    with tempfile.TemporaryDirectory(prefix="wag-native-uid-") as folder:
        scratch = Path(folder)
        scratch.chmod(0o755)
        root = scratch / "ledger"
        before, pause = seed(root)
        identity, anchor = root / "identity", root.with_suffix(".identity")
        identity_bytes, anchor_bytes = identity.read_bytes(), anchor.read_bytes()
        identity_inode, lock_inode = identity.stat().st_ino, (root / "lock").stat().st_ino
        support = runpy.run_path(str(fork / "tests/unit/test_wag_protection.py"))
        origin = Path(wag_protection.__file__).resolve().parent.parent
        if not origin.is_relative_to(Path(sys.prefix).resolve()) or origin.is_relative_to(fork):
            raise RuntimeError("migration fixture requires the wheel-installed package")
        support["registry"].__globals__["WORKSPACE"] = origin
        manifest = support["fixture_manifest"](root, support["registry"]())
        manifest.update(fork_commit=pinned["fork_commit"], allowed_uids=[0, READER, WRITER], shared_gid=GROUP)
        with zipfile.ZipFile(wheel) as archive:
            for path, sha in manifest["files"].items():
                installed = origin / path
                if digest(installed) != sha or installed.read_bytes() != archive.read(path):
                    raise RuntimeError("migration fixture installed file differs from the pinned wheel")
        manifest["artifact_digest"] = contract.json_digest({key: manifest[key] for key in contract.ARTIFACT_FIELDS})
        manifest_path = scratch / "manifest.json"
        manifest_path.write_text(contract.canonical_json(manifest), encoding="utf-8")
        manifest_path.chmod(0o644)
        executable = scratch / "worker.py"
        shutil.copyfile(__file__, executable)
        executable.chmod(0o644)
        boundaries = []

        def check_stopped():
            require_loopback()
            boundaries.append("isolated")

        maintenance = runpy.run_path(str(HERE / "searxng-ledger-maintenance.py"))
        coordinator = maintenance["migrate"]
        coordinator(wag_protection, manifest, root, "offline:cross-uid-migration", check_stopped)
        ledger = root / "ledger.sqlite"
        modes = {root: 0o2770, root / "lock": 0o660, ledger: 0o660, root / "identity": 0o640, root.with_suffix(".identity"): 0o640}
        for path, mode in modes.items():
            info = path.stat()
            if info.st_uid != 0 or info.st_gid != GROUP or stat.S_IMODE(info.st_mode) != mode:
                raise RuntimeError("migration did not publish the authorized ownership and mode")
        saved = digest(ledger)
        read = as_uid(READER, executable, "--worker", "read", manifest_path)
        denied = as_uid(DENIED, executable, "--worker", "write", manifest_path)
        wrong_group = as_uid(WRITER, executable, "--worker", "write", manifest_path, gid=GROUP + 1)
        if digest(ledger) != saved:
            raise RuntimeError("read-only and denied workers must leave the ledger byte-identical")
        write = as_uid(WRITER, executable, "--worker", "write", manifest_path)
        with sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True) as db:
            actual_history = history(db)
            pauses = db.execute("SELECT engine,strikes,until FROM pauses").fetchall()
            rows = db.execute("SELECT engine,caller,phase,outcome,http_attempted FROM attempts WHERE phase!='legacy'").fetchall()
            schema = db.execute("PRAGMA user_version").fetchone()[0]
        if (boundaries != ["isolated", "isolated"] or schema != 2 or actual_history != before or pauses != [pause]
                or identity_inode != identity.stat().st_ino or lock_inode != (root / "lock").stat().st_ino
                or identity.read_bytes() != identity_bytes or anchor.read_bytes() != anchor_bytes
                or read != {"uid": READER, "gid": GROUP, "status": "read", "public_snapshot": "evidence_unknown"}
                or denied != {"uid": DENIED, "gid": GROUP, "status": "provenance_error"}
                or wrong_group != {"uid": WRITER, "gid": GROUP + 1, "status": "storage_error"}
                or write != {"uid": WRITER, "gid": GROUP, "status": "empty", "paused_status": "cooldown", "build_calls": ["bing"]}
                or rows != [("bing", "probe", "engine_http", "empty", 0)]):
            raise RuntimeError(f"migration native access or ledger rows disagreed: {read}, {denied}, {wrong_group}, {write}, {rows}")

        bad_root = scratch / "bad-anchor"
        seed(bad_root)
        bad_root.with_suffix(".identity").write_bytes(b"2" * 32)
        bad_ledger = bad_root / "ledger.sqlite"
        bad_digest = digest(bad_ledger)
        try:
            coordinator(wag_protection, {**manifest, "root": str(bad_root)}, bad_root,
                        "offline:reject-cross-uid-migration", require_loopback)
        except maintenance["MaintenanceError"] as error:
            if str(error) != "identity_error" or digest(bad_ledger) != bad_digest:
                raise RuntimeError("mismatched anchor changed the original legacy ledger") from error
        else:
            raise RuntimeError("migration accepted a mismatched legacy anchor")
        return {"scope": "offline-synthetic", "schema_version": schema,
                "wag_commit": git_head(HERE.parent), "fork_commit": pinned["fork_commit"],
                "wheel_sha256": digest(wheel), "verified_wheel_files": verified,
                "legacy_rows": len(actual_history), "pause_preserved": True,
                "identity_preserved": True, "snapshot_status": read["public_snapshot"], "authorized_reservations": len(rows),
                "denied_status": denied["status"], "wrong_group_status": wrong_group["status"], "denied_ledger_unchanged": True,
                "mismatched_anchor_refused": True, "http_attempts": 0}


if __name__ == "__main__":
    require_loopback()
    if len(sys.argv) == 4 and sys.argv[1] == "--worker":
        print(json.dumps(worker(sys.argv[2], Path(sys.argv[3]))))
    else:
        parser = ArgumentParser(description=__doc__)
        parser.add_argument("--fork-source", type=Path, required=True)
        parser.add_argument("--wheel", type=Path, required=True)
        parser.add_argument("--evidence", type=Path, required=True)
        args = parser.parse_args()
        report = run(args.fork_source.resolve(strict=True), args.wheel.resolve(strict=True))
        with args.evidence.open("x", encoding="utf-8") as output:
            json.dump(report, output, indent=2, sort_keys=True)
            output.write("\n")
        print(json.dumps(report, sort_keys=True))
