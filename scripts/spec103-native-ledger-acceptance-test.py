"""Run real ledger migration and access checks on a disposable, isolated store."""

from argparse import ArgumentParser
from contextlib import closing
from hashlib import file_digest
from http.server import BaseHTTPRequestHandler, HTTPServer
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
import threading
import time
from types import SimpleNamespace
import zipfile


HERE = Path(__file__).resolve().parent
GROUP = 24151
READER, WRITER, DENIED = 24152, 24153, 24154
NATIVE, GATEWAY = 999, 1000
NATIVE_GID = 988
YANDEX_BODY = (b'<li class="serp-item"><h3 class="b-serp-item__title">'
               b'<a class="b-serp-item__title-link" href="https://fixture.invalid/source">'
               b'<span>Yandex fixture</span></a></h3><div class="b-serp-item__content">'
               b'<div class="b-serp-item__text">Local result</div></div></li>')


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


def as_uid(uid, script, *args, gid=GROUP, supplementary=False, readonly_mount=None):
    groups = ["--groups", str(GROUP)] if supplementary else ["--clear-groups"]
    command = ["setpriv", "--reuid", str(uid), "--regid", str(gid), *groups, "--no-new-privs",
               sys.executable, "-I", "-B", str(script), *map(str, args)]
    if readonly_mount is not None:
        command = ["unshare", "--mount", "--propagation", "private", "--", "sh", "-ec",
                   'mount --bind "$1" "$1"; mount -o remount,bind,ro "$1"; shift; exec "$@"',
                   "readonly-fixture", str(readonly_mount), *command]
    # Isolated Python still reads SearXNG application variables and host settings.
    env = {key: os.environ[key] for key in ("PATH", "LD_LIBRARY_PATH") if key in os.environ}
    env.update(SEARXNG_DISABLE_ETC_SETTINGS="1", LC_ALL="C.UTF-8", HOME=str(script.parent), TMPDIR=str(script.parent))
    result = subprocess.run(command, env=env, capture_output=True, check=False, text=True, timeout=10)
    if result.returncode != 0:
        raise RuntimeError(f"ledger worker {uid} failed: {result.stderr[-1200:]}")
    return json.loads(result.stdout)


def loopback_dispatch(store, port):
    import httpx
    from searx.network.client import get_loop
    from searx.network.protected import GuardedTransport

    async def request():
        async with httpx.AsyncClient(transport=GuardedTransport(), trust_env=False) as client:
            response = await client.get(f"http://127.0.0.1:{port}/migration", follow_redirects=False)
            response.raise_for_status()
            return response.content

    return store.run_engine("bing", caller="native_search", deadline_mono=time.monotonic() + 3,
                            build=lambda: None, send=lambda ctx, _: ctx.run_async(request, get_loop()),
                            parse=lambda body: [body] if body == b"charged" else [])


def pause_dispatch(store, manifest, role, port):
    """Use the installed parser and a single guarded HTTP peer in this namespace."""
    import httpx
    import wag_protection

    probe = runpy.run_path(str(HERE / "searxng-route-probe.py"))
    with probe["native_settings"](manifest):
        runtime = probe["load_engine"](wag_protection, manifest, {
            "engine": "yandex", "name": "yandex", "disabled": False, "categories": ["general"],
        })
        from searx.network.client import get_loop
        from searx.network.protected import GuardedTransport

        params = runtime.build("general")
        callbacks = []
        if role == "pause-challenge":
            # The same body is usable without the challenge header. No HTTP dispatch.
            control = probe["parser_response"](200, headers={"Content-Type": "text/html"}, content=YANDEX_BODY,
                                               request=httpx.Request("GET", params["url"]))
            if len(runtime.parse(control, params)) != 1:
                raise RuntimeError("the challenge control did not produce one result")

        async def request():
            async with httpx.AsyncClient(transport=GuardedTransport(), trust_env=False) as client:
                response = await client.get(f"http://127.0.0.1:{port}/pause", follow_redirects=False)
            return probe["parser_response"](response.status_code, headers=response.headers, content=response.content,
                                             request=httpx.Request("GET", params["url"]))

        def send(context, *_):
            callbacks.append("send")
            return context.run_async(request, get_loop())

        if role == "pause-probe":
            result = probe["attempt_arm"](store, runtime, SimpleNamespace(send=send), params,
                                          "proxy", time.monotonic() + 3)
            if result != {"status": "cooldown", "refused": True, "reserved": False, "attempted": False} or callbacks:
                raise RuntimeError("probe crossed a persisted native pause")
            return result["status"]

        def build():
            callbacks.append("build")
            return params

        dispatch = store.run_engine("yandex", caller="native_search", deadline_mono=time.monotonic() + 3,
                                    build=build, send=send, parse=lambda response: runtime.parse(response, params))
        if isinstance(dispatch, wag_protection.Refusal):
            if callbacks:
                raise RuntimeError("refused native sender executed a callback")
            return dispatch.reason
        if (callbacks != ["build", "send"] or dispatch.reservations != 1 or dispatch.connection_attempts != 1
                or dispatch.http_attempts != 1 or dispatch.deadline_exceeded):
            raise RuntimeError("native challenge accounting disagreed")
        return dispatch.outcome


def worker(role, manifest_path, port=0):
    import wag_protection

    connects = []

    def prohibit_connect(event, args):
        if event == "socket.connect":
            connects.append(args[1])
            if (role not in ("loopback", "pause-challenge", "pause-expired")
                    or os.getuid() != NATIVE or os.getgid() != NATIVE_GID
                    or os.getgroups() != [GROUP] or connects != [("127.0.0.1", port)]):
                raise RuntimeError("unexpected migration fixture connection")

    sys.addaudithook(prohibit_connect)
    os.umask(0o007)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (role == "loopback" or role.startswith("pause-") or os.getuid() == GATEWAY) and os.getgroups() != [GROUP]:
        raise RuntimeError("missing supplementary ledger group")
    if role == "readonly" and not os.statvfs(manifest["root"]).f_flag & os.ST_RDONLY:
        raise RuntimeError("migration worker did not enter a read-only mount")
    store = wag_protection.open_store(manifest["root"], manifest=manifest, mode="synthetic", readonly=role == "read")
    result = {"uid": os.getuid(), "gid": os.getgid()}
    if role in ("denied", "readonly"):
        if not isinstance(store, wag_protection.Refusal):
            store = loopback_dispatch(store, port)
        if not isinstance(store, wag_protection.Refusal) or connects:
            raise RuntimeError("invalid storage permitted a connection or a dispatch")
        return {**result, "status": store.reason, "connections": len(connects)}
    if role.startswith("pause-"):
        if isinstance(store, wag_protection.Refusal):
            raise RuntimeError(f"could not reopen the disposable store: {store.reason}")
        status = pause_dispatch(store, manifest, role, port)
        return {**result, "status": status, "connections": len(connects)}
    if isinstance(store, wag_protection.Refusal):
        return {**result, "status": store.reason}
    if role == "read":
        snapshot = store.public_snapshot(manifest["artifact_digest"], manifest["config_digest"])
        if os.getuid() == GATEWAY:
            ledger = Path(manifest["root"]) / "ledger.sqlite"
            with closing(sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True)) as db:
                result["completed"] = db.execute(
                    "SELECT dispatch_id FROM attempts WHERE caller='native_search' AND outcome='ok' "
                    "AND connection_attempted=1 AND http_attempted=1"
                ).fetchall()
        return {**result, "status": "read", "public_snapshot": snapshot.reason}
    if role == "loopback":
        dispatch = loopback_dispatch(store, port)
        if isinstance(dispatch, wag_protection.Refusal):
            return {**result, "status": dispatch.reason, "connections": len(connects)}
        return {**result, "status": dispatch.outcome, "connections": len(connects)}
    build_calls = []

    def reserve(engine):
        return store.run_engine(engine, caller="probe", deadline_mono=time.monotonic() + 3,
                                build=lambda: build_calls.append(engine), send=lambda *_: None, parse=lambda _: [])

    bing = reserve("bing")
    if isinstance(bing, wag_protection.Refusal):
        return {**result, "status": bing.reason}
    quark = reserve("quark")
    return {**result, "status": bing.outcome, "paused_status": quark.reason, "build_calls": build_calls}


def storage_refusals(executable, manifest_path, ledger, port):
    saved = digest(ledger)
    refusals = {}

    def reject(case, reason, uid=NATIVE, gid=GROUP, mount=None):
        role = "readonly" if mount else "denied"
        value = as_uid(uid, executable, "--worker", role, manifest_path, port, gid=gid, readonly_mount=mount)
        if value != {"uid": uid, "gid": gid, "status": reason, "connections": 0} or digest(ledger) != saved:
            raise RuntimeError(f"{case} failed to refuse before sending or writing: {value}")
        refusals[case] = value

    root = ledger.parent
    reject("wrong_member", "provenance_error", uid=DENIED)
    reject("wrong_group", "storage_error", gid=GROUP + 1)
    reject("readonly_mount", "storage_error", mount=root)
    identity = root / "identity"
    original = root / "saved-identity"
    identity.rename(original)
    try:
        identity.symlink_to(original)
        reject("symlink", "schema_error")
        identity.unlink()
        identity.write_bytes(b"2" * 32)
        identity.chmod(0o640)
        if identity.stat().st_ino == original.stat().st_ino:
            raise RuntimeError("identity replacement did not change inode")
        reject("replaced_identity", "identity_error")
        identity.unlink()
        # Materialize the permissions produced by an overly permissive writer.
        previous = os.umask(0o022)
        try:
            identity.write_bytes(original.read_bytes())
        finally:
            os.umask(previous)
        if stat.S_IMODE(identity.stat().st_mode) != 0o644:
            raise RuntimeError("permissive umask fixture did not expose the expected mode")
        reject("permissive_mode", "identity_error")
    finally:
        original.replace(identity)
    return refusals


def migrated_loopback(executable, manifest_path, ledger):
    """Observe the committed reservation from a second connection before replying."""
    observations = []

    class Handler(BaseHTTPRequestHandler):
        timeout = 3

        def log_message(self, *args):
            pass

        def do_GET(self):
            with closing(sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True, timeout=0)) as db:
                rows = db.execute("SELECT dispatch_id,engine,phase,connection_attempted,http_attempted,outcome "
                                  "FROM attempts WHERE caller='native_search'").fetchall()
            observations.append((self.path, rows))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"charged")

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        refusals = storage_refusals(executable, manifest_path, ledger, server.server_port)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            args = (executable, "--worker", "loopback", manifest_path, server.server_port)
            write = as_uid(NATIVE, *args, gid=NATIVE_GID, supplementary=True)
        finally:
            server.shutdown()
            thread.join()
    if (write != {"uid": NATIVE, "gid": NATIVE_GID, "status": "ok", "connections": 1}
            or len(observations) != 1 or observations[0][0] != "/migration" or len(observations[0][1]) != 1):
        raise RuntimeError("expected exactly one successful guarded loopback request")
    row = observations[0][1][0]
    if row[1:] != ("bing", "engine_http", 1, 1, None):
        raise RuntimeError("connection and HTTP charges were not committed before response")
    with closing(sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True)) as db:
        completed = db.execute("SELECT dispatch_id,outcome FROM attempts WHERE caller='native_search'").fetchall()
    if completed != [(row[0], "ok")]:
        raise RuntimeError("guarded response did not finalize the observed reservation")
    saved = digest(ledger)
    read = as_uid(GATEWAY, executable, "--worker", "read", manifest_path, gid=GATEWAY, supplementary=True)
    if (read != {"uid": GATEWAY, "gid": GATEWAY, "status": "read", "public_snapshot": "evidence_unknown",
                 "completed": [[row[0]]]}
            or digest(ledger) != saved):
        raise RuntimeError("gateway could not read the migrated store without mutation")
    return {"writer_uid": NATIVE, "reader_uid": GATEWAY, "supplementary_gid": GROUP, "connections": write["connections"],
            "http_attempts": len(observations), "pre_response_charge": True, "outcome": completed[0][1],
            "reader_confirmed_dispatch": True, "refusals": refusals}


def expiry_clock_observation(ledger):
    """Report clock deltas from this disposable store without publishing its identity."""
    from wag_protection.ledger import _clock, _clock_matches

    with closing(sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True, timeout=0)) as db:
        previous = json.loads(db.execute("SELECT checkpoint FROM state").fetchone()[0])
        clock_errors = db.execute("SELECT count(*) FROM poison WHERE reason='clock_error'").fetchone()[0]
    now = _clock()
    wall = now["wall"] - previous["wall"]
    mono = now["mono"] - previous["mono"]
    return {"same_boot": previous["boot"] == now["boot"], "wall_seconds": round(wall, 6),
            "monotonic_seconds": round(mono, 6), "difference_seconds": round(wall - mono, 6),
            "clock_matches": _clock_matches(previous, now), "clock_error_rows": clock_errors}


def cross_uid_pause(executable, manifest_path, ledger, *, wait_for_expiry=False):
    """New native challenge, then fresh probe and native processes against the same store."""
    observations = []

    def state():
        with closing(sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True, timeout=0)) as db:
            rows = db.execute("SELECT caller,connection_attempted,http_attempted,outcome,finished_mono "
                              "FROM attempts WHERE engine='yandex' ORDER BY attempt_id").fetchall()
            pauses = db.execute("SELECT strikes,until FROM pauses WHERE engine='yandex'").fetchall()
            return rows, pauses

    class Handler(BaseHTTPRequestHandler):
        timeout = 3

        def log_message(self, *args):
            pass

        def do_GET(self):
            observations.append((self.path, state()[0]))
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            if len(observations) == 1:
                self.send_header("x-yandex-captcha", "captcha")
            self.end_headers()
            self.wfile.write(YANDEX_BODY)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        def launch(role, expected, connections):
            uid, gid = (GATEWAY, GATEWAY) if role == "pause-probe" else (NATIVE, NATIVE_GID)
            result = as_uid(uid, executable, "--worker", role, manifest_path,
                            server.server_port, gid=gid, supplementary=True)
            if result != {"uid": uid, "gid": gid, "status": expected, "connections": connections}:
                raise RuntimeError(f"unexpected cross-UID pause outcome for {role}: {result}")
            return result

        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            outcome = launch("pause-challenge", "captcha", 1)["status"]
            rows, pauses = state()
            pending = ("native_search", 1, 1, None, None)
            if (observations != [("/pause", [pending])] or len(rows) != 1 or rows[0][:4] != (*pending[:3], outcome)
                    or len(pauses) != 1 or pauses[0][0] != 1):
                raise RuntimeError("native challenge was not durably charged exactly once")
            duration = pauses[0][1] - rows[0][4]
            if not 3599.999 <= duration <= 3600.001:
                raise RuntimeError("the native parser suspension was shortened or extended")
            saved = digest(ledger)

            def verify_refusal(role):
                refused = launch(role, "cooldown", 0)
                if state() != (rows, pauses) or digest(ledger) != saved or len(observations) != 1:
                    raise RuntimeError(f"{role} mutated the ledger or sent a request")
                return refused

            probe = verify_refusal("pause-probe")
            native = verify_refusal("pause-native")
            evidence = {"engine": "yandex", "first": outcome, "pause_seconds": round(duration), "control_results": 1,
                        "native_uid": native["uid"], "probe_uid": probe["uid"],
                        "reopened_probe": probe["status"], "reopened_native": native["status"],
                        "charges": len(rows), "http_attempts": len(observations),
                        "refused_connections": probe["connections"] + native["connections"],
                        "refused_ledger_unchanged": True}
            if wait_for_expiry:
                print(json.dumps({"waiting_for_actual_expiry": evidence}), file=sys.stderr, flush=True)
                while (remaining := pauses[0][1] - time.monotonic()) > 0:
                    time.sleep(remaining)
                # This read is diagnostic only. Admission always belongs to the installed worker.
                print(json.dumps({"before_expiry_worker": expiry_clock_observation(ledger)}),
                      file=sys.stderr, flush=True)
                try:
                    resumed = launch("pause-expired", "ok", 1)["status"]
                except (RuntimeError, subprocess.SubprocessError):
                    print(json.dumps({"failed_expiry_worker": expiry_clock_observation(ledger),
                                      "additional_http_requests": len(observations) - 1,
                                      "attempts_and_pause_unchanged": state() == (rows, pauses)}),
                          file=sys.stderr, flush=True)
                    raise
                after, remaining_pauses = state()
                if (len(observations) != 2 or observations[1] != ("/pause", rows + [pending])
                        or len(after) != 2 or after[0] != rows[0] or after[1][:4] != (*pending[:3], resumed)
                        or after[1][4] < pauses[0][1] or remaining_pauses):
                    raise RuntimeError("expiry did not retain history and clear only the successful engine pause")
                evidence["after_expiry"] = {"outcome": resumed, "http_attempts": 1, "pause_cleared": True,
                                            "elapsed_seconds": round(after[1][4] - rows[0][4], 3)}
            return evidence
        finally:
            server.shutdown()
            thread.join()


def replaced_entry(maintenance, manifest, executable, boundary, name):
    """Switch one inode without changing content or permissions at a stopped-sender boundary."""
    import wag_protection

    root = executable.parent / f"replace-{boundary}-{name.replace('.', '-')}"
    seed(root)
    ledger = root / "ledger.sqlite"
    target = root.with_suffix(".identity") if name == "anchor" else root / name
    fixture = {**manifest, "root": str(root)}
    path = root.with_suffix(".json")
    path.write_text(json.dumps(fixture), encoding="utf-8")
    path.chmod(0o644)
    checkpoints = []

    def check_stopped():
        require_loopback()
        checkpoints.append(digest(ledger))
        if len(checkpoints) != boundary:
            return
        original = target.stat()
        replacement = root / "replacement"
        shutil.copyfile(target, replacement)
        os.chown(replacement, original.st_uid, original.st_gid)
        replacement.chmod(stat.S_IMODE(original.st_mode))
        if replacement.stat().st_ino == original.st_ino or digest(replacement) != digest(target):
            raise RuntimeError("expected a distinct inode with identical bytes")
        replacement.replace(target)

    try:
        maintenance["migrate"](wag_protection, fixture, root, "offline:replaced-entry", check_stopped)
    except maintenance["MaintenanceError"] as error:
        if str(error) != "identity_error" or len(checkpoints) != boundary:
            raise RuntimeError("unexpected migration refusal boundary") from error
    else:
        raise RuntimeError("migration accepted a replaced ledger entry")
    if stat.S_IMODE(root.stat().st_mode) != 0o700 or digest(ledger) != checkpoints[-1]:
        raise RuntimeError("migration published access or changed the ledger after replacement")
    denied = as_uid(NATIVE, executable, "--worker", "denied", path, gid=NATIVE_GID, supplementary=True)
    expected = "identity_error" if boundary == 1 else "storage_error"
    if (denied != {"uid": NATIVE, "gid": NATIVE_GID, "status": expected, "connections": 0}
            or digest(ledger) != checkpoints[-1]):
        raise RuntimeError(f"unexpected writer result after {name} replacement: {denied}")
    return {"boundary": boundary, "entry": name, "migration": "identity_error", "writer": denied}


def run(fork, wheel, profile="native", *, wait_for_expiry=False):
    if os.getuid() != 0 or os.geteuid() != 0:
        raise RuntimeError("real ownership transitions require a root fixture coordinator")
    wag_commit = git_head(HERE.parent)
    checks = runpy.run_path(str(HERE / "spec103-wheel.py"))
    pinned = checks["ci_pin"](profile)
    if (git_head(fork) != pinned["fork_commit"] or git_head(fork, "HEAD^{tree}") != pinned["fork_tree"]
            or digest(fork / "requirements-protection.lock") != pinned["dependency_lock_sha256"]):
        raise RuntimeError("migration fixture requires the pinned fork checkout")
    verified = checks["verify_wheel"](wheel, pinned["wheel_sha256"])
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
        manifest.update(fork_commit=pinned["fork_commit"], allowed_uids=[0, NATIVE, GATEWAY, READER, WRITER], shared_gid=GROUP)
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
        probe = scratch / "searxng-route-probe.py"
        shutil.copyfile(HERE / probe.name, probe)
        probe.chmod(0o644)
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

        loopback = migrated_loopback(executable, manifest_path, ledger)
        if (identity_inode != identity.stat().st_ino or lock_inode != (root / "lock").stat().st_ino
                or identity.read_bytes() != identity_bytes or anchor.read_bytes() != anchor_bytes):
            raise RuntimeError("loopback fixture did not preserve the identity and lock")
        with closing(sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True)) as db:
            if history(db) != before or db.execute("SELECT engine,strikes,until FROM pauses").fetchall() != [pause]:
                raise RuntimeError("loopback dispatch changed migrated history or pause")
            total = db.execute("SELECT count(*) FROM attempts WHERE phase!='legacy'").fetchone()[0]
            if total != len(rows) + 1:
                raise RuntimeError("unexpected additional reservation")
        cross_pause = cross_uid_pause(executable, manifest_path, ledger, wait_for_expiry=wait_for_expiry)
        with closing(sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True)) as db:
            if (history(db) != before or db.execute("SELECT engine,strikes,until FROM pauses "
                                                    "WHERE engine='quark'").fetchall() != [pause]):
                raise RuntimeError("native challenge changed migrated history or an unrelated pause")
            additional = 2 if wait_for_expiry else 1
            if db.execute("SELECT count(*) FROM attempts WHERE phase!='legacy'").fetchone()[0] != total + additional:
                raise RuntimeError("unexpected reservation during pause test")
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
        replacements = [replaced_entry(maintenance, manifest, executable, boundary, entry)
                        for boundary in (1, 2) for entry in ("identity", "anchor", "lock", "ledger.sqlite")]
        report = {
            "scope": "offline-synthetic", "schema_version": schema, "same_byte_replacements": replacements,
            **checks["runtime_identity"](), "dependency_lock_sha256": pinned["dependency_lock_sha256"],
            "wag_commit": wag_commit, "fork_commit": pinned["fork_commit"],
            "wheel_sha256": digest(wheel), "verified_wheel_files": verified,
            "legacy_rows": len(actual_history), "pause_preserved": True,
            "identity_preserved": True, "snapshot_status": read["public_snapshot"],
            "authorized_reservations": total + additional, "cross_uid_pause": cross_pause,
            "denied_status": denied["status"], "wrong_group_status": wrong_group["status"],
            "denied_ledger_unchanged": True, "mismatched_anchor_refused": True,
            "http_attempts": loopback["http_attempts"] + additional, "loopback": loopback,
        }
        checks["verify_migration"](report, verified, waited_for_expiry=wait_for_expiry)
        return report


if __name__ == "__main__":
    require_loopback()
    if len(sys.argv) in (4, 5) and sys.argv[1] == "--worker":
        print(json.dumps(worker(sys.argv[2], Path(sys.argv[3]), int(sys.argv[4]) if len(sys.argv) == 5 else 0)))
    else:
        parser = ArgumentParser(description=__doc__)
        parser.add_argument("--fork-source", type=Path, required=True)
        parser.add_argument("--wheel", type=Path, required=True)
        parser.add_argument("--evidence", type=Path, required=True)
        parser.add_argument("--profile", choices=("native", "claim", "image"), default="native")
        parser.add_argument("--wait-for-expiry", action="store_true",
                            help="also wait for actual expiry on the disposable ledger (about an hour)")
        args = parser.parse_args()
        report = run(args.fork_source.resolve(strict=True), args.wheel.resolve(strict=True), args.profile,
                     wait_for_expiry=args.wait_for_expiry)
        with args.evidence.open("x", encoding="utf-8") as output:
            json.dump(report, output, indent=2, sort_keys=True)
            output.write("\n")
        print(json.dumps(report, sort_keys=True))
