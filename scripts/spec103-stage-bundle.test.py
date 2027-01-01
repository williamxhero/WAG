from pathlib import Path
import runpy
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile

stage = runpy.run_path(str(Path(__file__).with_name("spec103-stage-bundle.py")))
resolve = stage["locked_dependencies"]
digest = stage["digest"]


class StagingCLI(unittest.TestCase):
    scripts = Path(__file__).resolve().parent
    entries = (scripts / "spec103-stage-bundle.py", scripts.parent / "build_target_artifact.py")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def run_cli(self, script, *args):
        return subprocess.run([sys.executable, "-I", "-S", "-B", str(script), *args],
                              capture_output=True, text=True, cwd=self.root, timeout=20)

    def test_launcher_payload_uses_the_pinned_fork_interface(self):
        from types import SimpleNamespace
        wheel = self.root / "fixture.whl"
        wheel.write_bytes(b"fixture")
        record = "fixture.dist-info/RECORD"
        (self.root / record).parent.mkdir()
        (self.root / record).write_bytes(b"record")
        for indexed in (False, True):
            seen = []
            contract = SimpleNamespace(
                _wheel_payload=lambda value: seen.append(value) or {record: ()},
                _wheel_console_launchers=lambda *args: {},
            )
            if indexed:
                contract._verified_wheel = True
            inventory = {}
            stage["install_scripts"](contract, wheel, self.root, inventory, Path(sys.executable))
            self.assertEqual(seen, [b"fixture" if indexed else wheel])
            self.assertEqual(inventory, {record: digest(b"record")})

    def test_both_entries_require_explicit_inputs(self):
        for entry in self.entries:
            with self.subTest(entry=entry):
                result = self.run_cli(entry)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("baseline_sha256", result.stderr)
                self.assertEqual(list(self.root.iterdir()), [])

    def test_reject_changed_wheel_and_existing_destination(self):
        python = Path(sys.executable).resolve()
        review = dict(python_executable=str(python), python_digest=digest(python.read_bytes()),
                      mode="production", wheels={"searxng-old.whl": "old"}, distributions={})
        data = json.dumps(review).encode()
        (self.root / "review.json").write_bytes(data)
        wheel = self.root / "searxng-1+abcdef1-py3-none-any.whl"
        pin = dict(fork_commit="abcdef1" + "a" * 33, wheel_sha256=digest(b"pinned"))
        (self.root / "pin.json").write_text(json.dumps(pin), encoding="utf8")
        for index, entry in enumerate(self.entries):
            with self.subTest(entry=entry):
                output = self.root / f"output-{index}"
                args = (".", digest(data), "pin.json", wheel.name, output.name)
                wheel.write_bytes(b"changed")
                result = self.run_cli(entry, *args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("unexpected digest for " + wheel.name, result.stderr)
                self.assertFalse(output.exists())
                output.mkdir()
                marker = output / "retain"
                marker.write_bytes(b"previous staging")
                wheel.write_bytes(b"pinned")
                result = self.run_cli(entry, *args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("FileExistsError", result.stderr)
                self.assertEqual(list(output.iterdir()), [marker])
                self.assertEqual(marker.read_bytes(), b"previous staging")
                self.assertEqual(wheel.read_bytes(), b"pinned")
                self.assertEqual((self.root / "review.json").read_bytes(), data)


class RouteBundle(unittest.TestCase):
    def test_addition_with_existing_source_change_checks_both_pins_before_mutation(self):
        def sha(value):
            return digest(json.dumps(value, sort_keys=True).encode())

        old = dict(engine="news", module="news", source_digest=digest(b"old"))
        new = dict(old, source_digest=digest(b"new"))
        extra = dict(engine="web", module="web", source_digest=digest(b"web"))
        prior, target = (sha([old]), "a"), (sha([new, extra]), "b")
        pairs = {(prior, target): ("web",)}
        doc = dict(registry=[old], registry_digest=prior[0], config_digest="a")
        change = dict(previous=old["source_digest"], replacement=new["source_digest"])
        review = dict(additions=[extra], source_updates={"news": change}, config_digest="b")
        files = {}
        apply = stage["stage_additions"]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / "searx/engines"
            folder.mkdir(parents=True)
            (folder / "news.py").write_bytes(b"new")
            (folder / "web.py").write_bytes(b"web")
            for edits in ({}, {"news": dict(change, previous="wrong")}, {"news": dict(change, replacement="wrong")},
                          {"news": change, "web": change}):
                with self.assertRaises(ValueError):
                    apply(doc, dict(review, source_updates=edits), pairs, sha, root, files)
                self.assertEqual(sha(doc["registry"]), prior[0])
                self.assertEqual(files, {})
            apply(doc, review, pairs, sha, root, files)
            self.assertEqual(doc["registry"], [new, extra])
            self.assertEqual(files["searx/engines/news.py"], new["source_digest"])

    def test_engine_additions_pin_direction_config_and_installed_sources(self):
        def sha(value):
            return digest(json.dumps(value, sort_keys=True).encode())

        held = dict(engine="quark", module="quark", profile={"live_hold": True}, source_digest=digest(b"held"))
        image = dict(engine="demo images", module="demo", source_digest=digest(b"image"))
        doc = dict(registry=[held], registry_digest=sha([held]), config_digest="old")
        review = dict(additions=[image], config_digest="new")
        prior, target = (sha([held]), "old"), (sha([image, held]), "new")
        pairs = {(prior, target): ("demo images",)}
        files = {}
        apply = stage["stage_additions"]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            engines = root / "searx/engines"
            engines.mkdir(parents=True)
            (engines / "quark.py").write_bytes(b"held")
            (engines / "demo.py").write_bytes(b"changed")
            for candidate, approved in ((review, pairs), (dict(review, config_digest="old"), pairs),
                                        (review, {(target, prior): ("demo images",)}),
                                        (review, {(prior, target): ("other",)})):
                with self.assertRaises(ValueError):
                    apply(doc, candidate, approved, sha, root, files)
                self.assertEqual(files, {})
                self.assertEqual(doc["registry"], [held])
            (engines / "demo.py").write_bytes(b"image")
            apply(doc, review, pairs, sha, root, files)
            self.assertEqual(doc, dict(registry=[image, held], registry_digest=target[0], config_digest="new"))
            self.assertEqual(files["searx/engines/demo.py"], image["source_digest"])
            with self.assertRaises(ValueError):
                apply(doc, review, pairs, sha, root, files)
            with self.assertRaises(ValueError):
                stage["text_only_config"](doc, {})
            stage["text_only_config"](doc, pairs)
            self.assertEqual(doc, dict(registry=[image, held], registry_digest=target[0], config_digest="old"))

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
