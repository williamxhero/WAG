"""Exercise one authenticated release with the installed fork in a loopback namespace."""

from contextlib import ExitStack, contextmanager
from copy import deepcopy
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import runpy
import selectors
import shlex
import shutil
import socket
from socketserver import BaseRequestHandler
import sqlite3
import subprocess
import sys
from threading import Event, Thread
import time
from types import SimpleNamespace


SOURCE = Path(__file__).resolve().parent.parent
RELEASE_ID = "d" * 32
TIMEOUT_RELEASE_ID = "e" * 32
CLAIM_RELEASE_ID = "f" * 32
REPORT_RELEASE_ID = "b" * 32
BODY_RELEASE_ID = "a" * 32
PREFLIGHT_RELEASE_ID = "9" * 32
CONTENDED_RELEASE_ID = "8" * 32
STORAGE_RELEASE_ID = "7" * 32
QUERY = "offline synthetic query"
DOMAIN = "fixture.invalid"


def require_loopback():
    if not sys.flags.isolated or {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("native MCP acceptance requires isolated Python and loopback-only networking")


def monitor_native_calls(observations):
    """Observe Python entry points across backend threads without replacing fork functions."""
    monitor = sys.monitoring
    tool = monitor.PROFILER_ID
    monitor.use_tool_id(tool, "WAG native readiness counters")
    log = observations.with_suffix(".calls")

    def entered(code, offset):
        path, name = code.co_filename, code.co_name
        if path.endswith("/searx/webapp.py") and name == "config":
            kind = "config"
        elif ((path.endswith("/searx/search/__init__.py") and name == "initialize")
              or ("/searx/engines/" in path and name in ("load_engines", "call_engine_setup", "init", "setup"))
              or ("/searx/search/processors/" in path and name in ("init", "initialize", "init_engine"))):
            kind = "engine_init"
        elif ("/searx/network/" in path and name in (
                "request", "multi_requests", "stream", "get", "post", "head", "put", "patch", "delete",
                "options", "handle_async_request", "connect_tcp")):
            kind = "network_helper"
        else:
            return monitor.DISABLE
        with log.open("a", encoding="ascii") as stream:
            stream.write(kind + "\n")

    monitor.register_callback(tool, monitor.events.PY_START, entered)
    monitor.set_events(tool, monitor.events.PY_START)


def serve_backend(settings_file, upstream_port, observations, resume_search, port):
    from werkzeug.serving import make_server

    os.environ.update(SEARXNG_SETTINGS_PATH=str(settings_file), SEARXNG_DISABLE_ETC_SETTINGS="1")
    address = ("127.0.0.1", upstream_port)
    resolve = socket.getaddrinfo

    def loopback_resolver(host, *args, **kwargs):
        if host in {"www.bing.com", "quark.sm.cn"}:
            return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", address)]
        try:
            is_loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            is_loopback = host == "localhost"
        if not is_loopback:
            raise socket.gaierror(socket.EAI_NONAME, "external DNS disabled in native MCP fixture")
        return resolve(host, *args, **kwargs)

    def audit_connection(event, arguments):
        if event == "socket.connect" and arguments[1] != address:
            raise RuntimeError("unexpected connection destination in native MCP fixture")

    socket.getaddrinfo = loopback_resolver
    sys.addaudithook(audit_connection)
    from searx import webapp

    if not Path(webapp.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):
        raise RuntimeError("native MCP backend was not loaded from the installed wheel")
    monitor_native_calls(observations)

    def observe(environ, start_response):
        if environ["PATH_INFO"] == "/config":
            with observations.with_suffix(".config").open("a", encoding="utf-8") as file:
                file.write("config\n")
        if environ["PATH_INFO"] == "/search":
            with observations.open("a", encoding="utf-8") as file:
                file.write("search\n")
            # The fixture can park a search beyond the coordinator's ten-second deadline.
            deadline = time.monotonic() + 15
            while not resume_search.exists():
                if time.monotonic() >= deadline:
                    resume_search.with_name("parked-search-expired").touch()
                    raise RuntimeError("overlapping MCP calls did not finish before the fixture deadline")
                time.sleep(0.01)
        return webapp.app(environ, start_response)

    with make_server("127.0.0.1", port, observe) as server:
        print(server.server_port, flush=True)
        server.serve_forever()


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


@contextmanager
def running(command, **options):
    with subprocess.Popen([str(argument) for argument in command], **options) as child:
        try:
            yield child
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)


def wait_for_gateway(child, log):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and child.poll() is None:
        if "web-access-gateway listening" in log.read_text(encoding="utf-8"):
            return
        time.sleep(0.05)
    raise RuntimeError(f"native MCP gateway did not listen: {log.read_text(encoding='utf-8')[-2000:]}")


def stage_release(root, manifest_path, manifest, node, release_id):
    modules = root / "runtime/gateway"
    shutil.copytree(SOURCE / "gateway", modules,
                    ignore=shutil.ignore_patterns("node_modules", "*.test.mjs", "fixtures", "test-fixtures"))
    (modules / "node_modules").symlink_to((SOURCE / "gateway/node_modules").resolve(strict=True), target_is_directory=True)
    proxy = root / "runtime/proxy/public-address.mjs"
    proxy.parent.mkdir()
    shutil.copyfile(SOURCE / "proxy/public-address.mjs", proxy)
    node_bin = root / "runtime/node/bin"
    node_bin.mkdir(parents=True)
    (node_bin / "node").symlink_to(node)
    (root / "scripts").mkdir()
    paths = ["runtime/gateway/release-search-once.mjs", "runtime/gateway/server.mjs",
             "runtime/gateway/outbound-protection.mjs", "runtime/gateway/release-search-evidence.mjs",
             "runtime/proxy/public-address.mjs"]
    for name in ("searxng-release-check.py", "searxng-protection-state.py", "release.py",
                 "healthcheck.sh", "healthcheck-diagnostics.py"):
        shutil.copyfile(SOURCE / "scripts" / name, root / "scripts" / name)
        paths.append(f"scripts/{name}")
    (root / "eval").mkdir()
    write_json(root / "eval/samples.json", {"search": {"query": QUERY, "expected_domain": DOMAIN}})
    paths.append("eval/samples.json")
    tx = root / "releases/runtime-fixture"
    tx.mkdir(parents=True)
    units = root / "units"
    units.mkdir()
    binding = {key: manifest[key] for key in ("artifact_digest", "registry_digest", "config_digest")}
    binding.update(manifest=str(manifest_path), manifest_sha256=digest(manifest_path))
    write_json(tx / "state.json", {"schema": 1, "status": "activated", "root": str(root), "release_id": release_id,
              "unit_dir": str(units), "inventory": {name: {"sha256": digest(root / name)} for name in paths},
              "protection": binding})
    (root / ".release-pending").write_text(f"{tx}\n", encoding="utf-8")
    return tx


def replay(node, root, tx, store, manifest_path, environment, *, release_id=RELEASE_ID, unavailable=False):
    code = """
import { readFileSync } from 'node:fs';
import { createOutboundProtectionState } from './outbound-protection.mjs';
import { replayReleaseSearch } from './release-search-evidence.mjs';
import { evaluateCase, searchQualityChecks } from './eval-case.mjs';
const { store, manifestPath, manifestDigest, pythonPath, unavailable, ...request } = JSON.parse(readFileSync(0, 'utf8'));
const protectionState = createOutboundProtectionState({ root: store, manifestPath, manifestDigest, pythonPath, synthetic: true });
const run = () => replayReleaseSearch({ ...request, protectionState });
if (unavailable) {
  try {
    await run();
    throw new Error('unexpected replay');
  } catch (error) {
    if (error?.kind !== 'release_evidence_unavailable' || error.retryable !== false) throw error;
    process.stdout.write(JSON.stringify({ reason: error.kind }));
  }
} else {
  let results;
  const answer = await evaluateCase({
    retry: false, retryQuality: false, run,
    quality(payload) {
      results = payload.results.length;
      const checks = searchQualityChecks(payload, request.expectedDomain);
      return { passed: checks.every(check => check.passed), checks };
    },
  });
  if (answer.status !== 'passed' || answer.attempts !== 1 || !answer.evidence_reused
      || answer.release_search_status !== 'passed') throw new Error('invalid replay');
  process.stdout.write(JSON.stringify({ backend_transactions: answer.backend_transactions, results,
    quality_checks: answer.quality.checks.filter(check => check.passed).map(check => check.name) }));
}
"""
    result = subprocess.run([node, "--input-type=module", "--eval", code], cwd=root / "runtime/gateway",
                            input=json.dumps({"store": str(store), "manifestPath": str(manifest_path),
                                              "manifestDigest": digest(manifest_path),
                                              "pythonPath": sys.executable, "root": str(root), "transaction": str(tx),
                                              "releaseId": release_id, "unavailable": unavailable,
                                              "query": QUERY, "expectedDomain": DOMAIN}),
                            env=environment, capture_output=True, text=True, check=True, timeout=8)
    value = json.loads(result.stdout)
    if not unavailable and (value.get("backend_transactions") != 0 or value.get("results") != 2
                            or set(value["quality_checks"]) != {"has-results", "expected-domain",
                                                               "search-provenance", "recorded-release-supply"}):
        raise RuntimeError("replay did not recheck the sealed results without new transactions")
    return value


def peer_environment(env):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    return dict(env, GATEWAY_PORT=str(port), GATEWAY_EVAL_URL=f"http://127.0.0.1:{port}/mcp")


def refused_mcp_calls(node, root, environment, release_id, peer=None):
    code = """
import { readFileSync } from 'node:fs';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';
import { createHash } from 'node:crypto';
const { releaseId, query, peerEndpoint } = JSON.parse(readFileSync(0, 'utf8'));
const endpoint = new URL(process.env.GATEWAY_EVAL_URL);
const endpoints = peerEndpoint ? [endpoint, endpoint, new URL(peerEndpoint)] : [endpoint];
if (peerEndpoint && new Set(endpoints.map(url => url.origin)).size !== 2) throw new Error('expected two gateway origins');
const clients = endpoints.map((_, index) =>
  new Client({ name: `native-duplicate-${index}`, version: '1.0.0' }));
const signal = AbortSignal.timeout(4000);
try {
  await Promise.all(clients.map((client, index) => client.connect(new StreamableHTTPClientTransport(endpoints[index], {
    requestInit: { headers: { authorization: `Bearer ${process.env.GATEWAY_TOKEN}`, 'X-WAG-Release-Attempt': releaseId,
      'X-WAG-Manifest-Proof': createHash('sha256').update([releaseId, process.env.WAG_PROTECTION_MANIFEST,
        process.env.WAG_PROTECTION_MANIFEST_SHA256].join('\\0')).digest('hex') } }
  }), { signal })));
  const results = await Promise.all(clients.map(client =>
    client.callTool({ name: 'web_search', arguments: { query } }, undefined, { signal })));
  const reasons = results.map(({ isError, structuredContent: body }) => {
    if (!isError || body?.error?.kind !== 'outbound_protection_refused' || body.retryable !== false
        || !['release_consumed', 'lock_busy'].includes(body.blocked_reason)) {
      throw new Error('expected non-retryable release admission refusal');
    }
    return body.blocked_reason;
  });
  if (!reasons.includes('release_consumed')) throw new Error('release refusal was not observed');
  process.stdout.write(JSON.stringify(reasons.sort()));
} finally {
  await Promise.allSettled(clients.map(client => client.close()));
}
"""
    result = subprocess.run([node, "--input-type=module", "--eval", code], cwd=root / "runtime/gateway",
                            input=json.dumps({"releaseId": release_id, "query": QUERY,
                                              "peerEndpoint": peer and peer["GATEWAY_EVAL_URL"]}), env=environment,
                            stdout=subprocess.PIPE, text=True, check=True, timeout=5)
    return json.loads(result.stdout)


def unused_ingress_checks(node, root, env, manifest, ledger, observations, wire):
    """Exercise authenticated ingress before any claimant and after a real deadline."""
    from wag_protection import open_store

    unknown, expired = "5" * 32, "6" * 32
    store = open_store(manifest["root"], manifest=manifest, mode="synthetic")
    deadline = time.monotonic() + 1
    receipt = store.claim_release(expired, manifest["artifact_digest"], manifest["config_digest"], deadline)

    def stop_before_ingress():
        raise RuntimeError("synthetic interruption before gateway dispatch")

    if getattr(store.run_release_check(receipt, stop_before_ingress), "reason", None) != "evidence_unknown":
        raise RuntimeError("expected an interrupted synthetic operation")
    time.sleep(max(0, deadline - time.monotonic()))

    def snapshot():
        with sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True) as db:
            rows = db.execute("SELECT release_id,state,ingress_used,deadline_mono FROM release_checks "
                              "WHERE release_id IN (?,?)", (unknown, expired)).fetchall()
            if rows != [(expired, "unknown", 0, deadline)] or time.monotonic() < deadline:
                raise RuntimeError("expected only an expired, unused release")
            return (observations.read_bytes(), wire.accepts, wire.headers,
                    db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0])

    before = snapshot()
    result = {}
    for label, release_id in (("unknown_id", unknown), ("expired_id", expired)):
        reason, = refused_mcp_calls(node, root, env, release_id)
        if reason != "release_consumed" or snapshot() != before:
            raise RuntimeError(f"{label} reached the backend or changed admission state")
        result[label] = reason
    return {**result, "backend_searches": 0, "connection_attempts": 0, "ingress_used": 0}


def wait_for_claim_boundary(child, ready):
    deadline = time.monotonic() + 4
    while child.poll() is None and time.monotonic() < deadline:
        if ready.is_file():
            return
        time.sleep(0.01)
    raise RuntimeError("native release did not reach the claim boundary")


def claim_summary(code, output):
    """Describe an exited fixture worker without printing its payload or stderr."""
    try:
        result = json.loads(output)
    except (ValueError, RecursionError):
        result = None
    info = {"exit": code}
    if isinstance(result, dict):
        if result.get("status") in ("refused", "unknown", "recorded", "not_checked"):
            info["status"] = result["status"]
        if result.get("reason") in ("lock_busy", "release_consumed", "deadline_exceeded", "storage_error",
                                    "provenance_error", "evidence_unknown"):
            info["reason"] = result["reason"]
        for key in ("backend_transactions", "elapsed_ms"):
            if type(result.get(key)) is int and 0 <= result[key] <= 60000:
                info[key] = result[key]
    return info


def claim_exit(child):
    return claim_summary(child.returncode, child.communicate(timeout=2)[0])


def simultaneous_check(commands, environment, observations, resume_search, duplicate_checks):
    release_workers = observations.with_name("start-native-claim")
    with ExitStack() as stack:
        children = []
        for index, command in enumerate(commands):
            ready = observations.with_name(f"native-claim-ready-{index}")
            process = [*command[:4], __file__, "--race-claim", ready, release_workers, *command[4:]]
            child = stack.enter_context(running(process, env=environment, stdout=subprocess.PIPE,
                                               stderr=subprocess.PIPE, text=True))
            # Both contenders must finish journal inspection before either can write.
            wait_for_claim_boundary(child, ready)
            children.append(child)
        release_workers.touch()
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                exited = [index for index, child in enumerate(children) if child.poll() is not None]
                if len(exited) == 2:
                    raise RuntimeError(f"neither claimant stayed active in the native search: "
                                       f"{[claim_exit(child) for child in children]}")
                if len(exited) == 1 and observations.exists() and observations.read_bytes() == b"search\n":
                    break
                time.sleep(0.01)
            else:
                raise RuntimeError("did not observe one admitted search and one refused claimant")
            loser, = exited
            winner = 1 - loser
            refused = claim_exit(children[loser])
            if (refused["exit"] != 1 or refused.get("status") != "refused"
                    or refused.get("reason") not in {"lock_busy", "release_consumed"}
                    or refused.get("backend_transactions") != 0):
                raise RuntimeError(f"unexpected native claim outcome: {refused}")
            same_root = subprocess.run(commands[winner], env=environment, capture_output=True, text=True, timeout=5)
            concurrent = json.loads(same_root.stdout)
            if same_root.returncode != 1 or concurrent.get("backend_transactions") != 0:
                raise RuntimeError(f"same-root release lock did not exclude a second process: {concurrent}")
            duplicate_reasons = duplicate_checks()
            if children[winner].poll() is not None:
                raise RuntimeError("the admitted release did not stay in flight")
        finally:
            resume_search.touch()
        output, _ = children[winner].communicate(timeout=12)
        if children[winner].returncode != 0:
            raise RuntimeError(f"admitted native release did not finish: {output}")
        return winner, json.loads(output), duplicate_reasons, refused["reason"]


def stage_attempt(command, tx, name, release_id):
    pending = tx.parent / name
    pending.mkdir()
    state = json.loads((tx / "state.json").read_text(encoding="utf-8"))
    write_json(pending / "state.json", {**state, "release_id": release_id})
    (tx.parent.parent / ".release-pending").write_text(f"{pending}\n", encoding="utf-8")
    return pending, [str(pending) if argument == str(tx) else argument for argument in command]


def timeout_check(command, env, tx, observations, resume_search, ledger, retained_attempts):
    before = observations.read_bytes()
    pending, command = stage_attempt(command, tx, "runtime-timeout", TIMEOUT_RELEASE_ID)
    resume_search.unlink()

    first = subprocess.run(command, env=env, capture_output=True, text=True, timeout=14)
    expired = json.loads(first.stdout)
    repeat = subprocess.run(command, env=env, capture_output=True, text=True, timeout=5)
    refused = json.loads(repeat.stdout)
    with sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("SELECT state, ingress_used, finished_mono, evidence_json FROM release_checks WHERE release_id=?",
                         (TIMEOUT_RELEASE_ID,)).fetchone()
        attempts = db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
    if (first.returncode != 1 or expired.get("reason") != "deadline_exceeded" or expired.get("status") != "unknown"
            or expired.get("release_id") != TIMEOUT_RELEASE_ID or expired["backend_transactions"] is not None
            or not 9000 <= expired["elapsed_ms"] <= 11500
            or repeat.returncode != 1 or refused.get("reason") != "release_consumed"
            or refused["backend_transactions"] != 0 or row != ("unknown", 1, None, None) or attempts != retained_attempts
            or observations.read_bytes() != before + b"search\n"
            or (pending / "search-evidence.json").exists()):
        raise RuntimeError(f"native deadline or same-ID refusal disagreed: {expired}, {refused}, {row is not None}")
    return {"status": expired["status"], "reason": expired["reason"], "elapsed_ms": expired["elapsed_ms"],
            "backend_searches": 1, "same_id_repeat_transactions": refused["backend_transactions"]}


def run_with_claim_hook(script, args, make_claim):
    main = runpy.run_path(script)["main"]
    adapter = main.__globals__["adapter"]
    load_package = adapter["load_package"]

    def load_for_fixture(*args, **kwargs):
        loaded = load_package(*args, **kwargs)
        from wag_protection.ledger import Store

        Store.claim_release = make_claim(Store.claim_release, loaded[0].Refusal)
        return loaded

    adapter["load_package"] = load_for_fixture
    sys.argv = [script, *args]
    return main()


def stall_after_claim(script, args):
    def make_claim(claim, refusal):
        def claim_then_wait(self, *args):
            receipt = claim(self, *args)
            if not isinstance(receipt, refusal):
                # Exercise a real, already committed claim before the callback can send.
                time.sleep(12)
            return receipt
        return claim_then_wait

    return run_with_claim_hook(script, args, make_claim)


@contextmanager
def claim_lock_boundary(ledger, ready, start):
    # The pinned store inspects SQLite sidecars before opening the lock. A
    # journal can disappear during that inspection if the other worker has
    # already committed. Synchronize immediately before the real lock open.
    original = ledger._open_lock

    def synchronized_open(path):
        ledger._open_lock = original
        ready.touch()
        deadline = time.monotonic() + 5
        while not start.is_file():
            if time.monotonic() >= deadline:
                raise RuntimeError("native claim barrier timed out")
            time.sleep(0.005)
        return original(path)

    ledger._open_lock = synchronized_open
    try:
        yield
    finally:
        ledger._open_lock = original


def race_claim(ready, start, script, args):
    def make_claim(claim, refusal):
        def wait_then_claim(self, *args):
            from wag_protection import ledger
            with claim_lock_boundary(ledger, ready, start):
                receipt = claim(self, *args)
            # Both processes compete for a fresh ID. Finish arbitration before
            # the winner reacquires the ledger lock in run_release_check.
            refused = start.with_suffix(".refused")
            if isinstance(receipt, refusal):
                refused.touch()
            else:
                while not refused.is_file():
                    time.sleep(0.005)
            return receipt
        return wait_then_claim

    return run_with_claim_hook(script, args, make_claim)


def lock_after_claim(lock, script, args):
    with ExitStack() as stack:
        def make_claim(claim, refusal):
            def claim_then_lock(self, *args):
                receipt = claim(self, *args)
                if not isinstance(receipt, refusal):
                    handle = stack.enter_context(lock.open("rb"))
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return receipt
            return claim_then_lock
        return run_with_claim_hook(script, args, make_claim)


def fail_claim_close(script, args):
    def make_claim(claim, _refusal):
        def claim_with_close_error(self, *args):
            from wag_protection import ledger
            close = ledger._close_lock

            def close_then_fail(fd, pid):
                close(fd, pid)
                raise OSError("synthetic close error after the native commit")

            ledger._close_lock = close_then_fail
            try:
                return claim(self, *args)
            finally:
                ledger._close_lock = close
        return claim_with_close_error
    return run_with_claim_hook(script, args, make_claim)


def interrupted_claim_check(command, env, tx, observations, ledger, retained_attempts, *, close_error=False):
    before = observations.read_bytes()
    if close_error:
        release_id, name, reason = STORAGE_RELEASE_ID, "runtime-storage-claim", "storage_error"
        hook = ["--fail-claim-close"]
    else:
        release_id, name, reason = CONTENDED_RELEASE_ID, "runtime-contended-claim", "lock_busy"
        hook = ["--lock-after-claim", ledger.with_name("lock")]
    pending, command = stage_attempt(command, tx, name, release_id)
    interrupted = [*command[:4], __file__, *hook, *command[4:]]
    first = subprocess.run(interrupted, env=env, capture_output=True, text=True, timeout=5)
    repeat = subprocess.run(command, env=env, capture_output=True, text=True, timeout=5)
    result = claim_summary(first.returncode, first.stdout)
    refused = claim_summary(repeat.returncode, repeat.stdout)
    if (result.get("status") != "unknown" or result.get("reason") != reason
            or result.get("backend_transactions") != 0 or first.returncode != 1
            or refused.get("status") != "refused" or refused.get("reason") != "release_consumed"
            or refused.get("backend_transactions") != 0 or repeat.returncode != 1):
        raise RuntimeError(f"{name} failed: first={result}, repeat={refused}")
    with sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("SELECT state, ingress_used, finished_mono, evidence_json FROM release_checks WHERE release_id=?",
                         (release_id,)).fetchone()
        attempts = db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
    if (json.loads(first.stdout).get("release_id") != release_id
            or row != ("claimed", 0, None, None) or attempts != retained_attempts
            or observations.read_bytes() != before or (pending / "search-evidence.json").exists()):
        raise RuntimeError(f"{name} must preserve the unused claim without a search or retry")
    return {"status": result["status"], "reason": result["reason"], "backend_searches": result["backend_transactions"],
            "repeat_reason": refused["reason"], "same_id_repeat_transactions": refused["backend_transactions"],
            "ledger_state": row[0], "ingress_used": row[1], "retained_ledger_attempts": attempts}


def claim_timeout_check(command, env, tx, observations, ledger, retained_attempts):
    before = observations.read_bytes()
    pending, command = stage_attempt(command, tx, "runtime-claim-timeout", CLAIM_RELEASE_ID)
    slowed = [*command[:4], __file__, "--stall-after-claim", *command[4:]]
    # Exercise authentication while ingress is still available on a committed claim.
    started = time.monotonic()
    with running(slowed, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as first:
        with sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True, timeout=1) as db:
            while db.execute("SELECT state, ingress_used FROM release_checks WHERE release_id=?",
                             (CLAIM_RELEASE_ID,)).fetchone() != ("claimed", 0):
                if first.poll() is not None or time.monotonic() - started > 5:
                    raise RuntimeError("claim not available for authentication check")
                time.sleep(0.02)
        proof = hashlib.sha256("\0".join((CLAIM_RELEASE_ID, env["WAG_PROTECTION_MANIFEST"],
                                         env["WAG_PROTECTION_MANIFEST_SHA256"])).encode()).hexdigest()
        client = HTTPConnection("127.0.0.1", int(env["GATEWAY_PORT"]), timeout=2)
        try:
            client.request("POST", "/mcp", body=json.dumps({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "web_search", "arguments": {"query": QUERY}},
            }), headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                         "X-WAG-Release-Attempt": CLAIM_RELEASE_ID, "X-WAG-Manifest-Proof": proof})
            response = client.getresponse()
            if response.status != 401 or json.load(response) != {"error": "unauthorized"} or first.poll() is not None:
                raise RuntimeError("unauthenticated MCP call did not fail before ingress")
        finally:
            client.close()
        stdout, _ = first.communicate(timeout=max(1, 14 - (time.monotonic() - started)))
    repeat = subprocess.run(command, env=env, capture_output=True, text=True, timeout=5)
    expired, refused = json.loads(stdout), json.loads(repeat.stdout)
    with sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("SELECT state, ingress_used, finished_mono, evidence_json FROM release_checks WHERE release_id=?",
                         (CLAIM_RELEASE_ID,)).fetchone()
        attempts = db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
    if (first.returncode != 1 or expired.get("status") != "unknown" or expired.get("reason") != "deadline_exceeded"
            or expired.get("release_id") != CLAIM_RELEASE_ID or expired["backend_transactions"] != 0
            or not 9000 <= expired["elapsed_ms"] <= 11500
            or repeat.returncode != 1 or refused.get("reason") != "release_consumed"
            or refused["backend_transactions"] != 0 or row != ("claimed", 0, None, None) or attempts != retained_attempts
            or observations.read_bytes() != before or (pending / "search-evidence.json").exists()):
        raise RuntimeError(f"native claim deadline or same-ID refusal disagreed: {expired}, {refused}, {row is not None}")
    return {"unauthenticated_http": response.status, "status": expired["status"], "reason": expired["reason"], "elapsed_ms": expired["elapsed_ms"],
            "backend_searches": expired["backend_transactions"], "same_id_repeat_transactions": refused["backend_transactions"],
            "ledger_state": row[0], "ingress_used": row[1]}


def stall_after_report(script, args):
    main = runpy.run_path(script)["main"]
    write_evidence = main.__globals__["write_evidence"]

    def write_then_wait(*args):
        evidence_digest = write_evidence(*args)
        # The file is durable, but the native callback has yet to publish the result.
        time.sleep(12)
        return evidence_digest

    main.__globals__["write_evidence"] = write_then_wait
    sys.argv = [script, *args]
    return main()


def lock_before_search(lock, script, args):
    main = runpy.run_path(script)["main"]
    search = main.__globals__["one_search"]

    def search_while_locked(*args):
        with lock.open("rb") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return search(*args)

    main.__globals__["one_search"] = search_while_locked
    sys.argv = [script, *args]
    return main()


def preflight_refusal_check(command, env, tx, observations, ledger):
    before = observations.read_bytes()
    pending, command = stage_attempt(command, tx, "runtime-preflight-refusal", PREFLIGHT_RELEASE_ID)
    locked = [*command[:4], __file__, "--lock-before-search", str(ledger.with_name("lock")), *command[4:]]
    first = subprocess.run(locked, env=env, capture_output=True, text=True, timeout=14)
    repeat = subprocess.run(command, env=env, capture_output=True, text=True, timeout=5)
    refused, repeated = json.loads(first.stdout), json.loads(repeat.stdout)
    with sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True) as db:
        claim = db.execute("SELECT state, ingress_used, finished_mono, evidence_json FROM release_checks WHERE release_id=?",
                           (PREFLIGHT_RELEASE_ID,)).fetchone()
    if (first.returncode != 1 or refused.get("status") != "unknown" or refused.get("reason") != "evidence_unknown"
            or refused.get("release_id") != PREFLIGHT_RELEASE_ID or refused.get("backend_transactions") != 0
            or repeat.returncode != 1 or repeated.get("reason") != "release_consumed"
            or repeated.get("backend_transactions") != 0 or claim != ("unknown", 0, None, None)
            or observations.read_bytes() != before or (pending / "search-evidence.json").exists()):
        raise RuntimeError(f"native refusal before search was misreported: {refused}, {repeated}, {claim is not None}")
    return {"status": refused["status"], "backend_searches": refused["backend_transactions"],
            "same_id_repeat_transactions": repeated["backend_transactions"], "ledger_state": claim[0],
            "ingress_used": claim[1]}


def report_timeout_check(command, env, tx, observations, ledger, replay_unavailable):
    before = observations.read_bytes()
    pending, command = stage_attempt(command, tx, "runtime-report-timeout", REPORT_RELEASE_ID)
    slowed = [*command[:4], __file__, "--stall-after-report", *command[4:]]
    first = subprocess.run(slowed, env=env, capture_output=True, text=True, timeout=14)
    repeat = subprocess.run(command, env=env, capture_output=True, text=True, timeout=5)
    expired, refused = json.loads(first.stdout), json.loads(repeat.stdout)
    evidence_file = pending / "search-evidence.json"
    evidence = json.loads(evidence_file.read_bytes())
    with sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("SELECT state, ingress_used, finished_mono, evidence_json FROM release_checks WHERE release_id=?",
                         (REPORT_RELEASE_ID,)).fetchone()
        attempts = db.execute("SELECT engine,outcome,http_attempted FROM attempts ORDER BY engine").fetchall()
    replayed = replay_unavailable(pending)
    if (first.returncode != 1 or expired.get("status") != "unknown" or expired.get("reason") != "deadline_exceeded"
            or expired.get("release_id") != REPORT_RELEASE_ID or expired["backend_transactions"] != 1
            or not 9000 <= expired["elapsed_ms"] <= 11500
            or repeat.returncode != 1 or refused.get("reason") != "release_consumed" or refused["backend_transactions"] != 0
            or row != ("unknown", 1, None, None) or attempts != [("bing", "ok", 1)] * 2 + [("quark", "ok", 1)] * 2
            or evidence["release_id"] != REPORT_RELEASE_ID or len(evidence["payload"]["results"]) != 2
            or observations.read_bytes() != before + b"search\n"):
        raise RuntimeError(f"native report deadline or same-ID refusal disagreed: {expired}, {refused}, {row is not None}")
    return {"status": expired["status"], "reason": expired["reason"], "elapsed_ms": expired["elapsed_ms"],
            "backend_searches": expired["backend_transactions"], "same_id_repeat_transactions": refused["backend_transactions"],
            "ledger_state": row[0], "ingress_used": row[1], "file_sha256": digest(evidence_file),
            "replay_reason": replayed["reason"], "retained_ledger_attempts": len(attempts)}


def body_attempt_timings(rows, observed_mono):
    """Return relative timing in attempt order without exposing absolute clock readings."""
    return [
        (None if reserved is None else round((observed_mono - reserved) * 1000),
         None if reserved is None or finished is None else round((finished - reserved) * 1000))
        for reserved, finished in rows
    ]


def body_timeout_check(command, env, tx, observations, ledger, wire, body, manifest):
    before = observations.read_bytes()
    initial_headers = wire.headers
    with sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True) as db:
        last_attempt = db.execute("SELECT MAX(attempt_id) FROM attempts").fetchone()[0]
    pending, command = stage_attempt(command, tx, "runtime-body-timeout", BODY_RELEASE_ID)
    body.hold.set()
    try:
        first = subprocess.run(command, env=env, capture_output=True, text=True, timeout=14)
        active_repeat = subprocess.run(command, env=env, capture_output=True, text=True, timeout=5)
    finally:
        body.hold.clear()
        body.release.set()
    if not body.returned.wait(3):
        raise RuntimeError("the upstream body fixture did not finish")
    # The wire handler can return before the native worker releases the attempt lock.
    # Observe the lock without making another release request until the worker settles.
    lock_deadline = time.monotonic() + 3
    with ledger.with_name("lock").open("rb") as handle:
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= lock_deadline:
                    raise RuntimeError("the upstream body fixture retained the native lock") from None
                time.sleep(0.01)
    stopped_repeat = subprocess.run(command, env=env, capture_output=True, text=True, timeout=5)
    result = json.loads(first.stdout)
    active, stopped = (json.loads(repeat.stdout) for repeat in (active_repeat, stopped_repeat))
    pending_reasons = {"lock_busy", "unfinished_attempt"}
    with sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True) as db:
        attempts = db.execute("SELECT outcome,connection_attempted,http_attempted,engine FROM attempts WHERE attempt_id>? "
                              "ORDER BY attempt_id", (last_attempt,)).fetchall()
        claim = db.execute("SELECT state,ingress_used,evidence_json FROM release_checks WHERE release_id=?",
                           (BODY_RELEASE_ID,)).fetchone()
        # Sample once before replay assertions. Never poll for settlement or extend the deadline.
        observed_mono = time.monotonic()
        timing_rows = db.execute(
            "SELECT reserved_mono, finished_mono FROM attempts WHERE attempt_id>? ORDER BY attempt_id",
            (last_attempt,),
        ).fetchall()
        retained = db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
    checks = runpy.run_path(str(SOURCE / "scripts/spec103-wheel.py"))
    settled = checks["settles_body_timeout"](manifest)
    active_reasons = {"release_consumed"} if settled else pending_reasons
    stopped_reasons = {"release_consumed"} if settled else {"unfinished_attempt"}
    for repeat, refused, reasons in ((active_repeat, active, active_reasons), (stopped_repeat, stopped, stopped_reasons)):
        if (repeat.returncode != 1 or refused.get("status") != "refused" or refused.get("reason") not in reasons
                or refused["backend_transactions"] != 0):
            print("body deadline reservations (age_ms, duration_ms) in attempt order:",
                  body_attempt_timings(timing_rows, observed_mono), flush=True)
            raise RuntimeError(f"unexpected body deadline replay: {first.returncode}, {result}, {active}, {stopped}, "
                               f"{attempts}, {claim[:2] if claim else None}, {bool(claim and claim[2])}, "
                               f"{retained}, {wire.headers - initial_headers}, {(pending / 'search-evidence.json').exists()}")
    if settled:
        valid = (result.get("status") == "recorded" and result.get("search_status") == "refused"
                 and result.get("egress_status") == "not_checked" and claim and claim[:2] == ("complete", 1)
                 and claim[2] and json.loads(claim[2])["search"]["status"] == "refused"
                 and sorted(attempts) == [("timeout", 1, 1, engine) for engine in ("bing", "quark")])
    else:
        valid = (result.get("status") == "unknown" and result.get("reason") in pending_reasons
                 and [row[:3] for row in attempts] == [(None, 1, 1)] and claim == ("unknown", 1, None))
    if (first.returncode != 1 or not valid
            or result.get("release_id") != BODY_RELEASE_ID or result["backend_transactions"] != 1
            or not 0 < result["elapsed_ms"] <= 10500 or not body.sent.is_set()
            or wire.headers - initial_headers != len(attempts)
            or observations.read_bytes() != before + b"search\n" or (pending / "search-evidence.json").exists()):
        print("body deadline reservations (age_ms, duration_ms) in attempt order:",
              body_attempt_timings(timing_rows, observed_mono), flush=True)
        raise RuntimeError(f"upstream body deadline disagreed: {result}, {attempts}, "
                           f"{claim[:2] if claim else None}, {body.sent.is_set()}, {wire.headers - initial_headers}")
    detail = ({"search_status": result["search_status"], "egress_status": result["egress_status"]}
              if settled else {"reason": result["reason"]})
    return {"status": result["status"], **detail, "elapsed_ms": result["elapsed_ms"],
            "upstream_headers": wire.headers - initial_headers, "charged_attempts": len(attempts),
            "ledger_outcome": attempts[0][0], "ledger_state": claim[0], "ingress_used": claim[1],
            "same_id_refusals": 2, "same_id_repeat_transactions": 0,
            "active_repeat_reason": active["reason"], "stopped_repeat_reason": stopped["reason"],
            "retained_ledger_attempts": retained}


def check_native_readiness(root, env, observations, wire, *, phase="search_only"):
    """Run both staged shell modes after the one-shot search with loopback core peers."""
    proxy_connections = []
    core_requests = []

    class RejectProxy(BaseRequestHandler):
        def handle(self):
            proxy_connections.append(1)

    class CorePeer(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in ("/readyz", "/healthz", "/mcp"):
                self.send_error(404)
                return
            core_requests.append((self.server.server_port, self.path))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok":true,"initialized":true,"lifecycle":"ready"}')

        def log_message(self, *args):
            pass

    (root / "secrets").mkdir(exist_ok=True)
    (root / "secrets/gateway.env").touch()
    systemctl = root / "systemctl"
    systemctl.write_text('#!/bin/sh\ncase "$1" in is-active) exit 0;; show) echo 0;; *) exit 1;; esac\n')
    systemctl.chmod(0o700)
    environment = dict(env, WAG_ROOT=str(root), PATH=f"{root}:{env['PATH']}")
    configs = observations.with_suffix(".config")
    prior_configs = configs.read_text().splitlines() if configs.exists() else []
    calls = observations.with_suffix(".calls")
    prior_calls = calls.read_text().splitlines()
    if "network_helper" not in prior_calls:
        raise RuntimeError("native call observer missed the positive release search")
    passed = phase in ("fresh", "restarted", "second_worker")
    proxy_log = observations.parent.parent / "proxy-accepts.txt"
    initial_accepts = proxy_log.read_bytes() if phase != "search_only" else None
    initial_searches = observations.read_text().splitlines()
    initial_connections = wire.accepts
    initial_headers = wire.headers
    exits = []
    with ExitStack() as stack:
        # The shell probes these fixed ports only in the isolated loopback namespace.
        peers = [(11235, CorePeer)]
        if phase == "search_only":
            peers.append((7895, RejectProxy))
        for port, handler in peers:
            peer = stack.enter_context(HTTPServer(("127.0.0.1", port), handler))
            thread = Thread(target=peer.serve_forever, args=(0.05,), daemon=True)
            thread.start()
            stack.callback(thread.join)
            stack.callback(peer.shutdown)
        for args, expected in ((["--core-only"], 0), ([], 0 if passed else 1)):
            result = subprocess.run(["bash", root / "scripts/healthcheck.sh", *args], env=environment,
                                    timeout=15, capture_output=True, text=True)
            exits.append(result.returncode)
            lines = [json.loads(line) for line in (result.stdout + result.stderr).splitlines()]
            ready, = [line for line in lines if line["layer"] == "gateway-ready"]
            if (result.returncode != expected or ready["http_status"] != (200 if passed else 503)
                    or ready.get("core_ok") is not True or ready.get("public_connectivity_ok") is not passed
                    or (expected and ready.get("error", {}).get("kind") != "public_connectivity")
                    or any(not line["ok"] for line in lines if line["layer"] != "gateway-ready")):
                raise RuntimeError(f"unexpected installed readiness classification: {ready}")
            deps = {item["name"]: item for item in ready["dependencies"]}
            search, egress = deps["searxng_search"], deps["egress_proxy"]
            if phase == "expired":
                # Native A withholds the record entirely after 60 seconds.
                if (any(item.get("public_unknown") is not True or item.get("lookup_reason") != "evidence_unknown"
                        for item in (search, egress))
                        or "result_count" in search or "responsive_engine_count" in search):
                    raise RuntimeError("expired release did not report missing evidence without public results")
            elif (search["status"] != "passed" or search["result_count"] != 2 or search["responsive_engine_count"] != 2
                  or egress["status"] != ("passed" if passed else "not_checked")
                  or egress.get("public_unknown", False) is not (not passed)):
                raise RuntimeError(f"unexpected installed search or egress evidence: {search}, {egress}")
    reads = configs.read_text().splitlines()
    if reads != prior_configs + ["config"]:
        raise RuntimeError("cold and cached readiness must share a single native config lookup")
    observed = calls.read_text().splitlines()
    if observed != prior_calls + ["config"]:
        raise RuntimeError("expected only the native config handler during readiness")
    polled = observed[len(prior_calls):]
    # Two shell invocations also contact /healthz and /mcp directly. Only the
    crawler_reads = core_requests.count((11235, "/readyz"))
    if (crawler_reads, core_requests.count((11235, "/healthz"))) != (1, 2):
        raise RuntimeError(f"unexpected cold and cached core traffic: {core_requests}")
    searches = len(observations.read_text().splitlines()) - len(initial_searches)
    connections = wire.accepts - initial_connections
    headers = wire.headers - initial_headers
    if (searches or connections or headers or proxy_connections or (root / "public-lookup").exists()
            or (initial_accepts is not None and proxy_log.read_bytes() != initial_accepts)):
        raise RuntimeError("health polling attempted a search, upstream request, or public probe")
    return {"core_only_exit": exits[0], "full_exit": exits[1], "http_status": ready["http_status"],
            "crawler_ready_reads": crawler_reads,
            "config_handlers": polled.count("config"), "engine_initializations": polled.count("engine_init"),
            "network_helpers": polled.count("network_helper"),
            "config_reads": len(reads) - len(prior_configs), "backend_searches": searches, "upstream_headers": headers,
            "upstream_connections": connections, "proxy_connections": len(proxy_connections),
            "search_status": search["status"], "result_count": search.get("result_count"),
            "responsive_engine_count": search.get("responsive_engine_count"), "egress_status": egress["status"]}


@contextmanager
def rollback_pair(manifest):
    """Use the temporary deployment roots and service stubs, with the installed backend on loopback."""
    require_loopback()
    case = runpy.run_path(str(SOURCE / "scripts/deploy.test.py"))["ReleaseTests"]()
    try:
        case.setUp()
        fingerprints = {key: manifest[key] for key in ("artifact_digest", "config_digest", "registry_digest")}
        pin = case.protected_overlay_fixture(native_fingerprints=fingerprints)
        # The deployment fixture uses production-format locations in its overlay only.
        # The backend always uses its original, independently validated synthetic store.
        case.stub("ss", 'exec /usr/bin/ss "$@"')
        case.stub("curl", '''[[ " $* " == *" http://yosef-server:8801/config "* ]] || exit 19
exec /usr/bin/curl --disable --resolve yosef-server:8801:127.0.0.1 "$@"''')
        case.env["PRIOR_ACTIVE_UNIT"] = "web-access-gateway.service"
        previous = case.activate_protected(pin)
        # Distinguish both rollback snapshots without changing the engine configuration.
        check = Path("scripts/healthcheck.sh")
        previous_check = (case.root / check).read_bytes()
        with (case.source / check).open("a") as source:
            source.write("# second deployment\n")
        subprocess.run(["git", "-C", case.source, "-c", "user.name=Fixture", "-c",
                        "user.email=fixture@example.invalid", "commit", "-qm", "Second offline runtime", "--", check],
                       check=True, timeout=10)
        with case.settings.open("a") as settings_file:
            settings_file.write("\n# original operator formatting\n")
        settings = case.settings.read_bytes()
        gateway = case.root / "secrets/gateway.env"
        pins = gateway.read_bytes()
        current = case.activate_protected(pin)
        state = json.loads((current / "state.json").read_bytes())
        if (case.settings.read_bytes() == settings or (case.root / check).read_bytes() == previous_check
                or state["rollback_target"]["transaction"] != str(previous)
                or not all(state["protection"][k] == v for k, v in fingerprints.items())):
            raise RuntimeError("rollback target differs from the installed backend")
        yield SimpleNamespace(case=case, pin=pin, previous=previous, current=current, settings=settings,
                              check=case.root / check, previous_check=previous_check,
                              pins=pins, gateway=gateway, release_id=state["release_id"])
    finally:
        case.doCleanups()


def restore_installed(pair, observations, store, evidence):
    """Prove admission twice on a compatible restore, then no reads or side effects on replay."""
    case = pair.case
    files = [store / "ledger.sqlite", store / "identity", Path(str(store) + ".identity"), evidence]

    def protected_bytes():
        return [(file.stat().st_ino, digest(file)) for file in files]

    def counters():
        return [observations.with_suffix(suffix).read_bytes() for suffix in (".config", ".calls")]

    before = protected_bytes()
    observed = counters()
    # A syntactically valid but unrelated pin must fail against this very same listener.
    wrong = json.loads(pair.pin.read_bytes())
    wrong["config_digest"] = hashlib.sha256(wrong["config_digest"].encode()).hexdigest()
    drift = case.base / "other-config.json"
    write_json(drift, wrong)
    refused = subprocess.run(["python3", SOURCE / "scripts/searxng-overlay.py", "prove-protection",
                              "--manifest", drift, "--manifest-digest", digest(drift)],
                             env=case.env, capture_output=True, timeout=15)
    if (refused.returncode != 1 or json.loads(refused.stderr)["error"] != "overlay readiness failed"
            or counters() != [data + b"config\n" for data in observed] or protected_bytes() != before):
        raise RuntimeError("installed rollback did not reject configuration drift read-only")
    observed = counters()
    case.effects.write_text("")
    result = case.command("restore", pair.current)
    if result.returncode:
        raise RuntimeError(f"installed rollback failed: {result.stderr}")
    outcome = json.loads(result.stdout)
    current = case.root / ".release-current"
    pending = case.root / ".release-pending"
    effects = case.effects.read_text().splitlines()
    starts = [line for line in effects if line in ("service start searxng.service",
              "service start web-access-gateway.service", "rollback core --core-only")]
    if (outcome["status"] != "restored" or outcome["release_id"] != pair.release_id
            or outcome["rollback_readiness"] != "compatible" or outcome["public_readiness"] != "degraded"
            or current.read_text().strip() != str(pair.previous) or pending.exists()
            or starts != ["service start searxng.service", "service start web-access-gateway.service",
                          "rollback core --core-only"]
            or case.settings.read_bytes() != pair.settings or pair.gateway.read_bytes() != pair.pins
            or pair.check.read_bytes() != pair.previous_check
            or list(case.units.rglob("90-wag-protection-rollback.conf"))
            or counters() != [data + b"config\n" * 2 for data in observed] or protected_bytes() != before):
        raise RuntimeError(f"installed compatible restore evidence disagreed: {outcome}")
    observed = counters()
    files.extend([case.effects, case.settings, pair.check, pair.gateway, current, pair.current / "state.json",
                  pair.current / "searxng/state.json", pair.previous / "state.json"])
    restored = protected_bytes()
    again = case.command("restore", pair.current)
    if (again.returncode or json.loads(again.stdout) != outcome or counters() != observed
            or restored != protected_bytes() or pending.exists() or list(case.units.rglob("90-wag-protection-rollback.conf"))):
        raise RuntimeError("repeat restore changed deployment, ledger, evidence or native traffic")
    return {"rollback_readiness": outcome["rollback_readiness"], "public_readiness": outcome["public_readiness"],
            "drift_refused": True, "config_reads": 2, "repeat_config_reads": 0, "protected_files_unchanged": True,
            "prior_runtime_restored": True, "service_manager": "fixture"}


def release_lifecycle(start_gateway, command, tx, env, observations, wire, manifest_path, pair):
    """One release, overlapping gateway workers and natural expiry on the installed ledger."""
    scratch = observations.parent
    events = scratch.parent / "events.txt"
    accepts = scratch.parent / "proxy-accepts.txt"
    before = events.read_text().splitlines()
    connections = accepts.read_text().splitlines()
    root = tx.parents[1]
    store = env["SEARXNG_PROTECTION_STORE"]
    node = root / "runtime/node/bin/node"
    check = [*command, "--check-egress", "--fixture-egress-ca", scratch.parent / "cert.pem"]

    def require_consumed():
        repeat = subprocess.run(check, env=env, capture_output=True, text=True, timeout=8)
        refused = json.loads(repeat.stdout)
        if (repeat.returncode != 1 or refused.get("reason") != "release_consumed"
                or refused.get("backend_transactions") != 0
                or json.loads((tx / "state.json").read_bytes())["release_id"] != pair.release_id):
            raise RuntimeError("expiry or rollback reopened the release")
        return refused["reason"]

    with start_gateway():
        result = subprocess.run(check, env=env, capture_output=True, text=True, timeout=13, check=True)
        finished = time.monotonic()
        first = json.loads(result.stdout)
        if (first["status"] != "recorded" or first["backend_transactions"] != 1 or first["release_id"] != pair.release_id
                or first["search_status"] != "passed" or first["egress_status"] != "passed"):
            raise RuntimeError("the combined release did not record both checks")
        fresh = check_native_readiness(root, env, observations, wire, phase="fresh")
    with start_gateway() as primary:
        # Both workers share the installed manifest and ledger but have separate
        # caches. Sequence the polls so the nonblocking ledger reads do not race.
        peer_env = peer_environment(env)
        with start_gateway(peer_env) as peer:
            restarted = check_native_readiness(root, env, observations, wire, phase="restarted")
            second = check_native_readiness(root, peer_env, observations, wire, phase="second_worker")
            if primary.poll() is not None or peer.poll() is not None or primary.pid == peer.pid:
                raise RuntimeError("both gateway workers must stay alive throughout readiness checks")
        reused = replay(node, root, tx, store, manifest_path, env, release_id=pair.release_id)
        # Exercise the actual lifetime without changing either the clock or the database.
        time.sleep(max(0, finished + 61 - time.monotonic()))
        elapsed_ms = int((time.monotonic() - finished) * 1000)
        expired = check_native_readiness(root, env, observations, wire, phase="expired")
        stale = replay(node, root, tx, store, manifest_path, env, release_id=pair.release_id, unavailable=True)
        repeat_reason = require_consumed()
    rollback = restore_installed(pair, observations, Path(store), tx / "search-evidence.json")
    with start_gateway():
        after_restore = check_native_readiness(root, env, observations, wire, phase="expired")
        rollback["repeat_reason"] = require_consumed()
    with sqlite3.connect((Path(store) / "ledger.sqlite").as_uri() + "?mode=ro", uri=True) as db:
        claims = db.execute("SELECT release_id,state,ingress_used FROM release_checks").fetchall()
        rows = db.execute("SELECT engine,outcome,connection_attempted,http_attempted FROM attempts ORDER BY engine").fetchall()
    searches = observations.read_text().splitlines()
    if (claims != [(pair.release_id, "complete", 1)] or rows != [("bing", "ok", 1, 1), ("quark", "ok", 1, 1)]
            or searches != ["search"] or wire.accepts != sum(row[2] for row in rows)
            or wire.headers != sum(row[3] for row in rows)
            or events.read_text().splitlines() != before + ["CONNECT", "HEAD"]
            or accepts.read_text().splitlines() != connections + ["accept"]):
        raise RuntimeError("release lifecycle ledger or wire accounting disagreed")
    return {"fresh": fresh, "restarted": restarted, "expired": expired, "expiry_elapsed_ms": elapsed_ms,
            "second_worker": second, "overlapping_workers": 2, "rollback": rollback, "after_restore": after_restore,
            "expired_replay": stale["reason"], "repeat_reason": repeat_reason,
            "backend_searches": len(searches), "upstream_headers": wire.headers, "ledger_rows": len(rows),
            "connection_attempts": sum(row[2] for row in rows), "upstream_connections": wire.accepts,
            "quality_checks": reused["quality_checks"],
            "egress_connects": 1, "egress_heads": 1, "replay_transactions": reused["backend_transactions"]}


def exercise(fixture, scratch, settings_file, manifest_path, manifest, body, lifecycle):
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("the installed native gate requires Node")
    node_version = subprocess.check_output([node, "--version"], text=True, timeout=3).strip()
    root = scratch / "mcp-release"
    roots = [root] if lifecycle else [root, scratch / "competing-mcp-release"]
    interpreter = scratch / "synthetic-python"
    interpreter.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@" --synthetic\n', encoding="utf-8")
    interpreter.chmod(0o700)
    server_log, gateway_log = scratch / "native-backend.log", scratch / "native-gateway.log"
    observations = scratch / "native-backend-events.txt"
    resume_search = scratch / "resume-native-search"
    worker = [sys.executable, "-I", "-B", __file__, "--serve-backend", settings_file,
              fixture.tls_server.server_port, observations, resume_search, 8801 if lifecycle else 0]
    with ExitStack() as stack, server_log.open("w", encoding="utf-8") as backend_output, running(
        worker, stdout=subprocess.PIPE, stderr=backend_output, text=True,
    ) as backend:
        with selectors.DefaultSelector() as selector:
            selector.register(backend.stdout, selectors.EVENT_READ)
            if not selector.select(timeout=12):
                raise RuntimeError("native MCP backend did not listen")
        announced_port = backend.stdout.readline().strip()
        if not announced_port.isdecimal():
            raise RuntimeError(f"native MCP backend stopped before listening: {server_log.read_text(encoding='utf-8')[-2000:]}")
        backend_port = int(announced_port)
        pair = stack.enter_context(rollback_pair(manifest)) if lifecycle else None
        release_id = pair.release_id if pair else RELEASE_ID
        transactions = [stage_release(directory, manifest_path, manifest, node, release_id) for directory in roots]
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        store = manifest["root"]
        env = {key: os.environ[key] for key in ("PATH", "LD_LIBRARY_PATH", "HOME") if key in os.environ}
        env.update(GATEWAY_HOST="127.0.0.1", GATEWAY_BIND_HOST="127.0.0.1", GATEWAY_ALLOWED_HOSTS="127.0.0.1",
                   GATEWAY_PORT=str(port), GATEWAY_TOKEN="synthetic-native-mcp-acceptance-token",
                   CRAWL4AI_TOKEN="synthetic-crawler",
                   EGRESS_PROXY="http://127.0.0.1:7895",
                   GATEWAY_EVAL_URL=f"http://127.0.0.1:{port}/mcp", ARTIFACT_DIR=str(root / "artifacts"),
                   WAG_PROTECTION_MANIFEST=str(manifest_path), WAG_PROTECTION_MANIFEST_SHA256=digest(manifest_path),
                   SEARXNG_PYTHON=str(interpreter),
                   SEARXNG_PROTECTION_STORE=store, SEARXNG_URL=f"http://127.0.0.1:{backend_port}")
        commands = [[sys.executable, "-I", "-S", "-B", str(tx.parents[1] / "scripts/searxng-release-check.py"),
                     str(tx), "--store", store, "--synthetic"] for tx in transactions]
        # Observe the legacy public readiness target even if DNS would fail before CONNECT.
        preload = root / "observe-dns.mjs"
        preload.write_text("""import dns from 'node:dns/promises';
import { writeFileSync } from 'node:fs';
const lookup = dns.lookup;
dns.lookup = (host, options) => {
  if (host !== 'example.com') return lookup(host, options);
  writeFileSync(new URL('./public-lookup', import.meta.url), 'attempt');
  return Promise.resolve([{ address: '93.184.216.34', family: 4 }]);
};
""", encoding="utf-8")
        @contextmanager
        def start_gateway(worker_env=env):
            log = gateway_log if worker_env is env else scratch / "native-gateway-peer.log"
            with log.open("w", encoding="utf-8") as gateway_output, running(
                [node, "--import", preload.as_uri(), root / "runtime/gateway/server.mjs"],
                env=worker_env, stdout=gateway_output, stderr=gateway_output,
            ) as gateway:
                wait_for_gateway(gateway, log)
                yield gateway

        if lifecycle:
            resume_search.touch()
            return release_lifecycle(start_gateway, commands[0], transactions[0], env, observations,
                                     fixture.tls_server, manifest_path, pair)
        with start_gateway() as gateway:
            peer_env = peer_environment(env)
            with start_gateway(peer_env) as peer:
                winner, first, duplicates, claim_refusal = simultaneous_check(
                    commands, env, observations, resume_search,
                    lambda: refused_mcp_calls(node, root, env, RELEASE_ID, peer_env))
                if peer.poll() is not None or gateway.poll() is not None or peer.pid == gateway.pid:
                    raise RuntimeError("duplicate ingress checks require two live gateway workers")
            tx, command = transactions[winner], commands[winner]
            readiness = check_native_readiness(root, env, observations, fixture.tls_server)
            reused = replay(node, tx.parents[1], tx, store, manifest_path, env)
            for worker_command in commands:
                repeat = subprocess.run(worker_command, env=env, capture_output=True, text=True, timeout=8)
                repeated = json.loads(repeat.stdout)
                if (repeat.returncode != 1 or repeated.get("reason") != "release_consumed"
                        or repeated.get("backend_transactions") != 0):
                    raise RuntimeError(f"same-ID restart was not refused: {repeated}")
            with sqlite3.connect((Path(store) / "ledger.sqlite").as_uri() + "?mode=ro", uri=True) as db:
                rows = db.execute("SELECT engine,outcome,http_attempted FROM attempts ORDER BY engine").fetchall()
                claims = db.execute("SELECT state,ingress_used FROM release_checks WHERE release_id=?",
                                    (RELEASE_ID,)).fetchall()
            if (first["status"] != "recorded" or first["search_status"] != "passed"
                    or first["backend_transactions"] != 1 or first["egress_status"] != "not_checked"
                    or claims != [("complete", 1)] or (transactions[1 - winner] / "search-evidence.json").exists()
                    or backend.poll() is not None or gateway.poll() is not None
                    or observations.read_text(encoding="utf-8").splitlines() != ["search"]
                    or fixture.tls_server.headers != 2 or rows != [("bing", "ok", 1), ("quark", "ok", 1)]):
                raise RuntimeError("native MCP release search, wire, ledger, or reentry disagreed")
            ledger = Path(store) / "ledger.sqlite"
            unused = unused_ingress_checks(node, root, env, manifest, ledger, observations, fixture.tls_server)
            report_expired = report_timeout_check(
                command, env, tx, observations, ledger,
                lambda pending: replay(node, tx.parents[1], pending, store, manifest_path, env,
                                       release_id=REPORT_RELEASE_ID, unavailable=True))
            if fixture.tls_server.headers != 4:
                raise RuntimeError("the report timeout must preserve the native upstream charge")
            retained = report_expired["retained_ledger_attempts"]
            contended = interrupted_claim_check(command, env, tx, observations, ledger, retained)
            storage = interrupted_claim_check(command, env, tx, observations, ledger, retained, close_error=True)
            expired = timeout_check(command, env, tx, observations, resume_search, ledger, retained)
            claim_expired = claim_timeout_check(command, env, tx, observations, ledger, retained)
            preflight_refused = preflight_refusal_check(command, env, tx, observations, ledger)
            if fixture.tls_server.headers != 4:
                raise RuntimeError("a timeout before engine dispatch must not reach an upstream engine")
            parked_expired = resume_search.with_name("parked-search-expired")
            deadline = time.monotonic() + 6
            while not parked_expired.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            if not parked_expired.exists():
                raise RuntimeError("the preceding parked search did not expire")
            resume_search.touch()
            body_expired = body_timeout_check(command, env, tx, observations, ledger, fixture.tls_server, body, manifest)
    return {"status": "passed", "backend_searches": 1, "upstream_headers": 2, "ledger_rows": len(rows),
            "same_id_repeat_transactions": 0, "concurrent_transactions": 0, "replay_transactions": 0,
            "fresh_claim_fixture": {"processes": len(commands), "completed_claims": len(claims),
                                    "winner_transactions": first["backend_transactions"], "loser_transactions": 0,
                                    "loser_reason": claim_refusal, "same_id_refusals": len(commands)},
            "duplicate_mcp_refusals": duplicates, "duplicate_mcp_transactions": 0,
            "duplicate_mcp_workers": 2,
            "unused_ingress_fixture": unused,
            "readiness": readiness,
            "deadline_fixture": expired,
            "claim_deadline_fixture": claim_expired,
            "contended_claim_fixture": contended,
            "storage_claim_fixture": storage,
            "report_deadline_fixture": report_expired,
            "body_deadline_fixture": body_expired,
            "preflight_refusal_fixture": preflight_refused,
            "sealed_results": reused["results"], "search_elapsed_ms": first["elapsed_ms"],
            "evidence_sha256": digest(tx / "search-evidence.json"), "node": node_version,
            "node_sha256": digest(Path(node).resolve())}


def run(fork, template_path, scratch, *, lifecycle=False, proxy_observer=False):
    import yaml
    from wag_protection import contract

    fixture_support = scratch / "fork-test-support"
    shutil.copytree(fork / "tests", fixture_support / "tests", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    sys.path.insert(0, str(fixture_support))
    os.environ["TMPDIR"] = str(scratch)
    from tests.unit import test_wag_protection as support
    from tests.unit.network import test_protected as native

    body = SimpleNamespace(hold=Event(), sent=Event(), release=Event(), returned=Event())

    class PartialBodyHandler(native.FixtureHandler):
        def do_GET(self):
            if not body.hold.is_set():
                return super().do_GET()
            self.server.headers += 1
            self.send_response_only(200)
            self.send_header("Content-Length", "64")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"<")
            self.wfile.flush()
            body.sent.set()
            body.release.wait(14)
            body.returned.set()

    template = json.loads(template_path.read_text(encoding="utf-8"))
    support.WORKSPACE = Path(template["module_root"])
    native.WORKSPACE = fixture_support

    def installed_manifest(root, registry):
        manifest = {**template, "root": str(root), "registry": registry, "registry_digest": contract.json_digest(registry)}
        manifest["artifact_digest"] = contract.json_digest({key: manifest[key] for key in contract.ARTIFACT_FIELDS})
        return manifest

    native.fixture_manifest = installed_manifest
    if proxy_observer:
        import unittest

        suite = unittest.TestSuite(native.ProtectedTransportTest(name) for name in (
            "test_native_proxy_reservations_with_dispatch_observer",
            "test_reservation_notification_rejects_child_task_and_foreign_thread",
        ))
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        if not result.wasSuccessful() or result.skipped or result.testsRun != 2:
            raise RuntimeError("installed proxy dispatch checks incomplete")
        return {"tests": result.testsRun, "skips": len(result.skipped)}
    fixture = native.ProtectedTransportTest()
    try:
        fixture.setUp()
        _, _, manifest = fixture.native_search_fixture()
        fixture.tls_server.RequestHandlerClass = PartialBodyHandler
        from searx import settings

        config = yaml.safe_load((fixture_support / "tests/unit/settings/test_settings.yml").read_text(encoding="utf-8"))
        config["engines"] = deepcopy(settings["engines"])
        config["outgoing"] = {name: deepcopy(settings["outgoing"][name]) for name in (
            "verify", "proxies", "source_ips", "using_tor_proxy", "request_timeout", "max_request_timeout", "wag_protection",
        )}
        config["server"]["limiter"] = False
        config["general"] = {"enable_metrics": False}
        settings_file = scratch / "native-mcp-settings.yml"
        settings_file.write_text(yaml.safe_dump(config), encoding="utf-8")
        manifest_path = Path(settings["outgoing"]["wag_protection"]["artifact_manifest"])
        return exercise(fixture, scratch, settings_file, manifest_path, manifest, body, lifecycle)
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    require_loopback()
    if sys.argv[1] == "--proxy-observer":
        print(json.dumps(run(*(Path(argument) for argument in sys.argv[2:]), proxy_observer=True)))
    elif sys.argv[1] == "--lifecycle":
        print(json.dumps(run(*(Path(argument) for argument in sys.argv[2:]), lifecycle=True)))
    elif sys.argv[1] == "--serve-backend":
        serve_backend(Path(sys.argv[2]), int(sys.argv[3]), Path(sys.argv[4]), Path(sys.argv[5]), int(sys.argv[6]))
    elif sys.argv[1] == "--stall-after-claim":
        sys.exit(stall_after_claim(sys.argv[2], sys.argv[3:]))
    elif sys.argv[1] == "--race-claim":
        sys.exit(race_claim(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], sys.argv[5:]))
    elif sys.argv[1] == "--lock-after-claim":
        sys.exit(lock_after_claim(Path(sys.argv[2]), sys.argv[3], sys.argv[4:]))
    elif sys.argv[1] == "--fail-claim-close":
        sys.exit(fail_claim_close(sys.argv[2], sys.argv[3:]))
    elif sys.argv[1] == "--stall-after-report":
        sys.exit(stall_after_report(sys.argv[2], sys.argv[3:]))
    elif sys.argv[1] == "--lock-before-search":
        sys.exit(lock_before_search(Path(sys.argv[2]), sys.argv[3], sys.argv[4:]))
    else:
        print(json.dumps(run(*(Path(argument) for argument in sys.argv[1:]))))
