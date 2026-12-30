#!/usr/bin/env python3
"""Exercise the machine CLI without provisioning an artifact in default CI."""

import base64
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
    def test_all_operations_require_the_approved_bytes_before_package_import(self):
        root = '/var/lib/wag-route-probe'
        # No package is present. Only the exact byte match may reach package lookup.
        self.manifest.write_text(json.dumps({
            'schema': 'wag.protection-artifact.v2', 'contract': 'wag.outbound.v2', 'mode': 'production',
            'root': root, 'artifact_digest': 'a' * 64,
            'python_executable': str(Path(sys.executable).resolve()),
            'python_digest': hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest(),
            'module_root': '/opt/wag-searxng/artifacts/' + 'a' * 64 + '/pin-check', 'files': {},
        }), encoding='utf-8')
        approved = self.manifest.read_bytes()
        digest = hashlib.sha256(approved).hexdigest()
        for command in [('snapshot',), ('check-admission',), ('consume-release-ingress', '--release-id', 'a' * 32),
                        ('reconcile-release-claim', '--release-id', 'a' * 32)]:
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

    @unittest.skipUnless(os.name == 'posix', 'production root is an absolute POSIX path')
    def test_production_module_root_must_be_digest_pinned(self):
        root = '/var/lib/wag-route-probe'
        for directory in (str(self.root), '/opt/wag-searxng/artifacts/' + 'b' * 64 + '/runtime'):
            self.manifest.write_text(json.dumps({
                'schema': 'wag.protection-artifact.v2', 'contract': 'wag.outbound.v2', 'mode': 'production',
                'root': root, 'artifact_digest': 'a' * 64,
                'python_executable': str(Path(sys.executable).resolve()),
                'python_digest': hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest(),
                'module_root': directory, 'files': {},
            }), encoding='utf-8')
            digest = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
            self.expect(self.invoke('snapshot', '--manifest-digest', digest, root=root, manifest=self.manifest), 1,
                        {'error': True, 'reason': 'provenance_error'})

    def test_admission_is_readonly_and_independent_of_public_evidence(self):
        self.expect(self.invoke('check-admission'), 1, {'error': True, 'reason': 'manifest_required'})
        package = self.root / 'wag_protection'
        package.mkdir()
        source = package / '__init__.py'
        fields = {'artifact_digest': 'a' * 64, 'config_digest': 'b' * 64, 'registry_digest': 'c' * 64}
        for response, reason in [('None', None), ('True', 'invalid_response'), ('False', 'invalid_response'),
                                 ("Refusal('unfinished_attempt')", 'unfinished_attempt'),
                                 ("Refusal('lock_busy')", 'lock_busy'), ("Refusal('evidence_unknown')", 'evidence_unknown')]:
            with self.subTest(response=response):
                source.write_text(f"""CONTRACT = 'wag.outbound.v2'
VERSION = 2
class Refusal:
    def __init__(self, reason): self.reason = reason
class Store:
    def check_admission(self): return {response}
def open_store(*args, **kwargs):
    assert kwargs['readonly'] is True
    return Store()
""", encoding='utf-8')
                self.manifest.write_text(json.dumps({
                    'schema': 'wag.protection-artifact.v2', 'contract': 'wag.outbound.v2', 'mode': 'synthetic',
                    'root': str(self.root), **fields, 'python_executable': str(Path(sys.executable).resolve()),
                    'python_digest': hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest(),
                    'module_root': str(self.root),
                    'files': {'wag_protection/__init__.py': hashlib.sha256(source.read_bytes()).hexdigest()},
                }), encoding='utf-8')
                result = self.invoke('check-admission', manifest=self.manifest, synthetic=True)
                if reason:
                    self.expect(result, 1, {'error': True, 'reason': reason})
                else:
                    self.expect(result, 0, {'enabled': True, 'admission': 'available',
                                            'descriptor': {'contract': 'wag.outbound.v2', 'version': 2, **fields}})

    def test_synthetic_snapshot_and_consumption_use_manifest_digests(self):
        package = self.root / 'wag_protection'
        package.mkdir()
        source = package / '__init__.py'
        source.write_text("""CONTRACT = 'wag.outbound.v2'
VERSION = 2
class Refusal: pass
class Store:
    def public_snapshot(self, artifact, config):
        return [artifact, config]
    def consume_release_ingress(self, release, artifact, config):
        return (release, artifact, config) == ('d' * 32, 'a' * 64, 'b' * 64)
    def reconcile_release_claim(self, release, artifact, config):
        import os
        assert self.readonly and (artifact, config) == ('a' * 64, 'b' * 64)
        class ReleaseClaimInspection:
            release_id = release
            state = 'unknown'
            ingress_used = True
            evidence_state = 'absent'
            boot_matches = True
            age_s = None
        result = ReleaseClaimInspection()
        import json
        vars(result).update(json.loads(os.environ.get('TEST_CLAIM', '{}')))
        return result
def open_store(*args, readonly, **kwargs):
    store = Store()
    store.readonly = readonly
    return store
""", encoding='utf-8')
        fields = {'artifact_digest': 'a' * 64, 'config_digest': 'b' * 64, 'registry_digest': 'c' * 64}
        self.manifest.write_text(json.dumps({
            'schema': 'wag.protection-artifact.v2', 'contract': 'wag.outbound.v2', 'mode': 'synthetic',
            'root': str(self.root), **fields, 'python_executable': str(Path(sys.executable).resolve()),
            'python_digest': hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest(),
            'module_root': str(self.root), 'files': {'wag_protection/__init__.py': hashlib.sha256(source.read_bytes()).hexdigest()},
        }), encoding='utf-8')
        self.expect(self.invoke('snapshot', manifest=self.manifest, synthetic=True), 0,
                    {'enabled': True, 'descriptor': {'contract': 'wag.outbound.v2', 'version': 2, **fields},
                     'public_snapshot': ['a' * 64, 'b' * 64]})
        self.expect(self.invoke('consume-release-ingress', '--release-id', 'd' * 32,
                                manifest=self.manifest, synthetic=True), 0, {'success': True})
        self.expect(self.invoke('reconcile-release-claim', '--release-id', 'd' * 32,
                                manifest=self.manifest, synthetic=True), 0, {
            'enabled': True,
            'descriptor': {'contract': 'wag.outbound.v2', 'version': 2, **fields},
            'release_claim': {'release_id': 'd' * 32, 'state': 'unknown', 'ingress_used': True,
                              'evidence_state': 'absent', 'boot_matches': True, 'age_s': None},
        })

        def inspect(**fields):
            return self.invoke('reconcile-release-claim', '--release-id', 'd' * 32,
                               manifest=self.manifest, synthetic=True,
                               env={**os.environ, 'TEST_CLAIM': json.dumps(fields)})

        complete = dict(state='complete', age_s=60, evidence_state='valid')
        self.assertEqual(json.loads(inspect(**complete).stdout)['release_claim']['age_s'], 60)
        for stale in (dict(age_s=60.01), dict(age_s=None, boot_matches=False)):
            result = inspect(**(complete | stale | dict(evidence_state='stale')))
            self.assertEqual(json.loads(result.stdout)['release_claim']['evidence_state'], 'stale')
        for change in [dict(state='unknown'), dict(ingress_used=False), dict(boot_matches=False),
                       dict(evidence_state='stale'), dict(evidence_state='absent'),
                       dict(evidence_state='stale', age_s=None), dict(evidence_state='invalid', age_s=None),
                       dict(age_s=None), dict(age_s=True), dict(age_s=60.01), dict(age_s=-1),
                       dict(age_s=float('nan')), dict(age_s=10**400), dict(release_id='e' * 32),
                       dict(state=[]), dict(evidence_state={})]:
            with self.subTest(change=change):
                self.expect(inspect(**(complete | change)), 1, {'error': True, 'reason': 'invalid_response'})

    def test_reconciliation_requires_the_new_canonical_method(self):
        package = self.root / 'wag_protection'
        package.mkdir()
        source = package / '__init__.py'
        source.write_text("""CONTRACT = 'wag.outbound.v2'
VERSION = 2
class Refusal: pass
class Store: pass
def open_store(*args, **kwargs): return Store()
""", encoding='utf-8')
        fields = {'artifact_digest': 'a' * 64, 'config_digest': 'b' * 64, 'registry_digest': 'c' * 64}
        self.manifest.write_text(json.dumps({
            'schema': 'wag.protection-artifact.v2', 'contract': 'wag.outbound.v2', 'mode': 'synthetic',
            'root': str(self.root), **fields, 'python_executable': str(Path(sys.executable).resolve()),
            'python_digest': hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest(),
            'module_root': str(self.root), 'files': {'wag_protection/__init__.py': hashlib.sha256(source.read_bytes()).hexdigest()},
        }), encoding='utf-8')
        self.expect(self.invoke('reconcile-release-claim', '--release-id', 'd' * 32,
                                manifest=self.manifest, synthetic=True), 1,
                    {'error': True, 'reason': 'invalid_response'})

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

    def _record_backed_fixture(self, *, tamper_record=False):
        package = self.root / 'wag_protection'
        package.mkdir()
        dependency = self.root / 'approved_dependency.py'
        dependency.write_text('VALUE = 42\n', encoding='utf-8')
        source = package / '__init__.py'
        source.write_text("""from approved_dependency import VALUE
CONTRACT = 'wag.outbound.v2'
VERSION = 2
class Refusal: pass
class Store:
    def public_snapshot(self, artifact, config): return [VALUE, artifact, config]
    def consume_release_ingress(self, release, artifact, config): return True
def open_store(*args, **kwargs): return Store()
""", encoding='utf-8')
        dist_info = self.root / 'approved-1.0.dist-info'
        dist_info.mkdir()
        digest = base64.urlsafe_b64encode(hashlib.sha256(dependency.read_bytes()).digest()).decode().rstrip('=')
        record = dist_info / 'RECORD'
        record.write_text(f'approved_dependency.py,sha256={digest},{dependency.stat().st_size}\n', encoding='utf-8')
        self.manifest.write_text(json.dumps({
            'schema': 'wag.protection-artifact.v2', 'contract': 'wag.outbound.v2', 'mode': 'synthetic',
            'root': str(self.root), 'artifact_digest': 'a' * 64, 'config_digest': 'b' * 64,
            'registry_digest': 'c' * 64, 'python_executable': str(Path(sys.executable).resolve()),
            'python_digest': hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest(),
            'module_root': str(self.root), 'files': {
                'wag_protection/__init__.py': hashlib.sha256(source.read_bytes()).hexdigest(),
                'approved-1.0.dist-info/RECORD': hashlib.sha256(record.read_bytes()).hexdigest(),
            },
        }), encoding='utf-8')
        if tamper_record:
            record.write_text('approved_dependency.py,sha256=' + 'A' * 43 + ',10\n', encoding='utf-8')

    def test_dependency_import_can_use_a_manifest_pinned_record(self):
        self._record_backed_fixture()
        self.expect(self.invoke('snapshot', manifest=self.manifest, synthetic=True), 0, {
            'enabled': True,
            'descriptor': {'contract': 'wag.outbound.v2', 'version': 2,
                           'artifact_digest': 'a' * 64, 'config_digest': 'b' * 64,
                           'registry_digest': 'c' * 64},
            'public_snapshot': [42, 'a' * 64, 'b' * 64],
        })

    def test_dependency_import_refuses_a_tampered_record(self):
        self._record_backed_fixture(tamper_record=True)
        self.expect(self.invoke('snapshot', manifest=self.manifest, synthetic=True), 1,
                    {'error': True, 'reason': 'provenance_error'})

    def test_dependency_import_refuses_a_missing_record(self):
        self._record_backed_fixture()
        (self.root / 'approved-1.0.dist-info' / 'RECORD').unlink()
        self.expect(self.invoke('snapshot', manifest=self.manifest, synthetic=True), 1,
                    {'error': True, 'reason': 'provenance_error'})


if __name__ == '__main__':
    unittest.main()
