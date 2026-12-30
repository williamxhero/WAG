"""Verify a disposable staged bundle with the gateway's isolated import policy."""
import hashlib
import importlib.machinery
import os
from unittest.mock import patch
import json
from pathlib import Path
import runpy
import sys
import unittest


class BundleTest(unittest.TestCase):
    def check_engine_imports(self, root, manifest):
        # Load only staged modules and bundled defaults, without host settings.
        with patch.dict(os.environ, {"SEARXNG_DISABLE_ETC_SETTINGS": "1"}):
            os.environ.pop("SEARXNG_SETTINGS_PATH", None)
            from searx.network import protected
            from searx.search.processors import online
            self.assertTrue(callable(protected.GuardedTransport))
            self.assertTrue(callable(online.OnlineProcessor))
            for module in (protected, online):
                self.assertTrue(Path(module.__file__).resolve().is_relative_to(root))
            for entry in manifest["registry"]:
                with self.subTest(engine=entry["engine"]):
                    name = entry["module"]
                    engine = importlib.import_module("searx.engines." + name)
                    path = Path(engine.__file__).resolve()
                    self.assertEqual(path, root / "searx" / "engines" / (name + ".py"))
                    self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), entry["source_digest"])
                    self.assertTrue(callable(engine.request))
                    self.assertTrue(callable(engine.response))
            if "curl-cffi" in manifest["distributions"]:
                response = protected.GuardedResponse(200, text="<p>\u4e2d\u6587</p>")
                self.assertEqual(response.html().text_content(), "\u4e2d\u6587")

    def test_staged_provenance(self):
        adapter = runpy.run_path(str(Path(__file__).with_name("searxng-protection-state.py")))
        manifest = json.loads((bundle / "review.json").read_bytes())
        root = bundle / "runtime/lib/python3.12/site-packages"
        self.assertEqual(str(root), manifest["module_root"])
        target = json.loads((bundle / "target-review.json").read_bytes())
        destination = Path("/opt/wag-searxng/artifacts") / manifest["artifact_digest"] / root.relative_to(bundle)
        self.assertEqual(target, dict(manifest, module_root=str(destination)))
        files = manifest["files"]
        for source in (root / "wag_protection").rglob("*.py"):
            self.assertEqual(files[source.relative_to(root).as_posix()],
                             hashlib.sha256(source.read_bytes()).hexdigest())
        records = set(root.glob("*.dist-info/RECORD"))
        self.assertEqual(len(records), len(manifest["wheels"]))
        for record in records:
            self.assertEqual(files[record.relative_to(root).as_posix()], hashlib.sha256(record.read_bytes()).hexdigest())
        finder = adapter["ManifestImports"](root, files)
        sys.path.insert(0, str(root))
        sys.meta_path.insert(sys.meta_path.index(importlib.machinery.PathFinder), finder)
        from wag_protection import contract
        contract.validate_manifest(manifest, manifest["root"], "production")
        import httpx
        self.assertTrue(Path(httpx.__file__).is_relative_to(root))
        import wag_protection
        fixtures = runpy.run_path(str(Path(__file__).with_name("searxng-route-probe.test.py")))
        fixtures["check_native_parsers"](self, fixtures["helper"](), wag_protection, manifest)
        self.check_engine_imports(root, manifest)
        scripts = sorted(name for name in files if name.startswith("review_launchers/"))
        self.assertGreater(len(scripts), 1)
        del files[scripts[0]]
        manifest["artifact_digest"] = contract.json_digest({k: manifest[k] for k in contract.ARTIFACT_FIELDS})
        with self.assertRaisesRegex(ValueError, "artifact launcher inventory mismatch"):
            contract.validate_manifest(manifest, manifest["root"], "production")


if __name__ == "__main__":
    if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode):
        raise RuntimeError("use isolated Python with -I -S -B")
    bundle = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main()
