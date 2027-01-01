"""Release CLI acceptance seam; every host/dependency command is a temp-root stub."""
import json
import os
from pathlib import Path
import runpy
import shutil
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

SOURCE = Path(__file__).resolve().parents[1]


class DiagnosticTests(unittest.TestCase):
    def test_activation_capacity_uses_only_the_successful_local_check(self):
        scope = runpy.run_path(str(SOURCE / "scripts/release.py"))
        redact = runpy.run_path(str(SOURCE / "scripts/healthcheck-diagnostics.py"))["dependencies"]
        config = dict(name="searxng_config", ok=True, general_default_count=1, release_minimum_engines=2,
                      message="private-output")
        search = dict(name="searxng_search", diagnostic="evidence_unknown")
        state = {}
        def check(deps, fail=False):
            def probe(*args, diagnostics, **kwargs):
                data = dict(layer="gateway-ready", ok=True, core_ok=True, dependencies=deps)
                scope["record_diagnostics"](json.dumps(data).encode(), b"", diagnostics)
                if fail:
                    raise scope["ReleaseError"]("failed")
            with patch.dict(scope["check_activation_core"].__globals__, run=probe):
                scope["check_activation_core"]("health", {}, 2, state)

        for count in (0, 1, 2, 3):
            check(redact([search, dict(config, general_default_count=count)]))
            self.assertEqual(state["activation_capacity"], dict(general_default_count=count,
                             release_minimum_engines=2, shortfall=max(0, 2-count)))
            self.assertEqual(state["readiness_diagnostics"][-1]["search_diagnostic"], "evidence_unknown")
        with self.assertRaises(scope["ReleaseError"]):
            check([config], fail=True)
        self.assertNotIn("activation_capacity", state)
        for deps in ([], [config, config], [dict(config, ok=False)], [dict(config, name="egress_proxy")],
                     [dict(config, release_minimum_engines=0)], [dict(config, release_minimum_engines=True)]):
            check(deps)
            self.assertNotIn("activation_capacity", state)
        for value in (True, -1, 65536, 1.5, "private-output", None):
            check([dict(config, general_default_count=value)])
            self.assertNotIn("activation_capacity", state)
        self.assertNotIn("private-output", json.dumps(state))

    def test_search_diagnostics_are_bounded_at_both_steps(self):
        redact = runpy.run_path(str(SOURCE / "scripts/healthcheck-diagnostics.py"))["dependencies"]
        record = runpy.run_path(str(SOURCE / "scripts/release.py"))["record_diagnostics"]
        for name, value, keep in [
            ("searxng_search", "empty_with_responses", True),
            ("searxng_search", "evidence_expired", True),
            ("searxng_search", "private-output", False),
            ("searxng_search", ["private-output"], False),
            ("egress_proxy", "evidence_expired", False),
        ]:
            raw = [{"name": name, "diagnostic": value}]
            clean = redact(raw)
            self.assertEqual("diagnostic" in clean[0], keep)
            for deps in (raw, clean):
                records = []
                record(json.dumps({"layer": "gateway-ready", "dependencies": deps}).encode(), b"", records)
                expected = {"layer": "gateway-ready"}
                if keep:
                    expected["search_diagnostic"] = value
                self.assertEqual(records, [expected])


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="wag-release-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.source = self.base / "source"
        self.root = self.base / "target"
        self.units = self.base / "units"
        self.bin = self.base / "bin"
        self.effects = self.base / "effects"
        self.bin.mkdir()
        self.root.mkdir()
        self.units.mkdir()
        files = subprocess.check_output(["git", "-C", str(SOURCE), "ls-files"], text=True).splitlines()
        # Include the candidate implementation before it has been committed.
        files += [name for name in ("scripts/release.py", "scripts/searxng-overlay.py", "proxy/public-address.mjs",
                                    "scripts/provider-canary.mjs", "gateway/local-index.mjs") if (SOURCE / name).exists()]
        for name in set(files):
            file = SOURCE / name
            if file.is_file():
                dest = self.source / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(file, dest)
        for folder, package, version in (("gateway", "express", "5.1.0"),
):
            manifest = {"name": "fixture", "version": "1.0.0", "dependencies": {package: version}}
            (self.source / folder / "package.json").write_text(json.dumps(manifest))
            lock = {"lockfileVersion": 3, "packages": {"": manifest,
                    "node_modules/" + package: {"version": version}}}
            (self.source / folder / "package-lock.json").write_text(json.dumps(lock))
        (self.source / "config/crawl4ai-requirements.lock").write_text("Crawl4AI==0.9.2\nfastapi==0.141.1\nuvicorn==0.52.4\nplaywright==1.62.0\n")
        # The fixture has a reviewed revision, without touching the working repo.
        subprocess.run(["git", "init", "-q", str(self.source)], check=True)
        subprocess.run(["git", "-C", str(self.source), "add", "."], check=True)
        subprocess.run(["git", "-C", str(self.source), "-c", "user.name=Fixture", "-c",
                        "user.email=fixture@example.invalid", "commit", "-qm", "Fixture\n\nCo-Authored-By: Claude Code <noreply@anthropic.com>"], check=True)
        self.stub("systemctl", '''printf 'service %s\n' "$*" >> "$TEST_EFFECTS"
if [[ "$1" == stop && "${FAIL_STOP_UNIT:-}" == "${2:-}" ]]; then printf 'dummy-sensitive-output' >&2; exit 1; fi
if [[ "${FAIL_ACTION:-}" == "$1" && "${FAIL_ACTION_UNIT:-}" == "${2:-}" ]]; then printf 'dummy-sensitive-output' >&2; exit 1; fi
for unit in "${@:2}"; do
  [[ "$unit" != --* ]] || continue
  if [[ " ${ABSENT_UNIT:-} ${ABSENT_UNITS:-} " == *" $unit "* && ! -e "$TEST_UNIT_DIR/$unit" ]]; then
    case "$1" in
      is-active) printf 'inactive\n'; exit 3;;
      is-enabled) printf 'not-found\n'; exit 1;;
      stop|start|restart) printf 'Unit %s not loaded\n' "$unit" >&2; exit 5;;
      disable|enable) printf 'Unit file %s does not exist\n' "$unit" >&2; exit 1;;
      mask) ln -s /dev/null "$TEST_UNIT_DIR/$unit";;
    esac
  fi
  if [[ "${REQUIRE_UNIT_FILES:-}" == 1 && ! -e "$TEST_UNIT_DIR/$unit" ]]; then
    case "$1" in enable) exit 1;; start|restart) exit 5;; esac
  fi
done
if [[ "$1" == stop && "${NOT_LOADED_UNIT:-}" == "${2:-}" ]]; then exit 5; fi
case "$1" in
  is-active) if [[ "${PRIOR_ACTIVE_UNIT:-}" == "$2" ]]; then printf 'active\n'; else printf 'inactive\n'; exit 3; fi;;
  is-enabled)
    if [[ "${PRIOR_ENABLED_UNIT:-}" == "$2" ]]; then
      printf '%s\n' "$PRIOR_ENABLED_STATE"
      case "$PRIOR_ENABLED_STATE" in disabled|masked|masked-runtime|not-found) exit 1;; esac
    elif [[ -L "$TEST_UNIT_DIR/$2" && "$(readlink "$TEST_UNIT_DIR/$2")" == /dev/null ]]; then printf 'masked\n'; exit 1;
    else printf 'disabled\n'; exit 1;
    fi;;
esac
if [[ "${FAIL_SERVICE:-}" == 1 && "$1" == restart ]]; then exit 9; fi
if [[ "${FAIL_RESTORE:-}" == 1 && "$1" == stop ]]; then printf 'dummy-sensitive-output' >&2; exit 9; fi
# systemctl disable can remove the top-level link as well as wants links.
if [[ "$1" == disable ]]; then rm -f -- "$TEST_UNIT_DIR/$2"; fi''')
        self.stub("python3", '''case " $* " in
  *"searxng-ledger-maintenance.py --action terminated-sender "*)
    printf 'maintenance-called\\n' >> "$TEST_EFFECTS"
    printf '%s\\n' "$TEST_MAINTENANCE_RESULT"
    exit "${TEST_MAINTENANCE_CODE:-1}"
    ;;
  *"searxng-protection-state.py check-admission "*)
    [[ "${TEST_RECOVERY_READY:-}" == 1 ]] || exit 1
    printf '%s\\n' "$TEST_RECOVERY_RESULT"
    exit 0
    ;;
esac
exec /usr/bin/python3 "$@"''')
        self.stub("install", '''for arg in "$@"; do
  if [[ "$arg" == /* && "$arg" != "$TEST_BASE/"* ]]; then exit 91; fi
done
exec /usr/bin/install "$@"''')
        self.stub("npm", '''printf 'npm %s\n' "$*" >> "$TEST_EFFECTS"
[[ "${FAIL_INSTALL:-}" != 1 ]] || exit 9
exec /usr/bin/python3 "$TEST_NPM" "$@"''')
        npm_helper = self.base / "npm.py"
        npm_helper.write_text('''import json, pathlib, sys
args = sys.argv[1:]
if args == ['--version']:
    print('10.9.0'); sys.exit()
assert args[0] == 'ci' and '--omit=dev' in args and '--ignore-scripts' in args
root = pathlib.Path(args[args.index('--prefix') + 1])
import os, shutil
if os.environ.get('TEST_REAL_GATEWAY_PACKAGES') and root.name == 'gateway':
    shutil.copytree(os.environ['TEST_REAL_GATEWAY_PACKAGES'], root / 'node_modules')
    sys.exit()
for name, item in json.loads((root / 'package-lock.json').read_text())['packages'].items():
    if not name: continue
    file = root / name / 'package.json'
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps({'name': name.split('node_modules/')[-1], 'version': item['version']}))
''')
        self.stub("fixture-python", '''if [[ "$*" == '--version' ]]; then printf 'Python 3.12.3\n'; exit; fi
[[ "$1" == -m && "$2" == venv ]] || exit 91
mkdir -p "$3/bin"
cp "$TEST_BIN/pip" "$3/bin/pip"
cp "$TEST_BIN/venv-python" "$3/bin/python"''')
        self.stub("pip", '''printf 'pip %s\n' "$*" >> "$TEST_EFFECTS"
case "$1" in
 install) [[ "$*" == *--no-deps* && "$*" == *--requirement* && "${FAIL_PIP:-}" != 1 ]];;
 check) exit 0;;
 list) printf '[{"name":"Crawl4AI","version":"0.9.2"},{"name":"fastapi","version":"0.141.1"},{"name":"uvicorn","version":"0.52.4"},{"name":"playwright","version":"1.62.0"}]\n';;
 *) exit 91;;
esac''')
        self.stub("venv-python", '''if [[ "$*" == '--version' ]]; then printf 'Python 3.12.3\n'; else printf '["%s"]\n' "$TEST_BROWSER"; fi''')
        self.stub("health", '''printf 'health %s\n' "$*" >> "$TEST_EFFECTS"
if [[ "$*" == --core-only ]]; then
  if [[ "${HEALTH_TIMEOUT:-}" == 1 ]]; then sleep 2; fi
  if [[ "${INTERRUPT:-}" == 1 ]]; then kill -TERM "$PPID"; exit 9; fi
  if [[ "${CRASH:-}" == 1 ]]; then kill -KILL "$PPID"; exit 9; fi
  if [[ "${INTERRUPT_ONCE:-}" == 1 && ! -f "$TEST_EFFECTS.interrupted" ]]; then touch "$TEST_EFFECTS.interrupted"; kill -TERM "$PPID"; exit 0; fi
  if [[ "${FAIL_CORE:-}" == 1 ]]; then printf '%s\n' '{"layer":"gateway-ready","ok":false,"error":{"kind":"core_failure","message":"dummy-sensitive-output"},"authorization":"dummy-sensitive-output"}' >&2; exit 1; fi
else [[ "${FAIL_PUBLIC:-}" != 1 ]]; fi''')
        node = self.root / "runtime/node/bin/node"
        node.parent.mkdir(parents=True)
        actual_node = os.environ.get("WAG_TEST_NODE") or shutil.which("node")
        node.write_text('#!/usr/bin/env bash\nif [[ "$*" == --version ]]; then printf "v22.23.2\\n"; fi\n'
                        'if [[ "$1" == */provider-release-gate.mjs ]]; then exec '
                        + shlex.quote(str(Path(actual_node).resolve())) + ' "$@"; fi\n')
        node.chmod(0o755)
        browser = self.root / "runtime/playwright-browsers/chromium-1237/chrome-linux64/chrome"
        browser.parent.mkdir(parents=True)
        browser.write_text('#!/usr/bin/env bash\nprintf "Chromium 148.0.0\\n"\n')
        browser.chmod(0o755)
        secrets = self.root / "secrets"
        secrets.mkdir()
        (secrets / "gateway.env").write_text("GATEWAY_BIND_HOST=127.0.0.1\nGATEWAY_TOKEN=dummy-preserve-credential\n")
        (secrets / "crawl4ai.env").write_text("CRAWL4AI_TOKEN=dummy-preserve-credential\n")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("WAG_", "GATEWAY_", "CRAWL4AI_"))}
        self.env.update(PATH=str(self.bin) + os.pathsep + os.environ["PATH"],
                        # Hosts running SearXNG have a real uWSGI configuration.
                        # Only rotation tests install a native fixture and override this path.
                        WAG_UWSGI_CONFIG=str(self.base / "searxng/fixture-uwsgi.ini"),
                        WAG_RELEASE_NPM=str(self.bin / "npm"), WAG_RELEASE_PYTHON=str(self.bin / "fixture-python"),
                        WAG_RELEASE_HEALTHCHECK=str(self.bin / "health"),
                        TEST_BASE=str(self.base), TEST_EFFECTS=str(self.effects), TEST_NPM=str(npm_helper), TEST_BIN=str(self.bin),
                        TEST_BROWSER=str(browser), TEST_UNIT_DIR=str(self.units), WAG_RELEASE_ATTEMPTS="2", WAG_RELEASE_DELAY="0",
                         WAG_OVERLAY_ATTEMPTS="1", WAG_OVERLAY_DELAY="0", WAG_RELEASE_READY_SECONDS="60")

    def stub(self, name, body):
        file = self.bin / name
        file.write_text("#!/usr/bin/env bash\nset -euo pipefail\n" + body + "\n", newline="\n")
        file.chmod(0o755)

    def command(self, *args, **env):
        return subprocess.run(["bash", str(SOURCE / "scripts/deploy.sh"), *map(str, args)],
                              env={**self.env, **env}, capture_output=True, text=True, timeout=120)

    def prepare(self, **env):
        result = self.command("prepare", self.source, "--target", self.root, "--units", self.units, **env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return Path(json.loads(result.stdout)["transaction"])

    def test_native_source_revision_gate_requires_exact_pair_before_registry_switch(self):
        import runpy
        release = runpy.run_path(str(SOURCE / "scripts/release.py"))
        previous = {"config_digest": "c" * 64, "registry_digest": "b" * 64,
                    "manifest": "/prior/review.json", "manifest_sha256": "1" * 64}
        replacement = {"config_digest": "c" * 64, "registry_digest": "d" * 64,
                       "manifest": str(self.base / "replacement.json"), "manifest_sha256": "2" * 64}
        Path(replacement["manifest"]).write_text(json.dumps({"python_executable": str(Path(sys.executable).resolve())}))
        valid = json.dumps({"verified": True, "old_registry_digest": "b" * 64,
                            "new_registry_digest": "d" * 64, "engines": ["bing", "yandex"]})
        native_check = Mock(return_value=(valid, ""))
        with patch.dict(release["verify_artifact_registry_transition"].__globals__, run=native_check):
            release["verify_artifact_registry_transition"](previous, replacement, self.source)
        argv = native_check.call_args.args[0]
        self.assertIn("check-source-revision", argv)
        self.assertIn("--prior-manifest-digest", argv)
        self.assertIn("/prior/review.json", argv)

    def test_route_revision_requires_exact_chinaso_only_receipt(self):
        import runpy
        release = runpy.run_path(str(SOURCE / "scripts/release.py"))
        previous = {"registry_digest": "05943269d830f6e3e23376dc79ecec58c884886aedbf75a2a69f2dba06935637",
                    "config_digest": "a3c74f673a20630d1ab7ea1f62ff82d22fc20eef8f9259620fdb3d2ddf1f0cc1",
                    "manifest": "/prior/review.json", "manifest_sha256": "1" * 64}
        replacement = {"registry_digest": "f3417f53ba154b0061afe75566f3204e1110509a19f6e33cc7efd3b6c77f5a5c",
                       "config_digest": "590ff80598f65ed58165e8388e4b3f155d52f87031dc5fd65a5d77e2314aa8bb"}
        replacement["manifest"] = str(self.base / "replacement.json")
        replacement["manifest_sha256"] = "2" * 64
        Path(replacement["manifest"]).write_text(json.dumps({"python_executable": str(Path(sys.executable).resolve())}))
        for engines in (["chinaso news"], ["bing", "chinaso news"], ["yandex"]):
            receipt = json.dumps({"verified": True, "old_registry_digest": previous["registry_digest"],
                                  "new_registry_digest": replacement["registry_digest"], "engines": engines})
            with self.subTest(engines=engines), patch.dict(
                    release["verify_artifact_registry_transition"].__globals__, run=Mock(return_value=(receipt, ""))):
                if engines == ["chinaso news"]:
                    release["verify_artifact_registry_transition"](previous, replacement, self.source)
                else:
                    with self.assertRaisesRegex(release["ReleaseError"], "source revision validation"):
                        release["verify_artifact_registry_transition"](previous, replacement, self.source)

    def test_native_source_revision_gate_rejects_unverified_or_config_changes(self):
        import runpy
        release = runpy.run_path(str(SOURCE / "scripts/release.py"))
        previous = {"config_digest": "c" * 64, "registry_digest": "b" * 64,
                    "manifest": "/prior/review.json", "manifest_sha256": "1" * 64}
        replacement = {"config_digest": "c" * 64, "registry_digest": "d" * 64,
                       "manifest": str(self.base / "replacement.json"), "manifest_sha256": "2" * 64}
        Path(replacement["manifest"]).write_text(json.dumps({"python_executable": str(Path(sys.executable).resolve())}))
        invalid = json.dumps({"verified": True, "old_registry_digest": "b" * 64,
                              "new_registry_digest": "e" * 64, "engines": ["bing"]})
        with patch.dict(release["verify_artifact_registry_transition"].__globals__,
                        run=Mock(return_value=(invalid, ""))):
            with self.assertRaisesRegex(release["ReleaseError"], "source revision validation"):
                release["verify_artifact_registry_transition"](previous, replacement, self.source)
        replacement["config_digest"] = "f" * 64
        with self.assertRaisesRegex(release["ReleaseError"], "cannot change configuration"):
            release["verify_artifact_registry_transition"](previous, replacement, self.source)

    def test_startup_recovery_rejects_existing_claims_and_other_failures(self):
        import runpy
        import sqlite3
        release = runpy.run_path(str(SOURCE / "scripts/release.py"))
        verify = release["verify_unclaimed_startup"]
        previous, replacement = [dict(registry_digest=r, config_digest=c)
                                 for r, c in (release["CHINASO_ROUTE"][1], release["IMAGE_TARGET"])]
        state = {"failure_stage": "native_start"}
        for row in (None, "other", "attempt"):
            db = sqlite3.connect(":memory:")
            db.execute("CREATE TABLE release_checks (release_id TEXT)")
            if row:
                db.execute("INSERT INTO release_checks VALUES (?)", (row,))
            with patch.object(sqlite3, "connect", return_value=db) as connect:
                if row == "attempt":
                    with self.assertRaises(release["ReleaseError"]):
                        verify(state, previous, replacement, "attempt")
                else:
                    verify(state, previous, replacement, "attempt")
                connect.assert_called_once_with("file:/var/lib/wag-route-probe/ledger.sqlite?mode=ro", uri=True)
        with patch.object(sqlite3, "connect", side_effect=sqlite3.OperationalError("private path")):
            with self.assertRaisesRegex(release["ReleaseError"], "^startup claim audit unavailable; sender holds retained$"):
                verify(state, previous, replacement, "attempt")
        with self.assertRaises(release["ReleaseError"]):
            verify({}, previous, replacement, "attempt")
        with self.assertRaises(release["ReleaseError"]):
            verify(state, replacement, previous, "attempt")

    def test_cold_start_timeout_only_applies_to_runtime_proof(self):
        prove = runpy.run_path(str(SOURCE / "scripts/release.py"))["prove_native"]
        binding = dict(manifest="/fixture/review.json", manifest_sha256="a" * 64)
        runner = Mock()
        with patch.dict(prove.__globals__, run=runner):
            prove(binding)
            self.assertEqual(runner.call_args.kwargs["timeout"], 150)
            prove(binding, "prove-rollback-settings", self.base)
            self.assertEqual(runner.call_args.kwargs["timeout"], 60)

    def test_image_revision_receipt_requires_exact_added_engines(self):
        import runpy
        release = runpy.run_path(str(SOURCE / "scripts/release.py"))
        verify = release["verify_artifact_registry_transition"]
        pair = (("prior", "before"), ("candidate", "after"))
        old, new = [dict(registry_digest=r, config_digest=c, manifest=str(self.base / (r + ".json")),
                         manifest_sha256="a" * 64) for r, c in pair]
        Path(new["manifest"]).write_text(json.dumps({"python_executable": str(Path(sys.executable).resolve())}))
        with patch.dict(release["REVIEWED_IMAGE_ADDITIONS"], {pair: ("demo images",)}):
            for engines in (["demo images"], ["other"], ["demo images", "bing"]):
                receipt = json.dumps(dict(verified=True, old_registry_digest="prior",
                                          new_registry_digest="candidate", engines=engines))
                with patch.dict(verify.__globals__, run=Mock(return_value=(receipt, ""))):
                    if engines == ["demo images"]:
                        verify(old, new, self.source)
                    else:
                        with self.assertRaises(release["ReleaseError"]):
                            verify(old, new, self.source)

    def test_chinaso_route_transition_requires_reviewed_config_pair(self):
        import runpy
        release = runpy.run_path(str(SOURCE / "scripts/release.py"))
        transition = release["chinaso_route_transition"]
        old_registry = "05943269d830f6e3e23376dc79ecec58c884886aedbf75a2a69f2dba06935637"
        old_config = "a3c74f673a20630d1ab7ea1f62ff82d22fc20eef8f9259620fdb3d2ddf1f0cc1"
        new_registry = "f3417f53ba154b0061afe75566f3204e1110509a19f6e33cc7efd3b6c77f5a5c"
        new_config = "590ff80598f65ed58165e8388e4b3f155d52f87031dc5fd65a5d77e2314aa8bb"
        previous = {"registry_digest": old_registry, "config_digest": old_config}
        candidate = {"registry_digest": new_registry, "config_digest": new_config}
        self.assertTrue(transition(previous, candidate))
        self.assertTrue(transition(candidate, previous))
        unchanged = dict(previous)
        self.assertFalse(transition(previous, unchanged))
        for changed in (dict(candidate, config_digest="a" * 64),
                        dict(candidate, registry_digest="b" * 64)):
            with self.subTest(changed=changed), self.assertRaisesRegex(
                    release["ReleaseError"], "cannot change configuration"):
                transition(previous, changed)

    def test_same_registry_artifact_rotation_does_not_need_source_revision(self):
        import runpy
        release = runpy.run_path(str(SOURCE / "scripts/release.py"))
        previous = {"config_digest": "c" * 64, "registry_digest": "b" * 64}
        replacement = {"config_digest": "c" * 64, "registry_digest": "b" * 64}
        with patch.dict(release["verify_artifact_registry_transition"].__globals__,
                        run=Mock(side_effect=AssertionError("unexpected native call"))):
            release["verify_artifact_registry_transition"](previous, replacement, self.source)

    def test_prepare_binds_external_protection_manifest_without_copying_it(self):
        import hashlib
        manifest = self.base / "approved-protection.json"
        value = {"schema": "wag.protection-artifact.v2", "contract": "wag.outbound.v2", "mode": "production",
                 "module_root": "/opt/wag-searxng/artifacts/" + "a" * 64 + "/runtime",
                 "artifact_digest": "a" * 64, "registry_digest": "b" * 64, "config_digest": "c" * 64}
        manifest.write_text(json.dumps(value))
        with (self.root / "secrets/gateway.env").open("a") as env:
            env.write("WAG_PROTECTION_MANIFEST=" + str(manifest) + "\n")
            env.write("WAG_PROTECTION_MANIFEST_SHA256=" + hashlib.sha256(manifest.read_bytes()).hexdigest() + "\n")
        result = self.command("prepare", self.source, "--target", self.root, "--units", self.units,
                              "--protection-manifest", manifest)
        self.assertEqual(result.returncode, 0, result.stderr)
        path = Path(json.loads(result.stdout)["transaction"])
        state = json.loads((path / "state.json").read_bytes())
        self.assertEqual(state["protection"], {"manifest": str(manifest),
            "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
            **{key: value[key] for key in ("artifact_digest", "registry_digest", "config_digest")}})
        self.assertFalse(list(path.rglob(manifest.name)))
        provenance = json.loads((path / "provenance.json").read_bytes())
        self.assertEqual(provenance["protection"], state["protection"])
        self.assertEqual(provenance["verified_cli_pin"], ["snapshot", "consume-release-ingress"])

    def test_prepare_rejects_source_overlay_as_live_settings_before_staging(self):
        overlay = self.source / "config/searxng/settings-overlay.yml"
        original = overlay.read_bytes()
        result = self.command("prepare", self.source, "--target", self.root, "--units", self.units,
                              "--searxng-settings", overlay)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("live SearXNG settings must be external", result.stderr)
        self.assertEqual(overlay.read_bytes(), original)
        self.assertFalse((self.root / ".release-pending").exists())

    def test_protected_activation_requires_coordinated_native_settings(self):
        import hashlib
        manifest = self.base / "approved-protection.json"
        value = {"schema": "wag.protection-artifact.v2", "contract": "wag.outbound.v2", "mode": "production",
                 "module_root": "/opt/wag-searxng/artifacts/" + "a" * 64 + "/runtime",
                 "artifact_digest": "a" * 64, "registry_digest": "b" * 64, "config_digest": "c" * 64}
        manifest.write_text(json.dumps(value))
        with (self.root / "secrets/gateway.env").open("a") as env:
            env.write("WAG_PROTECTION_MANIFEST=" + str(manifest) + "\n")
            env.write("WAG_PROTECTION_MANIFEST_SHA256=" + hashlib.sha256(manifest.read_bytes()).hexdigest() + "\n")
        result = self.command("prepare", self.source, "--target", self.root, "--units", self.units,
                              "--protection-manifest", manifest)
        self.assertEqual(result.returncode, 0, result.stderr)
        tx = Path(json.loads(result.stdout)["transaction"])
        result = self.command("activate", tx)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("coordinated native settings", result.stderr)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["status"], "prepared")
        self.assertTrue((self.root / ".release-pending").is_file())

    def test_protected_activation_rejects_existing_rollback_hold_before_mutation(self):
        manifest = self.protected_overlay_fixture()
        result = self.command("prepare", self.source, "--target", self.root, "--units", self.units,
                              "--searxng-settings", self.settings, "--protection-manifest", manifest)
        self.assertEqual(result.returncode, 0, result.stderr)
        tx = Path(json.loads(result.stdout)["transaction"])
        hold = self.units / "searxng.service.d" / "90-wag-protection-rollback.conf"
        hold.parent.mkdir(parents=True)
        hold.write_text("[Unit]\nConditionPathExists=!/\n")
        result = self.command("activate", tx)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("rollback hold", result.stderr)
        self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "prepared")
        self.assertTrue((self.root / ".release-pending").is_file())
        self.assertNotIn("service stop", self.effects.read_text())

    def test_binding_rejects_unpinned_production_module_root(self):
        release = runpy.run_path(str(SOURCE / "scripts/release.py"))
        manifest = self.protected_overlay_fixture()
        value = json.loads(manifest.read_bytes())
        base = "/opt/wag-searxng/artifacts/"
        for suffix in (None, "latest/runtime", "a" * 40 + "/runtime", "b" * 64 + "/runtime",
                       "a" * 64, "a" * 64 + "/../other", "a" * 64 + "//runtime"):
            with self.subTest(suffix=suffix):
                value["module_root"] = base + suffix if suffix else None
                manifest.write_text(json.dumps(value))
                with self.assertRaisesRegex(release["ReleaseError"], "module root"):
                    release["protection_binding"](manifest, mode="production")

    def test_new_coordinator_refuses_legacy_source_without_cli_pin_enforcement(self):
        manifest = self.protected_overlay_fixture()
        cli = self.source / "scripts/searxng-protection-state.py"
        cli.write_text("import sys\nprint('{\"error\":true,\"reason\":\"import_error\"}')\nsys.exit(1)\n")
        subprocess.run(["git", "-C", str(self.source), "add", str(cli)], check=True)
        subprocess.run(["git", "-C", str(self.source), "-c", "user.name=Fixture", "-c",
                        "user.email=fixture@example.invalid", "commit", "-qm", "Legacy path-only CLI"], check=True)
        result = self.command("prepare", self.source, "--target", self.root, "--units", self.units,
                              "--protection-manifest", manifest)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / ".release-pending").exists())

    def test_protected_prepare_refuses_cli_with_only_snapshot_pin_enforcement(self):
        manifest = self.protected_overlay_fixture()
        cli = self.source / "scripts/searxng-protection-state.py"
        cli.write_text('''import sys
if sys.argv[1] == "consume-release-ingress":
    print('{"error":true,"reason":"import_error"}')
    sys.exit(1)

''' + cli.read_text())
        subprocess.run(["git", "-C", str(self.source), "add", str(cli)], check=True)
        subprocess.run(["git", "-C", str(self.source), "-c", "user.name=Fixture", "-c",
                        "user.email=fixture@example.invalid", "commit", "-qm", "Legacy ingress CLI"], check=True)
        result = self.command("prepare", self.source, "--target", self.root, "--units", self.units,
                              "--protection-manifest", manifest)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stderr)["error"], "gateway CLI does not enforce the manifest binding")
        self.assertFalse((self.root / ".release-pending").exists())

    def test_protected_prepare_refuses_reformatted_manifest_with_old_gateway_pin(self):
        manifest = self.protected_overlay_fixture()
        manifest.write_bytes(manifest.read_bytes() + b"\n")
        result = self.command("prepare", self.source, "--target", self.root, "--units", self.units,
                              "--protection-manifest", manifest)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / ".release-pending").exists())

    def test_protected_activation_refuses_reformatted_manifest_after_prepare(self):
        manifest = self.protected_overlay_fixture()
        result = self.command("prepare", self.source, "--target", self.root, "--units", self.units,
                              "--protection-manifest", manifest)
        self.assertEqual(result.returncode, 0, result.stderr)
        tx = Path(json.loads(result.stdout)["transaction"])
        manifest.write_bytes(manifest.read_bytes() + b"\n")
        self.assertNotEqual(self.command("activate", tx).returncode, 0)
        self.assertFalse((self.root / ".release-current").exists())

    def test_protected_commit_refuses_gateway_pin_drift(self):
        manifest = self.protected_overlay_fixture()
        result = self.command("prepare", self.source, "--target", self.root, "--units", self.units,
                              "--protection-manifest", manifest, "--searxng-settings", self.settings)
        self.assertEqual(result.returncode, 0, result.stderr)
        tx = Path(json.loads(result.stdout)["transaction"])
        activated = self.command("activate", tx)
        self.assertEqual(activated.returncode, 0, activated.stderr)
        with (self.root / "secrets/gateway.env").open("a") as env:
            env.write("WAG_PROTECTION_MANIFEST_SHA256=" + "f" * 64 + "\n")
        self.assertNotEqual(self.command("commit", tx).returncode, 0)
        self.assertFalse((self.root / ".release-current").exists())

    def overlay_fixture(self):
        self.settings = self.base / "searxng" / "settings.yml"
        self.settings.parent.mkdir()
        self.settings.write_text('''# Preserve exact bytes on restoration.
server:
  secret_key: dummy-settings-secret
outgoing:
  proxies:
    all://: [http://dummy-user:dummy-password@127.0.0.1:7999]
  unrelated: keep
engines:
  - name: google
    engine: operator-google-backend
    disabled: true
    api_key: dummy-engine-secret
  - name: operator-engine
    engine: custom
    disabled: false
''')
        self.settings.chmod(0o640)
        self.stub("ss", "printf 'LISTEN 0 128 127.0.0.1:8801 0.0.0.0:*\\n'")
        self.stub("curl", '''out=""
config=0
while (($#)); do
  case "$1" in
    --output) out="$2"; shift 2;;
    */config) config=1; shift;;
    */search*) exit 19;;
    *) shift;;
  esac
done
[[ "$config" == 1 ]] || exit 20
if [[ "${FAIL_CONFIG_ONCE:-}" == 1 && ! -f "$TEST_EFFECTS.config-failed" ]]; then
  touch "$TEST_EFFECTS.config-failed"
  printf '%s\\n' '{"categories":null,"authorization":"dummy-sensitive-output"}' > "$out"
else
  if [[ -n "${TEST_RESTARTED_CONFIG:-}" && -f "$TEST_EFFECTS.native-started" ]]; then
    cp "$TEST_RESTARTED_CONFIG" "$out"
  elif [[ -n "${TEST_PROTECTED_CONFIG:-}" ]]; then
    cp "$TEST_PROTECTED_CONFIG" "$out"
  else
    printf '%s\\n' '{"categories":["general"],"engines":[{"name":"bing"}]}' > "$out"
  fi
fi''')
        self.stub("systemctl", '''printf 'service %s\\n' "$*" >> "$TEST_EFFECTS"
case "$1" in
  is-active) if [[ ( "$2" == searxng.service && "${OVERLAY_INACTIVE:-}" != 1 ) || "$2" == "${PRIOR_ACTIVE_UNIT:-}" ]]; then printf 'active\\n'; else printf 'inactive\\n'; exit 3; fi; exit 0;;
  is-enabled) printf 'disabled\\n'; exit 1;;
esac
if [[ "${FAIL_SERVICE:-}" == 1 && "$1" == restart && "$2" != searxng.service ]]; then exit 9; fi
if [[ "${FAIL_OVERLAY:-}" == 1 && "$1" == restart && "$2" == searxng.service && ! -f "$TEST_EFFECTS.overlay-failed" ]]; then touch "$TEST_EFFECTS.overlay-failed"; printf 'dummy-sensitive-output' >&2; exit 9; fi
if [[ "${INTERRUPT_OVERLAY:-}" == 1 && "$1" == restart && "$2" == searxng.service && ! -f "$TEST_EFFECTS.overlay-interrupted" ]]; then touch "$TEST_EFFECTS.overlay-interrupted"; kill -TERM "$PPID"; exit 9; fi
if [[ "${FAIL_OVERLAY_RESTORE:-}" == 1 && "$1" == restart && "$2" == searxng.service ]]; then printf 'dummy-sensitive-output' >&2; exit 9; fi
if [[ "$1" == start && "$2" == searxng.service ]]; then touch "$TEST_EFFECTS.native-started"; fi
if [[ "$1" == disable ]]; then rm -f -- "$TEST_UNIT_DIR/$2"; fi''')

    def prepare_overlay(self):
        result = self.command("prepare", self.source, "--target", self.root, "--units", self.units,
                              "--searxng-settings", self.settings)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return Path(json.loads(result.stdout)["transaction"])

    def protected_overlay_fixture(self, *, native_fingerprints=None):
        import hashlib
        import yaml
        self.overlay_fixture()
        manifest = self.base / "rollback-manifest.json"
        fingerprints = native_fingerprints if native_fingerprints is not None else {
            "artifact_digest": "a" * 64, "registry_digest": "b" * 64, "config_digest": "c" * 64}
        manifest.write_text(json.dumps({"schema": "wag.protection-artifact.v2", "contract": "wag.outbound.v2",
                                        "mode": "production", "module_root": "/opt/wag-searxng/artifacts/" + fingerprints["artifact_digest"] + "/runtime",
                                        "python_executable": str(self.bin / "python3"), **fingerprints}))
        settings = yaml.safe_load(self.settings.read_text())
        settings["outgoing"]["wag_protection"] = {
            "enabled": True, "root": "/var/lib/wag-route-probe", "artifact_manifest": str(manifest),
        }
        self.settings.write_text(yaml.safe_dump(settings))
        if native_fingerprints is None:
            config = self.base / "protected-config.json"
            config.write_text(json.dumps({"categories": ["general"], "engines": [{"name": "bing"}],
                                          "outbound_protection": {"enabled": True, "version": 2, "admission": "available",
                                                                  "contract": "wag.outbound.v2", "reason": None, **fingerprints}}))
            self.env["TEST_PROTECTED_CONFIG"] = str(config)
        with (self.root / "secrets/gateway.env").open("a") as env:
            env.write("WAG_PROTECTION_MANIFEST=" + str(manifest) + "\n")
            env.write("WAG_PROTECTION_MANIFEST_SHA256=" + hashlib.sha256(manifest.read_bytes()).hexdigest() + "\n")
        check = self.source / "scripts/healthcheck.sh"
        check.write_text('#!/bin/bash\nprintf "rollback core %s\\n" "$*" >> "$TEST_EFFECTS"\n'
                         '[[ "$*" == --core-only && "${FAIL_ROLLBACK_CORE:-}" != 1 ]]\n')
        subprocess.run(["git", "-C", str(self.source), "add", str(check)], check=True)
        subprocess.run(["git", "-C", str(self.source), "-c", "user.name=Fixture", "-c",
                        "user.email=fixture@example.invalid", "commit", "-qm", "Fixture rollback health gate"], check=True)
        return manifest

    def activate_protected(self, manifest):
        result = self.command("prepare", self.source, "--target", self.root, "--units", self.units,
                              "--searxng-settings", self.settings, "--protection-manifest", manifest)
        self.assertEqual(result.returncode, 0, result.stderr)
        tx = Path(json.loads(result.stdout)["transaction"])
        for command in ("activate", "commit"):
            result = self.command(command, tx)
            self.assertEqual(result.returncode, 0, result.stderr)
            if command == "activate":
                self.assertEqual(json.loads(result.stdout)["public_readiness"], "degraded")
                self.assertNotIn("health ", self.effects.read_text().splitlines())
        return tx

    def prepare_protected(self, manifest):
        result = self.command("prepare", self.source, "--target", self.root, "--units", self.units,
                              "--searxng-settings", self.settings, "--protection-manifest", manifest)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return Path(json.loads(result.stdout)["transaction"])

    def activate_held(self, tx):
        self.env["OVERLAY_INACTIVE"] = "1"
        result = self.command("activate-held", tx)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr + self.effects.read_text())
        return result

    def recover_held(self, tx, identifier=41):
        receipt = {"status": "terminated_sender", "recovery_id": identifier, "terminated_count": 1, "senders": "hold"}
        result = self.command("recover-held", tx, "--authorization", "window-test", "--senders-stopped",
                              TEST_MAINTENANCE_RESULT=json.dumps(receipt), TEST_MAINTENANCE_CODE="0")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "activated_held")
        self.assertEqual(report["sender_recovery"], {"outcome": "confirmed", "recovery_id": identifier,
                                                     "terminated_count": 1})
        self.assertNotIn("window-test", (tx / "state.json").read_text())

    def recovery_snapshot(self):
        return json.dumps({"enabled": True, "admission": "available", "descriptor": {
            "version": 2, "contract": "wag.outbound.v2", "artifact_digest": "a" * 64,
            "config_digest": "c" * 64, "registry_digest": "b" * 64,
        }})

    def test_adopt_existing_native_receipt_binds_held_transaction(self):
        manifest = self.protected_overlay_fixture()
        tx = self.prepare_protected(manifest)
        self.activate_held(tx)
        receipt = self.base / "native-recovery.json"
        receipt.write_text(json.dumps({"status": "stale_poison", "recovery_id": 12,
                                       "terminated_count": 0, "senders": "hold"}))
        result = self.command("adopt-recovery", tx, "--receipt", receipt,
                              "--authorization", "window-test", TEST_RECOVERY_READY="1",
                              TEST_RECOVERY_RESULT=self.recovery_snapshot())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["sender_recovery"]["decision"], "stale_poison")
        self.assertEqual(state["sender_recovery"]["recovery_id"], 12)
        self.assertEqual(state["sender_recovery"]["adoption"], "existing_receipt")
        self.assertNotIn("window-test", (tx / "state.json").read_text())
        resumed = self.command("resume", tx, "--recovery-id", "12", TEST_RECOVERY_READY="1",
                               TEST_RECOVERY_RESULT=self.recovery_snapshot())
        self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)

    def test_adopt_existing_native_receipt_rejects_malformed_receipt(self):
        manifest = self.protected_overlay_fixture()
        tx = self.prepare_protected(manifest)
        self.activate_held(tx)
        receipt = self.base / "native-recovery-bad.json"
        receipt.write_text(json.dumps({"status": "stale_poison", "recovery_id": 12,
                                       "terminated_count": 1, "senders": "hold"}))
        result = self.command("adopt-recovery", tx, "--receipt", receipt,
                              "--authorization", "window-test", TEST_RECOVERY_READY="1",
                              TEST_RECOVERY_RESULT=self.recovery_snapshot())
        self.assertNotEqual(result.returncode, 0)
        state = json.loads((tx / "state.json").read_text())
        self.assertNotIn("sender_recovery", state)
        self.assertEqual(state["status"], "activated_held")

    def test_held_activation_waits_for_recovery_snapshot_before_resuming(self):
        manifest = self.protected_overlay_fixture()
        original = self.settings.read_bytes()
        ledger = self.base / "external-ledger"
        ledger.write_bytes(b"unfinished external attempt")
        tx = self.prepare_protected(manifest)
        self.effects.write_text("")

        result = self.activate_held(tx)
        self.assertEqual(json.loads(result.stdout)["status"], "activated_held")
        held_state = json.loads((tx / "state.json").read_text())
        self.assertEqual(held_state["status"], "activated_held")
        self.assertTrue((self.root / ".release-pending").is_file())
        self.assertNotEqual(self.settings.read_bytes(), original)
        self.assertEqual(ledger.read_bytes(), b"unfinished external attempt")
        effects = self.effects.read_text()
        for unit in ("searxng.service", "web-access-gateway.service", "web-access-healthcheck.service",
                     "web-access-healthcheck.timer"):
            self.assertTrue((self.units / (unit + ".d") / "90-wag-protection-rollback.conf").is_file())
            self.assertIn("service stop " + unit, effects)
            self.assertNotIn("service start " + unit, effects)
            self.assertNotIn("service restart " + unit, effects)

        rejected_commit = self.command("commit", tx)
        self.assertNotEqual(rejected_commit.returncode, 0)
        self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "activated_held")

        unbound = self.command("resume", tx, "--recovery-id", "41", TEST_RECOVERY_READY="1",
                               TEST_RECOVERY_RESULT=self.recovery_snapshot())
        self.assertNotEqual(unbound.returncode, 0)
        hold = self.units / "searxng.service.d/90-wag-protection-rollback.conf"
        original_hold = hold.read_bytes()
        hold.write_bytes(b"unexpected")
        incomplete = self.command("recover-held", tx, "--authorization", "window-test", "--senders-stopped")
        self.assertNotEqual(incomplete.returncode, 0)
        self.assertNotIn("maintenance-called", self.effects.read_text())
        hold.write_bytes(original_hold)
        self.recover_held(tx)
        repeated = self.command("recover-held", tx, "--authorization", "other", "--senders-stopped")
        self.assertNotEqual(repeated.returncode, 0)
        self.assertEqual(self.effects.read_text().count("maintenance-called"), 1)
        stale = self.command("resume", tx, "--recovery-id", "4", TEST_RECOVERY_READY="1",
                             TEST_RECOVERY_RESULT=self.recovery_snapshot())
        self.assertNotEqual(stale.returncode, 0)
        journal = tx / "state.json"
        original_journal = journal.read_bytes()
        for field in ("release_id", "manifest_sha256"):
            altered = json.loads(original_journal)
            altered["sender_recovery"][field] = "0" * len(altered["sender_recovery"][field])
            journal.write_text(json.dumps(altered))
            result = self.command("resume", tx, "--recovery-id", "41", TEST_RECOVERY_READY="1",
                                  TEST_RECOVERY_RESULT=self.recovery_snapshot())
            self.assertNotEqual(result.returncode, 0)
        journal.write_bytes(original_journal)
        rejected_resume = self.command("resume", tx, "--recovery-id", "41", TEST_RECOVERY_READY="0")
        self.assertIsNone(json.loads(self.command("status", tx).stdout)["recovery_reference"])
        self.assertNotEqual(rejected_resume.returncode, 0)
        self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "activated_held")
        self.assertFalse(any(" start " in line or " restart " in line for line in self.effects.read_text().splitlines()))

        legacy = json.loads(self.recovery_snapshot())
        del legacy["admission"]
        valid = self.recovery_snapshot()
        for malformed in (json.dumps(legacy), valid.replace('"version": 2', '"version": 2.0'),
                          valid.replace('"admission":', '"admission": "blocked", "admission":'),
                          valid.replace('"version":', '"version": 1, "version":')):
            with self.subTest(snapshot=malformed):
                self.assertNotEqual(malformed, valid)
                result = self.command("resume", tx, "--recovery-id", "41", TEST_RECOVERY_READY="1",
                                      TEST_RECOVERY_RESULT=malformed)
                self.assertNotEqual(result.returncode, 0)
                state = json.loads((tx / "state.json").read_text())
                self.assertEqual(state["status"], "activated_held")
                self.assertNotIn("recovery_id", state)
                self.assertFalse(any(" start " in line or " restart " in line
                                     for line in self.effects.read_text().splitlines()))
        result = self.command("resume", tx, "--recovery-id", "41", TEST_RECOVERY_READY="1",
                              TEST_RECOVERY_RESULT=self.recovery_snapshot())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "activated")
        effects = self.effects.read_text()
        self.assertIn("service start searxng.service", effects)
        self.assertTrue(any(line.startswith("service restart ") and "web-access-gateway.service" in line
                            for line in effects.splitlines()))
        self.assertIn("service start web-access-healthcheck.timer", effects)
        self.assertIn("health --core-only", effects)
        self.assertFalse(list(self.units.rglob("90-wag-protection-rollback.conf")))
        self.assertEqual(ledger.read_bytes(), b"unfinished external attempt")

        result = self.command("commit", tx, TEST_RECOVERY_READY="1", TEST_RECOVERY_RESULT=self.recovery_snapshot())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "committed")

    def test_held_recovery_refusal_or_lost_reply_keeps_compatible_rollback_stopped(self):
        manifest = self.protected_overlay_fixture()
        previous = self.activate_protected(manifest)
        tx = self.prepare_protected(manifest)
        self.activate_held(tx)
        self.effects.write_text("")
        failure = json.dumps({"status": "maintenance_refused", "stage": "session_close",
                              "recovery_reference": 41, "senders": "hold", "schema_version": None})
        args = ("recover-held", tx, "--authorization", "window-test", "--senders-stopped")
        result = self.command(*args, TEST_MAINTENANCE_RESULT=failure, TEST_MAINTENANCE_CODE="2")
        self.assertNotEqual(result.returncode, 0)
        report = json.loads(self.command("status", tx).stdout)
        self.assertEqual(report["sender_recovery"], {"outcome": "unconfirmed", "reason": "maintenance_refused",
                                                     "reconciliation_reference": 41})
        self.assertIsNone(report["recovery_reference"])
        self.assertNotEqual(self.command(*args).returncode, 0)
        self.assertEqual(self.effects.read_text().count("maintenance-called"), 1)
        refused = self.command("resume", tx, "--recovery-id", "41", TEST_RECOVERY_READY="1",
                               TEST_RECOVERY_RESULT=self.recovery_snapshot())
        self.assertNotEqual(refused.returncode, 0)
        result = self.command("abort", tx)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["rollback_target"]["transaction"], str(previous))
        self.assertEqual(state["rollback_readiness"], "held")
        self.assertTrue(list(self.units.rglob("90-wag-protection-rollback.conf")))
        for unit in ("searxng.service", "web-access-gateway.service"):
            self.assertNotIn("service start " + unit, self.effects.read_text())
            self.assertNotIn("service restart " + unit, self.effects.read_text())

    def test_held_maintenance_needs_a_complete_unique_success_receipt(self):
        module = runpy.run_path(str(SOURCE / "scripts/release.py"))
        recover = module["recover_held"]
        manifest = self.base / "manifest.json"
        manifest.write_text(json.dumps({"python_executable": "/approved/python"}))
        tx = self.base / "tx"
        tx.mkdir()
        (self.root / ".release-pending").write_text(str(tx))
        binding = {"manifest": str(manifest), "manifest_sha256": "a" * 64}
        receipt = {"status": "terminated_sender", "recovery_id": 41, "terminated_count": 1, "senders": "hold"}
        cases = [(json.dumps(dict(receipt, **change)), 0) for change in (
            {"recovery_id": True}, {"terminated_count": 0}, {"senders": "active"},
            {"status": "clock_reanchored"}, {"unexpected": "private"})]
        cases += [("", 0), ('{"recovery_id":4,' + json.dumps(receipt)[1:], 0),
                  (json.dumps(receipt), 2), ('{"status":"no_unfinished_attempt"}', 2),
                  ('{"status":"lock_busy"}', 2), subprocess.TimeoutExpired("private", 2)]
        for response in cases:
            with self.subTest(response=response):
                state = {"status": "activated_held", "release_id": "b" * 32, "protection": binding,
                         "searxng": {"active": False}, "inventory": ["scripts/searxng-ledger-maintenance.py",
                                                                     "scripts/searxng-protection-state.py"]}
                def invoke(*args, **kwargs):
                    saved = json.loads((tx / "state.json").read_text())
                    self.assertEqual(saved["sender_recovery"]["outcome"], "unconfirmed")
                    if isinstance(response, Exception):
                        raise response
                    return response
                with patch.dict(recover.__globals__, run=invoke, require_sender_holds=Mock(), verify=Mock(),
                                validate_candidate=Mock(), overlay_command=Mock(return_value=state["searxng"])):
                    with self.assertRaises((module["ReleaseError"], subprocess.TimeoutExpired)):
                        recover(tx, state, self.root, self.units, "window-test")
                    saved = json.loads((tx / "state.json").read_text())
                    self.assertNotIn("recovery_id", saved["sender_recovery"])
                    self.assertEqual(saved["status"], "activated_held")
                    if not isinstance(response, Exception) and response[0] in (
                            '{"status":"no_unfinished_attempt"}', '{"status":"lock_busy"}'):
                        self.assertEqual(saved["sender_recovery"]["outcome"], "refused")
                        self.assertEqual(saved["sender_recovery"]["reason"], json.loads(response[0])["status"])
                    else:
                        self.assertEqual(saved["sender_recovery"]["outcome"], "unconfirmed")
                    self.assertNotIn("private", str(saved))
                    with self.assertRaises(module["ReleaseError"]):
                        recover(tx, saved, self.root, self.units, "window-test")

    def test_held_resume_failure_restores_with_senders_held(self):
        manifest = self.protected_overlay_fixture()
        original = self.settings.read_bytes()
        tx = self.prepare_protected(manifest)
        self.activate_held(tx)
        self.recover_held(tx)
        self.effects.write_text("")

        result = self.command("resume", tx, "--recovery-id", "41", TEST_RECOVERY_READY="1",
                              TEST_RECOVERY_RESULT=self.recovery_snapshot(),
                              FAIL_CORE="1")
        self.assertNotEqual(result.returncode, 0)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["rollback_readiness"], "held")
        self.assertEqual(state["recovery_id"], 41)
        self.assertTrue(state["recovery_verified"])
        before = (tx / "state.json").read_bytes(), self.effects.read_bytes()
        report = json.loads(self.command("status", tx).stdout)
        self.assertEqual(report["recovery_reference"], 41)
        self.assertEqual(report["status"], "restored")
        self.assertEqual(report["rollback_readiness"], "held")
        self.assertEqual(before, ((tx / "state.json").read_bytes(), self.effects.read_bytes()))
        self.assertEqual(self.settings.read_bytes(), original)
        self.assertTrue(list(self.units.rglob("90-wag-protection-rollback.conf")))
        self.assertNotIn("dummy-sensitive-output", result.stdout + result.stderr)
        self.assertNotIn("service start web-access-gateway.service", self.effects.read_text())

    def test_interrupted_held_resume_restores_with_senders_held(self):
        manifest = self.protected_overlay_fixture()
        original = self.settings.read_bytes()
        tx = self.prepare_protected(manifest)
        self.activate_held(tx)
        self.recover_held(tx)
        result = self.command("resume", tx, "--recovery-id", "41", TEST_RECOVERY_READY="1",
                              TEST_RECOVERY_RESULT=self.recovery_snapshot(), INTERRUPT="1")
        self.assertNotEqual(result.returncode, 0)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["status"], "restored")
        self.assertTrue(state["recovery_verified"])
        self.assertEqual(self.settings.read_bytes(), original)
        self.assertTrue(list(self.units.rglob("90-wag-protection-rollback.conf")))
        effects = self.effects.read_text()
        self.assertNotIn("service start web-access-gateway.service", effects)
        self.assertNotIn("service start web-access-healthcheck.timer", effects)

    def test_recovery_verified_commit_failure_never_resumes_old_senders(self):
        manifest = self.protected_overlay_fixture()
        previous = self.activate_protected(manifest)
        tx = self.prepare_protected(manifest)
        self.activate_held(tx)
        self.recover_held(tx, 42)
        result = self.command("resume", tx, "--recovery-id", "42", TEST_RECOVERY_READY="1",
                              TEST_RECOVERY_RESULT=self.recovery_snapshot())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        installed = self.root / "runtime/gateway/search.mjs"
        installed.write_text(installed.read_text() + "\n// post-recovery drift\n")
        self.effects.write_text("")

        result = self.command("commit", tx)
        self.assertNotEqual(result.returncode, 0)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["rollback_readiness"], "held")
        self.assertTrue(state["recovery_verified"])
        self.assertEqual(state["rollback_target"]["transaction"], str(previous))
        self.assertTrue(list(self.units.rglob("90-wag-protection-rollback.conf")))
        effects = self.effects.read_text()
        self.assertNotIn("service start web-access-gateway.service", effects)
        self.assertNotIn("service restart web-access-gateway.service", effects)

    def test_protected_capacity_is_an_activation_snapshot_only(self):
        self.previous_runtime()
        tx = self.prepare_protected(self.protected_overlay_fixture())
        report = dict(layer="gateway-ready", ok=True, core_ok=True, public_connectivity_ok=False,
                      http_status=503, dependencies=[
                          dict(name="searxng_search", diagnostic="evidence_unknown"),
                          dict(name="searxng_config", ok=True, general_default_count=1,
                               release_minimum_engines=2, detail="dummy-sensitive-output")])
        self.stub("health", '[[ "$*" == --core-only ]]\necho ' + shlex.quote(json.dumps(report)))
        for action in ("activate", "status", "commit", "status"):
            result = self.command(action, tx)
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["activation_capacity"],
                             dict(general_default_count=1, release_minimum_engines=2, shortfall=1))
            self.assertEqual(payload["public_readiness"], "degraded")
            self.assertNotIn("dummy-sensitive-output", result.stdout)
        self.assertNotIn("dummy-sensitive-output", (tx / "state.json").read_text())
        restored = self.command("restore", tx)
        self.assertEqual(restored.returncode, 0, restored.stderr)
        self.assertNotIn("activation_capacity", json.loads(restored.stdout))

    def test_protected_rollback_holds_legacy_native_and_callers(self):
        self.previous_runtime()
        manifest = self.protected_overlay_fixture()
        original = self.settings.read_bytes()
        state = self.base / "external-ledger"
        state.write_bytes(b"keep history and consumed claims")
        tx = self.activate_protected(manifest)
        self.effects.write_text("")
        result = self.command("restore", tx)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["rollback_readiness"], "held")
        self.assertEqual(payload["public_readiness"], "degraded")
        self.assertEqual(self.settings.read_bytes(), original)
        self.assertEqual(state.read_bytes(), b"keep history and consumed claims")
        effects = self.effects.read_text()
        for unit in ("searxng.service", "web-access-gateway.service", "web-access-healthcheck.service",
                     "web-access-healthcheck.timer"):
            hold = self.units / (unit + ".d") / "90-wag-protection-rollback.conf"
            self.assertIn("ConditionPathExists=!/", hold.read_text())
            self.assertIn("service stop " + unit, effects)
            self.assertNotIn("service start " + unit, effects)
            self.assertNotIn("service restart " + unit, effects)
        self.assertEqual(self.command("restore", tx).returncode, 0)
        self.assertEqual(self.effects.read_text(), effects)

    def test_protected_commit_rejects_native_hold_before_promotion(self):
        manifest = self.protected_overlay_fixture()
        original = self.settings.read_bytes()
        result = self.command("prepare", self.source, "--target", self.root, "--units", self.units,
                              "--searxng-settings", self.settings, "--protection-manifest", manifest)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        tx = Path(json.loads(result.stdout)["transaction"])
        self.assertEqual(self.command("activate", tx).returncode, 0)

        config = Path(self.env["TEST_PROTECTED_CONFIG"])
        response = json.loads(config.read_text())
        response["outbound_protection"].update({"admission": "blocked", "reason": "operator_hold"})
        config.write_text(json.dumps(response))

        result = self.command("commit", tx)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["status"], "restored")
        self.assertEqual(state["rollback_readiness"], "held")
        self.assertEqual(self.settings.read_bytes(), original)
        for unit in ("searxng.service", "web-access-gateway.service", "web-access-healthcheck.timer"):
            hold = self.units / (unit + ".d") / "90-wag-protection-rollback.conf"
            self.assertTrue(hold.is_file())

    def test_coordinated_artifact_rotation_and_rollback(self):
        self.exercise_rotation(refused=False)

    def test_artifact_rotation_refused_before_switch_keeps_senders_held(self):
        self.exercise_rotation(refused=True)

    def test_reconcile_consumed_rotation_preserves_claim_and_checks_holds(self):
        self.exercise_rotation(refused=False, reconcile=True)

    def exercise_rotation(self, *, refused, reconcile=False):
        import hashlib
        import yaml
        manifest = self.protected_overlay_fixture()
        artifacts = self.base / "artifacts"
        coordinator = self.base / "coordinator"
        coordinator.mkdir()
        for name in ("release.py", "searxng-overlay.py", "searxng-protection-state.py"):
            shutil.copy2(SOURCE / "scripts" / name, coordinator / name)
        # Relocate only the production artifact prefix in the disposable CLI.
        script = coordinator / "release.py"
        script.write_text(script.read_text().replace('Path("/opt/wag-searxng/artifacts")', f'Path("{artifacts}")'))
        def invoke(*args, **env):
            return subprocess.run(["python3", script, *args], env={**self.env, **env},
                                  capture_output=True, text=True, timeout=30)
        self.command = invoke
        self.stub("native", """if [[ "$*" == *check-source-revision* ]]; then
  echo "$TEST_PAIR"
elif [[ "$*" == *reconcile-release-claim* ]]; then
  echo "$TEST_CLAIM"
elif [[ "$*" == *check-admission* ]]; then
  printf '%s\\n' "$TEST_RECOVERY_RESULT"
else
  printf '%064d\\n' 0
fi""")
        env = self.root / "secrets/gateway.env"
        old = json.loads(manifest.read_bytes())
        old.update(module_root=str(artifacts / old["artifact_digest"] / "runtime"),
                   python_executable=str(self.bin / "native"), config_digest="0"*64,
                   python_digest=hashlib.sha256((self.bin / "native").read_bytes()).hexdigest())
        new = dict(old, artifact_digest="d"*64, module_root=str(artifacts / ("d"*64) / "runtime"))
        if reconcile:
            new["registry_digest"] = "e"*64
            self.env["TEST_PAIR"] = json.dumps(dict(verified=True, old_registry_digest="b"*64,
                                                    new_registry_digest="e"*64, engines=["bing"]))
        candidate = artifacts / new["artifact_digest"] / "review.json"
        for file, item in ((manifest, old), (candidate, new)):
            (Path(item["module_root"]) / "searx").mkdir(parents=True)
            file.write_text(json.dumps(item))
        def pin(file):
            return hashlib.sha256(file.read_bytes()).hexdigest()
        env.write_text(env.read_text().split("WAG_PROTECTION_MANIFEST_SHA256=")[0]
                       + "WAG_PROTECTION_MANIFEST_SHA256=" + pin(manifest) + "\n")
        ini = self.settings.with_name("uwsgi-wag-artifact.ini")
        ini.write_text(f"[uwsgi]\nenv = SEARXNG_SETTINGS_PATH={self.settings}\n"
                       f"chdir = {old['module_root']}/searx\npythonpath = {old['module_root']}\n")
        self.env["WAG_UWSGI_CONFIG"] = str(ini)
        config = Path(self.env["TEST_PROTECTED_CONFIG"])
        config.write_text(config.read_text().replace("c"*64, "0"*64))
        self.activate_protected(manifest)
        originals = [file.read_bytes() for file in (env, ini, self.settings)]
        args = ("prepare", self.source, "--target", self.root, "--units", self.units,
                "--searxng-settings", self.settings, "--protection-manifest", candidate, "--switch-manifest-sha256")
        self.assertNotEqual(invoke(*args, "f"*64).returncode, 0)
        prepared = invoke(*args, pin(candidate))
        self.assertEqual(prepared.returncode, 0, prepared.stderr)
        cancelled = Path(json.loads(prepared.stdout)["transaction"])
        self.effects.write_text("")
        aborted = invoke("abort", cancelled)
        self.assertEqual(aborted.returncode, 0, aborted.stderr)
        self.assertEqual(json.loads(aborted.stdout)["status"], "restored")
        self.assertFalse((self.root / ".release-pending").exists())
        self.assertEqual(originals, [f.read_bytes() for f in (env, ini, self.settings)])
        self.assertNotIn("service start", self.effects.read_text())
        result = invoke(*args, pin(candidate))
        self.assertEqual(result.returncode, 0, result.stderr)
        tx = Path(json.loads(result.stdout)["transaction"])
        self.assertEqual(originals, [f.read_bytes() for f in (env, ini, self.settings)])
        self.assertNotEqual(invoke("activate-held", tx).returncode, 0)
        self.env.update(OVERLAY_INACTIVE="1", TEST_RECOVERY_RESULT=self.recovery_snapshot().replace(
            "a"*64, "d"*64).replace("c"*64, "0"*64))
        if refused:
            self.effects.write_text("")
            result = invoke("activate", tx, TEST_RECOVERY_RESULT='{"admission":"refused"}')
            self.assertNotEqual(result.returncode, 0)
            journal = json.loads((tx / "state.json").read_bytes())
            self.assertEqual(journal["failure_stage"], "artifact_switch")
            self.assertEqual(journal["rollback_readiness"], "held")
            self.assertEqual(originals, [f.read_bytes() for f in (env, ini, self.settings)])
            self.assertNotIn("service start", self.effects.read_text())
            self.assertTrue(list(self.units.rglob("90-wag-protection-rollback.conf")))
            return
        config.write_text(config.read_text().replace("a"*64, "d"*64))
        if reconcile:
            config.write_text(config.read_text().replace("b"*64, "e"*64))
            self.env["TEST_RECOVERY_RESULT"] = self.env["TEST_RECOVERY_RESULT"].replace("b"*64, "e"*64)
            active = invoke("activate", tx)
            self.assertEqual(active.returncode, 0, active.stderr)
            attempt = json.loads(active.stdout)["release_id"]
            self.assertNotEqual(invoke("commit", tx).returncode, 0)
            self.assertEqual(json.loads((tx / "state.json").read_bytes())["status"], "activated")
            self.assertEqual(invoke("abort", tx).returncode, 0)
            command = ("reconcile-rotation", tx, "--release-id", attempt)
            self.effects.write_text("")
            denied = invoke(*command, TEST_CLAIM="{}")
            self.assertIn("rotation claim mismatch", denied.stderr)
            claim = json.loads(self.env["TEST_RECOVERY_RESULT"])
            del claim["admission"]
            claim["release_claim"] = dict(release_id=attempt, state="unknown", ingress_used=True,
                                          evidence_state="absent", boot_matches=True, age_s=None)
            self.env["TEST_CLAIM"] = json.dumps(claim)
            holds = sorted(self.units.rglob("90-wag-protection-rollback.conf"))
            self.assertTrue(holds)
            files = [tx / "state.json", tx / "searxng/state.json", env, ini, self.settings, *holds]
            before = {path: path.read_bytes() for path in files}
            effects_before = self.effects.read_bytes()
            repeated = invoke("restore", tx)
            self.assertEqual(repeated.returncode, 0, repeated.stderr)
            self.assertEqual(json.loads(repeated.stdout)["rollback_readiness"], "held")
            self.assertEqual(self.effects.read_bytes(), effects_before)
            for path, original in before.items():
                self.assertEqual(path.read_bytes(), original, path.name)
            audit = invoke(*command, "--inspect-only")
            self.assertEqual(audit.returncode, 0, audit.stderr)
            self.assertEqual(json.loads(audit.stdout)["rotation"], "verified")
            self.assertFalse((tx / "held-rollback").exists())
            self.assertFalse((self.root / ".release-pending").exists())
            self.assertNotIn("service start", self.effects.read_text())
            recovered = invoke(*command)
            self.assertEqual(recovered.returncode, 0, recovered.stderr)
            self.assertEqual(json.loads(recovered.stdout)["release_id"], attempt)
            self.assertIsNone(json.loads(recovered.stdout)["rollback_readiness"])
            self.assertEqual(json.loads((tx / "held-rollback/claim.json").read_bytes()), claim)
            self.assertNotEqual(invoke(*command).returncode, 0)
            committed = invoke("commit", tx, OVERLAY_INACTIVE="0", PRIOR_ACTIVE_UNIT="web-access-gateway.service")
            self.assertEqual(committed.returncode, 0, committed.stderr)
            return
        for action in ("activate", "commit"):
            result = invoke(action, tx)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(pin(candidate), env.read_text())
        self.assertIn("dummy-preserve-credential", env.read_text())
        self.assertEqual(ini.read_text().count(new["module_root"]), 2)
        self.assertEqual(yaml.safe_load(self.settings.read_bytes())["outgoing"]["wag_protection"]["artifact_manifest"],
                         str(candidate))
        self.assertNotIn("recovery_id", json.loads((tx / "state.json").read_bytes()))
        result = invoke("restore", tx)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["rollback_readiness"], "held")
        self.assertEqual(originals, [f.read_bytes() for f in (env, ini, self.settings)])

    def test_verified_protected_rollback_resumes_native_and_prior_gateway(self):
        manifest = self.protected_overlay_fixture()
        self.env["PRIOR_ACTIVE_UNIT"] = "web-access-gateway.service"
        previous = self.activate_protected(manifest)
        before = self.settings.read_bytes()
        tx = self.activate_protected(manifest)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["rollback_target"]["transaction"], str(previous))
        self.effects.write_text("")
        result = self.command("restore", tx)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["rollback_readiness"], "compatible")
        self.assertEqual(payload["public_readiness"], "degraded")
        self.assertEqual(self.settings.read_bytes(), before)
        self.assertEqual((self.root / ".release-current").read_text().strip(), str(previous))
        self.assertFalse(list(self.units.rglob("90-wag-protection-rollback.conf")))
        effects = self.effects.read_text()
        self.assertIn("service start searxng.service", effects)
        self.assertIn("service start web-access-gateway.service", effects)
        self.assertIn("rollback core --core-only", effects)

    def test_repeated_compatible_restore_preserves_successor_and_evidence(self):
        manifest = self.protected_overlay_fixture()
        previous = self.activate_protected(manifest)
        retired = self.activate_protected(manifest)
        restored = self.command("restore", retired)
        self.assertEqual(restored.returncode, 0, restored.stderr)
        self.assertEqual(json.loads(restored.stdout)["rollback_readiness"], "compatible")
        current = self.root / ".release-current"
        pending = self.root / ".release-pending"
        self.assertEqual(current.read_text().strip(), str(previous))
        self.assertFalse(pending.exists())
        for successor in (False, True):
            with self.subTest(successor=successor):
                files = [current, self.settings, previous / "state.json", retired / "state.json",
                         retired / "searxng/state.json", self.root / "secrets/gateway.env"]
                if successor:
                    next_tx = self.prepare_protected(manifest)
                    self.assertEqual(pending.read_text().strip(), str(next_tx))
                    files.extend([pending, next_tx / "state.json", next_tx / "searxng/state.json"])
                before = {path: path.read_bytes() for path in files}
                self.effects.write_text("")
                repeated = self.command("restore", retired)
                self.assertEqual(repeated.returncode, 0, repeated.stderr)
                self.assertEqual(json.loads(repeated.stdout)["status"], "restored")
                self.assertEqual(self.effects.read_text(), "")
                self.assertEqual(pending.exists(), successor)
                for path, original in before.items():
                    self.assertEqual(path.read_bytes(), original, path.name)

    def test_native_rollback_proof_requires_exact_available_descriptor(self):
        import hashlib
        manifest = self.protected_overlay_fixture()
        config = Path(self.env["TEST_PROTECTED_CONFIG"])
        response = json.loads(config.read_text())
        descriptor = response["outbound_protection"]
        command = ["python3", SOURCE / "scripts/searxng-overlay.py", "prove-protection",
                   "--manifest", manifest, "--manifest-digest", hashlib.sha256(manifest.read_bytes()).hexdigest()]
        valid = json.dumps(response)
        invalid = {key: json.dumps({**response, "outbound_protection": {**descriptor, key: value}})
                   for key, value in (("reason", "operator_hold"), ("admission", "blocked"), ("enabled", 1),
                                      ("extra", "dummy-sensitive-output"), ("config_digest", "f" * 64))}
        invalid["missing reason"] = json.dumps({**response, "outbound_protection":
                                                {k: v for k, v in descriptor.items() if k != "reason"}})
        invalid["duplicate reason"] = valid.replace('"reason": null', '"reason": "operator_hold", "reason": null')
        for label, body in invalid.items():
            with self.subTest(label=label):
                self.assertNotEqual(body, valid)
                config.write_text(body)
                proof = subprocess.run(command, env=self.env, capture_output=True, text=True, timeout=10)
                self.assertEqual(proof.returncode, 1, proof.stdout + proof.stderr)
                self.assertNotIn("dummy-sensitive-output", proof.stdout + proof.stderr)
                self.assertEqual(json.loads(proof.stderr)["error"], "overlay readiness failed")
        config.write_text(valid)
        proof = subprocess.run(command, env=self.env, capture_output=True, text=True, timeout=10, check=True)
        self.assertTrue(json.loads(proof.stdout)["protected"])

    def test_operator_hold_exception_requires_exact_native_descriptor(self):
        import hashlib
        manifest = self.protected_overlay_fixture()
        config = Path(self.env["TEST_PROTECTED_CONFIG"])
        response = json.loads(config.read_text())
        held = dict(response["outbound_protection"], admission="blocked", reason="operator_hold")
        command = ["python3", SOURCE / "scripts/searxng-overlay.py", "prove-protection",
                   "--manifest", manifest, "--manifest-digest", hashlib.sha256(manifest.read_bytes()).hexdigest()]
        for change, allowed in (({}, True), ({"version": 2.0}, False), ({"extra": "dummy-sensitive-output"}, False),
                                ({"reason": "lock_busy"}, False), ({"registry_digest": "d" * 64}, False)):
            with self.subTest(change=change):
                config.write_text(json.dumps(dict(response, outbound_protection={**held, **change})))
                proof = subprocess.run([*command, "--allow-operator-hold"], env=self.env, capture_output=True,
                                       text=True, timeout=10)
                self.assertEqual(proof.returncode, 0 if allowed else 1, proof.stdout + proof.stderr)
                self.assertNotIn("dummy-sensitive-output", proof.stdout + proof.stderr)

    def test_malformed_operator_hold_after_native_restart_keeps_gateway_stopped(self):
        manifest = self.protected_overlay_fixture()
        self.env["PRIOR_ACTIVE_UNIT"] = "web-access-gateway.service"
        self.activate_protected(manifest)
        tx = self.activate_protected(manifest)
        response = json.loads(Path(self.env["TEST_PROTECTED_CONFIG"]).read_text())
        response["outbound_protection"].update(admission="blocked", reason="operator_hold", version=2.0)
        restarted = self.base / "restarted.json"
        restarted.write_text(json.dumps(response))
        self.effects.write_text("")
        result = self.command("restore", tx, TEST_RESTARTED_CONFIG=str(restarted))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["rollback_readiness"], "held")
        effects = self.effects.read_text()
        self.assertIn("service start searxng.service", effects)
        self.assertNotIn("service start web-access-gateway.service", effects)
        for unit in ("searxng.service", "web-access-gateway.service", "web-access-healthcheck.timer"):
            self.assertTrue((self.units / (unit + ".d") / "90-wag-protection-rollback.conf").is_file())

    def test_legacy_provenance_without_manifest_pin_cannot_resume_callers(self):
        manifest = self.protected_overlay_fixture()
        self.env["PRIOR_ACTIVE_UNIT"] = "web-access-gateway.service"
        previous = self.activate_protected(manifest)
        provenance = previous / "provenance.json"
        old = json.loads(provenance.read_text())
        old.pop("protection")
        provenance.write_text(json.dumps(old))
        tx = self.activate_protected(manifest)
        self.assertNotIn("rollback_target", json.loads((tx / "state.json").read_text()))
        self.effects.write_text("")
        result = self.command("restore", tx)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["rollback_readiness"], "held")
        self.assertNotIn("service start web-access-gateway.service", self.effects.read_text())

    def test_legacy_single_command_pin_proof_cannot_resume_callers(self):
        manifest = self.protected_overlay_fixture()
        self.env["PRIOR_ACTIVE_UNIT"] = "web-access-gateway.service"
        previous = self.activate_protected(manifest)
        provenance = previous / "provenance.json"
        old = json.loads(provenance.read_text())
        old["verified_cli_pin"] = True
        provenance.write_text(json.dumps(old))
        tx = self.activate_protected(manifest)
        self.assertNotIn("rollback_target", json.loads((tx / "state.json").read_text()))
        self.effects.write_text("")
        result = self.command("restore", tx)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["rollback_readiness"], "held")
        self.assertNotIn("service start web-access-gateway.service", self.effects.read_text())

    def test_malformed_previous_provenance_holds_senders_during_restore(self):
        manifest = self.protected_overlay_fixture()
        self.env["PRIOR_ACTIVE_UNIT"] = "web-access-gateway.service"
        previous = self.activate_protected(manifest)
        tx = self.activate_protected(manifest)
        self.assertIn("rollback_target", json.loads((tx / "state.json").read_text()))
        (previous / "provenance.json").write_text("null")
        self.effects.write_text("")
        result = self.command("restore", tx)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["rollback_readiness"], "held")
        for unit in ("searxng.service", "web-access-gateway.service", "web-access-healthcheck.timer"):
            self.assertNotIn("service start " + unit, self.effects.read_text())
            self.assertTrue((self.units / (unit + ".d") / "90-wag-protection-rollback.conf").is_file())

    def test_changed_gateway_manifest_pin_holds_rollback_before_resuming_callers(self):
        manifest = self.protected_overlay_fixture()
        self.env["PRIOR_ACTIVE_UNIT"] = "web-access-gateway.service"
        self.activate_protected(manifest)
        tx = self.activate_protected(manifest)
        env = self.root / "secrets/gateway.env"
        lines = [line for line in env.read_text().splitlines() if not line.startswith("WAG_PROTECTION_MANIFEST_SHA256=")]
        env.write_text("\n".join(lines + ["WAG_PROTECTION_MANIFEST_SHA256=" + "0" * 64]) + "\n")
        self.effects.write_text("")
        result = self.command("restore", tx)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["rollback_readiness"], "held")
        for unit in ("searxng.service", "web-access-gateway.service", "web-access-healthcheck.timer"):
            self.assertNotIn("service start " + unit, self.effects.read_text())
            self.assertTrue((self.units / (unit + ".d") / "90-wag-protection-rollback.conf").is_file())

    def test_contradictory_native_admission_holds_rollback_before_resuming_callers(self):
        manifest = self.protected_overlay_fixture()
        self.env["PRIOR_ACTIVE_UNIT"] = "web-access-gateway.service"
        self.activate_protected(manifest)
        tx = self.activate_protected(manifest)
        config = Path(self.env["TEST_PROTECTED_CONFIG"])
        response = json.loads(config.read_text())
        response["outbound_protection"]["reason"] = "provenance_error"
        config.write_text(json.dumps(response))
        self.effects.write_text("")
        result = self.command("restore", tx)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["rollback_readiness"], "held")
        effects = self.effects.read_text()
        for unit in ("searxng.service", "web-access-gateway.service", "web-access-healthcheck.timer"):
            self.assertNotIn("service start " + unit, effects)
            self.assertTrue((self.units / (unit + ".d") / "90-wag-protection-rollback.conf").is_file())

    def test_manifest_drift_preserves_hold_without_starting_search(self):
        manifest = self.protected_overlay_fixture()
        self.activate_protected(manifest)
        tx = self.activate_protected(manifest)
        with manifest.open("a") as stream:
            stream.write("\n")
        self.effects.write_text("")
        result = self.command("restore", tx)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["rollback_readiness"], "held")
        self.assertNotIn("service start searxng.service", self.effects.read_text())
        self.assertNotIn("service start web-access-gateway.service", self.effects.read_text())

    def test_failed_compatible_core_check_reinstates_the_search_hold(self):
        manifest = self.protected_overlay_fixture()
        self.env["PRIOR_ACTIVE_UNIT"] = "web-access-gateway.service"
        self.activate_protected(manifest)
        tx = self.activate_protected(manifest)
        self.effects.write_text("")
        result = self.command("restore", tx, FAIL_ROLLBACK_CORE="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["rollback_readiness"], "held")
        effects = self.effects.read_text()
        self.assertIn("rollback core --core-only", effects)
        self.assertNotIn("service start web-access-healthcheck.timer", effects)
        for unit in ("searxng.service", "web-access-gateway.service"):
            self.assertGreater(effects.rindex("service stop " + unit), effects.index("service start " + unit))
            self.assertTrue((self.units / (unit + ".d") / "90-wag-protection-rollback.conf").is_file())

    def test_coordinated_commit_preserves_backend_proxies_and_restores_exact_settings(self):
        import yaml
        self.previous_runtime()
        self.overlay_fixture()
        before, original = self.snapshot(), self.settings.read_bytes()
        metadata = self.settings.stat()
        tx = self.prepare_overlay()
        attempt = json.loads((tx / "state.json").read_text())["release_id"]
        self.assertRegex(attempt, r"^[0-9a-f]{32}$")
        self.assertEqual(json.loads((tx / "searxng/state.json").read_text())["release_id"], attempt)
        self.assertEqual(self.settings.read_bytes(), original, "prepare only snapshots")
        self.assertNotIn("service restart", self.effects.read_text())
        result = self.command("activate", tx)
        self.assertEqual(result.returncode, 0, result.stderr)
        effective = yaml.safe_load(self.settings.read_text())
        engines = {e["name"]: e for e in effective["engines"]}
        # The reviewed overlay pins google off (retired search endpoint) while the
        # operator's backend entry and its credential must survive untouched, and
        # a reviewed enabled engine plus the reviewed query budget must land.
        self.assertTrue(engines["google"]["disabled"])
        self.assertEqual(engines["google"]["engine"], "operator-google-backend")
        self.assertEqual(engines["google"]["api_key"], "dummy-engine-secret")
        self.assertTrue(engines["quark"]["disabled"])
        self.assertTrue(engines["quark"]["inactive"])
        self.assertEqual(engines["quark"]["timeout"], 3.0)
        self.assertEqual(effective["outgoing"]["request_timeout"], 5.0)
        self.assertEqual(engines["operator-engine"]["engine"], "custom")
        self.assertEqual(effective["outgoing"]["proxies"]["all://"],
                         ["http://dummy-user:dummy-password@127.0.0.1:7999"])
        self.assertEqual(effective["outgoing"]["unrelated"], "keep")
        self.assertEqual(self.command("commit", tx).returncode, 0)
        provenance = json.loads((tx / "provenance.json").read_text())
        self.assertEqual(len(provenance["searxng"]["effective_digest"]), 64)
        for secret in ("dummy-password", "dummy-settings-secret", "dummy-engine-secret"):
            self.assertNotIn(secret, json.dumps(provenance))
        for name in ("runtime/gateway/search.mjs", "runtime/gateway/evidence-metadata.mjs",
                     "scripts/searxng-overlay.py"):
            self.assertIn(name, provenance["inventory"])
        result = self.command("restore", tx)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.settings.read_bytes(), original)
        restored = self.settings.stat()
        self.assertEqual(restored.st_mode & 0o777, 0o640)
        self.assertEqual((restored.st_uid, restored.st_gid, restored.st_mtime_ns),
                         (metadata.st_uid, metadata.st_gid, metadata.st_mtime_ns))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.command("restore", tx).returncode, 0)
        self.assertEqual(json.loads((tx / "state.json").read_text())["release_id"], attempt)

    def test_coordinated_failures_and_interruption_restore_both_sides(self):
        self.previous_runtime()
        self.overlay_fixture()
        before, original = self.snapshot(), self.settings.read_bytes()
        for failure in ({"FAIL_OVERLAY": "1"}, {"FAIL_CONFIG_ONCE": "1"}, {"INTERRUPT_OVERLAY": "1"},
                        {"FAIL_SERVICE": "1"}, {"FAIL_CORE": "1"}, {"INTERRUPT": "1"}, {"INTERRUPT_ONCE": "1"}):
            with self.subTest(failure=failure):
                tx = self.prepare_overlay()
                result = self.command("activate", tx, **failure)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.settings.read_bytes(), original)
                self.assertEqual(self.snapshot(), before)
                self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "restored")
                self.assertFalse((self.root / ".release-pending").exists())
                self.assertNotIn("dummy-sensitive-output", result.stdout + result.stderr)
                self.retain_evidence(tx, "activation-" + next(iter(failure)).lower())

    def test_effective_overlay_drift_at_commit_restores_both_sides(self):
        import yaml
        self.previous_runtime()
        self.overlay_fixture()
        before, original = self.snapshot(), self.settings.read_bytes()
        for drift in ("engine", "proxy"):
            with self.subTest(drift=drift):
                tx = self.prepare_overlay()
                self.assertEqual(self.command("activate", tx).returncode, 0)
                value = yaml.safe_load(self.settings.read_text())
                if drift == "engine":
                    # Invert the reviewed state of the first engine instead of
                    # assuming it is on: the reviewed overlay may pin it either
                    # way, and either direction has to be detected as drift.
                    value["engines"][0]["disabled"] = not value["engines"][0].get("disabled", False)
                else:
                    value["outgoing"]["proxies"]["all://"] = ["http://127.0.0.1:7888"]
                self.settings.write_text(yaml.safe_dump(value))
                result = self.command("commit", tx)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.snapshot(), before)
                self.assertEqual(self.settings.read_bytes(), original)
                self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "restored")

    def test_failed_overlay_restore_is_sanitized_retryable_and_restores_runtime(self):
        self.previous_runtime()
        self.overlay_fixture()
        before, original = self.snapshot(), self.settings.read_bytes()
        tx = self.prepare_overlay()
        self.assertEqual(self.command("activate", tx).returncode, 0)
        self.assertEqual(self.command("commit", tx).returncode, 0)
        result = self.command("restore", tx, FAIL_OVERLAY_RESTORE="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("dummy-sensitive-output", result.stdout + result.stderr)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["status"], "restore_failed")
        self.assertEqual(state["restore_errors"], ["overlay_restore"])
        self.assertEqual(state["overlay_restore_errors"], ["service_restore"])
        self.assertEqual(json.loads(self.command("status", tx).stdout)["overlay_restore_errors"], ["service_restore"])
        self.assertTrue((self.root / ".release-pending").exists())
        self.assertEqual(self.snapshot(), before, "runtime restores even when the overlay service fails")
        self.assertEqual(self.settings.read_bytes(), original)
        self.assertEqual(self.command("restore", tx).returncode, 0)
        self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "restored")
        self.assertFalse((self.root / ".release-pending").exists())

    def test_superseded_restore_cannot_touch_the_overlay(self):
        self.overlay_fixture()
        first = self.prepare_overlay()
        self.assertEqual(self.command("activate", first).returncode, 0)
        self.assertEqual(self.command("commit", first).returncode, 0)
        second = self.prepare_overlay()
        effective = self.settings.read_bytes()
        effects = self.effects.read_bytes()
        self.assertNotEqual(self.command("restore", first).returncode, 0)
        self.assertEqual(self.settings.read_bytes(), effective)
        self.assertEqual(self.effects.read_bytes(), effects)
        self.assertEqual(self.command("abort", second).returncode, 0)
        self.assertEqual(self.command("restore", first).returncode, 0)

    def overlay_command(self, *args, **env):
        return subprocess.run(["python3", str(SOURCE / "scripts/searxng-overlay.py"), *map(str, args)],
                              env={**self.env, **env}, capture_output=True, text=True, timeout=30)

    def test_standalone_overlay_rejects_backup_collisions_and_malformed_inputs(self):
        self.overlay_fixture()
        original = self.settings.read_bytes()
        backup = self.base / "overlay-fixed"
        overlay = SOURCE / "config/searxng/settings-overlay.yml"
        result = self.overlay_command("prepare", self.settings, overlay, "--backup", backup)
        self.assertEqual(result.returncode, 0, result.stderr)
        snapshot = (backup / "settings.yml").read_bytes()
        result = self.overlay_command("prepare", self.settings, overlay, "--backup", backup)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((backup / "settings.yml").read_bytes(), snapshot)
        self.assertEqual(self.settings.read_bytes(), original)
        for malformed in ("server: [dummy-settings-secret", "engines: wrong", "- wrong-root",
                          "engines:\n  - name: google\n  - name: google\n"):
            self.settings.write_text(malformed)
            result = self.overlay_command("prepare", self.settings, overlay, "--backup", self.base / "bad-backup")
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("dummy-settings-secret", result.stdout + result.stderr)
            self.assertFalse((self.base / "bad-backup").exists())
            self.assertEqual(self.settings.read_text(), malformed)
        self.assertNotIn("service restart", self.effects.read_text())

    def test_overlay_prepare_snapshot_cannot_hide_settings_or_staged_merge_drift(self):
        self.overlay_fixture()
        for changed in ("settings", "merged"):
            with self.subTest(changed=changed):
                tx = self.prepare_overlay()
                target = self.settings if changed == "settings" else tx / "searxng/merged.yml"
                target.write_text(target.read_text().replace("dummy-drift-secret", "dummy-merge-secret")
                                  .replace("dummy-settings-secret", "dummy-drift-secret"))
                result = self.command("activate", tx)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("service restart", self.effects.read_text())
                self.assertNotIn("dummy-drift-secret", result.stdout + result.stderr)
                # No mutation happened, so operator edits made since prepare must
                # not be overwritten by aborting a still-prepared overlay.
                if changed == "settings":
                    self.assertIn("dummy-drift-secret", self.settings.read_text())
                self.effects.write_text("")

    def test_complete_offline_rehearsal_runs_provenance_matched_search_and_independent_helper(self):
        self.previous_runtime()
        self.overlay_fixture()
        # Provision separately with npm ci before this deterministic acceptance
        # run. The npm boundary copies that local cache; no network or install
        # hooks are used during the transaction rehearsal.
        packages = SOURCE / "gateway/node_modules"
        self.assertTrue((packages / "jsdom/package.json").is_file(), "provision gateway npm ci first")
        actual_node = os.environ.get("WAG_TEST_NODE") or shutil.which("node")
        self.assertTrue(actual_node, "Node 22 must be provisioned before the offline rehearsal")
        node = self.root / "runtime/node/bin/node"
        node.unlink()
        node.symlink_to(Path(actual_node).resolve())
        for name in ("package.json", "package-lock.json"):
            shutil.copy2(SOURCE / "gateway" / name, self.source / "gateway" / name)
        subprocess.run(["git", "-C", str(self.source), "add", "."], check=True)
        subprocess.run(["git", "-C", str(self.source), "-c", "user.name=Fixture", "-c",
                        "user.email=fixture@example.invalid", "commit", "-qm",
                        "Reviewed gateway locks\n\nCo-Authored-By: Claude Code <noreply@anthropic.com>"], check=True)
        self.env["TEST_REAL_GATEWAY_PACKAGES"] = str(packages)
        before, original = self.snapshot(), self.settings.read_bytes()
        tx = self.prepare_overlay()
        self.assertEqual(self.command("activate", tx).returncode, 0)
        self.assertEqual(self.command("commit", tx).returncode, 0)
        provenance = json.loads((tx / "provenance.json").read_text())
        import hashlib
        installed = {module: self.root / "runtime/gateway" / (module + ".mjs")
                     for module in ("search", "evidence-metadata", "engine-health")}
        listener = (SOURCE / "gateway/fixtures/safe-listen.mjs").as_uri()
        tests = []
        for module, implementation in installed.items():
            self.assertEqual(hashlib.sha256(implementation.read_bytes()).hexdigest(),
                             provenance["inventory"]["runtime/gateway/" + module + ".mjs"]["sha256"])
            test = self.base / (module + ".test.mjs")
            source = (SOURCE / "gateway" / test.name).read_text()
            for dependency, target in installed.items():
                source = source.replace(f"'./{dependency}.mjs'", f"'{target.as_uri()}'")
            test.write_text(source.replace("'./fixtures/safe-listen.mjs'", f"'{listener}'"))
            tests.append(str(test))
        result = subprocess.run([str(node), "--test", "--test-concurrency=1", *tests],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("fallback diagnostics do not inherit failures", result.stdout)
        self.assertIn("native timeout cools only the failed engine", result.stdout)
        self.assertIn("native half-open recovery needs an unambiguous success", result.stdout)
        self.assertIn("page evidence keeps publisher time separate", result.stdout)
        self.assertEqual(self.command("restore", tx).returncode, 0)
        self.assertEqual(self.settings.read_bytes(), original)
        self.assertEqual(self.snapshot(), before)
        actions = self.effects.read_text().splitlines()
        allowed = {"searxng.service"} | {p.name for p in (SOURCE / "systemd").glob("web-access-*.*")}
        for action in actions:
            if action.startswith("service "):
                for unit in action.split()[2:]:
                    if not unit.startswith("--"):
                        self.assertIn(unit, allowed, "all service actions are scoped to WAG/SearXNG stubs")

    def check_installed_monthly_reports(self, node):
        import hashlib
        import sys
        folder = self.base / "monthly"
        folder.mkdir(mode=0o700)
        html = b'<meta name="pubdate" content="2024-02-10">'
        (folder / "article.html").write_bytes(html)
        sample = {"id": "fixture", "url": "https://publisher.example/article", "snapshot": "article.html",
                  "sha256": hashlib.sha256(html).hexdigest(), "retrieved_at": "2024-02-10T04:00:00Z",
                  "now": "2024-02-10T04:00:00Z", "window": "calendar_today",
                  "expected": {"status": "verified", "publication": {
                      "published_on": "2024-02-10", "published_at": None, "precision": "day"}}}
        (folder / "dates.json").write_text(json.dumps({"samples": [sample]}))
        dates = json.loads(subprocess.check_output(
            [sys.executable, "-B", self.root / "scripts/spec82-date-benchmark.py", folder / "dates.json"],
            cwd=folder, env={"PATH": ""}, timeout=15))
        self.assertEqual((dates["dates_correct"], dates["status_correct"]), (1, 1))
        rows = ["utc_month,provider,settled_cny_cents,statement_sha256"]
        for name, cents in (("baidu", 0), ("aliyun", 1), ("tencent", 0)):
            statement = f"fixture {name} {cents}".encode()
            (folder / f"{name}.statement").write_bytes(statement)
            rows.append(f"2024-02,{name},{cents},{hashlib.sha256(statement).hexdigest()}")
        (folder / "settled.csv").write_text("\n".join(rows))
        # Explicit fixture database only. Never invoke the production-path CLI.
        script = """
import { createPersistentBudgetLedger } from './provider-budget.mjs';
import { reconcile } from './provider-month.mjs';
const dir = process.argv[1];
const databasePath = dir + '/fixture.sqlite';
const ledger = createPersistentBudgetLedger({databasePath, initialize: true, now: () => Date.parse('2024-02-28')});
try { ledger.reserve('aliyun', 1); } finally { ledger.close(); }
console.log(JSON.stringify(reconcile(dir, '2024-02', {databasePath, now: () => Date.parse('2024-03-01')})));
"""
        receipt = json.loads(subprocess.check_output(
            [node, "--input-type=module", "-e", script, folder], cwd=self.root / "runtime/gateway", env={}, timeout=10))
        self.assertEqual((receipt["settled_cents"], receipt["reserved_cents"]), (1, 1))
        self.assertFalse(receipt["next_allocation"]["applied"])
        self.assertEqual(sum(receipt["next_allocation"]["limits_cents"].values()), 1000)
        subprocess.run(["python3", "-B", "-c", """
from contextlib import closing
from spec82_subscription_health import SubscriptionHealth
import sys
source = {"source_id": "fixture", "publisher": "fixture", "host": "news.example.org"}
with closing(SubscriptionHealth(sys.argv[1], clock=lambda: clock)) as health:
    clock = 1704153600  # Jan 2, 2024 UTC
    for _ in range(30):
        assert health.check("/fixture", source, [])
        clock += 86400
    clock += 86400
    assert not health.check("/fixture", source)
""", folder], cwd=self.root / "scripts", check=True, timeout=10)
        registry = folder / "active.json"
        registry.write_text('{"version":1,"routes":{}}')
        audit = folder / "gateway.jsonl"
        audit.write_text("".join(json.dumps({"trace_id": f"00000000-0000-4000-8000-{i:012}", "tool": "web_search",
            "outcome": "ok", "verified_sources": {"month": "2024-02", "hosts": ["news.example.org"]}}) + "\n"
            for i in range(2)))
        candidates = json.loads(subprocess.check_output([
            "python3", "-B", self.root / "scripts/spec82-subscription-candidates.py", "--month", "2024-02",
            "--audit", audit, "--subscriptions", registry, "--minimum-searches", "2",
            "--health-directory", folder], cwd=folder, timeout=10))
        self.assertEqual(candidates["auto_disabled"], [
            {"source_id": "fixture", "disabled_on": "2024-02-02", "reason": "fetch_failed"}])
        self.assertEqual(candidates["candidates"], [{"host": "news.example.org", "searches": 2}])

    def test_staged_release_wrapper_exercises_complete_offline_evaluation_before_commit(self):
        self.previous_runtime()
        self.overlay_fixture()
        packages = SOURCE / "gateway/node_modules"
        self.assertTrue((packages / "jsdom/package.json").is_file(), "provision locked gateway dependencies first")
        actual_node = os.environ.get("WAG_TEST_NODE") or shutil.which("node")
        self.assertTrue(actual_node, "provision Node 22 first")
        node = self.root / "runtime/node/bin/node"
        node.unlink()
        node.symlink_to(Path(actual_node).resolve())
        for name in ("package.json", "package-lock.json"):
            shutil.copy2(SOURCE / "gateway" / name, self.source / "gateway" / name)
        subprocess.run(["git", "-C", str(self.source), "add", "."], check=True)
        subprocess.run(["git", "-C", str(self.source), "-c", "user.name=Fixture", "-c",
                        "user.email=fixture@example.invalid", "commit", "-qm",
                        "Reviewed release fixture locks\n\nCo-Authored-By: Claude Code <noreply@anthropic.com>"], check=True)
        self.env["TEST_REAL_GATEWAY_PACKAGES"] = str(packages)
        before, original = self.snapshot(), self.settings.read_bytes()
        tx = self.prepare_overlay()
        # Runtime core readiness permits public degradation; evaluator policy is
        # independent and must still return nonzero for degraded/gate-failed runs.
        activated = self.command("activate", tx, FAIL_PUBLIC="1")
        self.assertEqual(activated.returncode, 0, activated.stderr)
        self.assertEqual(json.loads(activated.stdout)["public_readiness"], "degraded")
        self.check_installed_monthly_reports(node)
        result = subprocess.run([str(node), "--test", str(SOURCE / "gateway/release-rehearsal.test.mjs")],
                                env={**self.env, "WAG_TEST_RELEASE_ROOT": str(self.root),
                                     "WAG_TEST_GATEWAY_DIRECTORY": str(self.root / "runtime/gateway"),
                                     "WAG_TEST_PROXY_DIRECTORY": str(self.root / "runtime/proxy"),
                                     "WAG_TEST_RELEASE_WRAPPER": str(self.root / "scripts/eval-release.sh"),
                                     "WAG_TEST_RELEASE_EVIDENCE": str(tx / "offline-evidence")},
                                capture_output=True, text=True, timeout=50)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.command("commit", tx).returncode, 0)
        provenance = json.loads((tx / "provenance.json").read_text())
        import hashlib
        for module in ("server.mjs", "search.mjs", "evidence-metadata.mjs", "eval-runner.mjs", "eval-case.mjs", "eval-core.mjs",
                       "provider-month.mjs", "spec82-evidence.mjs"):
            name = "runtime/gateway/" + module
            self.assertEqual(hashlib.sha256((self.root / name).read_bytes()).hexdigest(),
                             provenance["inventory"][name]["sha256"])
        evidence = tx / "offline-evidence"
        reports = [json.loads(file.read_text()) for file in evidence.glob("*.json")]
        self.assertEqual(len(reports), 5, "retain every outcome, even reports with the same second stamp")
        self.assertEqual({report["status"] for report in reports}, {"passed", "failed", "degraded"})
        self.assertTrue(all(report["acceptance_scope"] == "deterministic_offline" for report in reports))
        self.assertNotIn("offline-release-fixture-only-not-a-live-token", json.dumps(reports))
        shutil.rmtree(self.root / "reports")  # only this fixture's newly created tree
        self.assertEqual(self.command("restore", tx).returncode, 0)
        self.assertEqual(self.settings.read_bytes(), original)
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(list(evidence.glob("*.json")), "sanitized evidence survives coordinated restore")
        self.retain_evidence(tx, "complete-release")

    def retain_evidence(self, tx, label, command=None):
        destination = os.environ.get("WAG_OFFLINE_EVIDENCE_DIR")
        if not destination:
            return
        output = Path(destination).resolve()
        self.assertTrue(output.is_relative_to(SOURCE), "evidence must stay in the owning repository")
        output = output / label
        output.mkdir(parents=True, exist_ok=True)
        if command is not None:
            # Preparation can fail before a transaction exists. Retain a fixed
            # classification and measured exit, never raw dependency output.
            diagnostic = {"classification": label, "exit_code": command.returncode,
                          "reviewed_revision": subprocess.check_output(
                              ["git", "-C", str(self.source), "rev-parse", "HEAD"], text=True).strip()}
            (output / "diagnostic.json").write_text(json.dumps(diagnostic, indent=2) + "\n")
        if tx is None:
            return
        for name in ("provenance.json", "state.json", "searxng/state.json"):
            file = tx / name
            if file.exists():
                value = json.loads(file.read_text())
                self.assertNotIn("dummy-sensitive-output", json.dumps(value))
                (output / name.replace("/", "-")).write_text(json.dumps(value, indent=2) + "\n")
        if (tx / "offline-evidence").exists():
            shutil.copytree(tx / "offline-evidence", output / "evaluations", dirs_exist_ok=True)

    def test_standalone_shell_uses_exclusive_backups_and_restores_failed_apply(self):
        self.overlay_fixture()
        original = self.settings.read_bytes()
        backup_root = self.base / "backups"
        args = ["bash", str(SOURCE / "scripts/searxng-apply-overlay.sh"),
                str(SOURCE / "config/searxng/settings-overlay.yml"), "--settings", str(self.settings),
                "--backup-root", str(backup_root), "--stamp", "fixed"]
        result = subprocess.run(args, env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        effective = self.settings.read_bytes()
        effects = self.effects.read_bytes()
        result = subprocess.run(args, env=self.env, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.settings.read_bytes(), effective)
        self.assertEqual(self.effects.read_bytes(), effects, "collision must never restore another backup")
        backup = backup_root / "overlay-fixed"
        self.assertEqual((backup / "settings.yml").read_bytes(), original)
        self.assertEqual(self.overlay_command("restore", backup).returncode, 0)
        args[-1] = "failure"
        result = subprocess.run(args, env={**self.env, "FAIL_OVERLAY": "1"},
                                capture_output=True, text=True, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.settings.read_bytes(), original)
        self.assertNotIn("dummy-sensitive-output", result.stdout + result.stderr)

    def test_overlay_digests_ignore_credentials_but_detect_relevant_configuration(self):
        self.overlay_fixture()
        first = self.prepare_overlay()
        provenance = json.loads((first / "provenance.json").read_text())["searxng"]
        self.assertEqual(self.command("abort", first).returncode, 0)
        self.settings.write_text(self.settings.read_text().replace("dummy-password", "different-dummy-password")
                                 .replace("dummy-settings-secret", "different-dummy-settings-secret")
                                 .replace("dummy-engine-secret", "different-dummy-engine-secret"))
        second = self.prepare_overlay()
        self.assertEqual(json.loads((second / "provenance.json").read_text())["searxng"], provenance)
        self.assertEqual(self.command("abort", second).returncode, 0)
        self.settings.write_text(self.settings.read_text().replace(":7999", ":7888"))
        third = self.prepare_overlay()
        changed = json.loads((third / "provenance.json").read_text())["searxng"]
        self.assertNotEqual(changed["effective_digest"], provenance["effective_digest"])
        self.assertNotEqual(changed["outgoing_digest"], provenance["outgoing_digest"])
        self.assertEqual(changed["engines_digest"], provenance["engines_digest"])
        self.assertEqual(self.command("abort", third).returncode, 0)

    def test_coordinated_crash_and_dependency_commit_failure_restore_overlay(self):
        self.previous_runtime()
        self.overlay_fixture()
        before, original = self.snapshot(), self.settings.read_bytes()
        tx = self.prepare_overlay()
        self.assertNotEqual(self.command("activate", tx, CRASH="1").returncode, 0)
        self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "activating")
        self.assertNotEqual(self.settings.read_bytes(), original)
        self.assertEqual(self.command("abort", tx).returncode, 0)
        self.assertEqual(self.settings.read_bytes(), original)
        self.assertEqual(self.snapshot(), before)
        tx = self.prepare_overlay()
        self.assertEqual(self.command("activate", tx).returncode, 0)
        (tx / "candidate/runtime/gateway/node_modules/express/package.json").write_text('{"version":"0.0.0"}')
        self.assertNotEqual(self.command("commit", tx).returncode, 0)
        self.assertEqual(self.settings.read_bytes(), original)
        self.assertEqual(self.snapshot(), before)

    def test_incomplete_inventory_and_failed_locked_install_never_mutate_runtime_or_overlay(self):
        self.previous_runtime()
        self.overlay_fixture()
        before, original = self.snapshot(), self.settings.read_bytes()
        for failure in ({"FAIL_INSTALL": "1"}, {"FAIL_PIP": "1"}):
            with self.subTest(failure=failure):
                result = self.command("prepare", self.source, "--target", self.root, "--units", self.units,
                                      "--searxng-settings", self.settings, **failure)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.snapshot(), before)
                self.assertEqual(self.settings.read_bytes(), original)
                self.assertFalse((self.root / ".release-pending").exists())
                self.assertNotIn("service restart", self.effects.read_text())
                self.retain_evidence(None, "prepare-" + next(iter(failure)).lower(), result)
        subprocess.run(["git", "-C", str(self.source), "rm", "gateway/evidence-metadata.mjs"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.source), "-c", "user.name=Fixture", "-c",
                        "user.email=fixture@example.invalid", "commit", "-qm",
                        "Incomplete fixture inventory\n\nCo-Authored-By: Claude Code <noreply@anthropic.com>"], check=True)
        result = self.command("prepare", self.source, "--target", self.root, "--units", self.units,
                              "--searxng-settings", self.settings)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("required release inventory missing", result.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.settings.read_bytes(), original)
        self.assertEqual(list((self.root / "releases").iterdir()), [])
        self.retain_evidence(None, "prepare-incomplete-inventory", result)

    def test_missing_complete_release_entrypoints_rejects_staging(self):
        for name in ("gateway/eval-core.mjs", "scripts/eval-release.sh", "proxy/public-address.mjs"):
            with self.subTest(name=name):
                file = self.source / name
                original = file.read_bytes()
                subprocess.run(["git", "-C", str(self.source), "rm", name], check=True, capture_output=True)
                subprocess.run(["git", "-C", str(self.source), "-c", "user.name=Fixture", "-c",
                                "user.email=fixture@example.invalid", "commit", "-qm",
                                "Incomplete release entrypoint\n\nCo-Authored-By: Claude Code <noreply@anthropic.com>"], check=True)
                result = self.command("prepare", self.source, "--target", self.root, "--units", self.units)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("required release inventory missing", result.stderr)
                self.assertFalse((self.root / ".release-pending").exists())
                file.write_bytes(original)
                subprocess.run(["git", "-C", str(self.source), "add", name], check=True)
                subprocess.run(["git", "-C", str(self.source), "-c", "user.name=Fixture", "-c",
                                "user.email=fixture@example.invalid", "commit", "-qm",
                                "Restore fixture entrypoint\n\nCo-Authored-By: Claude Code <noreply@anthropic.com>"], check=True)

    def test_same_revision_cannot_hide_mixed_installed_modules_config_versions_or_overlay(self):
        import yaml
        self.previous_runtime()
        self.overlay_fixture()
        before, original = self.snapshot(), self.settings.read_bytes()
        for drift in ("module", "version", "overlay"):
            with self.subTest(drift=drift):
                tx = self.prepare_overlay()
                revision = json.loads((tx / "provenance.json").read_text())["reviewed_revision"]
                self.assertEqual(self.command("activate", tx).returncode, 0)
                if drift == "module":
                    (self.root / "runtime/gateway/evidence-metadata.mjs").write_text("// different installed helper\n")
                elif drift == "version":
                    (tx / "candidate/runtime/gateway/node_modules/express/package.json").write_text('{"version":"0.0.0"}')
                else:
                    value = yaml.safe_load(self.settings.read_text())
                    # Same as the engine drift above: invert the reviewed state so
                    # the mutation is real whatever the overlay pins.
                    value["engines"][0]["disabled"] = not value["engines"][0].get("disabled", False)
                    self.settings.write_text(yaml.safe_dump(value))
                result = self.command("commit", tx)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(json.loads((tx / "provenance.json").read_text())["reviewed_revision"], revision)
                expected = dict(before)
                self.assertEqual(self.snapshot(), expected)
                self.assertEqual(self.settings.read_bytes(), original)
                self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "restored")
                self.retain_evidence(tx, "drift-" + drift)

    def test_per_engine_proxy_choices_are_preserved_in_effective_verification(self):
        import yaml
        self.overlay_fixture()
        value = yaml.safe_load(self.settings.read_text())
        value["engines"][0]["proxies"] = {"https://": ["socks5://dummy:dummy-password@127.0.0.1:9000"]}
        self.settings.write_text(yaml.safe_dump(value))
        tx = self.prepare_overlay()
        self.assertEqual(self.command("activate", tx).returncode, 0)
        engines = {e["name"]: e for e in yaml.safe_load(self.settings.read_text())["engines"]}
        self.assertEqual(engines["google"]["proxies"], value["engines"][0]["proxies"])
        engines["google"]["proxies"]["https://"] = ["socks5://127.0.0.1:9001"]
        changed = yaml.safe_load(self.settings.read_text())
        changed["engines"] = list(engines.values())
        self.settings.write_text(yaml.safe_dump(changed))
        self.assertNotEqual(self.command("commit", tx).returncode, 0)
        self.assertEqual(yaml.safe_load(self.settings.read_text()), value)

    def test_restore_missing_target_and_failed_snapshot_copy_are_retryable(self):
        self.previous_runtime()
        self.overlay_fixture()
        self.env["OVERLAY_INACTIVE"] = "1"
        before, original = self.snapshot(), self.settings.read_bytes()
        tx = self.prepare_overlay()
        self.assertEqual(self.command("activate", tx).returncode, 0)
        self.assertEqual(self.command("commit", tx).returncode, 0)
        snapshot = tx / "searxng/settings.yml"
        saved = self.base / "saved-snapshot.yml"
        snapshot.rename(saved)
        result = self.command("restore", tx)
        self.assertNotEqual(result.returncode, 0)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["overlay_restore_errors"], ["snapshot_copy"])
        self.assertEqual(self.snapshot(), before)
        saved.rename(snapshot)
        self.settings.unlink()
        result = self.command("restore", tx)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.settings.read_bytes(), original)
        self.assertIn("service stop searxng.service", self.effects.read_text())
        self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "restored")

    def test_prepare_refuses_incomplete_provider_contract_receipt(self):
        gate = self.source / "scripts/provider-release-gate.mjs"
        gate.write_text('console.log(JSON.stringify({status: "passed", tests: 3, skipped: 0}));\n')
        subprocess.run(["git", "-C", str(self.source), "add", str(gate)], check=True)
        subprocess.run(["git", "-C", str(self.source), "-c", "user.name=Fixture", "-c",
                        "user.email=fixture@example.invalid", "commit", "-qm", "Incomplete provider gate"], check=True)
        result = self.command("prepare", self.source, "--target", self.root, "--units", self.units)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("provider contract gate evidence mismatch", result.stderr)
        self.assertFalse((self.root / ".release-pending").exists())
        self.assertNotIn("service restart", self.effects.read_text())

    def test_prepare_stages_reviewed_production_inventory_without_activation(self):
        tx = self.prepare()
        receipt = json.loads((tx / "provenance.json").read_text())["versions"]["provider_gate"]
        self.assertEqual(receipt["budget_checks"]["exhausted_cents"], 1000)
        self.assertEqual(receipt["settlement"], {"settled_cents": 1000, "offset_rejected": True,
                                               "missing_free_statement_rejected": True, "ledger_unchanged": True})
        candidate = tx / "candidate"
        for name in ("runtime/gateway/search.mjs", "runtime/gateway/public/evals.html",
                     "runtime/gateway/eval-runner.mjs", "runtime/crawl4ai-service/app.py",
                     "runtime/proxy/server.mjs",
                     "eval/samples.json", "scripts/searxng-apply-overlay.sh",
                     "systemd/web-access-artifact-cleanup.timer"):
            self.assertTrue((candidate / name).is_file(), name)
        self.assertFalse((candidate / "runtime/gateway/search.test.mjs").exists())
        self.assertFalse((candidate / "runtime/gateway/fixtures").exists())
        self.assertFalse((self.root / "runtime/gateway/server.mjs").exists())
        effects = self.effects.read_text()
        self.assertIn("npm ci", effects)
        self.assertIn("--requirement", effects)
        self.assertNotIn("service restart", effects)
        self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "prepared")

    def snapshot(self):
        result = {}
        for base, prefix in ((self.root, "root"), (self.units, "units")):
            for file in base.rglob("*"):
                rel = file.relative_to(base)
                if rel.parts[0] == "releases" or rel.name.startswith(".release-"):
                    continue
                if file.is_symlink():
                    result[prefix + "/" + str(rel)] = ("link", os.readlink(file))
                elif file.is_file():
                    result[prefix + "/" + str(rel)] = ("file", file.read_bytes(), file.stat().st_mode & 0o777)
                elif file.is_dir():
                    result[prefix + "/" + str(rel)] = ("directory",)
        return result

    def previous_runtime(self):
        for name, content in {"runtime/gateway/server.mjs": "// previous runtime\n",
                              "runtime/gateway/obsolete.mjs": "// obsolete owned code\n",
                              "runtime/gateway/obsolete.test.mjs": "// previously shipped test\n",
                              "runtime/gateway/reports/keep.json": "retained report",
                              "runtime/gateway/operator.env": "DUMMY_SECRET=keep",
                              "config/operator.conf": "keep unrelated config",
                              "artifacts/keep.pdf": "keep artifact",
                              "scripts/obsolete.sh": "#!/bin/bash\n",
                              "scripts/operator.conf": "keep unrelated config"}.items():
            file = self.root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(content)
        (self.units / "web-access-gateway.service").symlink_to("/dummy/previous-unit")
        (self.units / "unrelated.service").write_text("keep unrelated unit")

    def test_activation_synchronizes_owned_files_and_abort_restores_exact_absence(self):
        self.previous_runtime()
        before = self.snapshot()
        tx = self.prepare()
        result = self.command("activate", tx)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / "runtime/gateway/obsolete.mjs").exists())
        self.assertFalse((self.root / "runtime/gateway/obsolete.test.mjs").exists())
        self.assertFalse((self.root / "scripts/obsolete.sh").exists())
        for name in ("runtime/gateway/operator.env", "runtime/gateway/reports/keep.json",
                     "config/operator.conf", "artifacts/keep.pdf", "scripts/operator.conf"):
            self.assertEqual(self.snapshot()["root/" + name], before["root/" + name])
        for unit in (SOURCE / "systemd").glob("web-access-*.*"):
            self.assertEqual((self.root / "systemd" / unit.name).read_bytes(), unit.read_bytes())
            self.assertEqual(os.readlink(self.units / unit.name), str(self.root / "systemd" / unit.name))
        self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "activated")
        self.assertIn("web-access-artifact-cleanup.timer", self.effects.read_text())
        result = self.command("abort", tx)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_absent_cleanup_timer_activates_installs_and_commits(self):
        unit = "web-access-artifact-cleanup.timer"
        self.env["ABSENT_UNIT"] = unit
        self.assertFalse((self.units / unit).exists())
        tx = self.prepare()
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["services"][unit], {"active": False, "enabled": "not-found"})
        result = self.command("activate", tx)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "activated")
        for name in ("web-access-artifact-cleanup.service", unit):
            self.assertTrue((self.units / name).is_file(), name)
            self.assertEqual(os.readlink(self.units / name), str(self.root / "systemd" / name))
        self.assertIn("service enable --now " + unit, self.effects.read_text(),
                      "the real cleanup installer must install and start the timer")
        self.assertEqual(self.command("commit", tx).returncode, 0)
        self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "committed")

    def test_absent_units_restore_committed_release_without_enablement_commands(self):
        units = ("web-access-egress-proxy.service", "web-access-crawl4ai.service",
                 "web-access-gateway.service",
                 "web-access-healthcheck.timer", "web-access-artifact-cleanup.timer")
        self.env["ABSENT_UNITS"] = " ".join(units)
        before = self.snapshot()
        tx = self.prepare()
        state = json.loads((tx / "state.json").read_text())
        for unit in units:
            self.assertEqual(state["services"][unit], {"active": False, "enabled": "not-found"})
        result = self.command("activate", tx)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.command("commit", tx).returncode, 0)
        self.effects.write_text("")
        result = self.command("restore", tx)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["status"], "restored")
        self.assertNotIn("restore_errors", state)
        self.assertFalse((self.root / ".release-pending").exists())
        self.assertEqual(self.snapshot(), before)
        actions = self.effects.read_text().splitlines()
        self.assertFalse(any(action.startswith(("service enable ", "service disable ",
                                               "service mask ", "service start ")) for action in actions))
        self.assertEqual(self.command("restore", tx).returncode, 0, "restore remains idempotent")

    def test_disabled_restore_issues_disable_and_keeps_genuine_failure_retryable(self):
        unit = "web-access-gateway.service"
        (self.units / unit).write_text("# previous disabled unit\n")
        before = self.snapshot()
        tx = self.prepare()
        self.assertEqual(json.loads((tx / "state.json").read_text())["services"][unit]["enabled"], "disabled")
        self.assertEqual(self.command("activate", tx).returncode, 0)
        result = self.command("restore", tx, FAIL_ACTION="disable", FAIL_ACTION_UNIT=unit)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("snapshot restoration failed: service_restore", result.stderr)
        self.assertNotIn("dummy-sensitive-output", result.stdout + result.stderr)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["status"], "restore_failed")
        self.assertEqual(state["restore_errors"], ["service_restore"])
        self.assertTrue((self.root / ".release-pending").exists())
        self.assertIn("service disable " + unit, self.effects.read_text())
        self.effects.write_text("")
        result = self.command("restore", tx)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("service disable " + unit, self.effects.read_text())
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["status"], "restored")
        self.assertNotIn("restore_errors", state)
        self.assertFalse((self.root / ".release-pending").exists())
        self.assertEqual(self.snapshot(), before)

    def test_enabled_unit_files_are_restored_before_enable_and_start(self):
        unit = "web-access-gateway.service"
        previous = self.root / "systemd" / unit
        previous.parent.mkdir()
        previous.write_text("# previous enabled unit\n")
        (self.units / unit).symlink_to(previous)
        self.env.update(PRIOR_ENABLED_UNIT=unit, PRIOR_ACTIVE_UNIT=unit, REQUIRE_UNIT_FILES="1")
        before = self.snapshot()
        for enabled in ("enabled", "enabled-runtime", "masked-runtime"):
            with self.subTest(enabled=enabled):
                self.env["PRIOR_ENABLED_STATE"] = enabled
                tx = self.prepare()
                self.assertEqual(self.command("activate", tx).returncode, 0)
                # The old unit is only available again once BOTH its target code
                # and the unit-dir link have been restored from the snapshot.
                (self.units / unit).unlink()
                previous.unlink()
                result = self.command("restore", tx)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                if enabled in {"enabled", "enabled-runtime"}:
                    option = "--runtime " if enabled == "enabled-runtime" else ""
                    self.assertIn("service enable " + option + unit, self.effects.read_text())
                else:
                    self.assertIn("service mask --runtime " + unit, self.effects.read_text())
                self.assertEqual(self.snapshot(), before)
                self.assertFalse((self.root / ".release-pending").exists())

    def test_absent_systemctl_fixture_matches_measured_exit_codes(self):
        unit = "web-access-artifact-cleanup.timer"
        env = {**self.env, "ABSENT_UNIT": unit}
        for action, code, output in (("stop", 5, ""), ("start", 5, ""),
                                     ("disable", 1, ""), ("enable", 1, ""),
                                     ("is-active", 3, "inactive"), ("is-enabled", 1, "not-found"),
                                     ("mask", 0, ""), ("is-enabled", 1, "masked"),
                                     ("is-active", 3, "inactive")):
            with self.subTest(action=action, output=output):
                result = subprocess.run([str(self.bin / "systemctl"), action, unit],
                                        env=env, capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, code, result.stdout + result.stderr)
                self.assertEqual(result.stdout.strip(), output)

    def test_required_restore_service_actions_keep_failures_fatal_and_recorded(self):
        unit = "web-access-gateway.service"
        (self.units / unit).write_text("# previous unit\n")
        before = self.snapshot()
        for action, enabled, active in (("enable", "enabled", False),
                                        ("mask", "masked", False),
                                        ("start", "enabled", True),
                                        ("daemon-reload", "enabled", False)):
            with self.subTest(action=action):
                self.env.update(PRIOR_ENABLED_UNIT=unit, PRIOR_ENABLED_STATE=enabled,
                                PRIOR_ACTIVE_UNIT=unit if active else "")
                tx = self.prepare()
                self.assertEqual(self.command("activate", tx).returncode, 0)
                result = self.command("restore", tx, FAIL_ACTION=action,
                                      FAIL_ACTION_UNIT="" if action == "daemon-reload" else unit)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("dummy-sensitive-output", result.stdout + result.stderr)
                state = json.loads((tx / "state.json").read_text())
                self.assertEqual(state["status"], "restore_failed")
                self.assertEqual(state["restore_errors"], ["service_restore"])
                self.assertTrue((self.root / ".release-pending").exists())
                result = self.command("restore", tx)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.snapshot(), before)
                self.assertFalse((self.root / ".release-pending").exists())

    def test_not_loaded_units_allow_activation(self):
        self.previous_runtime()
        before = self.snapshot()
        units = ("web-access-egress-proxy.service", "web-access-crawl4ai.service",
                 "web-access-gateway.service",
                 "web-access-healthcheck.timer", "web-access-artifact-cleanup.timer")
        for unit in units:
            with self.subTest(unit=unit):
                tx = self.prepare()
                result = self.command("activate", tx, NOT_LOADED_UNIT=unit)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(json.loads(result.stdout)["status"], "activated")
                result = self.command("restore", tx)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                state = json.loads((tx / "state.json").read_text())
                self.assertEqual(state["status"], "restored")
                self.assertNotIn("service_stop", state.get("restore_errors", []))
                self.assertFalse((self.root / ".release-pending").exists())
                self.assertEqual(self.snapshot(), before)

    def test_not_loaded_units_allow_explicit_restore(self):
        self.previous_runtime()
        before = self.snapshot()
        units = ("web-access-egress-proxy.service", "web-access-crawl4ai.service",
                 "web-access-gateway.service",
                 "web-access-healthcheck.timer", "web-access-artifact-cleanup.timer")
        for unit in units:
            with self.subTest(unit=unit):
                tx = self.prepare()
                self.assertEqual(self.command("activate", tx).returncode, 0)
                result = self.command("restore", tx, NOT_LOADED_UNIT=unit)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                state = json.loads((tx / "state.json").read_text())
                self.assertEqual(state["status"], "restored")
                self.assertNotIn("service_stop", state.get("restore_errors", []))
                self.assertFalse((self.root / ".release-pending").exists())
                self.assertEqual(self.snapshot(), before)

    def test_absent_cleanup_timer_does_not_block_automatic_rollback(self):
        self.previous_runtime()
        self.env["ABSENT_UNIT"] = "web-access-artifact-cleanup.timer"
        before = self.snapshot()
        tx = self.prepare()
        result = self.command("activate", tx, FAIL_SERVICE="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("activation restart failed", result.stderr)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["status"], "restored")
        self.assertNotIn("service_stop", state.get("restore_errors", []))
        self.assertFalse((self.root / ".release-pending").exists())
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.effects.read_text().count(
            "service stop web-access-artifact-cleanup.timer"), 2)

    def test_genuine_stop_failure_aborts_activation_and_records_restore_error(self):
        before = self.snapshot()
        tx = self.prepare()
        result = self.command("activate", tx, FAIL_STOP_UNIT="web-access-artifact-cleanup.timer")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("snapshot restoration failed: service_stop", result.stderr)
        self.assertNotIn("dummy-sensitive-output", result.stdout + result.stderr)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["status"], "restore_failed")
        self.assertEqual(state["restore_errors"], ["service_stop"])
        self.assertTrue((self.root / ".release-pending").exists())
        self.assertNotIn("service restart", self.effects.read_text())
        self.assertEqual(self.effects.read_text().count(
            "service stop web-access-artifact-cleanup.timer"), 2)
        self.assertEqual(self.command("restore", tx).returncode, 0)
        self.assertEqual(self.snapshot(), before)

    def test_genuine_stop_failure_blocks_explicit_restore_and_can_retry(self):
        before = self.snapshot()
        tx = self.prepare()
        self.assertEqual(self.command("activate", tx).returncode, 0)
        result = self.command("restore", tx, FAIL_STOP_UNIT="web-access-gateway.service")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("dummy-sensitive-output", result.stdout + result.stderr)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["status"], "restore_failed")
        self.assertEqual(state["restore_errors"], ["service_stop"])
        self.assertTrue((self.root / ".release-pending").exists())
        self.assertEqual(self.command("restore", tx).returncode, 0)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["status"], "restored")
        self.assertNotIn("restore_errors", state)
        self.assertEqual(self.snapshot(), before)

    def test_readiness_and_interruption_abort_but_public_degradation_can_commit(self):
        self.previous_runtime()
        before = self.snapshot()
        for failure in ({"FAIL_CORE": "1"}, {"INTERRUPT": "1"}, {"INTERRUPT_ONCE": "1"}, {"FAIL_SERVICE": "1"}):
            with self.subTest(failure=failure):
                tx = self.prepare()
                result = self.command("activate", tx, **failure)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.snapshot(), before)
                state = json.loads((tx / "state.json").read_text())
                self.assertEqual(state["status"], "restored")
                if "FAIL_CORE" in failure:
                    self.assertEqual(state["failure_stage"], "core_readiness")
                    self.assertEqual(json.loads(self.command("status", tx).stdout)["failure_stage"], "core_readiness")
                    self.assertEqual(state["readiness_diagnostics"][-1]["error"]["kind"], "core_failure")
                    self.assertNotIn("dummy-sensitive-output", json.dumps(state))
                self.assertNotIn("dummy-preserve-credential", result.stdout + result.stderr)
        tx = self.prepare()
        result = self.command("activate", tx, FAIL_PUBLIC="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["public_readiness"], "degraded")
        self.assertEqual(self.command("commit", tx).returncode, 0)
        self.assertEqual(self.command("restore", tx).returncode, 0)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.command("restore", tx).returncode, 0, "restore is idempotent")

    def test_readiness_timeout_retains_sanitized_failure_diagnostic(self):
        self.previous_runtime()
        tx = self.prepare()
        result = self.command("activate", tx, HEALTH_TIMEOUT="1", WAG_RELEASE_READY_SECONDS="1")
        self.assertNotEqual(result.returncode, 0)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["status"], "restored")
        self.assertEqual(state["readiness_diagnostics"][-1], {
            "layer": "healthcheck", "ok": False,
            "error": {"kind": "healthcheck_timeout"}})
        self.assertNotIn("dummy-sensitive-output", json.dumps(state))

    def test_dependency_failures_leave_runtime_untouched_and_clear_staging(self):
        self.previous_runtime()
        before = self.snapshot()
        for failure in ({"FAIL_INSTALL": "1"}, {"FAIL_PIP": "1"}):
            result = self.command("prepare", self.source, "--target", self.root, "--units", self.units, **failure)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(before, self.snapshot())
            self.assertEqual(list((self.root / "releases").iterdir()), [])
            self.assertFalse((self.root / ".release-pending").exists())

    def test_gateway_endpoint_drift_blocks_commit_without_overwriting_operator_env(self):
        self.previous_runtime()
        file = self.root / "secrets/gateway.env"
        original = file.read_text()
        for key, endpoint in (("SEARXNG_URL", "http://search.fixture.test:8801/search"),
                              ("CRAWL4AI_URL", "http://127.0.0.1:11235/crawl"),
                              ("EGRESS_PROXY", "http://127.0.0.1:7895"),
                              ):
            with self.subTest(endpoint=key):
                file.write_text(original + f'{key}="{endpoint}"\n')
                before = self.snapshot()
                tx = self.prepare()
                self.assertEqual(self.command("activate", tx).returncode, 0)
                changed = file.read_text().replace(endpoint, endpoint + "/different-route")
                file.write_text(changed)
                result = self.command("commit", tx)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("safe configuration changed", result.stderr)
                self.assertEqual(file.read_text(), changed)
                expected = dict(before)
                entry = before["root/secrets/gateway.env"]
                expected["root/secrets/gateway.env"] = ("file", changed.encode(), entry[2])
                self.assertEqual(self.snapshot(), expected)
                self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "restored")
                self.retain_evidence(tx, "gateway-endpoint-" + key.lower())
        file.write_text(original)

    def test_provider_configuration_drift_blocks_commit_without_hashing_credentials(self):
        file = self.root / "secrets/gateway.env"
        file.write_text(file.read_text() + "WAG_SEARCH_BAIDU_ENABLED=0\nWAG_SEARCH_EVIDENCE_POLICY=spec78_legacy\nAPPBUILDER_API_KEY=dummy-provider-one\n")
        provider_file = self.root / "secrets/search-providers.env"
        provider_file.write_text("IQS_API_KEY=dummy-provider-file-one\n")
        tx = self.prepare()
        first = (tx / "provenance.json").read_bytes()
        inventory = json.loads(first)["inventory"]
        for name in ("runtime/gateway/provider-routing.mjs", "runtime/gateway/provider-budget.mjs", "runtime/gateway/provider-adapters.mjs",
                     "runtime/gateway/provider-http-transport.mjs", "runtime/gateway/provider-contract.mjs", "runtime/gateway/spec82-evidence.mjs", "scripts/provider-canary.mjs"):
            self.assertIn(name, inventory)
        self.assertFalse(any(".test." in name or "fixtures/" in name for name in inventory))
        self.assertEqual(self.command("abort", tx).returncode, 0)
        file.write_text(file.read_text().replace("dummy-provider-one", "dummy-provider-two"))
        provider_file.write_text("IQS_API_KEY=dummy-provider-file-two\n")
        tx = self.prepare()
        self.assertEqual(first, (tx / "provenance.json").read_bytes())
        self.assertNotIn("dummy-provider", first.decode())
        self.assertEqual(self.command("activate", tx).returncode, 0)
        file.write_text(file.read_text().replace("WAG_SEARCH_BAIDU_ENABLED=0", "WAG_SEARCH_BAIDU_ENABLED=1"))
        result = self.command("commit", tx)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("safe configuration changed", result.stderr)
        self.assertIn("WAG_SEARCH_BAIDU_ENABLED=1", file.read_text())
        self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "restored")

    def test_source_tier_change_after_activation_prevents_commit(self):
        file = self.root / "secrets/gateway.env"
        file.write_text(file.read_text() + "WAG_SEARCH_EVIDENCE_POLICY=spec82_page_only\nWAG_SEARCH_SOURCE_TIERS=press.example:T2\n")
        tx = self.prepare()
        self.assertEqual(self.command("activate", tx).returncode, 0)
        file.write_text(file.read_text().replace("press.example:T2", "press.example:T5"))
        result = self.command("commit", tx)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("safe configuration changed", result.stderr)
        self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "restored")

    def test_source_tier_configuration_is_bound_without_exposing_the_host_list(self):
        release = runpy.run_path(str(SOURCE / "scripts/release.py"))
        configure = release["safe_configuration"]
        file = self.root / "secrets/gateway.env"
        original = file.read_text()

        def project(tiers, policy="spec82_page_only"):
            file.write_text(original + f"WAG_SEARCH_EVIDENCE_POLICY={policy}\nWAG_SEARCH_SOURCE_TIERS={tiers}\n")
            return configure(self.root, self.source, {})

        with patch.dict(configure.__globals__, {"run": Mock(return_value=("fixture bind", 0))}):
            self.assertNotIn("search_source_tiers_sha256", configure(self.root, self.source, {}))
            first = project("press.example:T2,portal.example:T5")
            self.assertNotIn("press.example", json.dumps(first))
            self.assertEqual(first, project("portal.example:T5,press.example:T2"))
            self.assertNotEqual(first, project("press.example:T3,portal.example:T5"))
            with self.assertRaisesRegex(release["ReleaseError"], "invalid search source tiers"):
                project("press.example:T1", "spec78_legacy")
            for value in ("press.example:T1,press.example:T2", "*.example:T5", "press.example:T6",
                          "127.0.0.1:T1", "press..example:T3", "press.example:443:T1", "-host.example:T1"):
                with self.assertRaisesRegex(release["ReleaseError"], "invalid search source tiers"):
                    project(value)

    def test_local_index_configuration_requires_page_policy_and_regular_inputs(self):
        release = runpy.run_path(str(SOURCE / "scripts/release.py"))
        configure = release["safe_configuration"]
        file = self.root / "secrets/gateway.env"
        original = file.read_text()
        page_only = original + "WAG_SEARCH_EVIDENCE_POLICY=spec82_page_only\n"
        directory = self.base / "trusted index"
        directory.mkdir()
        database = directory / "index.sqlite"
        database.touch()
        publishers = directory / "publishers.json"
        publishers.write_text("{}")
        linked = self.base / "linked-index"
        linked.symlink_to(directory, target_is_directory=True)

        def set_local(env, path):
            file.write_text(env + f"WAG_SEARCH_LOCAL_INDEX_DIR={json.dumps(str(path))}\n")

        with patch.dict(configure.__globals__, {"run": Mock(return_value=("fixture bind", 0))}):
            self.assertNotIn("search_local_index_dir", configure(self.root, self.source, {}))
            set_local(original, directory)
            with self.assertRaisesRegex(release["ReleaseError"], "requires spec82_page_only"):
                configure(self.root, self.source, {})
            for invalid in ("", "relative-index", "/", linked, directory / "missing"):
                with self.subTest(directory=invalid):
                    set_local(page_only, invalid)
                    with self.assertRaisesRegex(release["ReleaseError"], "invalid local search index directory"):
                        configure(self.root, self.source, {})
            set_local(page_only, directory)
            self.assertEqual(configure(self.root, self.source, {})["search_local_index_dir"], str(directory))
            vocabulary = directory / "expansion.json"
            vocabulary.write_bytes(b"{}")
            expected = release["digest"](vocabulary.read_bytes())
            enabled = page_only + f"WAG_SEARCH_LOCAL_EXPANSION_SHA256={expected}\nWAG_SEARCH_LOCAL_OPENCC=1\n"
            file.write_text(enabled)
            with self.assertRaisesRegex(release["ReleaseError"], "expansion configuration"):
                configure(self.root, self.source, {})
            set_local(enabled, directory)
            self.assertEqual(configure(self.root, self.source, {})["search_local_expansion"],
                             {"WAG_SEARCH_LOCAL_EXPANSION_SHA256": expected, "WAG_SEARCH_LOCAL_OPENCC": "1"})
            vocabulary.write_bytes(b"{}\n")
            with self.assertRaisesRegex(release["ReleaseError"], "expansion digest"):
                configure(self.root, self.source, {})
            vocabulary.unlink()
            vocabulary.symlink_to(publishers)
            with self.assertRaisesRegex(release["ReleaseError"], "expansion input"):
                configure(self.root, self.source, {})
            set_local(page_only, directory)
            publishers.unlink()
            with self.assertRaisesRegex(release["ReleaseError"], "invalid local search index inputs"):
                configure(self.root, self.source, {})
            publishers.symlink_to(database)
            with self.assertRaisesRegex(release["ReleaseError"], "invalid local search index inputs"):
                configure(self.root, self.source, {})

    def test_local_index_is_inventoried_and_path_drift_restores_older_runtime(self):
        self.previous_runtime()
        self.env["PRIOR_ACTIVE_UNIT"] = "web-access-gateway.service"
        file = self.root / "secrets/gateway.env"
        page_only = file.read_text() + "WAG_SEARCH_EVIDENCE_POLICY=spec82_page_only\n"
        file.write_text(page_only)
        baseline = self.prepare()
        default_digest = json.loads((baseline / "provenance.json").read_bytes())["safe_configuration_digest"]
        self.assertEqual(self.command("abort", baseline).returncode, 0)

        directories = [self.base / "old index", self.base / "new index"]
        for directory in directories:
            directory.mkdir()
            (directory / "index.sqlite").write_bytes(b"operator's fixture index")
            (directory / "publishers.json").write_text("{}")
        file.write_text(page_only + f"WAG_SEARCH_LOCAL_INDEX_DIR={json.dumps(str(directories[0]))}\n")
        tx = self.prepare()
        provenance = (tx / "provenance.json").read_bytes()
        loaded = json.loads(provenance)
        self.assertNotEqual(loaded["safe_configuration_digest"], default_digest)
        for name in ("runtime/gateway/local-index.mjs", "runtime/gateway/spec82-index-search.mjs",
                     "runtime/gateway/spec82-index-evidence.mjs", "runtime/gateway/spec82-page-identity.mjs",
                     "runtime/gateway/spec82-reprint-fusion.mjs", "runtime/gateway/spec82-rrf.mjs",
                     "runtime/gateway/news-verified.mjs", "scripts/spec82-index-search.py",
                     "scripts/spec82_index.py", "scripts/spec82_query_expansion.py",
                     "scripts/spec82-index-maintenance.sh", "scripts/spec82-index-ingest.py",
                     "scripts/spec82-subscription-poll.py", "scripts/spec82-subscription-probe.py",
                     "scripts/spec82_snapshot_batch.py", "scripts/spec82_subscription_health.py",
                     "scripts/spec82-rsshub-registry.json",
                     "runtime/gateway/spec82-subscription-evidence.mjs"):
            self.assertIn(name, loaded["inventory"])
        self.assertNotIn(str(directories[0]).encode(), provenance)
        active = self.command("activate", tx)
        self.assertEqual(active.returncode, 0, active.stderr)

        changed = page_only + f"WAG_SEARCH_LOCAL_INDEX_DIR={json.dumps(str(directories[1]))}\n"
        file.write_text(changed)
        result = self.command("commit", tx)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("safe configuration changed", result.stderr)
        self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "restored")
        self.assertEqual(file.read_text(), changed)
        self.assertEqual((self.root / "runtime/gateway/server.mjs").read_text(), "// previous runtime\n")
        self.assertFalse((self.root / "runtime/gateway/local-index.mjs").exists())
        self.assertIn("service start web-access-gateway.service", self.effects.read_text())
        for directory in directories:
            self.assertEqual((directory / "index.sqlite").read_bytes(), b"operator's fixture index")

    def test_gateway_endpoint_projection_is_credential_insensitive_and_parsed(self):
        file = self.root / "secrets/gateway.env"
        original = file.read_text()
        file.write_text(original + '''export SEARXNG_URL="https://dummy-user:dummy-password@SEARCH.fixture.test:443/search?token=dummy-query#secret"
CRAWL4AI_URL='http://127.0.0.1:11235'
EGRESS_PROXY=http://dummy-user:dummy-password@127.0.0.1:7895
''')
        tx = self.prepare()
        first = (tx / "provenance.json").read_bytes()
        self.assertIn("safe_configuration_digest", json.loads(first))
        self.assertEqual(self.command("abort", tx).returncode, 0)
        file.write_text(file.read_text().replace("dummy-password", "rotated-password").replace("dummy-query", "rotated-query").replace("#secret", "#rotated")
                        .replace("export SEARXNG_URL=", "SEARXNG_URL=").replace("SEARCH.fixture.test:443", "search.fixture.test")
                        .replace("CRAWL4AI_URL='http://127.0.0.1:11235'", "CRAWL4AI_URL=http://127.0.0.1:11235/"))
        tx = self.prepare()
        self.assertEqual(first, (tx / "provenance.json").read_bytes())
        for secret in ("dummy-password", "rotated-password", "dummy-user", "dummy-query", "rotated-query"):
            self.assertNotIn(secret, first.decode())
        self.assertEqual(self.command("abort", tx).returncode, 0)

    def test_provenance_is_deterministic_and_does_not_hash_env_or_report_data(self):
        tx = self.prepare()
        first = (tx / "provenance.json").read_bytes()
        self.assertEqual(self.command("abort", tx).returncode, 0)
        secret = self.root / "secrets/gateway.env"
        secret.write_text(secret.read_text().replace("dummy-preserve-credential", "different-dummy-credential"))
        tx = self.prepare()
        second = (tx / "provenance.json").read_bytes()
        self.assertEqual(first, second)
        provenance = json.loads(second)
        self.assertIn("express", str(provenance["versions"]["node_packages"]))
        self.assertNotIn("credential", second.decode())
        self.assertEqual(self.command("abort", tx).returncode, 0)

    def test_tampered_candidate_is_aborted_before_services_change(self):
        before = self.snapshot()
        tx = self.prepare()
        (tx / "candidate/runtime/gateway/search.mjs").write_text("// mixed candidate")
        result = self.command("activate", tx)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "restored")
        self.assertNotIn("service stop", self.effects.read_text())

    def test_crashed_activation_keeps_journal_for_explicit_abort(self):
        self.previous_runtime()
        before = self.snapshot()
        tx = self.prepare()
        result = self.command("activate", tx, CRASH="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "activating")
        self.assertNotEqual(self.command("prepare", self.source, "--target", self.root, "--units", self.units).returncode, 0)
        self.assertEqual(self.command("abort", tx).returncode, 0)
        self.assertEqual(before, self.snapshot())

    def test_commit_rejects_provider_gate_drift_and_restores_previous_runtime(self):
        self.previous_runtime()
        before = self.snapshot()
        tx = self.prepare()
        self.assertEqual(self.command("activate", tx).returncode, 0)
        file = tx / "provenance.json"
        provenance = json.loads(file.read_text())
        provenance["versions"]["provider_gate"]["budget_checks"]["reopened_exhausted"] = 1
        file.write_text(json.dumps(provenance))
        result = self.command("commit", tx)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("provider contract gate changed after prepare", result.stderr)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "restored")

    def test_commit_rejects_dependency_drift_and_restores_previous_runtime(self):
        self.previous_runtime()
        before = self.snapshot()
        tx = self.prepare()
        self.assertEqual(self.command("activate", tx).returncode, 0)
        package = tx / "candidate/runtime/gateway/node_modules/express/package.json"
        package.write_text('{"name":"express","version":"0.0.0"}')
        result = self.command("commit", tx)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(json.loads((tx / "state.json").read_text())["status"], "restored")

    def test_failed_committed_restore_reports_sanitized_evidence_and_can_retry(self):
        self.previous_runtime()
        before = self.snapshot()
        tx = self.prepare()
        self.assertEqual(self.command("activate", tx).returncode, 0)
        self.assertEqual(self.command("commit", tx).returncode, 0)
        result = self.command("restore", tx, FAIL_RESTORE="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("dummy-sensitive-output", result.stdout + result.stderr)
        state = json.loads((tx / "state.json").read_text())
        self.assertEqual(state["status"], "restore_failed")
        self.assertEqual(state["restore_errors"], ["service_stop"])
        self.assertEqual(self.command("restore", tx).returncode, 0)
        self.assertEqual(before, self.snapshot())

    def test_missing_browser_prerequisite_cannot_activate_or_leave_staging(self):
        Path(self.env["TEST_BROWSER"]).unlink()
        before = self.snapshot()
        result = self.command("prepare", self.source, "--target", self.root, "--units", self.units)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("browser", result.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(list((self.root / "releases").iterdir()), [])
        self.assertNotIn("service ", self.effects.read_text())

    def test_new_tracked_helpers_are_included_but_new_test_artifacts_are_not(self):
        for name in ("gateway/future-helper.mjs", "scripts/future-helper.py", "gateway/future-helper.test.mjs",
                     "gateway/fixtures/future-helper.mjs"):
            file = self.source / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("# fixture\n" if file.suffix == ".py" else "// fixture\n")
        subprocess.run(["git", "-C", str(self.source), "add", "."], check=True)
        subprocess.run(["git", "-C", str(self.source), "-c", "user.name=Fixture", "-c",
                        "user.email=fixture@example.invalid", "commit", "-qm", "Future helpers\n\nCo-Authored-By: Claude Code <noreply@anthropic.com>"], check=True)
        tx = self.prepare()
        entries = json.loads((tx / "provenance.json").read_text())["inventory"]
        self.assertIn("runtime/gateway/future-helper.mjs", entries)
        self.assertIn("scripts/future-helper.py", entries)
        self.assertNotIn("runtime/gateway/future-helper.test.mjs", entries)
        self.assertNotIn("runtime/gateway/fixtures/future-helper.mjs", entries)


class ProtectedRollbackTests(unittest.TestCase):
    def test_invalid_hold_after_failed_resume_preserves_retry_journal(self):
        scope = runpy.run_path(str(SOURCE / "scripts/release.py"))["restore"].__globals__
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            tx = root / "releases/active"
            tx.mkdir(parents=True)
            (root / ".release-current").write_text(str(tx))
            pending = root / ".release-pending"
            units = root / "units"
            units.mkdir()
            senders = scope["PROTECTED_SENDERS"]
            dropin = units / (senders[0] + ".d") / "90-wag-protection-rollback.conf"
            state = {"status": "committed", "protection": {"artifact_digest": "fixture"},
                     "rollback_native_verified": True}
            run = Mock()
            runtime = Mock()
            other_dropins = [units / (unit + ".d") / dropin.name for unit in senders[1:]]

            def fail_resume(*args):
                dropin.write_bytes(b"\xff")
                for file in other_dropins:
                    file.unlink()
                run.reset_mock()
                raise scope["ReleaseError"]("incompatible fixture")

            resume = Mock(side_effect=fail_resume)
            with patch.dict(scope, {"rollback_target": Mock(return_value=({}, {})), "run": run,
                                    "resume_compatible": resume, "restore_runtime": runtime}):
                with self.assertRaisesRegex(scope["ReleaseError"], "unknown rollback hold file"):
                    scope["restore"](tx, state, root, units)
                record = json.loads((tx / "state.json").read_text())
                self.assertEqual(record["status"], "restore_failed")
                self.assertEqual(record["restore_errors"], ["compatibility_hold"])
                self.assertEqual(pending.read_text().strip(), str(tx))
                self.assertEqual(dropin.read_bytes(), b"\xff")
                for file in other_dropins:
                    self.assertEqual(file.read_text(), scope["ROLLBACK_HOLD"] + "\n")
                self.assertEqual([call.args[0] for call in run.call_args_list],
                                 [["systemctl", "daemon-reload"],
                                  *[["systemctl", "stop", unit] for unit in senders]])

                dropin.unlink()
                resume.side_effect = None
                scope["restore"](tx, record, root, units)
                record = json.loads((tx / "state.json").read_text())
                self.assertEqual(record["status"], "restored")
                self.assertEqual(record["rollback_readiness"], "compatible")
                self.assertNotIn("restore_errors", record)
                self.assertFalse(pending.exists())

    def test_timeout_reestablishing_hold_records_retryable_failure(self):
        scope = runpy.run_path(str(SOURCE / "scripts/release.py"))["restore"].__globals__
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            tx = root / "releases/active"
            tx.mkdir(parents=True)
            current = root / ".release-current"
            current.write_text(str(tx))
            pending = root / ".release-pending"
            state = {"status": "committed", "protection": {"artifact_digest": "fixture"}, "rollback_native_verified": True}
            hold = Mock(side_effect=[None, subprocess.TimeoutExpired("systemctl", 5), None])
            resume = Mock(side_effect=[scope["ReleaseError"]("incompatible fixture"), None])
            runtime = Mock()
            with patch.dict(scope, {"rollback_target": Mock(return_value=({}, {})), "establish_hold": hold,
                                    "resume_compatible": resume, "restore_runtime": runtime}):
                with self.assertRaises(subprocess.TimeoutExpired):
                    scope["restore"](tx, state, root, root / "units")
                record = json.loads((tx / "state.json").read_text())
                self.assertEqual(record["status"], "restore_failed")
                self.assertEqual(record["restore_errors"], ["compatibility_hold"])
                self.assertEqual(record["rollback_readiness"], "held")
                self.assertEqual(pending.read_text().strip(), str(tx))
                scope["restore"](tx, record, root, root / "units")
                record = json.loads((tx / "state.json").read_text())
                self.assertEqual(record["status"], "restored")
                self.assertEqual(record["rollback_readiness"], "compatible")
                self.assertNotIn("restore_errors", record)
                self.assertFalse(pending.exists())
                self.assertEqual(hold.call_count, 3)
                self.assertEqual(runtime.call_count, 2)


if __name__ == "__main__":
    unittest.main()
