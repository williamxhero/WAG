"""Offline regression tests for the Linux suite gate."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("ci-test-receipt.py").resolve()
gate = runpy.run_path(str(SCRIPT))
counts = gate["counts"]
PROVIDER = dict(schema="wag.provider-release-gate.v1", status="passed", network="disabled",
                tests=3, skipped=0, monthly_cents=4,
                budget_checks=dict(exhausted_cents=1000, reopened_exhausted=True,
                                   rollover_month="2027-01", aggregate_limit_cents=3),
                settlement=dict(settled_cents=1000, offset_rejected=True,
                                missing_free_statement_rejected=True, ledger_unchanged=True))


class SuiteTests(unittest.TestCase):
    def test_provider_requires_all_three_offline_arms(self):
        value = PROVIDER
        self.assertEqual(counts("provider", json.dumps(value))["passed"], 3)
        for change in (dict(tests=2), dict(skipped=False), dict(network="enabled"), dict(monthly_cents=0),
                       dict(budget_checks={}), dict(settlement={}),
                       dict(settlement=dict(value["settlement"], ledger_unchanged=1))):
            with self.assertRaises(ValueError):
                counts("provider", json.dumps({**value, **change}))
        with self.assertRaises(ValueError):
            counts("provider", json.dumps(value).replace('"offset_rejected": true',
                                                        '"offset_rejected": false, "offset_rejected": true'))

    def test_only_named_live_skip_and_complete_positive_tap(self):
        text = (f"ok 1 - test\nok 2 - {gate['LIVE']} # SKIP\n"
                "# tests 2\n# pass 1\n# fail 0\n# cancelled 0\n# skipped 1\n# todo 0\n")
        self.assertEqual(counts("node", text)["passed"], 1)
        for bad in (text.replace(gate["LIVE"], "other"), text + "# tests 2\n",
                    text.replace("pass 1", "pass 0"), text.replace("todo 0", "todo 1"),
                    text.replace("skipped 1", "skipped 2"), text.replace("# fail 0\n", "")):
            with self.assertRaises(ValueError):
                counts("node", bad)

    def test_python_skips_are_bound_to_suite_and_method(self):
        name = "searxng-route-probe.test.py"
        method = gate["DEFERRED"][name][0]
        text = (f"test_x (__main__.{method}) ... skipped 'native'\n"
                "Ran 2 tests in 0.02s\n\nOK (skipped=1)\n")
        self.assertEqual(counts(name, text)["skipped"], [method])
        for bad in (text.replace(method, "Other.test_y"), text.replace("2 tests", "1 test"),
                    text.replace("OK", "FAILED"), text + text):
            with self.assertRaises(ValueError):
                counts(name, bad)
        with self.assertRaises(ValueError):
            counts("crawler", text)
        with self.assertRaises(ValueError):
            counts("crawler", "Ran 0 tests in 0.0s\nOK\n")

    def test_child_exit_and_revision_are_mandatory_and_logs_are_not_archived(self):
        with tempfile.TemporaryDirectory() as tmp:
            git = ["git", "-C", str(SCRIPT.parent), "rev-parse"]
            head = subprocess.check_output([*git, "HEAD"], text=True).strip()
            git_dir = subprocess.check_output([*git, "--absolute-git-dir"], text=True).strip()
            env = dict(os.environ, GIT_DIR=git_dir, GITHUB_SHA=head, WAG_CANDIDATE_SHA="a"*40,
                       GITHUB_RUN_ID="4", GITHUB_RUN_ATTEMPT="2")
            cmd = [sys.executable, SCRIPT, "fixture", sys.executable, "-c",
                   "print('private diagnostic\\nRan 1 test in 0.1s\\nOK')"]
            file = Path(tmp) / "reports/offline-release/suites/fixture.json"
            for command, environment in [(cmd[:-1] + [cmd[-1] + "; exit(1)"], env), (cmd, dict(env, GITHUB_SHA="bad"))]:
                self.assertNotEqual(subprocess.run(command, env=environment, cwd=tmp, capture_output=True).returncode, 0)
                self.assertFalse(file.exists())
            subprocess.run(cmd, env=env, cwd=tmp, check=True, capture_output=True)
            receipt = json.loads(file.read_bytes())
            self.assertEqual(receipt["tested_commit"], head)
            self.assertEqual(receipt["candidate_commit"], "a" * 40)
            self.assertNotIn("private diagnostic", file.read_text())
            provider = PROVIDER
            warning = "ExperimentalWarning: SQLite is an experimental feature"
            code = f"import sys; print({warning!r}, file=sys.stderr); print({json.dumps(provider)!r})"
            result = subprocess.run([sys.executable, SCRIPT, "provider", sys.executable, "-c", code],
                                    env=env, cwd=tmp, check=True, capture_output=True, text=True)
            self.assertIn(warning, result.stderr)
            saved = json.loads(file.with_name("provider.json").read_bytes())
            self.assertEqual(saved["passed"], 3)
            self.assertEqual(saved["provider_gate"], PROVIDER)
            self.assertNotIn(warning, str(saved))


if __name__ == "__main__":
    unittest.main()
