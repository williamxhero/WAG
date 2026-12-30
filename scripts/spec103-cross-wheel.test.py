"""Argument-free checks for separate two-wheel acceptance commands."""
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
PAIR = HERE / "spec103-cross-wheel-acceptance.py"
ROUND_TRIP = HERE / "spec103-revision-fixture-acceptance.py"


class WheelCommands(unittest.TestCase):
    def test_explicit_inputs_required(self):
        for path in (PAIR, ROUND_TRIP):
            with self.subTest(command=path.name):
                result = subprocess.run([sys.executable, "-IB", str(path)], capture_output=True, text=True, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("expected baseline.whl claim.whl", result.stderr)

    def test_unapproved_wheel_refused_before_extraction(self):
        prepare = runpy.run_path(str(ROUND_TRIP))["prepare"]
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            wheel = directory / "searxng-unapproved.whl"
            wheel.write_bytes(b"fixture")
            with self.assertRaisesRegex(ValueError, "unapproved wheel"):
                prepare([wheel, wheel], directory)
            self.assertFalse((directory / "0").exists())


if __name__ == "__main__":
    unittest.main()
