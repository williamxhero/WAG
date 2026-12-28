#!/usr/bin/env python3
"""Use the approved A package to run and record one protected release search."""

import argparse
from datetime import datetime, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import runpy
import signal
import socket
import subprocess
import sys
import time
from types import SimpleNamespace
from urllib.parse import urlsplit


HERE = Path(__file__).resolve().parent
release = runpy.run_path(str(HERE / 'release.py'))
adapter = runpy.run_path(str(HERE / 'searxng-protection-state.py'))
LIMIT = 1024 * 1024
TOTAL_S = 10
# ``SIGALRM`` and ``setitimer`` are POSIX-only.  The bounded child calls and
# monotonic deadline checks below still enforce the operation budget on hosts
# without them, so importing the release checker remains possible on Windows.
EXPIRY_SIGNALS = tuple(signal_value for signal_name in ('SIGALRM', 'SIGTERM', 'SIGINT', 'SIGHUP')
                        if (signal_value := getattr(signal, signal_name, None)) is not None)
HAS_REAL_TIMER = hasattr(signal, 'setitimer') and hasattr(signal, 'ITIMER_REAL')
MCP_DEADLINE_EXIT = 124
EGRESS_S = 1.5
EVIDENCE_RESERVE_S = 0.25
SHARED_PROXY = 'http://127.0.0.1:7895'
EGRESS_TARGET = 'https://example.com/'


class DeadlineExceeded(BaseException):
    """Never let the A callback translate an expired process into success."""


def expire(_number, _frame):
    raise DeadlineExceeded()


def remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise DeadlineExceeded()
    return seconds


def endpoint_for(args):
    endpoint = os.environ.get('GATEWAY_EVAL_URL', f"http://yosef-server:{os.environ.get('GATEWAY_PORT', '8930')}/mcp")
    parsed = urlsplit(endpoint)
    if (parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username is not None
            or parsed.path != '/mcp' or parsed.query or parsed.fragment):
        raise ValueError
    if args.synthetic and (parsed.hostname not in ('127.0.0.1', '::1')
                           or {name for _, name in socket.if_nameindex()} != {'lo'}):
        raise ValueError
    if len(os.environ.get('GATEWAY_TOKEN', '')) < 32:
        raise ValueError
    return endpoint


def manifest_proof(nonce, binding):
    return hashlib.sha256(
        '\0'.join((nonce, binding['manifest'], binding['manifest_sha256'])).encode()).hexdigest()


def verify_running_gateway(endpoint, binding, deadline):
    """Match the running process's startup binding before taking a one-shot claim."""
    parsed = urlsplit(endpoint)
    nonce = os.urandom(16).hex()
    expected = manifest_proof(nonce, binding)
    client = http.client.HTTPSConnection if parsed.scheme == 'https' else http.client.HTTPConnection
    connection = client(parsed.hostname, parsed.port, timeout=min(1.0, remaining(deadline)))
    try:
        connection.request('GET', '/healthz', headers={
            'Authorization': 'Bearer ' + os.environ['GATEWAY_TOKEN'], 'X-WAG-Manifest-Nonce': nonce})
        with connection.getresponse() as response:
            if response.status != 200 or response.getheader('X-WAG-Manifest-Proof') != expected:
                raise ValueError
    except http.client.HTTPException as error:
        raise ValueError from error
    finally:
        connection.close()


def run_bounded(command, deadline, *, data=None, env=None):
    child = None
    interrupted = False
    deferred = []

    def defer_expiry(_number, _frame):
        nonlocal interrupted
        interrupted = True

    try:
        # Popen can be interrupted after fork and before it records the PID.
        try:
            for event in EXPIRY_SIGNALS:
                if signal.getsignal(event) is expire:
                    deferred.append(event)
                    signal.signal(event, defer_expiry)
            remaining(deadline)
            if interrupted:
                raise DeadlineExceeded()
            child = subprocess.Popen(command, stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True, env=env)
        finally:
            for event in deferred:
                signal.signal(event, expire)
        if interrupted:
            raise DeadlineExceeded()
        output, _ = child.communicate(data, timeout=remaining(deadline))
    except BaseException:
        if child is not None:
            with child:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        raise
    return child.returncode, output


def unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def validate_client_result(result, request):
    """Only the three release-search-once envelopes establish a dispatch count."""
    if not isinstance(result, dict):
        raise ValueError
    if set(result) == {'backend_transactions'}:
        count = result['backend_transactions']
        if type(count) is not int or count != 0:
            raise ValueError
        return result
    search = result.get('search')
    if not isinstance(search, dict) or set(search) != {
            'status', 'result_count', 'responsive_engine_count', 'protection_status', 'reason'}:
        raise ValueError
    responsive = search['responsive_engine_count']
    protection = search['protection_status']
    if type(responsive) is not int or responsive < 0 or protection not in ('complete', 'partial', 'refused', 'unfinished'):
        raise ValueError
    if search['status'] == 'refused':
        if (set(result) != {'search', 'release_id', 'backend_transactions'}
                or result['release_id'] != request['releaseId']
                or type(result['backend_transactions']) is not int or result['backend_transactions'] != 1
                or search['result_count'] is not None or protection == 'complete'
                or search['reason'] != 'operation_failed'):
            raise ValueError
        return result
    payload = result.get('payload')
    count = search['result_count']
    if (set(result) != {'search', 'payload', 'total_ms'} or not isinstance(payload, dict)
            or type(result['total_ms']) is not int or not 0 <= result['total_ms'] <= TOTAL_S * 1000
            or payload.get('release_id') != request['releaseId'] or payload.get('query') != request['search']['query']
            or type(payload.get('backend_transactions')) is not int or payload['backend_transactions'] != 1
            or type(count) is not int or not isinstance(payload.get('results'), list)
            or not 0 <= count == len(payload['results']) <= 20):
        raise ValueError
    if search['status'] == 'passed':
        if protection != 'complete' or responsive < 2 or not count or search['reason'] is not None:
            raise ValueError
    elif search['status'] != 'degraded' or search['reason'] != ('quality_failed' if count else 'empty'):
        raise ValueError
    return result


def one_search(node, script, request, deadline):
    request['budgetMs'] = max(1, int(remaining(deadline) * 1000))
    try:
        status, output = run_bounded([node, script], deadline, data=json.dumps(request).encode(),
                                     env={'GATEWAY_TOKEN': os.environ['GATEWAY_TOKEN']})
    except subprocess.TimeoutExpired as error:
        # A catches ordinary callback exceptions and otherwise reports evidence_unknown.
        raise DeadlineExceeded() from error
    if status == MCP_DEADLINE_EXIT:
        raise DeadlineExceeded()
    if status != 0 or len(output) > LIMIT:
        raise ValueError
    return validate_client_result(json.loads(output, object_pairs_hook=unique_fields), request)


def egress_diagnostic(deadline, fixture_ca=None):
    started = time.monotonic()
    available = min(EGRESS_S, deadline - started - EVIDENCE_RESERVE_S)
    if available < 0.10:
        return {'status': 'not_checked', 'reason': 'not_checked'}
    budget = f'{available:.3f}'
    command = ['/usr/bin/curl', '--disable', '--silent', '--output', '/dev/null',
               '--write-out', '%{http_code}', '--head', '--proxy', SHARED_PROXY, '--noproxy', '',
               '--proto', '=https', '--connect-timeout', budget, '--max-time', budget, '--retry', '0']
    if fixture_ca is not None:
        command.extend(['--cacert', str(fixture_ca)])
    try:
        result, output = run_bounded([*command, EGRESS_TARGET], started + available, env={})
    except subprocess.TimeoutExpired:
        return {'status': 'degraded', 'reason': 'deadline_exceeded'}
    except OSError:
        return {'status': 'degraded', 'reason': 'connect_failed'}
    if result == 0 and output == b'200':
        return {'status': 'passed', 'reason': None}
    return {'status': 'degraded', 'reason': 'deadline_exceeded' if result == 28 else 'connect_failed'}


def fixture_ca_for(args):
    if args.fixture_egress_ca is None:
        return None
    path = args.fixture_egress_ca
    if (not args.synthetic or not args.check_egress or not path.is_absolute() or path.resolve() != path
            or not path.is_file() or path.stat().st_size > 65536):
        raise ValueError
    return path


def write_evidence(file, value, deadline):
    remaining(deadline)
    data = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    if len(data) > LIMIT:
        raise ValueError
    fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    fd = os.open(file.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    remaining(deadline)
    return hashlib.sha256(data).hexdigest()


def check(args, deadline, observed):
    tx, state, root, _ = release['transaction'](args.transaction)
    with release['root_lock'](root):
        tx, state, locked_root, _ = release['transaction'](args.transaction)
        attempt = state.get('release_id')
        if locked_root != root or state['status'] != 'activated' or not release['valid_release_id'](attempt):
            raise ValueError
        release['pending'](root, tx)
        if not args.synthetic and HERE != root / 'scripts':
            raise ValueError
        binding = state['protection']
        if not args.synthetic:
            release['verify_transaction_binding'](tx, state, root)
        elif binding != release['protection_binding'](binding['manifest']):
            raise ValueError
        endpoint = endpoint_for(args)
        fixture_ca = fixture_ca_for(args)
        release['verify'](root, state['inventory'])
        node = root / 'runtime/node/bin/node'
        script = root / 'runtime/gateway/release-search-once.mjs'
        samples = root / 'eval/samples.json'
        if not {'eval/samples.json', 'runtime/gateway/release-search-once.mjs'}.issubset(state['inventory']):
            raise ValueError
        if not node.is_file():
            raise ValueError
        with samples.open('rb') as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValueError
        search = json.loads(raw)['search']
        if (not isinstance(search.get('query'), str) or not search['query'].strip() or len(search['query']) > 500
                or not isinstance(search.get('expected_domain'), str) or not search['expected_domain'].strip()):
            raise ValueError

        package, manifest, store_root, mode = adapter['load_package'](SimpleNamespace(
            manifest=binding['manifest'], root=args.store, synthetic=args.synthetic),
            manifest_digest=binding['manifest_sha256'])
        if any(manifest[key] != binding[key] for key in ('artifact_digest', 'registry_digest', 'config_digest')):
            raise ValueError
        store = package.open_store(store_root, manifest=manifest, mode=mode)
        if isinstance(store, package.Refusal):
            return {'status': 'refused', 'reason': store.reason}
        verify_running_gateway(endpoint, binding, deadline)
        remaining(deadline)
        artifact, config = manifest['artifact_digest'], manifest['config_digest']
        # The claim may commit before the caller receives its receipt.
        observed['release_id'] = attempt
        receipt = store.claim_release(attempt, artifact, config, deadline)
        if isinstance(receipt, package.Refusal):
            # A can report storage_error after SQLite commits, during directory
            # sync or lock cleanup. Retain the ID for a separate read-only audit.
            if receipt.reason == 'storage_error':
                return {'status': 'unknown', 'reason': receipt.reason}
            observed.pop('release_id')
            return {'status': 'refused', 'reason': receipt.reason}

        diagnostics = {}

        def operation():
            observed['backend_transactions'] = None
            result = one_search(node, script, {'endpoint': endpoint, 'releaseId': attempt, 'search': search,
                'manifestProof': manifest_proof(attempt, binding),
                'expected': {key: binding[key] for key in ('artifact_digest', 'registry_digest', 'config_digest')}},
                deadline)
            if result == {'backend_transactions': 0}:
                observed['backend_transactions'] = 0
                # Leave the native claim incomplete when no search was dispatched.
                raise ValueError
            checked_at = datetime.now(timezone.utc).isoformat()
            evidence = result['search']
            payload = result.get('payload')
            evidence['quality_evidence_digest'] = None
            # A typed search summary is present only after a native response.
            observed['backend_transactions'] = 1
            if payload is not None:
                evidence['quality_evidence_digest'] = write_evidence(tx / 'search-evidence.json', {
                    'schema': 1, 'release_id': attempt, 'artifact_digest': artifact, 'config_digest': config,
                    'checked_at': checked_at, 'payload': payload, 'total_ms': result['total_ms'],
                }, deadline)
                if evidence['status'] == 'degraded':
                    # Keep the sealed evidence and native contract unchanged. Only
                    # project bounded fields from the validated search response.
                    diagnostics.update(search_reason=evidence['reason'],
                                       protection_status=evidence['protection_status'],
                                       responsive_engine_count=evidence['responsive_engine_count'],
                                       result_count=evidence['result_count'])
                    summary = payload.get('outbound_protection')
                    engines = summary.get('engines') if isinstance(summary, dict) else None
                    if isinstance(engines, list) and engines:
                        diagnostics['cooldown_refusals'] = sum(
                            isinstance(entry, dict) and entry.get('status') == 'refused'
                            and entry.get('reason') == 'cooldown' for entry in engines)
            egress = {'status': 'not_checked', 'reason': 'not_checked'}
            if args.check_egress and evidence['status'] == 'passed' and evidence['quality_evidence_digest'] is not None:
                egress = egress_diagnostic(deadline, fixture_ca)
            remaining(deadline)
            return {'version': 2, 'release_id': attempt, 'artifact_digest': artifact, 'config_digest': config,
                    'checked_at': checked_at, 'age_s': 0, 'search': evidence,
                    'egress': egress}

        result = store.run_release_check(receipt, operation)
        if isinstance(result, package.Refusal):
            return {'status': 'unknown', 'reason': result.reason}
        return {'status': 'recorded', 'search_status': result['search']['status'],
                'egress_status': result['egress']['status'], **diagnostics}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('transaction')
    parser.add_argument('--store', default=str(adapter['PRODUCTION_ROOT']))
    parser.add_argument('--synthetic', action='store_true')
    parser.add_argument('--check-egress', action='store_true',
                        help='explicitly allow one HTTPS HEAD through the shared proxy after a passing search')
    parser.add_argument('--fixture-egress-ca', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    started = time.monotonic()
    observed = {'backend_transactions': 0}
    for event in EXPIRY_SIGNALS:
        signal.signal(event, expire)
    if HAS_REAL_TIMER:
        signal.setitimer(signal.ITIMER_REAL, TOTAL_S)
    try:
        result = check(args, started + TOTAL_S, observed)
    except (DeadlineExceeded, subprocess.TimeoutExpired):
        result = {'status': 'unknown' if 'release_id' in observed else 'not_checked', 'reason': 'deadline_exceeded'}
    except adapter['AdapterError'] as error:
        result = {'status': 'refused', 'reason': error.reason}
    except (OSError, ValueError, KeyError, TypeError, ImportError, release['ReleaseError']):
        result = {'status': 'unknown' if 'release_id' in observed else 'not_checked', 'reason': 'provenance_error'}
    finally:
        if HAS_REAL_TIMER:
            signal.setitimer(signal.ITIMER_REAL, 0)
    print(json.dumps({**result, **observed, 'elapsed_ms': round((time.monotonic() - started) * 1000)}))
    return 0 if (result.get('search_status') == 'passed'
                 and (not args.check_egress or result.get('egress_status') == 'passed')) else 1


if __name__ == '__main__':
    sys.exit(main())
