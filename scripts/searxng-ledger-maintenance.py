#!/usr/bin/env python3
"""Prepare and migrate the existing canonical A ledger in a stopped maintenance window."""

import argparse
from contextlib import ExitStack, contextmanager
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from types import SimpleNamespace


UNITS = ("searxng.service", "web-access-gateway.service",
         "web-access-healthcheck.timer", "web-access-healthcheck.service",
         "searxng-healthcheck.timer", "searxng-healthcheck.service")
UNIT_PREFIXES = ("searxng", "web-access", "wag-")
SYSTEMCTL = "/usr/bin/systemctl"
SYSTEMCTL_ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "LC_ALL": "C"}


def discover_units():
    units = set()
    commands = (
        ("list-unit-files", "--no-pager", "--no-legend"),
        ("list-units", "--all", "--plain", "--type=service,timer", "--no-pager", "--no-legend"),
    )
    for command in commands:
        result = subprocess.run(
            [SYSTEMCTL, *command], capture_output=True, text=True, timeout=5, check=False,
            env=SYSTEMCTL_ENV, close_fds=True,
        )
        if result.returncode:
            raise MaintenanceError("senders_not_stopped")
        for line in result.stdout.splitlines():
            fields = line.split()
            if len(fields) < 2:
                raise MaintenanceError("senders_not_stopped")
            unit = fields[0]
            if (unit.endswith((".service", ".timer"))
                    and unit.startswith(UNIT_PREFIXES)):
                units.add(unit)
    if not set(UNITS).issubset(units):
        raise MaintenanceError("senders_not_stopped")
    return tuple(sorted(units))


class MaintenanceError(Exception):
    def __init__(self, reason, *, stage=None, recovery_reference=None):
        super().__init__(reason)
        self.stage = stage
        self.recovery_reference = recovery_reference


def adapter_module():
    path = Path(__file__).resolve().with_name("searxng-protection-state.py")
    spec = importlib.util.spec_from_file_location("wag_maintenance_adapter", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def verify_stopped():
    for unit in discover_units():
        result = subprocess.run(
            [SYSTEMCTL, "show", "--property=LoadState,ActiveState,MainPID,ControlPID,ControlGroup", unit],
            capture_output=True, text=True, timeout=5, check=False,
            env=SYSTEMCTL_ENV, close_fds=True,
        )
        fields = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        missing_pid = "0" if unit.endswith(".timer") or fields.get("LoadState") == "not-found" else ""
        if (result.returncode or fields.get("ActiveState") not in ("inactive", "failed")
                or fields.get("LoadState") not in ("loaded", "not-found", "masked")
                or any(fields.get(key, missing_pid) != "0" for key in ("MainPID", "ControlPID"))):
            raise MaintenanceError("senders_not_stopped")
        group = fields.get("ControlGroup", "")
        if group:
            root = Path("/sys/fs/cgroup")
            path = root / group.removeprefix("/")
            if not group.startswith("/") or not path.resolve().is_relative_to(root):
                raise MaintenanceError("senders_not_stopped")
            if any(file.read_bytes().strip() for file in path.rglob("cgroup.procs")):
                raise MaintenanceError("senders_not_stopped")


def open_managed(stack, parent, name, *, directory=False, writable=False):
    flags = os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
    flags |= os.O_DIRECTORY if directory else 0
    flags |= os.O_RDWR if writable else os.O_RDONLY
    fd = os.open(name, flags, dir_fd=parent)
    stack.callback(os.close, fd)
    info = os.fstat(fd)
    if (info.st_uid != 0 or not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode)
            or (not directory and info.st_nlink != 1)):
        raise MaintenanceError("identity_error")
    return fd


def same_entry(parent, name, fd):
    current = os.stat(name, dir_fd=parent, follow_symlinks=False)
    held = os.fstat(fd)
    if (current.st_dev, current.st_ino) != (held.st_dev, held.st_ino):
        raise MaintenanceError("identity_error")


@contextmanager
def exclusive(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise MaintenanceError("lock_busy") from None
    try:
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)


def set_access(fd, gid, mode):
    if os.fstat(fd).st_gid != gid:
        os.fchown(fd, -1, gid)
    os.fchmod(fd, mode)
    os.fsync(fd)


def migrate(package, manifest, root, authorization, check_stopped):
    # The directory flock serializes maintenance. The original lock file still
    # serializes A with other cooperative clients and keeps its original inode.
    with ExitStack() as stack:
        parent = open_managed(stack, None, root.parent, directory=True)
        parent_info = os.fstat(parent)
        gid = manifest["shared_gid"]
        if (parent_info.st_mode & 0o022 or not (parent_info.st_mode & stat.S_IXOTH
                or parent_info.st_gid == gid and parent_info.st_mode & stat.S_IXGRP)):
            raise MaintenanceError("identity_error")
        directory = open_managed(stack, parent, root.name, directory=True)
        stack.enter_context(exclusive(directory))
        lock = open_managed(stack, directory, "lock", writable=True)
        identity = open_managed(stack, directory, "identity")
        ledger = open_managed(stack, directory, "ledger.sqlite")
        anchor_name = root.name + ".identity"
        anchor = open_managed(stack, parent, anchor_name)
        entries = ((parent, root.name, directory), (directory, "lock", lock),
                   (directory, "identity", identity), (directory, "ledger.sqlite", ledger),
                   (parent, anchor_name, anchor))
        def recheck():
            for dir_fd, name, fd in entries:
                same_entry(dir_fd, name, fd)
            token = os.pread(identity, 33, 0)
            if not re.fullmatch(rb"[0-9a-f]{32}", token) or token != os.pread(anchor, 33, 0):
                raise MaintenanceError("identity_error")

        check_stopped()
        with exclusive(lock):
            recheck()
            # Refuse ambiguous SQLite or in-flight completion state. An
            # operator must first review it with A's recovery procedure.
            pending = {"ledger.sqlite-journal", "ledger.sqlite-wal", "ledger.sqlite-shm", "completion.pending"}
            if pending.intersection(os.listdir(directory)):
                raise MaintenanceError("storage_error")
            os.fchmod(directory, 0o700)
            set_access(directory, gid, 0o700)
            for fd in (lock, identity, ledger, anchor):
                set_access(fd, gid, 0o600)

        result = package.migrate_legacy(root, manifest=manifest, authorization=authorization)
        if isinstance(result, package.Refusal):
            raise MaintenanceError(result.reason)

        check_stopped()
        with exclusive(lock):
            recheck()
            for fd, mode in ((lock, 0o660), (ledger, 0o660), (identity, 0o640), (anchor, 0o640)):
                set_access(fd, gid, mode)
            # Publish access only after the schema and all file modes are ready.
            set_access(directory, gid, 0o2770)


def clock_reanchor(package, manifest, root, authorization, check_stopped):
    """Run A's one-shot clock recovery while every sender remains held."""
    required = ("begin_production_maintenance", "recover", "Refusal")
    if any(not hasattr(package, name) for name in required):
        raise MaintenanceError("maintenance_refused", stage="package_capability")
    try:
        check_stopped()
    except MaintenanceError as error:
        raise MaintenanceError(str(error), stage="sender_precheck") from None
    session = package.begin_production_maintenance(
        root, manifest=manifest, authorization=authorization, decision="clock_reanchor"
    )
    return recover_session(package, session, root, authorization, "clock_reanchor", check_stopped)


def terminated_sender(package, manifest, root, authorization, check_stopped):
    """Finish an interrupted dispatch as unknown after every sender is stopped."""
    required = ("open_store", "begin_production_maintenance", "recover", "Refusal")
    if any(not hasattr(package, name) for name in required):
        raise MaintenanceError("maintenance_refused", stage="package_capability")
    try:
        check_stopped()
    except MaintenanceError as error:
        raise MaintenanceError(str(error), stage="sender_precheck") from None
    # A missing or expired public release result says nothing about sender
    # termination. Require A's explicit admission refusal before opening a
    # maintenance session. A still rechecks its witness under the write lock.
    store = package.open_store(root, manifest=manifest, mode="production", readonly=True)
    if isinstance(store, package.Refusal):
        raise MaintenanceError(store.reason, stage="admission_open")
    check = getattr(store, "check_admission", None)
    if not callable(check):
        raise MaintenanceError("maintenance_refused", stage="admission_check")
    try:
        admission = check()
    except Exception as error:
        reason = getattr(error, "reason", None)
        raise MaintenanceError(reason if isinstance(reason, str) else "maintenance_refused",
                               stage="admission_check") from None
    if admission is None:
        raise MaintenanceError("no_unfinished_attempt", stage="admission_check")
    if not isinstance(admission, package.Refusal):
        raise MaintenanceError("maintenance_refused", stage="admission_check")
    if admission.reason != "unfinished_attempt":
        raise MaintenanceError(admission.reason, stage="admission_check")
    # A previous recovery can reconcile every attempt while leaving the
    # unfinished-attempt poison row behind.  The native terminated-sender
    # contract cannot consume that poison without an unfinished attempt, so
    # detect the stale state before opening a maintenance session.  This is a
    # read-only diagnostic through the validated store witness.  It never
    # edits SQLite and leaves the native recovery path unchanged for the real
    # unfinished-attempt case.
    locked = getattr(store, "_locked", None)
    decision = "terminated_sender"
    if callable(locked):
        try:
            with locked(readonly=True) as db:
                unfinished_count = db.execute(
                    "SELECT count(*) FROM attempts WHERE outcome IS NULL"
                ).fetchone()[0]
        except Exception as error:
            reason = getattr(error, "reason", None)
            raise MaintenanceError(
                reason if isinstance(reason, str) else "storage_error",
                stage="admission_check",
            ) from None
        if type(unfinished_count) is not int:
            raise MaintenanceError("storage_error", stage="admission_check")
        if unfinished_count < 1:
            decision = "stale_poison"
    session = package.begin_production_maintenance(
        root, manifest=manifest, authorization=authorization, decision=decision
    )
    # Bind the poison selection to the package's validated store witness. The
    # recovery API clears it atomically with the terminated attempts. Direct
    # SQLite edits are deliberately avoided. Resolve this lazily after the
    # session capability checks so refusals retain their original stage.
    def poison_witness():
        witness = getattr(session, "unfinished_poison", None)
        if callable(witness):
            return witness()
        locked = getattr(getattr(session, "_store"), "_locked")
        contract = __import__("wag_protection.contract", fromlist=["PoisonSelection"])
        with locked(readonly=True) as db:
            rows = tuple((row["rowid"], row["reason"])
                         for row in db.execute("SELECT rowid,reason FROM poison ORDER BY rowid"))
        return tuple(contract.PoisonSelection(rowid, reason) for rowid, reason in rows
                     if reason == "unfinished_attempt")
    return recover_session(package, session, root, authorization, decision, check_stopped,
                           clear_poison=poison_witness)


def source_revision(package, manifest, root, authorization, prior, target,
                    prior_digest, replacement_digest, check_stopped):
    """Commit one reviewed registry source revision while every sender is held."""
    ledger = getattr(package, "ledger", None)
    begin = getattr(ledger, "begin_source_revision", None)
    commit = getattr(ledger, "commit_source_revision", None)
    if not callable(begin) or not callable(commit) or not hasattr(package, "Refusal"):
        raise MaintenanceError("maintenance_refused", stage="package_capability")
    try:
        check_stopped()
    except MaintenanceError as error:
        raise MaintenanceError(str(error), stage="sender_precheck") from None
    try:
        session = begin(root, manifest=manifest, authorization=authorization, prior=prior,
                        target=target, prior_digest=prior_digest,
                        replacement_digest=replacement_digest)
    except Exception as error:
        reason = getattr(error, "reason", None)
        raise MaintenanceError(reason if isinstance(reason, str) else "maintenance_refused",
                               stage="session_begin") from None
    if isinstance(session, package.Refusal):
        raise MaintenanceError(session.reason, stage="session_begin")
    if not callable(getattr(session, "seal", None)) or not callable(getattr(session, "close", None)):
        close = getattr(session, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass
        raise MaintenanceError("maintenance_refused", stage="session_capability")
    amendment_id = None
    try:
        try:
            proof = session.seal()
        except Exception as error:
            reason = getattr(error, "reason", None)
            raise MaintenanceError(reason if isinstance(reason, str) else "maintenance_refused",
                                   stage="proof_seal") from None
        try:
            check_stopped()
        except (MaintenanceError, subprocess.TimeoutExpired, OSError, ValueError):
            raise MaintenanceError("senders_not_stopped", stage="sender_precommit") from None
        try:
            result = commit(root, authorization=authorization, proof=proof,
                            prior_digest=prior_digest, replacement_digest=replacement_digest)
        except Exception as error:
            reason = getattr(error, "reason", None)
            raise MaintenanceError(reason if isinstance(reason, str) else "maintenance_refused",
                                   stage="revision_commit") from None
        if isinstance(result, package.Refusal):
            raise MaintenanceError(result.reason, stage="revision_commit")
        amendment_id = getattr(result, "amendment_id", None)
        old_digest = getattr(result, "old_registry_digest", None)
        new_digest = getattr(result, "new_registry_digest", None)
        engines = getattr(result, "engines", None)
        if (type(amendment_id) is not int or not 0 < amendment_id < 10**18
                or old_digest != prior.get("registry_digest")
                or new_digest != target.get("registry_digest")
                or not isinstance(engines, tuple) or not engines
                or any(type(engine) is not str for engine in engines)):
            raise MaintenanceError("maintenance_refused", stage="revision_receipt",
                                   recovery_reference=amendment_id)
        try:
            check_stopped()
        except (MaintenanceError, subprocess.TimeoutExpired, OSError, ValueError):
            raise MaintenanceError("senders_not_stopped", stage="sender_postcheck",
                                   recovery_reference=amendment_id) from None
        return result
    finally:
        try:
            session.close()
        except Exception:
            raise MaintenanceError("maintenance_refused", stage="session_close",
                                   recovery_reference=amendment_id) from None


def recover_session(package, session, root, authorization, decision, check_stopped, *, clear_poison=()):
    if isinstance(session, package.Refusal):
        raise MaintenanceError(session.reason, stage="session_begin")
    if not callable(getattr(session, "close", None)):
        raise MaintenanceError("maintenance_refused", stage="session_capability")
    reference = None
    try:
        if (not callable(getattr(session, "seal", None)) or
                (decision == "clock_reanchor" and not callable(getattr(session, "clock_reanchor_poison", None)))):
            raise MaintenanceError("maintenance_refused", stage="proof_seal")
        try:
            if decision == "clock_reanchor":
                proof = session.seal(clear_poison=session.clock_reanchor_poison())
            else:
                if callable(clear_poison):
                    clear_poison = clear_poison()
                proof = session.seal(clear_poison=clear_poison)
        except MaintenanceError:
            raise
        except Exception as error:
            reason = getattr(error, "reason", None)
            raise MaintenanceError(reason if isinstance(reason, str) else "maintenance_refused",
                                   stage="proof_seal") from None
        try:
            result = package.recover(
                root, authorization=authorization, decision=decision, proof=proof
            )
        except MaintenanceError:
            raise
        except Exception as error:
            reason = getattr(error, "reason", None)
            raise MaintenanceError(reason if isinstance(reason, str) else "maintenance_refused",
                                   stage="recovery_call") from None
        if isinstance(result, package.Refusal):
            raise MaintenanceError(result.reason, stage="recovery_call")
        identifier = getattr(result, "recovery_id", None)
        terminated = getattr(result, "terminated_count", None)
        reanchored = getattr(result, "reanchored_count", None)
        if (type(identifier) is not int or not 0 < identifier < 10**18
                or getattr(result, "decision", None) != decision
                or type(terminated) is not int or type(reanchored) is not int
                or not 0 <= reanchored < 2**63 or not 0 <= terminated < 2**63
                or (decision == "clock_reanchor" and terminated != 0)
                or (decision == "terminated_sender" and (terminated == 0 or reanchored != 0))
                or (decision == "stale_poison" and (terminated != 0 or reanchored != 0))):
            raise MaintenanceError("maintenance_refused", stage="recovery_receipt")
        reference = identifier
        try:
            check_stopped()
        except (MaintenanceError, subprocess.TimeoutExpired, OSError, ValueError):
            raise MaintenanceError("senders_not_stopped", stage="sender_postcheck",
                                   recovery_reference=reference) from None
        return result
    finally:
        try:
            session.close()
        except Exception:
            raise MaintenanceError("maintenance_refused", stage="session_close",
                                   recovery_reference=reference) from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--action", choices=("migrate", "clock-reanchor", "terminated-sender", "source-revision"), default="migrate",
                        help="migrate the legacy ledger or perform an audited recovery")
    parser.add_argument("--manifest", required=True, help="approved canonical external A manifest")
    parser.add_argument("--manifest-digest", required=True, help="SHA-256 of the approved manifest file")
    parser.add_argument("--authorization", required=True, help="nonsecret maintenance window reference")
    parser.add_argument("--prior-manifest", help="retained prior production manifest for source-revision")
    parser.add_argument("--prior-manifest-digest", help="SHA-256 of the exact prior manifest bytes")
    parser.add_argument("--senders-stopped", action="store_true", required=True,
                        help="attest that standalone and automatic senders have stopped")
    args = parser.parse_args()
    adapter = adapter_module()
    reference = None
    stage = "package_load" if args.action != "migrate" else None
    try:
        if os.getuid() != 0 or os.geteuid() != 0:
            raise MaintenanceError("maintenance_requires_root")
        if (not re.fullmatch(r"[0-9a-f]{64}", args.manifest_digest)
                or not args.authorization.strip() or len(args.authorization.encode()) > 256
                or not args.authorization.isprintable()):
            raise MaintenanceError("maintenance_input_invalid")
        if args.action == "source-revision" and (
                not args.prior_manifest or not args.prior_manifest_digest
                or not re.fullmatch(r"[0-9a-f]{64}", args.prior_manifest_digest)):
            raise MaintenanceError("maintenance_input_invalid", stage="manifest_pair")
        package, manifest, root, mode = adapter.load_package(SimpleNamespace(
            manifest=args.manifest, root=str(adapter.PRODUCTION_ROOT), synthetic=False),
            manifest_digest=args.manifest_digest)
        from wag_protection.contract import validate_manifest

        manifest = validate_manifest(manifest, root, mode)
        os.umask(0o007)
        if args.action == "clock-reanchor":
            result = clock_reanchor(package, manifest, root, args.authorization, verify_stopped)
            print(json.dumps({"status": "clock_reanchored", "recovery_id": result.recovery_id,
                              "senders": "hold"}))
            return 0
        if args.action == "terminated-sender":
            result = terminated_sender(package, manifest, root, args.authorization, verify_stopped)
            print(json.dumps({"status": result.decision, "recovery_id": result.recovery_id,
                              "terminated_count": result.terminated_count, "senders": "hold"}))
            return 0
        if args.action == "source-revision":
            prior_path = Path(args.prior_manifest).resolve(strict=True)
            prior_bytes = prior_path.read_bytes()
            if (len(prior_bytes) > 131072
                    or hashlib.sha256(prior_bytes).hexdigest() != args.prior_manifest_digest):
                raise MaintenanceError("provenance_error", stage="prior_manifest")
            prior = json.loads(prior_bytes)
            from wag_protection.contract import canonical_json
            if canonical_json(prior).encode("utf-8") != prior_bytes:
                raise MaintenanceError("provenance_error", stage="prior_manifest")
            result = source_revision(package, manifest, root, args.authorization, prior, manifest,
                                     args.prior_manifest_digest, args.manifest_digest, verify_stopped)
            print(json.dumps({"status": "source_revision_committed", "amendment_id": result.amendment_id,
                              "old_registry_digest": result.old_registry_digest,
                              "new_registry_digest": result.new_registry_digest,
                              "engines": result.engines, "senders": "hold"}))
            return 0
        migrate(package, manifest, root, args.authorization, verify_stopped)
    except (MaintenanceError, adapter.AdapterError) as error:
        status = error.reason if isinstance(error, adapter.AdapterError) else str(error)
        stage = error.stage if isinstance(error, MaintenanceError) else None
        if isinstance(error, MaintenanceError):
            reference = error.recovery_reference
    except subprocess.TimeoutExpired:
        status = "senders_not_stopped"
        if args.action != "migrate":
            stage = "sender_precheck"
    except (ImportError, OSError, ValueError, TypeError, KeyError):
        status = "maintenance_refused"
        if args.action != "migrate":
            stage = "package_load"
    else:
        print(json.dumps({"status": "migrated", "schema_version": 2, "senders": "stopped"}))
        return 0
    output = {"status": status, "schema_version": None, "senders": "hold"}
    if args.action != "migrate":
        output["stage"] = stage
        if reference is not None:
            output["recovery_reference"] = reference
    print(json.dumps(output))
    return 2


if __name__ == "__main__":
    sys.exit(main())
