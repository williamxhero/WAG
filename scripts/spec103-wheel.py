"""Compare the disposable CI installation with the pinned SearXNG wheel before import."""

from contextlib import contextmanager
import hashlib
import importlib.util
import json
from pathlib import Path
import runpy
import sys
import sysconfig
import zipfile


def runtime_identity():
    abi = sysconfig.get_config_var("SOABI")
    if not isinstance(abi, str) or not abi.strip():
        raise RuntimeError("native Python SOABI is unavailable")
    with Path(sys.executable).resolve(strict=True).open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"python": sys.version.split()[0], "python_soabi": abi, "python_sha256": digest,
            "module_root": str(Path(sysconfig.get_path("purelib")).resolve(strict=True))}


def require_fields(receipt, **expected):
    for key, value in expected.items():
        if not isinstance(receipt, dict) or key not in receipt or type(receipt[key]) is not type(value) or receipt[key] != value:
            raise RuntimeError(f"unexpected native fixture evidence: {key}")


def settles_body_timeout(pin):
    # This fork cancels each slow read before releasing the ledger lock.
    return pin.get("fork_commit") in {
        "734154c6dec1e7604f2ef658cc17b2e589cf9afa",
        "d794f9101ee3b22ab6b6c5e40ee7f8db44f5c373",
        "e388f3bdc51b03eb7ee66534c2b793670fdd7775",
        "4160179fe9cbf547562cab590b5ef11ec871df6d",
        "1659bb44e65105709f2cabf713304517562893be",
        "8f1a5f4917a3b4fa8e6e69384ea7ebd6f28f0843",
        "9feb692c0f85a0ed972312a23a5faeb0aadbe22a",
        "25df731d409c6cb5dc5c78099e4f1a7313c9d277",
        "6200e5989a079f333a9b40c7546185217a61ca93",
        "4736a655f5ea175787308fe01c0b634596130757",
        "5679ff86636d3989bc0d9cbe4953132291065015",
        "c866896e90192faccfe345d1c726f3d4b293e059",
        "18258d2dec9079a491d5c04ba4fd6d370c22be78",
        "f3e631472cff1e0bb1e1498ae811150b18f8bdf5",
        "b809616cf9b419b126e6d90ef55687fe1fcac1b8",
        "5cf647c320d79e133d936e55a381f8b45e7a79bf",
        "196b79ce1e717ede8bc953588a9c94a706f865b3",
        "67ddb2a9e6220ffde2aaf424abfc0a0c1bbe8108",
        "9d36f95a3142057da4abbd8654f9936e3492ea65",
        "42ecc7b4686bccc4d6d6d00fc27635e9d6a3c2e6",
        "3126eb112f5a3d25f9e61b59ec9e1ae23161db1c",
    }


def verify_deadlines(mcp, pin):
    # Mirror the installed fixture's scheduling tolerance and per-stage send counts.
    for stage, searches in (("claim_deadline_fixture", 0), ("deadline_fixture", 1),
                            ("report_deadline_fixture", 1)):
        row = mcp.get(stage)
        require_fields(row, status="unknown", reason="deadline_exceeded", backend_searches=searches,
                       same_id_repeat_transactions=0)
        elapsed = row.get("elapsed_ms")
        if type(elapsed) is not int or not 9000 <= elapsed <= 11500:
            raise RuntimeError(f"invalid elapsed time for {stage}")
    require_fields(mcp["claim_deadline_fixture"], unauthenticated_http=401, ledger_state="claimed", ingress_used=0)
    require_fields(mcp["report_deadline_fixture"], ledger_state="unknown", ingress_used=1,
                   replay_reason="release_evidence_unavailable", retained_ledger_attempts=4)
    body = mcp.get("body_deadline_fixture")
    elapsed = body.get("elapsed_ms") if isinstance(body, dict) else None
    if type(elapsed) is not int or not 0 < elapsed <= 10500:
        raise RuntimeError("invalid upstream body elapsed time")
    if settles_body_timeout(pin):
        require_fields(body, status="recorded", search_status="refused", egress_status="not_checked",
                       ledger_state="complete", ingress_used=1, ledger_outcome="timeout",
                       upstream_headers=2, charged_attempts=2, same_id_refusals=2, same_id_repeat_transactions=0,
                       active_repeat_reason="release_consumed", stopped_repeat_reason="release_consumed",
                       retained_ledger_attempts=6)
        return
    require_fields(body, status="unknown", ledger_state="unknown", ingress_used=1, ledger_outcome=None,
                   upstream_headers=1, charged_attempts=1, same_id_refusals=2, same_id_repeat_transactions=0,
                   stopped_repeat_reason="unfinished_attempt", retained_ledger_attempts=5)
    for key in ("reason", "active_repeat_reason"):
        if body.get(key) not in ("lock_busy", "unfinished_attempt"):
            raise RuntimeError(f"invalid pending upstream body refusal: {key}")


def verify_outcomes(native, migration, pin, wheel_files):
    if type(wheel_files) is not int or wheel_files <= 0:
        raise RuntimeError("empty native wheel")
    require_fields(native, schema="wag.spec103.native-ci.v1", scope="offline-only", fork_tree=pin["fork_tree"],
                   verified_wheel_files=wheel_files, parser_tests=1, parser_skips=0, positive_arms=2,
                   connection_attempts=2, http_headers=3, ledger_rows=3, release_egress="passed",
                   release_egress_connects=1, release_egress_heads=1)
    require_fields(native.get("proxy_observer"), tests=2, skips=0)
    require_fields(native.get("probe_accounting"), quark_floor_seconds=1800, reopened="cooldown",
                   connections=6, charged=6, cross_category="engine_rate")
    for arm in (("proxy", "direct") if pin.get("wheel_code_repository") == "williamxhero/searxng-ex" else ("proxy",)):
        timeout = native["probe_accounting"].get(arm)
        require_fields(timeout, charged=1, connections=1, headers=int(arm == "proxy"))
        if timeout.get("status") not in ("timeout", "unfinished_attempt"):
            raise RuntimeError("invalid protected timeout receipt")
    require_fields(native.get("worker_crash"), during_parse="lock_busy", after_exit="unfinished_attempt",
                   unfinished_rows=1)
    require_fields(native.get("shared_limit"), probe_pairs=2, ledger_rows=6,
                   native_refusal="engine_rate", native_callbacks=0)
    require_fields(native.get("release_mcp"), status="passed", backend_searches=1, sealed_results=2,
                   ledger_rows=2, concurrent_transactions=0, duplicate_mcp_transactions=0, duplicate_mcp_workers=2,
                   same_id_repeat_transactions=0, replay_transactions=0)
    refusals = native["release_mcp"].get("duplicate_mcp_refusals")
    if (not isinstance(refusals, list) or len(refusals) != 3 or "release_consumed" not in refusals
            or any(reason not in ("release_consumed", "lock_busy") for reason in refusals)):
        raise RuntimeError("missing cross-worker duplicate ingress refusals")
    require_fields(native["release_mcp"].get("unused_ingress_fixture"),
                   unknown_id="release_consumed", expired_id="release_consumed",
                   backend_searches=0, connection_attempts=0, ingress_used=0)
    verify_deadlines(native["release_mcp"], pin)
    race = native["release_mcp"].get("fresh_claim_fixture")
    require_fields(race, processes=2, completed_claims=1, winner_transactions=1,
                   loser_transactions=0, same_id_refusals=2)
    if race.get("loser_reason") not in ("lock_busy", "release_consumed"):
        raise RuntimeError("unexpected concurrent claim refusal")
    for key, reason in (("storage_claim_fixture", "storage_error"), ("contended_claim_fixture", "lock_busy")):
        require_fields(native["release_mcp"].get(key), status="unknown", reason=reason, backend_searches=0,
                       repeat_reason="release_consumed", same_id_repeat_transactions=0,
                       ledger_state="claimed", ingress_used=0, retained_ledger_attempts=4)
    require_fields(native["release_mcp"].get("preflight_refusal_fixture"), status="unknown",
                   backend_searches=0, ingress_used=0, ledger_state="unknown", same_id_repeat_transactions=0)
    lifecycle = native.get("release_lifecycle")
    require_fields(lifecycle, backend_searches=1, connection_attempts=2, ledger_rows=2,
                   egress_connects=1, egress_heads=1, replay_transactions=0, repeat_reason="release_consumed",
                   expired_replay="release_evidence_unavailable")
    if sorted(lifecycle.get("quality_checks", [])) != [
            "expected-domain", "has-results", "recorded-release-supply", "search-provenance"]:
        raise RuntimeError("incomplete release replay quality checks")
    require_fields(lifecycle, overlapping_workers=2)
    elapsed = lifecycle.get("expiry_elapsed_ms")
    if type(elapsed) is not int or elapsed < 60000:
        raise RuntimeError("release evidence expiry was not observed")
    require_fields(lifecycle.get("rollback"), rollback_readiness="compatible", public_readiness="degraded",
                   drift_refused=True, config_reads=2, repeat_config_reads=0, protected_files_unchanged=True,
                   prior_runtime_restored=True, service_manager="fixture", repeat_reason="release_consumed")
    for phase in ("fresh", "restarted", "second_worker", "expired", "after_restore"):
        expired = phase in ("expired", "after_restore")
        status = "not_checked" if expired else "passed"
        require_fields(lifecycle.get(phase), backend_searches=0, upstream_connections=0, upstream_headers=0,
                       config_reads=1, crawler_ready_reads=1,
                       config_handlers=1, engine_initializations=0, network_helpers=0,
                       proxy_connections=0, core_only_exit=0, full_exit=int(expired),
                       http_status=503 if expired else 200, search_status=status, egress_status=status)
    verify_migration(migration, wheel_files)


def verify_migration(migration, wheel_files, *, waited_for_expiry=False):
    additional = int(waited_for_expiry)
    require_fields(migration, scope="offline-synthetic", schema_version=2, verified_wheel_files=wheel_files,
                   legacy_rows=3, pause_preserved=True, identity_preserved=True, denied_ledger_unchanged=True,
                   mismatched_anchor_refused=True, authorized_reservations=3 + additional, http_attempts=2 + additional,
                   denied_status="provenance_error", wrong_group_status="storage_error")
    pause = migration.get("cross_uid_pause")
    require_fields(pause, engine="yandex", first="captcha", control_results=1, pause_seconds=3600,
                   native_uid=999, probe_uid=1000, reopened_probe="cooldown", reopened_native="cooldown",
                   charges=1, http_attempts=1, refused_connections=0, refused_ledger_unchanged=True)
    if waited_for_expiry:
        resumed = pause.get("after_expiry")
        require_fields(resumed, outcome="ok", http_attempts=1, pause_cleared=True)
        elapsed = resumed.get("elapsed_seconds")
        if type(elapsed) not in (float, int) or not 3600 <= elapsed < float("inf"):
            raise RuntimeError("native pause expiry lacks the full suspension interval")
    elif "after_expiry" in pause:
        raise RuntimeError("unexpected expiry observation in the short migration receipt")
    loopback = migration.get("loopback")
    require_fields(loopback, connections=1, http_attempts=1, outcome="ok", pre_response_charge=True,
                   reader_confirmed_dispatch=True)
    for case, reason in (("permissive_mode", "identity_error"), ("readonly_mount", "storage_error"),
                         ("replaced_identity", "identity_error"), ("symlink", "schema_error"),
                         ("wrong_group", "storage_error"), ("wrong_member", "provenance_error")):
        require_fields(loopback.get("refusals", {}).get(case), connections=0, status=reason)
    remaining = {(boundary, entry) for boundary in (1, 2) for entry in ("identity", "anchor", "lock", "ledger.sqlite")}
    for row in migration.get("same_byte_replacements", []):
        pair = (row.get("boundary"), row.get("entry"))
        if type(pair[0]) is not int or pair not in remaining:
            raise RuntimeError("unexpected or duplicate migration replacement")
        remaining.remove(pair)
        require_fields(row, migration="identity_error")
        require_fields(row.get("writer"), connections=0, status="identity_error" if pair[0] == 1 else "storage_error")
    if remaining:
        raise RuntimeError("missing migration replacement")


def verify_baseline(native):
    score = runpy.run_path(str(Path(__file__).with_name("spec82-p0-baseline-score.py")))["score"]
    baseline = score(native["route_probe_report"].encode("utf-8"))
    require_fields(baseline, query_id="q002", mode="synthetic", partial=False)
    require_fields(baseline["pairs"], both_nonempty=1)
    if json.dumps(baseline, sort_keys=True, allow_nan=False) != json.dumps(
            native.get("route_probe_baseline"), sort_keys=True, allow_nan=False):
        raise RuntimeError("native route baseline differs from saved observations")


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise RuntimeError("duplicate native receipt field")
    return result


def ci_pin(profile):
    if profile not in ("native", "claim", "image"):
        raise ValueError("unknown native CI profile")
    path = Path(__file__).resolve().parents[1] / "config/searxng" / f"{profile}-ci-artifact.json"
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_fields)


@contextmanager
def pinned_archive(wheel, expected_sha256):
    """Keep reading the descriptor that supplied the pinned digest."""
    with wheel.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected_sha256:
            raise RuntimeError("native wheel differs from the pinned review artifact")
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            names = archive.namelist()
            if len(names) != len(set(names)):
                raise RuntimeError("duplicate wheel member")
            yield archive, {name for name in names if not name.endswith(".dist-info/RECORD")}


def verify_receipts(stage, wag_commit, migration_base, profile="native"):
    pin = ci_pin(profile)
    expected = {**runtime_identity(), "wag_commit": wag_commit,
                "fork_commit": pin["fork_commit"], "wheel_sha256": pin["wheel_sha256"],
                "dependency_lock_sha256": pin["dependency_lock_sha256"]}
    migration_base = Path(migration_base).resolve(strict=True)
    receipts = []
    for name in ("native-evidence.json", "native-ledger-migration.json"):
        receipt = json.loads((stage / name).read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
        receipts.append(receipt)
        fields = expected if name == "native-evidence.json" else {
            key: value for key, value in expected.items() if key != "module_root"}
        for field, value in fields.items():
            if receipt.get(field) != value:
                raise RuntimeError(f"{name} differs from CI runtime or artifact: {field}")
        module_root = Path(receipt.get("module_root", ""))
        if not module_root.is_absolute():
            raise RuntimeError(f"{name} has no absolute installed package path: module_root")
        if module_root.resolve(strict=False) != module_root:
            raise RuntimeError(f"{name} package path is not canonical: module_root")
        if name == "native-evidence.json":
            if module_root != Path(expected["module_root"]):
                raise RuntimeError(f"{name} install path differs from the active native venv: module_root")
        else:
            version = ".".join(receipt["python"].split(".")[:2])
            under_cross_uid_venv = any(
                parent.name == "runtime" and parent.parent.name.startswith("wag-native-cross-uid.") and
                parent.parent.parent == migration_base
                for parent in module_root.parents)
            if (module_root.name != "site-packages" or len(module_root.parts) < 4 or
                    module_root.parts[-3:-1] != ("lib", f"python{version}") or not under_cross_uid_venv):
                raise RuntimeError(
                    f"{name} install path is outside the pinned cross-UID Python {version} venv: module_root={module_root}")
    if profile in ("claim", "image"):
        claim = json.loads((stage / "claim-evidence.json").read_bytes(), object_pairs_hook=unique_fields)
        require_fields(claim, **expected, fork_tree=pin["fork_tree"], scope="offline-synthetic",
                       verified_wheel_files=receipts[0]["verified_wheel_files"],
                       ledger_unchanged_on_inspection=True, absent_refused=True, claimed=True,
                       interrupted_before_ingress=True, interrupted_after_ingress=True,
                       fresh_complete=True, historical_claim_isolated=True)
    wheel_paths = tuple((stage / "wheels").glob("*.whl"))
    if len(wheel_paths) != 1:
        raise RuntimeError("held receipt requires exactly one pinned wheel")
    with pinned_archive(wheel_paths[0], pin["wheel_sha256"]) as (archive, members):
        if "wag_protection/ledger.py" not in members:
            raise RuntimeError("pinned wheel has no protection ledger")
        ledger_sha256 = hashlib.sha256(archive.read("wag_protection/ledger.py")).hexdigest()
    for receipt in receipts:
        require_fields(receipt, verified_wheel_files=len(members))
    held = json.loads((stage / "held-recovery.json").read_bytes(), object_pairs_hook=unique_fields)
    require_fields(held, **expected, fork_tree=pin["fork_tree"], verified_wheel_files=len(members),
                   ledger_sha256=ledger_sha256, schema="wag.spec103.held-recovery.v1", synthetic=True)
    cases = held.get("cases")
    if not isinstance(cases, list) or len(cases) != 3:
        raise RuntimeError("held receipt must contain exactly three caller cases")
    by_caller = {}
    for case in cases:
        if not isinstance(case, dict) or "caller" not in case or case["caller"] not in ("native_search", "probe", None):
            raise RuntimeError("held receipt has an invalid caller")
        caller = case["caller"]
        if caller in by_caller:
            raise RuntimeError("duplicate held receipt caller")
        by_caller[caller] = case
    for caller in ("native_search", "probe"):
        require_fields(by_caller.get(caller), caller=caller, outcome="confirmed", reason=None, attempts=2, audit_rows=2,
                       recoveries=1, pauses=1, holds_retained=True, maintenance_calls=1)
    require_fields(by_caller.get(None), caller=None, outcome="refused", reason="no_unfinished_attempt", attempts=0, audit_rows=0,
                   recoveries=0, pauses=0, holds_retained=True, maintenance_calls=1)
    return receipts


def verify_wheel(wheel, expected_sha256):
    root = Path(sysconfig.get_path("purelib")).resolve(strict=True)
    with pinned_archive(wheel, expected_sha256) as (archive, members):
        # pip regenerates RECORD with installation-specific launcher paths.
        # Check every other byte against the original archive, independent of RECORD.
        for name in members:
            installed = root / name
            if installed.resolve() != installed or not installed.is_file() or installed.read_bytes() != archive.read(name):
                raise RuntimeError("installed SearXNG file differs from the pinned wheel")
    for package in ("searx", "wag_protection"):
        spec = importlib.util.find_spec(package)
        if spec is None or spec.origin != str(root / package / "__init__.py"):
            raise RuntimeError("native package resolves outside the wheel installation")
        # CI installs with --no-compile. Even -B interpreters can read bytecode.
        for path in (root / package).rglob("*"):
            if path.is_symlink() or (not path.is_dir() and path.relative_to(root).as_posix() not in members):
                raise RuntimeError("unexpected file in the installed native package")
    return len(members)


if __name__ == "__main__":
    stage = Path(sys.argv[1])
    profile = sys.argv[4] if len(sys.argv) == 5 else "native"
    native, migration = verify_receipts(stage, sys.argv[2], Path(sys.argv[3]), profile)
    pin = ci_pin(profile)
    wheel, = (stage / "wheels").glob("*.whl")
    verify_outcomes(native, migration, pin, verify_wheel(wheel, pin["wheel_sha256"]))
    verify_baseline(native)
