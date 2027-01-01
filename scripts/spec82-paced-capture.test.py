"""Exercise live-slice scheduling without starting a gateway."""
from pathlib import Path
import json
import runpy
import tempfile
import unittest
from unittest.mock import patch


here = Path(__file__).parent
runner = runpy.run_path(str(here / "spec82-paced-capture.py"))
bench = runpy.run_path(str(here / "spec82-gateway-benchmark.py"))
plan = bench["encode"](bench["make_plan"](bench["labels"]()))
ids = runner["ordered"](plan)


class PacingTests(unittest.TestCase):
    def test_live_order(self):
        self.assertEqual(len(set(ids)), 120)
        self.assertEqual(ids[:5], ["general-en-01", "long_tail-en-01", "news-en-01",
                                  "platform-en-01", "general-zh-01"])
        with self.assertRaises(ValueError):
            runner["ordered"](plan + b" ")

    def test_window_includes_slow_finishes_and_short_sleeps(self):
        now = 0
        finishes = []

        def advance(seconds):
            nonlocal now
            now += min(17, seconds)

        def send(key):
            self.assertGreaterEqual(now, 61)
            self.assertLessEqual(sum(2 for t in finishes if t > now - 60) + 2, 6)
            advance(len(finishes) % 5)
            finishes.append(now)

        runner["paced"](ids, send, lambda: now, advance)
        self.assertEqual(len(finishes), 120)

    def test_no_retry_or_followup(self):
        calls = []

        def stop(key):
            calls.append(key)
            raise RuntimeError("refused")

        with self.assertRaisesRegex(RuntimeError, "refused"):
            runner["paced"](ids, stop, iter([0, 61]).__next__, self.fail)
        self.assertEqual(calls, ids[:1])

    def test_refuses_existing_directory_and_release_change(self):
        with tempfile.TemporaryDirectory() as tmp, patch("subprocess.run") as send:
            root = Path(tmp)
            path = root / "plan"
            path.write_bytes(plan)
            output = root / "private"
            (root / ".release-current").write_text("changed")
            with self.assertRaisesRegex(RuntimeError, "release changed"):
                runner["run"](root, "runtime-a", path, output, ids[4])
            with self.assertRaises(FileExistsError):
                runner["run"](root, "runtime-a", path, output, ids[4])
            (root / ".release-current").write_text(str(root / "releases/runtime-a"))
            (root / "secrets").mkdir()
            (root / "secrets/gateway.env").write_text('WAG_SEARCH_TENCENT_ENABLED="1"')
            with self.assertRaisesRegex(RuntimeError, "provider switch"):
                runner["run"](root, "runtime-a", path, root / "paid", ids[4])
            send.assert_not_called()

    def test_fresh_slice_stops_on_changed_binding(self):
        self.assert_stopped("unexpected capture", [], 2)

    def test_first_bad_row_stops_before_another_send(self):
        valid = dict(provider="searxng", date_level="E5", state="unknown", cluster_representative=False)
        self.assert_stopped("incomplete result diagnostics", [valid, {}], 1)
        self.assert_stopped("incomplete result diagnostics", [dict(valid, state="verified")], 1)
        self.assert_stopped("unexpected capture", [valid], 2)

    def assert_stopped(self, reason, results, count):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".release-current").write_text(str(root / "releases/runtime-a"))
            (root / "secrets").mkdir()
            (root / "secrets/gateway.env").write_text("WAG_SEARCH_BAIDU_ENABLED=0")
            path = root / "plan"
            path.write_bytes(plan)
            calls = []

            def fake(cmd, check):
                self.assertTrue(check)
                key, directory = cmd[-2:]
                calls.append(key)
                (directory / (key + ".intent")).write_text(json.dumps(
                    dict(plan_sha256=runner["PIN"], mode="live", id=key)))
                native = dict(artifact_digest="a", config_digest=key, registry_digest="b",
                              status="complete", engines=[dict(outcome="ok" if results else "empty", reservations=2)])
                payload = dict(results=results, outbound_protection=native)
                attempt = dict(id=key, response=dict(structuredContent=payload))
                (directory / (key + ".json")).write_text(json.dumps(
                    dict(mode="live", plan_sha256=runner["PIN"], attempts=[attempt])))

            pace = runner["paced"]
            with patch("subprocess.run", fake), patch.dict(runner["run"].__globals__,
                    paced=lambda keys, fn: pace(keys, fn, iter([0, 61, 62, 63, 64]).__next__)):
                with self.assertRaisesRegex(RuntimeError, reason):
                    runner["run"](root, "runtime-a", path, root / "fresh", ids[4])
            self.assertEqual(calls, ids[4:4 + count])
            output = root / "fresh"
            self.assertEqual((output / "pending-or-stopped.json").read_bytes(),
                             (output / (calls[-1] + ".intent")).read_bytes())


if __name__ == "__main__":
    unittest.main()
