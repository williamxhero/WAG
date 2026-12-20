"""Exercise the maintenance coordinator without touching the canonical host ledger."""
import fcntl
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

        with patch("subprocess.run", side_effect=response) as command:
            maintenance["verify_stopped"]()
        self.assertEqual([call.args[0][-1] for call in command.call_args_list], list(maintenance["UNITS"]))

    def test_inactive_unit_with_surviving_pid_is_refused(self):
        response = SimpleNamespace(returncode=0, stdout="LoadState=loaded\nActiveState=inactive\nMainPID=42\nControlPID=0\n")
        with patch("subprocess.run", return_value=response), self.assertRaisesRegex(Failure, "senders_not_stopped"):
            maintenance["verify_stopped"]()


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
