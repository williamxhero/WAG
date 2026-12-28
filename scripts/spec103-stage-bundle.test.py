from pathlib import Path
import runpy
import json
import tempfile
import unittest
import zipfile

stage = runpy.run_path(str(Path(__file__).with_name("spec103-stage-bundle.py")))
resolve = stage["locked_dependencies"]
digest = stage["digest"]


class RouteBundle(unittest.TestCase):
    def test_local_version(self):
        check = stage["check_version"]
        check("2026.12.28+249239", "0249239" + "a" * 33)
        check("1+00abcde", "00abcde" + "f" * 33)
        for version in ("1+abcde", "1+0+00abcde", "1+00abcdf"):
            with self.assertRaises(ValueError):
                check(version, "00abcde" + "f" * 33)

    def test_route_pair(self):
        def sha(value):
            return digest(json.dumps(value, sort_keys=True).encode())
        held = {"engine": "quark", "profile": {"live_hold": True}}
        rows = [held, {"engine": "chinaso news", "profile": {"live_hold": False}}]
        expected = [held, dict(rows[1], profile=dict(rows[1]["profile"], proxy_digest=sha({})))]
        doc = dict(registry=rows, registry_digest=sha(rows), config_digest="old")
        prior = (sha(rows), "old")
        target = (sha(expected), "new")
        for pair in (((sha(rows), "other"), target), (prior, ("wrong", "new"))):
            with self.assertRaises(ValueError):
                stage["direct_route"](doc, pair, sha)
            self.assertNotIn("proxy_digest", rows[1]["profile"])
        stage["direct_route"](doc, (prior, target), sha)
        self.assertEqual(doc, dict(registry=expected, registry_digest=sha(expected), config_digest="new"))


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

    def test_new_protection_sources_and_required_baseline(self):
        new = "wag_protection/source_revision.py"
        old = "searx/engines/demo.py"
        with zipfile.ZipFile(self.wheel, "a") as archive:
            archive.writestr(new, b"revision")
            archive.writestr(old, b"engine")
            archive.extractall(self.root)
        (self.root / "wag_protection/unrelated.py").write_bytes(b"extra")
        inventory = stage["source_inventory"]
        self.assertEqual(inventory([old], self.wheel, self.root),
                         {new: digest(b"revision"), old: digest(b"engine")})
        with self.assertRaises(FileNotFoundError):
            inventory(["wag_protection/missing.py"], self.wheel, self.root)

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


class EngineReview(unittest.TestCase):
    def setUp(self):
        self.profile = {"live_hold": True}
        self.entry = {"module": "quark", "profile": self.profile, "source_digest": "a" * 64}
        self.manifest = {"registry": [self.entry], "registry_digest": "original"}
        self.review = {"fork_commit": "candidate", "baseline_registry_digest": "original",
                       "sources": {"quark": "b" * 64}}

    def apply(self):
        stage["apply_engine_review"](self.manifest, {"fork_commit": "candidate"}, self.review,
                                     {"searx/engines/quark.py": "b" * 64})

    def test_preserve_hold(self):
        self.apply()
        self.assertEqual(self.entry["source_digest"], "b" * 64)
        self.assertEqual(self.entry["profile"], {"live_hold": True})

    def test_refuse_stale_or_partial_review(self):
        for change in ({"fork_commit": "other"}, {"baseline_registry_digest": "other"},
                       {"sources": {}}, {"sources": {"quark": "c" * 64}}):
            with self.subTest(change=change):
                original = self.review
                self.review = dict(original, **change)
                with self.assertRaises(ValueError):
                    self.apply()
                self.assertEqual(self.entry["source_digest"], "a" * 64)
                self.review = original


if __name__ == "__main__":
    unittest.main()
