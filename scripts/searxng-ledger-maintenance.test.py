"""Exercise the maintenance coordinator without touching the canonical host ledger."""
import fcntl
import hashlib
import json
import subprocess
import os
from pathlib import Path
import runpy
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


maintenance = runpy.run_path(str(Path(__file__).with_name("searxng-ledger-maintenance.py")))
Failure = maintenance["MaintenanceError"]


class SenderTests(unittest.TestCase):
    def test_stopped_set_includes_both_healthcheck_schedulers(self):
        self.assertEqual(
            maintenance["UNITS"][-4:],
            ("web-access-healthcheck.timer", "web-access-healthcheck.service",
             "searxng-healthcheck.timer", "searxng-healthcheck.service"),
        )

    def test_stopped_system_units(self):
        def response(args, **kwargs):
            fields = "LoadState=loaded\nActiveState=inactive\n"
            if args[-1].endswith(".service"):
                fields += "MainPID=0\nControlPID=0\n"
            return SimpleNamespace(returncode=0, stdout=fields)

        original_discover = maintenance["verify_stopped"].__globals__["discover_units"]
        maintenance["verify_stopped"].__globals__["discover_units"] = lambda: maintenance["UNITS"]
        try:
            with patch("subprocess.run", side_effect=response) as command:
                maintenance["verify_stopped"]()
        finally:
            maintenance["verify_stopped"].__globals__["discover_units"] = original_discover
        self.assertEqual([call.args[0][-1] for call in command.call_args_list], list(maintenance["UNITS"]))

    def test_stopped_check_includes_installed_relevant_extra_units(self):
        extra = "web-access-crawl4ai.service"

        def response(args, **kwargs):
            fields = "LoadState=loaded\nActiveState=inactive\n"
            if args[-1].endswith(".service"):
                fields += "MainPID=0\nControlPID=0\n"
            return SimpleNamespace(returncode=0, stdout=fields)

        units = (*maintenance["UNITS"], extra)
        original_discover = maintenance["verify_stopped"].__globals__["discover_units"]
        maintenance["verify_stopped"].__globals__["discover_units"] = lambda: units
        try:
            with patch("subprocess.run", side_effect=response) as command:
                maintenance["verify_stopped"]()
        finally:
            maintenance["verify_stopped"].__globals__["discover_units"] = original_discover
        self.assertIn(extra, [call.args[0][-1] for call in command.call_args_list])

    def test_discover_units_binds_relevant_inventory_and_requires_core_units(self):
        inventory = "\n".join(f"{unit} enabled" for unit in (
            *maintenance["UNITS"], "web-access-crawl4ai.service"
        ))
        with patch("subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=inventory)):
            self.assertIn("web-access-crawl4ai.service", maintenance["discover_units"]())
        missing = "\n".join(f"{unit} enabled" for unit in maintenance["UNITS"][1:])
        with patch("subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=missing)), \
                self.assertRaisesRegex(Failure, "senders_not_stopped"):
            maintenance["discover_units"]()

    def test_discover_units_unions_transient_inventory(self):
        core = "\n".join(f"{unit} enabled" for unit in maintenance["UNITS"])
        transient = core + "\nweb-access-transient.service active running\n"
        responses = [
            SimpleNamespace(returncode=0, stdout=core),
            SimpleNamespace(returncode=0, stdout=transient),
        ]
        with patch("subprocess.run", side_effect=responses) as run:
            self.assertIn(
                "web-access-transient.service", maintenance["discover_units"]()
            )
            self.assertIn("--plain", run.call_args.args[0])

    def test_inactive_unit_with_surviving_pid_is_refused(self):
        response = SimpleNamespace(returncode=0, stdout="LoadState=loaded\nActiveState=inactive\nMainPID=42\nControlPID=0\n")
        with patch("subprocess.run", return_value=response), self.assertRaisesRegex(Failure, "senders_not_stopped"):
            maintenance["verify_stopped"]()


class RecoveryFixtures:
    class Refusal:
        def __init__(self, reason):
            self.reason = reason

    class NativeFailure(Exception):
        def __init__(self, reason):
            self.reason = reason

    class Session:
        def __init__(self, selections=(), failure=None):
            self.selections = selections
            self.failure = failure
            self.proof = object()
            self.closed = False

        def clock_reanchor_poison(self):
            if self.failure:
                raise self.failure
            return self.selections

        def unfinished_poison(self):
            if self.failure:
                raise self.failure
            return self.selections

        def seal(self, *, clear_poison=()):
            if clear_poison != self.selections:
                raise AssertionError("proof selection changed")
            return self.proof

        def close(self):
            self.closed = True

    def package(self, session, result):
        calls = []

        def begin(root, *, manifest, authorization, decision):
            calls.append(("begin", root, manifest, authorization, decision))
            return session

        def recover(root, *, authorization, decision, proof):
            calls.append(("recover", root, authorization, decision, proof))
            return result

        return SimpleNamespace(begin_production_maintenance=begin, recover=recover,
                               Refusal=self.Refusal), calls


class ClockReanchorTests(RecoveryFixtures, unittest.TestCase):
    def receipt(self, **changes):
        fields = dict(recovery_id=12, terminated_count=0, decision="clock_reanchor", reanchored_count=0)
        return SimpleNamespace(**(fields | changes))

    def test_clock_receipt_must_match_action_and_have_valid_counts(self):
        for result in (None, self.receipt(decision="terminated_sender"), self.receipt(terminated_count=1),
                       self.receipt(reanchored_count=-1), self.receipt(reanchored_count=True),
                       self.receipt(recovery_id=False), self.receipt(recovery_id=10**18)):
            session = self.Session()
            package, _ = self.package(session, result)
            with self.assertRaises(Failure) as raised:
                maintenance["clock_reanchor"](package, {}, Path("/fixture"), "window-12", Mock())
            self.assertEqual(raised.exception.stage, "recovery_receipt")
            self.assertIsNone(raised.exception.recovery_reference)
            self.assertTrue(session.closed)

    def test_legacy_package_without_clock_api_fails_closed_before_recovery(self):
        package = SimpleNamespace()
        stopped = Mock()

        with self.assertRaisesRegex(Failure, "maintenance_refused"):
            maintenance["clock_reanchor"](
                package, {}, Path("/fixture"), "window-legacy", stopped
            )

        stopped.assert_not_called()

    def test_clock_reanchor_checks_hold_and_consumes_one_proof(self):
        session = self.Session(selections=((7, "clock_error"),))
        result = self.receipt(reanchored_count=3)
        package, calls = self.package(session, result)
        stopped = Mock()

        actual = maintenance["clock_reanchor"](
            package, {"artifact_digest": "a" * 64}, Path("/fixture"), "window-12", stopped
        )

        self.assertIs(actual, result)
        self.assertEqual(stopped.call_count, 2)
        self.assertTrue(session.closed)
        self.assertEqual(calls, [
            ("begin", Path("/fixture"), {"artifact_digest": "a" * 64}, "window-12", "clock_reanchor"),
            ("recover", Path("/fixture"), "window-12", "clock_reanchor", session.proof),
        ])

    def test_clock_reanchor_refusal_keeps_hold_and_closes_proof_session(self):
        session = self.Session(failure=Failure("evidence_unknown"))
        package, calls = self.package(session, None)
        stopped = Mock()

        with self.assertRaisesRegex(Failure, "evidence_unknown"):
            maintenance["clock_reanchor"](
                package, {}, Path("/fixture"), "window-refused", stopped
            )

        self.assertEqual(stopped.call_count, 1)
        self.assertTrue(session.closed)
        self.assertEqual([call[0] for call in calls], ["begin"])

    def test_native_protection_error_is_normalized_to_structured_maintenance_failure(self):
        session = self.Session(failure=self.NativeFailure("evidence_unknown"))
        package, calls = self.package(session, None)

        with self.assertRaisesRegex(Failure, "evidence_unknown"):
            maintenance["clock_reanchor"](
                package, {}, Path("/fixture"), "window-native-error", Mock()
            )

        self.assertTrue(session.closed)
        self.assertEqual([call[0] for call in calls], ["begin"])

    def test_clock_reanchor_native_refusal_is_not_reported_as_success(self):
        session = self.Session(selections=((8, "clock_error"),))
        package, calls = self.package(session, self.Refusal("storage_error"))

        with self.assertRaisesRegex(Failure, "storage_error"):
            maintenance["clock_reanchor"](
                package, {}, Path("/fixture"), "window-storage", Mock()
            )

        self.assertTrue(session.closed)
        self.assertEqual([call[0] for call in calls], ["begin", "recover"])

    def test_package_without_session_selection_api_fails_closed_and_closes_session(self):
        session = SimpleNamespace(close=Mock())
        package, calls = self.package(session, None)

        with self.assertRaisesRegex(Failure, "maintenance_refused"):
            maintenance["clock_reanchor"](
                package, {}, Path("/fixture"), "window-legacy-session", Mock()
            )

        session.close.assert_called_once_with()
        self.assertEqual([call[0] for call in calls], ["begin"])


class TerminatedSenderTests(RecoveryFixtures, unittest.TestCase):
    def receipt(self, **changes):
        fields = dict(recovery_id=19, terminated_count=1, decision="terminated_sender", reanchored_count=0)
        return SimpleNamespace(**(fields | changes))

    def package(self, session, result):
        package, calls = super().package(session, result)
        package.open_store = Mock(return_value=SimpleNamespace(
            check_admission=Mock(return_value=self.Refusal("unfinished_attempt"))))
        return package, calls

    def test_only_unfinished_admission_can_start_maintenance(self):
        for value, reason in [(None, "no_unfinished_attempt"), (True, "maintenance_refused"),
                              (self.Refusal("lock_busy"), "lock_busy"),
                              (self.Refusal("evidence_unknown"), "evidence_unknown"),
                              (self.Refusal("clock_error"), "clock_error")]:
            with self.subTest(reason=reason):
                package, calls = self.package(self.Session(), None)
                package.open_store.return_value.check_admission.return_value = value
                with self.assertRaisesRegex(Failure, reason):
                    self.invoke(package, Mock())
                package.open_store.assert_called_once_with(
                    Path("/fixture"), manifest={}, mode="production", readonly=True)
                self.assertEqual(calls, [])

    def test_failed_store_open_does_not_authorize_maintenance(self):
        package, calls = self.package(self.Session(), None)
        package.open_store.return_value = self.Refusal("unfinished_attempt")
        with self.assertRaisesRegex(Failure, "unfinished_attempt"):
            self.invoke(package, Mock())
        self.assertEqual(calls, [])

    def test_stale_unfinished_poison_uses_native_stale_recovery(self):
        session = self.Session(selections=(SimpleNamespace(rowid=1, reason="unfinished_attempt"),))
        result = self.receipt(terminated_count=0, decision="stale_poison")
        package, calls = self.package(session, result)

        class ReadOnlyStore:
            check_admission = Mock(return_value=self.Refusal("unfinished_attempt"))

            class Locked:
                def __enter__(self):
                    return self

                def __exit__(self, *unused):
                    return False

                def execute(self, statement):
                    self.statement = statement
                    return self

                def fetchone(self):
                    return (0,)

            def _locked(self, *, readonly):
                self.readonly = readonly
                return self.Locked()

        package.open_store.return_value = ReadOnlyStore()
        actual = self.invoke(package, Mock())
        self.assertIs(actual, result)
        self.assertEqual(calls[0][-1], "stale_poison")
        self.assertEqual(calls[1][3], "stale_poison")
        self.assertTrue(session.closed)

    def invoke(self, package, stopped):
        return maintenance["terminated_sender"](
            package, {}, Path("/fixture"), "window-test", stopped
        )

    def test_legacy_package_refused_before_session(self):
        stopped = Mock()
        with self.assertRaisesRegex(Failure, "maintenance_refused"):
            self.invoke(SimpleNamespace(), stopped)
        stopped.assert_not_called()

    def test_active_sender_prevents_session(self):
        package, calls = self.package(self.Session(), None)
        with self.assertRaisesRegex(Failure, "senders_not_stopped") as raised:
            self.invoke(package, Mock(side_effect=Failure("senders_not_stopped")))
        self.assertEqual(raised.exception.stage, "sender_precheck")
        self.assertEqual(calls, [])

    def test_begin_refusal_never_reaches_recover(self):
        package, calls = self.package(self.Refusal("lock_busy"), None)
        with self.assertRaisesRegex(Failure, "lock_busy") as raised:
            self.invoke(package, Mock())
        self.assertEqual(raised.exception.stage, "session_begin")
        self.assertEqual([call[0] for call in calls], ["begin"])

    def test_missing_close_refused_before_sealing(self):
        session = SimpleNamespace(seal=Mock())
        package, calls = self.package(session, None)
        with self.assertRaisesRegex(Failure, "maintenance_refused"):
            self.invoke(package, Mock())
        session.seal.assert_not_called()
        self.assertEqual([call[0] for call in calls], ["begin"])

    def test_seal_failure_closes_session_without_recovery(self):
        session = self.Session()
        session.seal = Mock(side_effect=self.NativeFailure("evidence_unknown"))
        package, calls = self.package(session, None)
        with self.assertRaisesRegex(Failure, "evidence_unknown") as raised:
            self.invoke(package, Mock())
        self.assertEqual(raised.exception.stage, "proof_seal")
        self.assertTrue(session.closed)
        self.assertEqual([call[0] for call in calls], ["begin"])

    def test_failed_final_stop_check_closes_session_without_retry(self):
        session = self.Session()
        package, calls = self.package(session, self.receipt())
        stopped = Mock(side_effect=[None, Failure("senders_not_stopped")])
        with self.assertRaisesRegex(Failure, "senders_not_stopped") as raised:
            self.invoke(package, stopped)
        self.assertEqual(raised.exception.stage, "sender_postcheck")
        self.assertEqual(raised.exception.recovery_reference, 19)
        self.assertTrue(session.closed)
        self.assertEqual([call[0] for call in calls], ["begin", "recover"])


    def test_malformed_or_unrelated_receipts_never_produce_a_reference(self):
        for result in (None, self.receipt(recovery_id=True), self.receipt(recovery_id=10**18),
                       self.receipt(terminated_count=0), self.receipt(terminated_count=True),
                       self.receipt(decision="clock_reanchor"), self.receipt(reanchored_count=1)):
            session = self.Session()
            package, calls = self.package(session, result)
            with self.assertRaises(Failure) as raised:
                self.invoke(package, Mock())
            self.assertEqual(raised.exception.stage, "recovery_receipt")
            self.assertIsNone(raised.exception.recovery_reference)
            self.assertTrue(session.closed)
            self.assertEqual([call[0] for call in calls], ["begin", "recover"])

    def test_cli_retains_only_a_historical_reference_after_late_failure(self):
        for action, stage in (("terminated-sender", "sender_postcheck"), ("terminated-sender", "session_close"),
                              ("clock-reanchor", "sender_postcheck"), ("clock-reanchor", "session_close")):
            session = self.Session()
            stopped = Mock()
            if stage == "sender_postcheck":
                stopped.side_effect = [None, subprocess.TimeoutExpired("private", 5)]
            else:
                session.close = Mock(side_effect=OSError("private"))
            receipt = self.receipt() if action == "terminated-sender" else self.receipt(
                decision="clock_reanchor", terminated_count=0)
            package, calls = self.package(session, receipt)
            adapter = SimpleNamespace(PRODUCTION_ROOT=Path("/fixture"), AdapterError=ValueError,
                load_package=Mock(return_value=(package, {}, Path("/fixture"), "production")))
            contract = SimpleNamespace(validate_manifest=lambda *args: {})
            main = maintenance["main"]
            args = ["maintenance", "--action", action, "--manifest", "/fixture",
                    "--manifest-digest", "a" * 64, "--authorization", "private", "--senders-stopped"]
            with patch.dict(main.__globals__, adapter_module=lambda: adapter, verify_stopped=stopped), \
                    patch.dict("sys.modules", {"wag_protection.contract": contract}), \
                    patch("sys.argv", args), patch("os.getuid", return_value=0), \
                    patch("os.geteuid", return_value=0), patch("os.umask"), patch("builtins.print") as output:
                self.assertEqual(main(), 2)
            output.assert_called_once()
            self.assertEqual(json.loads(output.call_args.args[0]), {
                "status": "senders_not_stopped" if stage == "sender_postcheck" else "maintenance_refused",
                "schema_version": None, "senders": "hold", "stage": stage, "recovery_reference": 19})
            self.assertEqual([call[0] for call in calls], ["begin", "recover"])

    def test_terminated_sender_checks_hold_and_consumes_one_proof(self):
        session = self.Session()
        result = self.receipt()
        package, calls = self.package(session, result)
        stopped = Mock()

        actual = maintenance["terminated_sender"](
            package, {"artifact_digest": "a" * 64}, Path("/fixture"), "window-19", stopped
        )

        self.assertIs(actual, result)
        self.assertEqual(stopped.call_count, 2)
        self.assertTrue(session.closed)
        self.assertEqual(calls, [
            ("begin", Path("/fixture"), {"artifact_digest": "a" * 64}, "window-19", "terminated_sender"),
            ("recover", Path("/fixture"), "window-19", "terminated_sender", session.proof),
        ])

    def test_terminated_sender_native_refusal_keeps_hold_and_closes_session(self):
        session = self.Session()
        package, calls = self.package(session, self.Refusal("evidence_unknown"))

        with self.assertRaisesRegex(Failure, "evidence_unknown") as raised:
            maintenance["terminated_sender"](
                package, {}, Path("/fixture"), "window-refused", Mock()
            )

        self.assertEqual(raised.exception.stage, "recovery_call")
        self.assertTrue(session.closed)
        self.assertEqual([call[0] for call in calls], ["begin", "recover"])


class SourceRevisionTests(unittest.TestCase):
    class Refusal:
        def __init__(self, reason):
            self.reason = reason

    class Session:
        def __init__(self, *, failure=None):
            self.failure = failure
            self.closed = False
            self.proof = object()

        def seal(self):
            if self.failure:
                raise self.failure
            return self.proof

        def close(self):
            self.closed = True

    class NativeFailure(Exception):
        def __init__(self, reason):
            super().__init__(reason)
            self.reason = reason

    def package(self, session, result):
        calls = []

        def begin(root, **kwargs):
            calls.append(("begin", root, kwargs))
            return session

        def commit(root, **kwargs):
            calls.append(("commit", root, kwargs))
            return result

        return SimpleNamespace(
            Refusal=self.Refusal,
            ledger=SimpleNamespace(begin_source_revision=begin, commit_source_revision=commit),
        ), calls

    def run_revision(self, package, check=Mock(), **changes):
        values = dict(
            manifest={"registry_digest": "b" * 64}, root=Path("/fixture"),
            authorization="window-22", prior={"registry_digest": "a" * 64},
            target={"registry_digest": "b" * 64}, prior_digest="c" * 64,
            replacement_digest="d" * 64, check_stopped=check,
        )
        values.update(changes)
        return maintenance["source_revision"](package, **values)

    def result(self, **changes):
        return SimpleNamespace(**({"amendment_id": 23, "old_registry_digest": "a" * 64,
                                   "new_registry_digest": "b" * 64,
                                   "engines": ("bing", "yandex")} | changes))

    def test_success_commits_exact_pins_and_rechecks_stopped_senders(self):
        session = self.Session()
        package, calls = self.package(session, self.result())
        check = Mock()

        result = self.run_revision(package, check)

        self.assertEqual(result.amendment_id, 23)
        self.assertEqual(check.call_count, 3)
        self.assertTrue(session.closed)
        self.assertEqual([item[0] for item in calls], ["begin", "commit"])
        self.assertEqual(calls[0][2]["prior_digest"], "c" * 64)
        self.assertEqual(calls[1][2]["replacement_digest"], "d" * 64)
        self.assertIs(calls[1][2]["proof"], session.proof)

    def test_refusal_and_seal_failure_do_not_commit_and_close(self):
        for session, reason in (
            (self.Refusal("evidence_unknown"), "evidence_unknown"),
            (self.Session(failure=self.NativeFailure("lock_busy")), "lock_busy"),
        ):
            with self.subTest(reason=reason):
                package, calls = self.package(session, self.result())
                with self.assertRaisesRegex(Failure, reason):
                    self.run_revision(package)
                self.assertEqual([item[0] for item in calls], ["begin"])
                if hasattr(session, "closed"):
                    self.assertTrue(session.closed)

    def test_postcommit_sender_change_preserves_audit_reference(self):
        session = self.Session()
        package, _ = self.package(session, self.result())
        check = Mock(side_effect=[None, None, Failure("senders_not_stopped")])

        with self.assertRaises(Failure) as raised:
            self.run_revision(package, check)

        self.assertEqual(raised.exception.stage, "sender_postcheck")
        self.assertEqual(raised.exception.recovery_reference, 23)
        self.assertTrue(session.closed)

    def test_invalid_receipt_is_not_reported_as_success(self):
        session = self.Session()
        package, calls = self.package(session, self.result(amendment_id=True))

        with self.assertRaisesRegex(Failure, "maintenance_refused") as raised:
            self.run_revision(package)

        self.assertEqual(raised.exception.stage, "revision_receipt")
        self.assertEqual([item[0] for item in calls], ["begin", "commit"])
        self.assertTrue(session.closed)

    def test_cli_binds_both_manifest_files_and_reports_audited_revision(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        prior = Path(folder.name) / "prior.json"
        target = Path(folder.name) / "target.json"
        prior_doc = {"registry_digest": "a" * 64}
        target_doc = {"registry_digest": "b" * 64}
        encode = lambda value: json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        prior_bytes = encode(prior_doc)
        target_bytes = encode(target_doc)
        prior.write_bytes(prior_bytes)
        target.write_bytes(target_bytes)
        session = self.Session()
        package, calls = self.package(session, self.result())
        adapter = SimpleNamespace(
            AdapterError=type("AdapterError", (Exception,), {}), PRODUCTION_ROOT=Path("/fixture"),
            load_package=Mock(return_value=(package, target_doc, Path("/fixture"), "production")),
        )
        contract = SimpleNamespace(
            canonical_json=lambda value: json.dumps(value, sort_keys=True, separators=(",", ":")),
            validate_manifest=lambda value, root, mode: value,
        )
        argv = ["maintenance", "--action", "source-revision", "--manifest", str(target),
                "--manifest-digest", hashlib.sha256(target_bytes).hexdigest(),
                "--prior-manifest", str(prior), "--prior-manifest-digest",
                hashlib.sha256(prior_bytes).hexdigest(), "--authorization", "window-24",
                "--senders-stopped"]
        with patch.dict(maintenance["main"].__globals__, adapter_module=lambda: adapter,
                        verify_stopped=Mock()), \
                patch.dict("sys.modules", {"wag_protection.contract": contract}), \
                patch("sys.argv", argv), patch("os.getuid", return_value=0), \
                patch("os.geteuid", return_value=0), patch("os.umask"), \
                patch("builtins.print") as output:
            self.assertEqual(maintenance["main"](), 0)
        receipt = json.loads(output.call_args.args[0])
        self.assertEqual(receipt["status"], "source_revision_committed")
        self.assertEqual(receipt["amendment_id"], 23)
        self.assertEqual([item[0] for item in calls], ["begin", "commit"])

    def test_cli_rejects_changed_prior_manifest_before_any_ledger_call(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        prior = Path(folder.name) / "prior.json"
        target = Path(folder.name) / "target.json"
        prior.write_text("{}", encoding="utf-8")
        target.write_text("{}", encoding="utf-8")
        package, calls = self.package(self.Session(), self.result())
        adapter = SimpleNamespace(
            AdapterError=type("AdapterError", (Exception,), {}), PRODUCTION_ROOT=Path("/fixture"),
            load_package=Mock(return_value=(package, {"registry_digest": "b" * 64},
                                            Path("/fixture"), "production")),
        )
        contract = SimpleNamespace(
            canonical_json=lambda value: json.dumps(value, sort_keys=True, separators=(",", ":")),
            validate_manifest=lambda value, root, mode: value,
        )
        argv = ["maintenance", "--action", "source-revision", "--manifest", str(target),
                "--manifest-digest", "1" * 64, "--prior-manifest", str(prior),
                "--prior-manifest-digest", "0" * 64, "--authorization", "window-25",
                "--senders-stopped"]
        with patch.dict(maintenance["main"].__globals__, adapter_module=lambda: adapter,
                        verify_stopped=Mock()), \
                patch.dict("sys.modules", {"wag_protection.contract": contract}), \
                patch("sys.argv", argv), patch("os.getuid", return_value=0), \
                patch("os.geteuid", return_value=0), patch("os.umask"), \
                patch("builtins.print") as output:
            self.assertEqual(maintenance["main"](), 2)
        self.assertEqual(json.loads(output.call_args.args[0])["stage"], "prior_manifest")
        self.assertEqual(calls, [])




@unittest.skipUnless(os.geteuid() == 0, "needs real Linux root for ownership and permission transitions")
class FileAccessTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        Path(folder.name).chmod(0o755)
        self.root = Path(folder.name) / "ledger"
        self.root.mkdir(mode=0o700)
        self.anchor = self.root.with_suffix(".identity")
        (self.root / "identity").write_bytes(b"1" * 32)
        self.anchor.write_bytes(b"1" * 32)
        self.lock = self.root / "lock"
        self.lock.touch(mode=0o600)
        self.database = self.root / "ledger.sqlite"
        self.database.write_bytes(b"unchanged")
        self.database.chmod(0o644)
        self.manifest = {"shared_gid": 1000}
        self.stopped = Mock()
        self.package = Mock(Refusal=Failure)

    def mode(self, file):
        return stat.S_IMODE(file.stat().st_mode)

    def run_migration(self):
        maintenance["migrate"](self.package, self.manifest, self.root, "isolated-test", self.stopped)

    def test_success_stages_private_access_then_publishes_approved_modes(self):
        inode = self.lock.stat().st_ino

        def native_migrate(*args, **kwargs):
            self.assertEqual(self.mode(self.root), 0o700)
            self.assertEqual(self.mode(self.database), 0o600)
            self.assertEqual(self.root.stat().st_gid, 1000)
            return object()

        self.package.migrate_legacy.side_effect = native_migrate
        self.run_migration()
        self.assertEqual(self.stopped.call_count, 2)
        self.assertEqual([self.mode(path) for path in (self.root, self.lock, self.database, self.anchor)],
                         [0o2770, 0o660, 0o660, 0o640])
        self.assertEqual(self.lock.stat().st_ino, inode)
        self.assertEqual(self.database.read_bytes(), b"unchanged")

    def test_bad_anchor_and_locked_store_leave_modes_unchanged(self):
        self.anchor.write_bytes(b"2" * 32)
        with self.assertRaisesRegex(Failure, "identity_error"):
            self.run_migration()
        self.anchor.write_bytes(b"1" * 32)
        with self.lock.open("r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaisesRegex(Failure, "lock_busy"):
                self.run_migration()
        self.assertEqual(self.mode(self.database), 0o644)
        self.package.migrate_legacy.assert_not_called()

    def test_native_refusal_leaves_store_private(self):
        refusal = Failure("schema_error")
        refusal.reason = "schema_error"
        self.package.migrate_legacy.return_value = refusal
        with self.assertRaisesRegex(Failure, "schema_error"):
            self.run_migration()
        self.assertEqual(self.mode(self.root), 0o700)
        self.assertEqual(self.mode(self.database), 0o600)


if __name__ == "__main__":
    unittest.main()
