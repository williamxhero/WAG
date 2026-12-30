"""Release browser probe guards; real dependencies/cache require WAG_PROBE_REAL=1."""
import ast
from contextlib import redirect_stdout
import importlib.util
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

SOURCE = Path(__file__).with_name("release.py")


def browser_probe():
    # Inspect the real Linux release module without importing fcntl on Windows.
    module = ast.parse(SOURCE.read_text())
    assignment = next(node for node in module.body if isinstance(node, ast.Assign)
                      and any(isinstance(target, ast.Name) and target.id == "BROWSER_PROBE"
                              for target in node.targets))
    return ast.literal_eval(assignment.value), module


def browser_cache():
    configured = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if configured == "0":
        package = importlib.util.find_spec("playwright")
        if package is None:
            return None
        return Path(package.origin).parent / "driver/package/.local-browsers"
    if configured:
        return Path(configured)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "ms-playwright"
    if sys.platform == "darwin":
        return Path.home() / "Library/Caches/ms-playwright"
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "ms-playwright"


class BrowserProbeTests(unittest.TestCase):
    def test_prerequisites_uses_the_guarded_probe(self):
        _, module = browser_probe()
        prerequisites = next(node for node in module.body if isinstance(node, ast.FunctionDef)
                             and node.name == "prerequisites")
        command = next(node for node in ast.walk(prerequisites) if isinstance(node, ast.Call)
                       and isinstance(node.func, ast.Name) and node.func.id == "run"
                       and len(node.args) > 1 and isinstance(node.args[1], ast.Constant)
                       and node.args[1].value == "crawler/browser imports")
        self.assertEqual(command.args[0].elts[-2].value, "-c")
        self.assertIsInstance(command.args[0].elts[-1], ast.Name)
        self.assertEqual(command.args[0].elts[-1].id, "BROWSER_PROBE")

    def test_sync_drivers_use_separate_non_nested_contexts(self):
        source, _ = browser_probe()
        module = ast.parse(source)
        contexts = [node for node in ast.walk(module) if isinstance(node, ast.With)]
        self.assertEqual(len(contexts), 2, "both sync drivers need separate with statements")
        self.assertTrue(all(len(node.items) == 1 for node in contexts),
                        "never combine sync drivers in a single with statement")
        self.assertTrue(all(node in module.body for node in contexts),
                        "exit the first sync context before entering the second")
        self.assertEqual([node.items[0].context_expr.func.id for node in contexts],
                         ["sync_playwright", "patch"])

    def test_probe_reports_each_driver_in_order_even_when_versions_match(self):
        # Both real drivers can point at one Chromium. Give them distinct
        # paths here so reusing a driver or overwriting a result is observable.
        modules = {name: MagicMock() for name in ("crawl4ai", "fastapi", "uvicorn")}
        for name in ("playwright", "patchright"):
            api = MagicMock()
            api.sync_playwright.return_value.__enter__.return_value.chromium.executable_path = name
            modules[f"{name}.sync_api"] = api
        output = StringIO()
        with patch.dict(sys.modules, modules), redirect_stdout(output):
            exec(browser_probe()[0], {})
        self.assertEqual(json.loads(output.getvalue()), ["playwright", "patchright"])
        for name in ("playwright", "patchright"):
            modules[f"{name}.sync_api"].sync_playwright.assert_called_once_with()

    def test_explicit_probe_rejects_empty_cache(self):
        with tempfile.TemporaryDirectory() as cache:
            result = subprocess.run(
                [sys.executable, __file__, "BrowserProbeTests.test_real_probe_exits_zero_and_reports_existing_executables"],
                env=dict(os.environ, WAG_PROBE_REAL="1", PLAYWRIGHT_BROWSERS_PATH=cache),
                capture_output=True, text=True, timeout=15)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no Chromium browser cache", result.stderr)

    @unittest.skipUnless(os.environ.get("WAG_PROBE_REAL") == "1",
                         "real browser probe requires explicit opt-in WAG_PROBE_REAL=1")
    def test_real_probe_exits_zero_and_reports_existing_executables(self):
        cache = browser_cache()
        if cache is None or not cache.is_dir() or not any(cache.glob("chromium-*")):
            self.fail(f"no Chromium browser cache available at {cache}")
        source, _ = browser_probe()
        env = dict(os.environ, PLAYWRIGHT_SKIP_BROWSER_GC="1", PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD="1")
        result = subprocess.run([sys.executable, "-c", source], env=env,
                                capture_output=True, text=True, timeout=120)
        # Successful sync-driver teardown can emit stderr noise; exit/JSON are the contract.
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        paths = json.loads(result.stdout.strip())
        self.assertIsInstance(paths, list)
        self.assertEqual(len(paths), 2)
        for driver, path in zip(("playwright", "patchright"), paths, strict=True):
            self.assertIsInstance(path, str)
            executable = Path(path)
            self.assertTrue(executable.is_absolute() and executable.is_file() and os.access(executable, os.X_OK),
                            f"browser executable missing: {path}")
            if os.environ.get("PLAYWRIGHT_BROWSERS_PATH") != "0":
                self.assertTrue(executable.resolve().is_relative_to(cache.resolve()), f"outside browser cache: {path}")
            version = subprocess.check_output([path, "--version"], env=env, text=True, timeout=15).strip()
            self.assertRegex(version, r"^[A-Za-z ]+ [0-9.]+$")
            print(f"{driver} release probe: {version}")


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux release coordinator")
class CLIPinTests(unittest.TestCase):
    def test_valid_pin_provenance_refusal_is_distinct_and_still_fatal(self):
        spec = importlib.util.spec_from_file_location("release", SOURCE)
        release = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(release)
        refusal = (json.dumps({"error": True, "reason": "provenance_error"}), "")
        empty = (json.dumps({"error": True, "reason": "import_error"}), "")
        for index, command in enumerate(release.CLI_PIN_COMMANDS):
            with self.subTest(command=command), patch.object(release, "run") as run:
                run.side_effect = [refusal, refusal, empty] * index + [refusal] * 3
                with self.assertRaisesRegex(release.ReleaseError, "valid pin fixture before import"):
                    release.verify_cli_pin(SOURCE.parent.parent)
                self.assertEqual(run.call_count, 3 * (index + 1))
                self.assertIn(command, run.call_args.args[0])


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux release coordinator")
class RollbackInspectionTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("release", SOURCE)
        self.release = r = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(r)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        tx, old = root / "releases/current", root / "releases/old"
        old.mkdir(parents=True)
        (old / "provenance.json").write_bytes(b"proof")
        self.folder = tx / "snapshot"
        self.folder.mkdir(parents=True)
        units = root / "units"
        units.mkdir()
        self.state = state = {"root": str(root), "unit_dir": str(units), "inventory": {},
                              "obsolete": ["old.py"], "rollback_target": {"transaction": str(old)}}
        (root / "old.py").write_bytes(b"original")
        (root / ".release-current").write_text(str(old))
        r.UNITS = ("test.service",)
        for name in r.DEPENDENCY_DIRS:
            directory = old / "candidate" / name
            directory.mkdir(parents=True)
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).symlink_to(directory)
        (root / "systemd").mkdir()
        (root / "systemd/test.service").write_bytes(b"unit")
        (units / "test.service").symlink_to(root / "systemd/test.service")
        state["inventory"]["systemd/test.service"] = {"sha256": r.digest(b"unit")}
        with patch.object(r, "RUNTIME", ()), patch.object(r, "TIMERS", ()):
            r.snapshot(tx, state)
        self.inventory = {"old.py": {"sha256": r.digest(b"original")}, **state["inventory"]}
        self.args = tx, state, root, units

    def inspect(self):
        r = self.release
        with patch.object(r, "verified_current_helper") as current, \
                patch.object(r, "rollback_target", return_value=({}, self.inventory)), \
                patch.object(r, "run", side_effect=AssertionError):
            result = r.inspect_rollback(*self.args)
            current.assert_called_once_with(*self.args)
            return result

    def test_retained_obsolete_file(self):
        result = self.inspect()
        self.assertEqual(result, {"rollback_performed": False, "verified_inventory_files": 2,
                                  "snapshot_entries": len(self.state["snapshot"]),
                                  "target_provenance_sha256": self.release.digest(b"proof")})

    def test_retargeted_links(self):
        for entry in self.state["snapshot"]:
            link = self.folder / entry["backup"]
            if link.is_symlink():
                original = link.readlink()
                link.unlink()
                link.symlink_to(self.args[2])
                with self.assertRaisesRegex(self.release.ReleaseError, "unexpected rollback link"):
                    self.inspect()
                link.unlink()
                link.symlink_to(original)

    def test_invalid_snapshot(self):
        entries = self.state["snapshot"]
        for change in ({"path": "../old.py"}, {"scope": "units"}, {"backup": "1"}, {"present": 1}):
            with self.subTest(change=change), patch.dict(entries[0], change):
                with self.assertRaises(self.release.ReleaseError):
                    self.inspect()
        self.inventory["missing"] = self.inventory["old.py"]
        with self.assertRaisesRegex(self.release.ReleaseError, "incomplete"):
            self.inspect()

    def test_damaged_backup(self):
        file = self.folder / "0"
        file.write_bytes(b"changed")
        with self.assertRaisesRegex(self.release.ReleaseError, "inventory mismatch"):
            self.inspect()
        file.unlink()
        with self.assertRaisesRegex(self.release.ReleaseError, "invalid rollback backup"):
            self.inspect()
        file.symlink_to(self.args[2] / "old.py")
        with self.assertRaisesRegex(self.release.ReleaseError, "invalid rollback backup"):
            self.inspect()

    def test_wrong_previous_transaction(self):
        marker = next(e for e in self.state["snapshot"] if e["path"] == ".release-current")
        (self.folder / marker["backup"]).write_text(str(self.args[0]))
        with self.assertRaisesRegex(self.release.ReleaseError, "marker mismatch"):
            self.inspect()


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux release coordinator")
class CurrentClaimReuseTests(unittest.TestCase):
    def test_current_claim_reuses_verified_predecessor_after_release_consumed(self):
        spec = importlib.util.spec_from_file_location("release", SOURCE)
        release = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(release)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tx, previous = root / "releases/current", root / "releases/previous"
            tx.mkdir(parents=True)
            previous.mkdir()
            (root / "units").mkdir()
            (root / ".release-current").write_text(str(tx))
            helper = "scripts/searxng-protection-state.py"
            (root / "scripts").mkdir()
            (root / helper).write_bytes(b"installed")
            inventory = {helper: {"sha256": release.digest(b"installed")}}
            fields = {"artifact_digest": "a"*64, "registry_digest": "b"*64, "config_digest": "c"*64}
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps(dict(fields, schema="wag.protection-artifact.v2",
                contract="wag.outbound.v2", mode="production",
                python_executable="/usr/bin/python3.12",
                module_root="/opt/wag-searxng/artifacts/" + "a"*64 + "/runtime")))
            binding = release.protection_binding(manifest)
            (root / "secrets").mkdir()
            (root / "secrets/gateway.env").write_text(
                f"WAG_PROTECTION_MANIFEST={manifest}\n"
                f"WAG_PROTECTION_MANIFEST_SHA256={binding['manifest_sha256']}\n")
            current = dict(schema=1, status="committed", root=str(root),
                           unit_dir=str(root / "units"), inventory=inventory,
                           protection=binding, searxng=True, release_id="d"*32,
                           rollback_target={"transaction": str(previous),
                                            "protection": binding})
            old = dict(current, release_id="e"*32, rollback_target=None)
            release.save(tx / "state.json", current)
            release.save(tx / "provenance.json", dict(inventory=inventory,
                protection=binding, verified_cli_pin=list(release.CLI_PIN_COMMANDS)))
            release.save(previous / "state.json", old)
            release.save(previous / "provenance.json", dict(inventory=inventory,
                protection=binding, verified_cli_pin=list(release.CLI_PIN_COMMANDS)))
            receipt = dict(enabled=True,
                descriptor=dict(fields, version=2, contract="wag.outbound.v2"),
                release_claim=dict(release_id=old["release_id"], state="complete",
                    ingress_used=True, evidence_state="stale", boot_matches=True, age_s=300))
            with patch.object(release, "verified_current_helper"), \
                    patch.object(release, "rollback_target",
                                 return_value=(binding, inventory)), \
                    patch.object(release, "run", side_effect=[
                        (json.dumps({"error": True, "reason": "release_consumed"}), 1),
                        (json.dumps(receipt), 0),
                    ]):
                result = release.inspect_current_claim(tx, current, root, root / "units")
            self.assertEqual(result["current_release_id"], current["release_id"])
            self.assertEqual(result["release_id"], old["release_id"])
            self.assertTrue(result["claim_reused"])


class ProviderReleaseGateInventoryTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux release coordinator")
    def test_historical_manifest_cannot_be_substituted_for_committed_release_pin(self):
        spec = importlib.util.spec_from_file_location("release", SOURCE)
        release = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(release)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tx = root / "releases/current"
            tx.mkdir(parents=True)
            marker = root / ".release-current"
            marker.write_text(str(tx))
            helper = "scripts/searxng-protection-state.py"
            (root / "scripts").mkdir()
            (root / helper).write_bytes(b"installed")
            inventory = {helper: {"sha256": release.digest(b"installed")}}
            manifests = []
            for suffix, artifact in (("current", "a"), ("historical", "b")):
                manifest = root / f"{suffix}.json"
                manifest.write_text(json.dumps(dict(
                    artifact_digest=artifact*64, registry_digest="c"*64, config_digest="d"*64,
                    schema="wag.protection-artifact.v2", contract="wag.outbound.v2",
                    mode="production", python_executable="/usr/bin/python3.12",
                    module_root="/opt/wag-searxng/artifacts/" + artifact*64 + "/runtime")))
                manifests.append(manifest)
            binding = release.protection_binding(manifests[0])
            (root / "secrets").mkdir()
            (root / "secrets/gateway.env").write_text(
                f"WAG_PROTECTION_MANIFEST={manifests[0]}\n"
                f"WAG_PROTECTION_MANIFEST_SHA256={binding['manifest_sha256']}\n")
            state = dict(inventory=inventory, protection=binding, status="committed", searxng=True,
                         release_id="e"*32)
            release.save(tx / "provenance.json", dict(inventory=inventory, protection=binding,
                                                     verified_cli_pin=list(release.CLI_PIN_COMMANDS)))
            with patch.object(release, "run") as run:
                substituted = dict(state, protection=release.protection_binding(manifests[1]))
                with self.assertRaisesRegex(release.ReleaseError, "differs from provenance"):
                    release.inspect_current_claim(tx, substituted, root, root / "units")
                run.assert_not_called()
                run.side_effect = release.ReleaseError("fixture native refusal")
                with self.assertRaises(release.ReleaseError):
                    release.inspect_current_claim(tx, state, root, root / "units")
                argv = run.call_args.args[0]
                self.assertEqual(argv[argv.index("--manifest")+1], manifests[0])
                self.assertNotEqual(argv[argv.index("--manifest")+1], manifests[1])
                self.assertEqual(argv[argv.index("--release-id")+1], state["release_id"])

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux release coordinator")
    def test_current_admission_only_uses_verified_committed_pin_once(self):
        spec = importlib.util.spec_from_file_location("release", SOURCE)
        release = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(release)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tx = root / "releases/current"
            tx.mkdir(parents=True)
            marker = root / ".release-current"
            marker.write_text(str(tx))
            helper = "scripts/searxng-protection-state.py"
            (root / "scripts").mkdir()
            (root / helper).write_bytes(b"installed")
            inventory = {helper: {"sha256": release.digest(b"installed")}}
            fields = {"artifact_digest": "a"*64, "registry_digest": "b"*64, "config_digest": "c"*64}
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps(dict(fields, schema="wag.protection-artifact.v2",
                contract="wag.outbound.v2", mode="production", python_executable="/usr/bin/python3.12",
                module_root="/opt/wag-searxng/artifacts/" + "a"*64 + "/runtime")))
            binding = release.protection_binding(manifest)
            pin = binding["manifest_sha256"]
            (root / "secrets").mkdir()
            env = root / "secrets/gateway.env"
            env.write_text(f"WAG_PROTECTION_MANIFEST={manifest}\nWAG_PROTECTION_MANIFEST_SHA256={pin}\n")
            state = dict(inventory=inventory, protection=binding, status="committed", searxng=True,
                         release_id="d"*32)
            release.save(tx / "provenance.json", dict(inventory=inventory, protection=binding,
                                                     verified_cli_pin=list(release.CLI_PIN_COMMANDS)))
            def check():
                release.check_current_admission(tx, state, root, root / "units")
            def inspect():
                return release.inspect_current_claim(tx, state, root, root / "units")
            with patch.object(release, "run") as run:
                for file, value in [(marker, "other"), (root / ".release-pending", "pending"),
                                    (env, "wrong"), (manifest, manifest.read_text()+" "),
                                    (root / helper, "drift")]:
                    old = file.read_bytes() if file.exists() else None
                    file.write_text(value)
                    with self.assertRaises(release.ReleaseError):
                        check()
                    with self.assertRaises(release.ReleaseError):
                        inspect()
                    if old is None:
                        file.unlink()
                    else:
                        file.write_bytes(old)
                run.assert_not_called()
                run.return_value = (json.dumps({"descriptor": dict(fields, version=2, contract="wag.outbound.v2"),
                                               "enabled": True, "admission": "available"}), 0)
                check()
                run.assert_called_once()
                argv = run.call_args.args[0]
                self.assertEqual(argv[4:6], [root / helper, "check-admission"])
                self.assertEqual(argv[-2:], ["--manifest-digest", pin])
                run.reset_mock()
                claim = dict(release_id=state["release_id"], state="complete", ingress_used=True,
                             evidence_state="stale", boot_matches=True)
                receipt = dict(enabled=True, descriptor=dict(fields, version=2, contract="wag.outbound.v2"),
                               release_claim=dict(claim, age_s=300))
                run.return_value = (json.dumps(receipt), 0)
                self.assertEqual(inspect(), claim)
                run.assert_called_once()
                argv = run.call_args.args[0]
                self.assertEqual(argv[4:6], [root / helper, "reconcile-release-claim"])
                self.assertEqual(argv[-6:], ["--manifest", manifest, "--manifest-digest", pin,
                                             "--release-id", state["release_id"]])
                for wrong in (dict(receipt, descriptor=dict(receipt["descriptor"], registry_digest="f"*64)),
                              dict(receipt, release_claim=dict(claim, release_id="e"*32)),
                              dict(receipt, release_claim=dict(claim, ingress_used=1))):
                    run.return_value = (json.dumps(wrong), 0)
                    with self.assertRaises(release.ReleaseError):
                        inspect()
                run.reset_mock()
                run.side_effect = release.ReleaseError("refused")
                with self.assertRaises(release.ReleaseError):
                    check()
                run.assert_called_once()

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux release coordinator")
    def test_staged_probe_loads_corpus_and_routing_template_offline(self):
        spec = importlib.util.spec_from_file_location("release", SOURCE)
        release = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(release)
        source = SOURCE.resolve().parents[1]
        _, entries = release.inventory(source)
        self.assertIn("config/searxng/cn-routing-candidate.yml", release.REQUIRED)
        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory)
            for name, entry in entries.items():
                release.copy(source / entry["source"], stage / name)
            probe = stage / "scripts/searxng-route-probe.py"
            settings = stage / "fixture.json"
            settings.write_text('{"engines":[{"name":"chinaso news","disabled":false}]}')

            def run_probe(*args):
                result = subprocess.run([sys.executable, "-I", "-B", probe, *args],
                                        cwd=stage, capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                return json.loads(result.stdout)

            self.assertEqual(run_probe("baseline-plan", "--query-id", "q008")["mode"], "offline")
            proposal = run_probe("candidate", "--isolated-dir", stage, "--settings", settings)
            self.assertEqual(proposal["overlay"]["engines"], [{"name": "chinaso news", "proxies": {}}])

    def test_offline_provider_gate_and_entrypoint_are_required_release_files(self):
        module = ast.parse(SOURCE.read_text())
        required = next(node.value for node in module.body if isinstance(node, ast.Assign)
                        and any(isinstance(target, ast.Name) and target.id == "REQUIRED"
                                for target in node.targets))
        names = {node.value for node in ast.walk(required)
                 if isinstance(node, ast.Constant) and isinstance(node.value, str)}
        self.assertIn("scripts/provider-release-gate.mjs", names)
        self.assertIn("scripts/provider-release-gate.sh", names)
        self.assertIn("runtime/gateway/provider-month.mjs", names)

    def test_frozen_route_probe_baseline_is_required_in_release_inventory(self):
        module = ast.parse(SOURCE.read_text())
        required = next(node.value for node in module.body if isinstance(node, ast.Assign)
                        and any(isinstance(target, ast.Name) and target.id == "REQUIRED"
                                for target in node.targets))
        names = {node.value for node in ast.walk(required)
                 if isinstance(node, ast.Constant) and isinstance(node.value, str)}
        self.assertIn("eval/spec82-p0-baseline-20261028/test-queries.json", names)


if __name__ == "__main__":
    result = unittest.main(exit=False).result
    if os.environ.get("WAG_PROBE_REAL") == "1" and (not result.testsRun or result.skipped):
        sys.exit("explicit browser acceptance requires a nonempty run with no skipped tests")
    sys.exit(not result.wasSuccessful())
