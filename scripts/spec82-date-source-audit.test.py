"""Offline checks for the redacted historical coverage summary."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("spec82-date-source-audit.py")
GOLDEN = SCRIPT.parent.parent / "eval/spec82-golden-v2.json"
audit = runpy.run_path(str(SCRIPT))["audit"]


def row(query="Private Topic", urls=("https://private.example/story",), language="zh-CN"):
    return {"args": {"query": query, "language": language}, "ok": True,
            "results": [{"url": url} for url in urls]}


def encode(**data):
    return json.dumps(data).encode()


class AuditTest(unittest.TestCase):
    def test_combined_formats_and_redaction(self):
        traced = row(" private   TOPIC ", ["https://www.private.example./other", "https://mp.weixin.qq.com/a"])
        traced.update(params=traced.pop("args"), query_echo_ok=True, query=" private   TOPIC ")
        reports = [encode(search=[row(), row("second"), row("second", []),
                                  row(language="en"), dict(row(), ok=False)]),
                   encode(searches=[traced, dict(traced, query="different"), dict(traced, query_echo_ok=False)])]
        result = audit(GOLDEN.read_bytes(), reports)
        self.assertEqual(result, audit(GOLDEN.read_bytes(), reversed(reports)))
        self.assertEqual(result["legacy_zh_searches"], 4)
        self.assertEqual(result["empty_searches"], 1)
        self.assertEqual(result["excluded_searches"], 4)
        self.assertEqual(result["result_rows"], 4)
        self.assertEqual(result["distinct_zh_queries"], 2)
        self.assertEqual(result["hosts_by_distinct_query_count"], {"1": 1, "2": 1})
        self.assertEqual(result["observed_hosts_short_of_50"], 48)
        self.assertTrue(result["observed_wechat_host"])
        self.assertNotRegex(json.dumps(result).lower(), "private|weixin|https|topic")

    def test_reject_untrusted_inputs(self):
        good = encode(search=[row()])
        for inputs in ([good, good], [b'{"search":[],"search":[]}'], [encode(search=[])],
                       [encode(search=[row()], searches=[row()])], [encode(search=[row(language="en")])],
                       [encode(search=[row()], stopped=True)], [encode(search=[row()], attempts=[])],
                       [encode(search=[row()], plan_sha256="other")]):
            with self.assertRaises(ValueError):
                audit(GOLDEN.read_bytes(), inputs)
        with self.assertRaises(ValueError):
            audit(GOLDEN.read_bytes() + b" ", [good])

    def test_invalid_origins(self):
        for url in (None, "", "http://localhost", "file:///private", "http://127.0.0.1",
                    "https://private.example:", "https://private.example:443", "https://u@private.example",
                    "https://pri\nvate.example", "https://-x.example", "https://private.example\\path"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                audit(GOLDEN.read_bytes(), [encode(search=[row(urls=[url])])])

    def test_cli_failure_is_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "private-report"
            path.write_bytes(encode(search=[row(urls=["https://private.example:secret"])]))
            result = subprocess.run([sys.executable, SCRIPT, "--golden", GOLDEN, path], capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertFalse(result.stdout)
            self.assertEqual(result.stderr.strip(), b"Cannot verify historical search evidence.")


if __name__ == "__main__":
    unittest.main()
