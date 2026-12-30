#!/usr/bin/env python3
"""Bounded machine interface to the approved SearXNG protection package."""

import argparse
import base64
import binascii
import csv
import hashlib
import importlib.machinery
import json
import math
from pathlib import Path
import re
import sys


CONTRACT = 'wag.outbound.v2'
PRODUCTION_ROOT = Path('/var/lib/wag-route-probe')
ARTIFACT_ROOT = Path('/opt/wag-searxng/artifacts')
MAX_MANIFEST = 128 * 1024
MAX_OUTPUT = 16 * 1024
SHA256 = re.compile(r'[0-9a-f]{64}')
RELEASE_ID = re.compile(r'[0-9a-f]{32}')
CLAIM_STATES = frozenset(('claimed', 'complete', 'unknown'))
EVIDENCE_STATES = frozenset(('absent', 'invalid', 'stale', 'valid'))


class AdapterError(Exception):
    def __init__(self, reason):
        self.reason = reason


def canonical(value):
    if not isinstance(value, str):
        raise ValueError
    path = Path(value)
    if not path.is_absolute() or str(path) != value or path.resolve() != path:
        raise ValueError
    return path


def pairs(entries):
    result = dict(entries)
    if len(result) != len(entries):
        raise ValueError
    return result


def file_digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def production_module_root(value, artifact_digest):
    """Require installed code to live below the digest-pinned artifact root."""
    module_root = canonical(value)
    try:
        relative = module_root.relative_to(ARTIFACT_ROOT)
    except ValueError:
        raise AdapterError('provenance_error')
    parts = relative.parts
    if len(parts) < 2 or parts[0] != artifact_digest:
        raise AdapterError('provenance_error')
    return module_root


class ManifestSource(importlib.machinery.SourceFileLoader):
    def __init__(self, fullname, path, source):
        super().__init__(fullname, path)
        self.source = source

    def get_code(self, fullname):
        # Compile the verified bytes without reading or writing a bytecode cache.
        return self.source_to_code(self.source, self.path)


class ManifestImports:
    def __init__(self, root, files):
        self.root = root
        self.files = files

    def _record_digest(self, relative):
        """Resolve an omitted dependency through a pinned installed RECORD."""
        matches = []
        for distribution in self.root.glob('*.dist-info'):
            record = distribution / 'RECORD'
            if not record.is_file():
                continue
            record = canonical(str(record))
            record_name = record.relative_to(self.root).as_posix()
            record_expected = self.files.get(record_name)
            if not isinstance(record_expected, str) or SHA256.fullmatch(record_expected) is None:
                continue
            if file_digest(record) != record_expected:
                raise AdapterError('provenance_error')
            try:
                with record.open(newline='', encoding='utf-8') as stream:
                    for row in csv.reader(stream):
                        if len(row) != 3 or row[0] != relative:
                            continue
                        value = row[1]
                        if not value.startswith('sha256='):
                            raise AdapterError('provenance_error')
                        encoded = value[7:]
                        if re.fullmatch(r'[A-Za-z0-9_-]{43}', encoded) is None:
                            raise AdapterError('provenance_error')
                        try:
                            digest = base64.urlsafe_b64decode(encoded + '=' * (-len(encoded) % 4))
                        except (ValueError, binascii.Error):
                            raise AdapterError('provenance_error')
                        if len(digest) != hashlib.sha256().digest_size:
                            raise AdapterError('provenance_error')
                        matches.append(digest.hex())
            except (OSError, UnicodeError, csv.Error):
                raise AdapterError('provenance_error')
        if len(matches) != 1:
            raise AdapterError('provenance_error')
        return matches[0]

    def find_spec(self, fullname, path=None, target=None):
        spec = importlib.machinery.PathFinder.find_spec(fullname, path, target)
        if spec is None or spec.origin is None:
            return None
        origin = Path(spec.origin)
        if not origin.is_relative_to(self.root):
            return None
        origin = canonical(spec.origin)
        expected = self.files.get(origin.relative_to(self.root).as_posix())
        if not isinstance(expected, str) or SHA256.fullmatch(expected) is None:
            expected = self._record_digest(origin.relative_to(self.root).as_posix())
        if isinstance(spec.loader, importlib.machinery.SourceFileLoader):
            source = origin.read_bytes()
            if hashlib.sha256(source).hexdigest() != expected:
                raise AdapterError('provenance_error')
            spec.loader = ManifestSource(fullname, spec.origin, source)
        elif not isinstance(spec.loader, importlib.machinery.ExtensionFileLoader) or file_digest(origin) != expected:
            raise AdapterError('provenance_error')
        return spec


def load_package(args, *, manifest_digest=None):
    if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode):
        raise AdapterError('unsafe_interpreter')
    if not args.manifest:
        raise AdapterError('manifest_required')
    mode = 'synthetic' if args.synthetic else 'production'
    root = canonical(args.root)
    if (mode == 'production' and root != PRODUCTION_ROOT
            or mode == 'synthetic' and root.is_relative_to(PRODUCTION_ROOT)):
        raise AdapterError('invalid_root')
    if (mode == 'production' or manifest_digest is not None) and (
            not isinstance(manifest_digest, str) or not SHA256.fullmatch(manifest_digest)):
        raise AdapterError('provenance_error')

    with canonical(args.manifest).open('rb') as stream:
        raw = stream.read(MAX_MANIFEST + 1)
    if len(raw) > MAX_MANIFEST:
        raise AdapterError('provenance_error')
    if manifest_digest is not None and hashlib.sha256(raw).hexdigest() != manifest_digest:
        raise AdapterError('provenance_error')
    manifest = json.loads(raw, object_pairs_hook=pairs)
    if (manifest['schema'] != 'wag.protection-artifact.v2' or manifest['contract'] != CONTRACT
            or manifest['mode'] != mode or manifest['root'] != str(root)):
        raise AdapterError('provenance_error')

    artifact_digest = manifest.get('artifact_digest')
    if not isinstance(artifact_digest, str) or SHA256.fullmatch(artifact_digest) is None:
        raise AdapterError('provenance_error')
    interpreter = canonical(manifest['python_executable'])
    if interpreter != Path(sys.executable).resolve() or file_digest(interpreter) != manifest['python_digest']:
        raise AdapterError('provenance_error')
    module_root = (production_module_root(manifest['module_root'], artifact_digest)
                   if mode == 'production' else canonical(manifest['module_root']))
    files = manifest['files']
    package = module_root / 'wag_protection' / '__init__.py'
    if not isinstance(files, dict) or not module_root.is_dir() or not package.is_file():
        raise AdapterError('import_error')
    if any(name == 'wag_protection' or name.startswith('wag_protection.') for name in sys.modules):
        raise AdapterError('import_error')
    # The isolated helper starts with system paths ahead of the artifact.  On
    # hosts that ship the same distribution in /usr/lib, importlib.metadata
    # would otherwise validate the wrong installed RECORD files.  Put the
    # digest-pinned artifact first so dependency provenance is evaluated
    # against the exact runtime selected by the manifest.
    sys.path.insert(0, str(module_root))
    spec = importlib.machinery.PathFinder.find_spec('wag_protection')
    if spec is None or spec.origin != str(package):
        raise AdapterError('import_error')
    sys.meta_path.insert(sys.meta_path.index(importlib.machinery.PathFinder), ManifestImports(module_root, files))

    import wag_protection as protection

    if protection.CONTRACT != CONTRACT or protection.VERSION != 2:
        raise AdapterError('provenance_error')
    return protection, manifest, root, mode


def execute(args):
    readonly = args.command in ('snapshot', 'check-admission', 'reconcile-release-claim',
                                'check-source-revision')
    if args.manifest is None and args.manifest_digest is None and args.command == 'snapshot' and not args.synthetic:
        return {'enabled': False}
    if args.command in ('consume-release-ingress', 'reconcile-release-claim') and not RELEASE_ID.fullmatch(args.release_id):
        raise AdapterError('invalid_release_id')
    protection, manifest, root, mode = load_package(args, manifest_digest=args.manifest_digest)
    if args.command == 'check-source-revision':
        if mode != 'production':
            raise AdapterError('invalid_mode')
        prior_path = canonical(args.prior_manifest)
        raw = prior_path.read_bytes()
        if len(raw) > MAX_MANIFEST or file_digest(prior_path) != args.prior_manifest_digest:
            raise AdapterError('provenance_error')
        prior = json.loads(raw, object_pairs_hook=pairs)
        if protection.contract.canonical_json(prior).encode('utf-8') != raw:
            raise AdapterError('provenance_error')
        try:
            from wag_protection import source_revision
            changes = source_revision.verify_installations(
                prior, manifest, prior_digest=args.prior_manifest_digest,
                replacement_digest=args.manifest_digest)
        except protection.ProtectionError as error:
            raise AdapterError(error.reason) from None
        if not changes:
            raise AdapterError('provenance_error')
        return {'verified': True, 'old_registry_digest': prior['registry_digest'],
                'new_registry_digest': manifest['registry_digest'],
                'engines': [change[0] for change in changes]}
    handle = protection.open_store(root, manifest=manifest, mode=mode, readonly=readonly)
    if isinstance(handle, protection.Refusal):
        raise AdapterError(handle.reason)
    artifact = manifest['artifact_digest']
    config = manifest['config_digest']
    if not readonly:
        value = handle.consume_release_ingress(args.release_id, artifact, config)
        if isinstance(value, protection.Refusal):
            raise AdapterError(value.reason)
        if value is not True:
            raise AdapterError('invalid_response')
        return {'success': True}

    result = {'enabled': True, 'descriptor': {'version': protection.VERSION, 'contract': CONTRACT,
              'artifact_digest': artifact, 'config_digest': config, 'registry_digest': manifest['registry_digest']}}
    if args.command == 'check-admission':
        check = getattr(handle, 'check_admission', None)
        if not callable(check):
            raise AdapterError('invalid_response')
        value = check()
        if isinstance(value, protection.Refusal):
            raise AdapterError(value.reason)
        if value is not None:
            raise AdapterError('invalid_response')
        return {**result, 'admission': 'available'}
    if args.command == 'reconcile-release-claim':
        inspect = getattr(handle, 'reconcile_release_claim', None)
        if not callable(inspect):
            raise AdapterError('invalid_response')
        value = inspect(args.release_id, artifact, config)
        if isinstance(value, protection.Refusal):
            raise AdapterError(value.reason)
        fields = ('release_id', 'state', 'ingress_used', 'evidence_state', 'boot_matches', 'age_s')
        if type(value).__name__ != 'ReleaseClaimInspection' or any(not hasattr(value, field) for field in fields):
            raise AdapterError('invalid_response')
        claim = {field: getattr(value, field) for field in fields}
        age, state, evidence = claim['age_s'], claim['state'], claim['evidence_state']
        if (claim['release_id'] != args.release_id or type(state) is not str or state not in CLAIM_STATES
                or type(evidence) is not str or evidence not in EVIDENCE_STATES
                or type(claim['ingress_used']) is not bool or type(claim['boot_matches']) is not bool
                or (age is not None and (type(age) not in (int, float) or age < 0
                    or age > sys.float_info.max or not math.isfinite(age) or not claim['boot_matches']))):
            raise AdapterError('invalid_response')
        # A sets ingress during the unknown phase and finishes atomically.
        if ((state == 'claimed' and claim['ingress_used'])
                or (state != 'complete' and (age is not None or evidence != 'absent'))
                or (state == 'complete' and (not claim['ingress_used'] or evidence == 'absent'
                    or claim['boot_matches'] != (age is not None)))
                or (evidence == 'valid' and (age is None or age > 60))
                or (evidence == 'stale' and age is not None and age <= 60)):
            raise AdapterError('invalid_response')
        return {**result, 'release_claim': claim}
    value = handle.public_snapshot(artifact, config)
    if isinstance(value, protection.Refusal):
        if value.reason != 'evidence_unknown':
            raise AdapterError(value.reason)
    else:
        result['public_snapshot'] = value
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('snapshot', 'check-admission', 'consume-release-ingress', 'reconcile-release-claim',
                 'check-source-revision'):
        command = commands.add_parser(name)
        command.add_argument('--root', required=True)
        command.add_argument('--manifest')
        command.add_argument('--manifest-digest')
        command.add_argument('--synthetic', action='store_true')
        if name in ('consume-release-ingress', 'reconcile-release-claim'):
            command.add_argument('--release-id', required=True)
        if name == 'check-source-revision':
            command.add_argument('--prior-manifest', required=True)
            command.add_argument('--prior-manifest-digest', required=True)
    args = parser.parse_args()
    try:
        output = json.dumps(execute(args), separators=(',', ':'), allow_nan=False)
        if len(output.encode('utf-8')) + 1 > MAX_OUTPUT:
            raise AdapterError('output_too_large')
    except AdapterError as error:
        reason = error.reason
    except ImportError:
        reason = 'import_error'
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        reason = 'provenance_error'
    else:
        print(output)
        return 0
    print(json.dumps({'error': True, 'reason': reason}, separators=(',', ':')))
    return 1


if __name__ == '__main__':
    sys.exit(main())
