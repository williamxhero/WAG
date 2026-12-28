"""Healthcheck CLI arguments must exit before loading credentials or probing."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("healthcheck.sh")


class HealthcheckCliTests(unittest.TestCase):
    def invoke(self, *args):
        with tempfile.TemporaryDirectory(prefix="wag-healthcheck-cli-") as root:
            env = {key: value for key, value in os.environ.items()
                   if not key.startswith(("WAG_", "GATEWAY_", "CRAWL4AI_"))}
            env.update(WAG_ROOT=root, WAG_HEALTHCHECK_BOUNDED="1")
            bash = shutil.which("bash") or "bash"
            if sys.platform == "win32":
                candidates = (Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git/bin/bash.exe",
                              Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git/usr/bin/bash.exe")
                bash = next((str(path) for path in candidates if path.is_file()), bash)
            return subprocess.run([bash, str(SCRIPT), *args], env=env,
                                  capture_output=True, text=True, timeout=5)

    def test_help_prints_usage_without_reading_secrets_or_probing(self):
        result = self.invoke("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Usage:", result.stdout)
        self.assertIn("[--core-only]", result.stdout)
        self.assertNotIn("gateway", result.stderr)

    def test_short_help_alias_prints_usage(self):
        result = self.invoke("-h")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Usage:", result.stdout)
        self.assertIn("[--core-only]", result.stdout)

    def test_unknown_argument_fails_before_reading_secrets_or_probing(self):
        result = self.invoke("--not-a-healthcheck-mode")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr.strip(),
                         '{"layer":"healthcheck","ok":false,"error":{"kind":"invalid_argument"}}')

    def test_extra_argument_fails_before_reading_secrets_or_probing(self):
        result = self.invoke("--core-only", "unexpected")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr.strip(),
                         '{"layer":"healthcheck","ok":false,"error":{"kind":"invalid_argument"}}')


if __name__ == "__main__":
    unittest.main()
