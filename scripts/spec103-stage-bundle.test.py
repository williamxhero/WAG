from pathlib import Path
import runpy
import tempfile
import unittest
import zipfile

stage = runpy.run_path(str(Path(__file__).with_name("spec103-stage-bundle.py")))
resolve = stage["locked_dependencies"]
digest = stage["digest"]


class LockedDependencies(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.directory = self.root / "deps"
        self.directory.mkdir()
        self.wheel = self.directory / "demo_pkg-1.0-py3-none-any.whl"
        with zipfile.ZipFile(self.wheel, "w") as archive:
            archive.writestr("demo_pkg-1.0.dist-info/METADATA", "Name: Demo-Pkg\nVersion: 1.0\n")
        self.sha = digest(self.wheel.read_bytes())
        self.lock = self.root / "requirements.lock"
        self.lock.write_text(f"demo-pkg==1.0 \\\n    --hash=sha256:{self.sha}\n", encoding="utf8")
        self.pin = {"dependency_lock_sha256": digest(self.lock.read_bytes())}

    def check(self):
        return resolve(self.lock, self.directory, self.pin)

    def test_complete(self):
        self.assertEqual(self.check(), ({"demo-pkg": "1.0"}, {self.wheel.name: self.sha}))

    def test_missing(self):
        self.wheel.unlink()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.check()

    def test_extra(self):
        (self.directory / "other-1-py3-none-any.whl").write_bytes(self.wheel.read_bytes())
        with self.assertRaisesRegex(ValueError, "unexpected"):
            self.check()

    def test_changed_bytes(self):
        self.wheel.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "unapproved"):
            self.check()

    def test_changed_lock(self):
        self.lock.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.check()

    def test_duplicate(self):
        (self.directory / "demo_pkg-1.0-1-py3-none-any.whl").write_bytes(self.wheel.read_bytes())
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.check()


if __name__ == "__main__":
    unittest.main()
