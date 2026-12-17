#!/usr/bin/env python3
"""Exercise the machine CLI without provisioning an artifact in default CI."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).with_name('searxng-protection-state.py').resolve()


class ProtectionStateCli(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.manifest = self.root / 'manifest.json'

    def invoke(self, *options, flags=('-I', '-S', '-B'), root=None, manifest=None, synthetic=False, env=None):
        command = [sys.executable, *flags, str(CLI), *options, '--root', str(root or self.root)]
        if manifest:
            command += ['--manifest', str(manifest)]
        if synthetic:
            command += ['--synthetic']
        return subprocess.run(command, capture_output=True, text=True, timeout=5, env=env)

    def expect(self, result, code, value):
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertEqual(json.loads(result.stdout), value)
        self.assertEqual(result.stderr, '')

    def test_off_snapshot_does_not_require_a_root_on_disk(self):
        self.expect(self.invoke('snapshot', root=self.root / 'missing'), 0, {'enabled': False})

    def test_consumption_requires_a_manifest_and_a_hex_release_id(self):
        self.expect(self.invoke('consume-release-ingress', '--release-id', 'bad'), 1,
                    {'error': True, 'reason': 'invalid_release_id'})
        self.expect(self.invoke('consume-release-ingress', '--release-id', 'a' * 32), 1,
                    {'error': True, 'reason': 'manifest_required'})

    def test_production_cannot_use_a_fixture_store(self):
        self.expect(self.invoke('snapshot', manifest=self.manifest), 1, {'error': True, 'reason': 'invalid_root'})

    @unittest.skipUnless(os.name == 'posix', 'production root is an absolute POSIX path')
    def test_both_operations_require_the_approved_bytes_before_package_import(self):
        root = '/var/lib/wag-route-probe'
        # No package is present. Only the exact byte match may reach package lookup.
        self.manifest.write_text(json.dumps({
            'schema': 'wag.protection-artifact.v2', 'contract': 'wag.outbound.v2', 'mode': 'production',
            'root': root, 'python_executable': str(Path(sys.executable).resolve()),
            'python_digest': hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest(),
            'module_root': str(self.root), 'files': {},
        }), encoding='utf-8')
        approved = self.manifest.read_bytes()
        digest = hashlib.sha256(approved).hexdigest()
        for command in [('snapshot',), ('consume-release-ingress', '--release-id', 'a' * 32)]:
            self.manifest.write_bytes(approved)
            for extra in [(), ('--manifest-digest', 'bad'), ('--manifest-digest', '0' * 64)]:
                self.expect(self.invoke(*command, *extra, root=root, manifest=self.manifest), 1,
                            {'error': True, 'reason': 'provenance_error'})
            self.expect(self.invoke(*command, '--manifest-digest', digest, root=root, manifest=self.manifest), 1,
                        {'error': True, 'reason': 'import_error'})
            self.manifest.write_bytes(approved + b'\n')
            self.expect(self.invoke(*command, '--manifest-digest', digest, root=root, manifest=self.manifest), 1,
                        {'error': True, 'reason': 'provenance_error'})

    def test_digest_without_manifest_is_not_off(self):
        self.expect(self.invoke('snapshot', '--manifest-digest', 'a' * 64), 1,
                    {'error': True, 'reason': 'manifest_required'})

    def test_missing_duplicate_and_oversized_manifest_are_refused(self):
        for payload in [None, '{"schema":1,"schema":2}', ' ' * (128 * 1024 + 1)]:
            with self.subTest(size=None if payload is None else len(payload)):
                if payload is not None:
                    self.manifest.write_text(payload, encoding='utf-8')
                result = self.invoke('snapshot', manifest=self.manifest, synthetic=True)
                self.expect(result, 1, {'error': True, 'reason': 'provenance_error'})
                self.assertNotIn(str(self.root), result.stdout)

    def test_unisolated_interpreter_cannot_load_an_artifact(self):
        self.expect(self.invoke('snapshot', manifest=self.manifest, synthetic=True, flags=()), 1,
                    {'error': True, 'reason': 'unsafe_interpreter'})

    def test_user_import_path_is_ignored(self):
        (self.root / 'wag_protection.py').write_text("raise RuntimeError('shadow package executed')", encoding='utf-8')
        result = self.invoke('snapshot', env={**os.environ, 'PYTHONPATH': str(self.root)})
        self.expect(result, 0, {'enabled': False})


if __name__ == '__main__':
    unittest.main()
