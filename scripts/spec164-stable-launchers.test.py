"""Offline checks for the digest-stable installed launcher RECORD adapter."""

import base64
import csv
import hashlib
from pathlib import Path
import runpy
import tempfile
import unittest


rewrite = runpy.run_path(str(Path(__file__).with_name("spec164-stable-launchers.py")))["rewrite_launcher_records"]


def row(name, payload):
    digest = base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).decode("ascii").rstrip("=")
    return [name, "sha256=" + digest, str(len(payload))]


class LauncherRecordTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.scripts = self.base / "launcher-runtimes" / ("c" * 64) / "bin"
        self.scripts.mkdir(parents=True)
        self.launcher = b"#!/opt/wag-searxng/launcher-runtimes/runtime-v1/bin/python\nprint('ok')\n"
        (self.scripts / "searxng-run").write_bytes(self.launcher)
        self.roots = []
        for digest in ("a" * 64, "b" * 64):
            root = self.base / "artifacts" / digest / "runtime/lib/python3.12/site-packages"
            dist = root / "fixture-1.dist-info"
            dist.mkdir(parents=True)
            (dist / "entry_points.txt").write_text(
                "[console_scripts]\nsearxng-run = searx.webapp:run\n", encoding="utf-8")
            with (dist / "RECORD").open("w", encoding="utf-8", newline="") as stream:
                csv.writer(stream, lineterminator="\n").writerows([
                    row("../../../bin/searxng-run", self.launcher),
                    ["fixture-1.dist-info/METADATA", "", ""],
                ])
            self.roots.append(root)

    def read_record(self, root):
        path = root / "fixture-1.dist-info/RECORD"
        with path.open(encoding="utf-8", newline="") as stream:
            return list(csv.reader(stream))

    def test_launcher_path_is_stable_across_digest_roots_and_idempotent(self):
        self.assertEqual(rewrite(self.roots[0], self.scripts), 1)
        self.assertEqual(rewrite(self.roots[1], self.scripts), 1)
        first, second = (self.read_record(root) for root in self.roots)
        self.assertEqual(first, second)
        self.assertEqual(first[0][0], "../../../../../../launcher-runtimes/" + "c" * 64 + "/bin/searxng-run")
        self.assertEqual(first[0][1:], row(first[0][0], self.launcher)[1:])
        self.assertEqual(rewrite(self.roots[0], self.scripts), 1)
        self.assertEqual(self.read_record(self.roots[0]), first)

    def test_tampered_launcher_bytes_are_rejected(self):
        (self.scripts / "searxng-run").write_bytes(self.launcher + b"changed")
        with self.assertRaisesRegex(ValueError, "digest or size mismatch"):
            rewrite(self.roots[0], self.scripts)

    def test_duplicate_or_missing_launcher_record_is_rejected(self):
        record = self.roots[0] / "fixture-1.dist-info/RECORD"
        with record.open("a", encoding="utf-8", newline="") as stream:
            csv.writer(stream, lineterminator="\n").writerow(row("bin/searxng-run", self.launcher))
        with self.assertRaisesRegex(ValueError, "expected one RECORD row"):
            rewrite(self.roots[0], self.scripts)

    def test_missing_launcher_is_rejected(self):
        (self.scripts / "searxng-run").unlink()
        with self.assertRaisesRegex(ValueError, "missing regular console launcher"):
            rewrite(self.roots[0], self.scripts)

    def test_scripts_root_outside_sibling_launcher_runtimes_is_rejected(self):
        external = self.base / "external" / ("d" * 64) / "bin"
        external.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "beside artifacts"):
            rewrite(self.roots[0], external)

    def test_module_root_outside_digest_artifact_layout_is_rejected(self):
        malformed = self.base / "artifacts" / "current" / "runtime/lib/python3.12/site-packages"
        malformed.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "module root must be below"):
            rewrite(malformed, self.scripts)


if __name__ == "__main__":
    unittest.main()
