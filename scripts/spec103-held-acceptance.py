"""Join WAG's held coordinator and maintenance CLI to the installed offline ledger."""

import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import sqlite3
import subprocess
import sys
import sysconfig
import tempfile
from contextlib import closing, redirect_stdout
from unittest.mock import Mock, patch


HERE = Path(__file__).resolve().parent


def require(value, message):
    if not value:
        raise RuntimeError(message)


def exercise(folder, fixtures, api, caller):
    from wag_protection import ledger

    release = runpy.run_path(str(HERE / "release.py"))
    root, tx, units = folder / "target", folder / "transaction", folder / "units"
    store_root = folder / "isolated-ledger"
    for directory in (root / "scripts", tx, units):
        directory.mkdir(parents=True)
    (root / ".release-pending").write_text(str(tx))
    with patch.dict(release["hold_senders"].__globals__, run=Mock()):
        release["hold_senders"](units, release["PROTECTED_SENDERS"], True)
    now = {"wall": 21000.0, "mono": 1000.0,
           "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip()}
    engines = fixtures.registry()
    api.initialize_fixture(store_root, registry=engines, clock=lambda: dict(now))
    manifest = fixtures.fixture_manifest(store_root, engines)
    store = api.open_store(store_root, manifest=manifest, mode="synthetic")
    require(not isinstance(store, api.Refusal), "fixture store refused")

    def interrupt():
        ledger.CURRENT_DISPATCH.get().reserve("proxy_connect")
        raise SystemExit(0)

    if caller:
        with patch.object(ledger, "_clock", return_value=now):
            try:
                store.run_engine("bing", caller=caller, deadline_mono=1003.0, build=interrupt, send=None, parse=None)
            except SystemExit as error:
                require(error.code == 0, "unexpected interruption")
            else:
                raise RuntimeError("fixture did not interrupt")

    manifest["mode"] = "production"
    path = folder / "manifest.json"
    path.write_bytes(release["canonical"](manifest))
    pin = release["digest"](path.read_bytes())
    binding = {key: manifest[key] for key in ("artifact_digest", "registry_digest", "config_digest")}
    binding.update(manifest=str(path), manifest_sha256=pin)
    inventory = {}
    for name in ("searxng-protection-state.py", "searxng-ledger-maintenance.py"):
        target = root / "scripts" / name
        shutil.copyfile(HERE / name, target)
        inventory["scripts/" + name] = {"sha256": release["digest"](target.read_bytes())}
    state = dict(status="activated_held", inventory=inventory, release_id="a" * 32,
                 protection=binding, searxng={"active": False})
    maintenance = runpy.run_path(str(root / "scripts/searxng-ledger-maintenance.py"))
    adapter = maintenance["adapter_module"]()
    stopped = Mock()
    calls = []

    def load(args, *, manifest_digest):
        require(Path(args.root) == adapter.PRODUCTION_ROOT and not args.synthetic, "unexpected ledger target")
        require(Path(args.manifest) == path and manifest_digest == pin, "manifest pin mismatch")
        return api, manifest, store_root, "production"

    def invoke(argv, label, **kwargs):
        # Execute both CLI parsers in process so only the disposable paths,
        # operating-system witness and fixed clock need to be substituted.
        require(argv[:4] == [manifest["python_executable"], "-I", "-S", "-B"], "wrong interpreter")
        helper = argv[4]
        require(helper in (root / name for name in inventory), "unexpected helper")
        calls.append(helper.name)
        if helper.name.endswith("maintenance.py"):
            intent = release["load"](tx / "state.json")["sender_recovery"]
            require(intent == dict(release_id=state["release_id"], manifest_sha256=pin,
                                   authorization_sha256=release["digest"](reference.encode()),
                                   outcome="unconfirmed"), "missing durable intent")
        output = io.StringIO()
        entry = maintenance["main"] if helper.name.endswith("maintenance.py") else adapter.main
        with patch.object(sys, "argv", list(map(str, argv[4:]))), redirect_stdout(output):
            code = entry()
        require(code in kwargs.get("allowed", (0,)), label)
        return output.getvalue(), code

    def snapshot(unit):
        return dict(unit=unit, load="masked", active="inactive", sub="dead", pid=0, cgroup="", masked=True)

    reference = "offline:held-" + (caller or "empty")
    recover = release["recover_held"]
    with (
        patch.object(ledger, "PRODUCTION_ROOT", store_root),
        patch("wag_protection.contract.PRODUCTION_ROOT", store_root),
        patch("wag_protection.contract.validate_manifest", return_value=manifest),
        patch.object(ledger, "validate_manifest", return_value=manifest),
        patch.object(ledger, "_read_systemd_unit_inventory", return_value=ledger.PRODUCTION_SENDER_UNITS),
        patch.object(ledger, "_read_systemd_unit_snapshot", side_effect=snapshot),
        patch.object(ledger, "_systemd_processes", return_value=()),
        patch.object(ledger, "_systemd_process", return_value=None),
        patch.object(ledger, "_clock", return_value=now),
        patch.object(os, "geteuid", return_value=0),
        patch.object(os, "getuid", return_value=0),
        patch.object(adapter, "load_package", load),
        patch.dict(maintenance["main"].__globals__, adapter_module=lambda: adapter, verify_stopped=stopped),
        patch.dict(recover.__globals__, run=invoke, validate_candidate=Mock(),
                   overlay_command=Mock(return_value=state["searxng"])),
    ):
        try:
            recover(tx, state, root, units, reference)
        except release["ReleaseError"] as error:
            if caller or "no_unfinished_attempt" not in str(error):
                raise
        saved = release["load"](tx / "state.json")
        record = saved["sender_recovery"]
        require(saved["status"] == "activated_held", "unexpected activation")
        release["require_sender_holds"](units)
        try:
            recover(tx, saved, root, units, reference)
        except release["ReleaseError"]:
            pass
        else:
            raise RuntimeError("duplicate maintenance allowed")
        require(calls == ["searxng-ledger-maintenance.py"], "maintenance repeated")
        if caller:
            release["verify_recovery_ready"](binding, installed_cli=root / "scripts/searxng-protection-state.py")
            require(calls[1:] == ["searxng-protection-state.py"], "missing admission check")
            require(stopped.call_count == 2, "incomplete sender checks")
            require(record["outcome"] == "confirmed" and record["terminated_count"] == 2, "missing receipt")
        else:
            require(record["outcome"] == "refused", "empty ledger accepted")
            require(record["reason"] == "no_unfinished_attempt" and "recovery_id" not in record, "false receipt")

    with closing(sqlite3.connect((store_root / "ledger.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT recovery_id,authorization,decision FROM recoveries").fetchall()
        attempts = db.execute("SELECT attempt_id,outcome FROM attempts ORDER BY attempt_id").fetchall()
        audit = db.execute("SELECT recovery_id,attempt_id FROM recovery_attempts ORDER BY attempt_id").fetchall()
        pauses = db.execute("SELECT engine,strikes,until FROM pauses").fetchall()
        if caller:
            identifier = record["recovery_id"]
            require(rows == [(identifier, reference, "terminated_sender")], "recovery binding mismatch")
            require([outcome for _, outcome in attempts] == ["unknown_terminated"] * 2, "attempt history changed")
            require(audit == [(identifier, key) for key, _ in attempts], "incomplete recovery audit")
            require(pauses == [("bing", 1, 2800.0)], "missing protective pause")
        else:
            require(not (rows or attempts or audit or pauses), "unexpected empty-ledger mutation")
    return dict(caller=caller, outcome=record["outcome"], reason=record.get("reason"),
                attempts=len(attempts), audit_rows=len(audit),
                recoveries=len(rows), pauses=len(pauses), holds_retained=True,
                maintenance_calls=calls.count("searxng-ledger-maintenance.py"))


def main(fork, evidence, wheel, profile="native"):
    require(sys.flags.isolated and sys.dont_write_bytecode and {name for _, name in socket.if_nameindex()} == {"lo"},
            "requires isolated Python and a loopback-only namespace")
    verifier = runpy.run_path(str(HERE / "spec103-wheel.py"))
    pin = verifier["ci_pin"](profile)
    wheel_files = verifier["verify_wheel"](wheel, pin["wheel_sha256"])
    fork_commit = subprocess.check_output(["git", "-C", fork, "rev-parse", "HEAD"], text=True).strip()
    fork_tree = subprocess.check_output(["git", "-C", fork, "rev-parse", "HEAD^{tree}"], text=True).strip()
    lock = hashlib.sha256((fork / "requirements-protection.lock").read_bytes()).hexdigest()
    require(fork_commit == pin["fork_commit"] and fork_tree == pin["fork_tree"]
            and lock == pin["dependency_lock_sha256"], "unexpected fixture revision or lock")
    subprocess.run(["git", "-C", fork, "diff", "--quiet", "HEAD", "--"], check=True)
    import wag_protection as api
    from wag_protection import ledger

    installed = Path(sysconfig.get_path("purelib")).resolve()
    require(Path(ledger.__file__).resolve() == installed / "wag_protection/ledger.py", "requires installed protection wheel")
    ledger_sha256 = hashlib.sha256(Path(ledger.__file__).read_bytes()).hexdigest()
    sys.path.append(str(fork.resolve() / "tests/unit"))
    import test_wag_protection as fixtures

    fixtures.WORKSPACE = installed
    cases = []
    for caller in ("native_search", "probe", None):
        with tempfile.TemporaryDirectory() as folder:
            cases.append(exercise(Path(folder).resolve(), fixtures, api, caller))
    report = {"schema": "wag.spec103.held-recovery.v1", "synthetic": True, "cases": cases,
              **verifier["runtime_identity"](), "fork_tree": fork_tree, "dependency_lock_sha256": lock,
              "verified_wheel_files": wheel_files, "ledger_sha256": ledger_sha256,
              "fork_commit": fork_commit, "wheel_sha256": pin["wheel_sha256"],
              "wag_commit": subprocess.check_output(["git", "-C", HERE, "rev-parse", "HEAD"], text=True).strip()}
    evidence.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]), *sys.argv[4:])
