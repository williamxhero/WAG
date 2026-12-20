"""Exercise one authenticated release with the installed fork in a loopback namespace."""

from contextlib import contextmanager
from copy import deepcopy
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
import sqlite3
import subprocess
import sys
import time


SOURCE = Path(__file__).resolve().parent.parent
RELEASE_ID = "d" * 32
TIMEOUT_RELEASE_ID = "e" * 32
CLAIM_RELEASE_ID = "f" * 32
QUERY = "offline synthetic query"
DOMAIN = "fixture.invalid"


def require_loopback():
    if not sys.flags.isolated or {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("native MCP acceptance requires isolated Python and loopback-only networking")


def serve_backend(settings_file, upstream_port, observations, resume_search):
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

    def observe(environ, start_response):
        if environ["PATH_INFO"] == "/search":
            with observations.open("a", encoding="utf-8") as file:
                file.write("search\n")
            # The fixture can park a search beyond the coordinator's ten-second deadline.
            deadline = time.monotonic() + 15
            while not resume_search.exists():
                if time.monotonic() >= deadline:
                    raise RuntimeError("overlapping MCP calls did not finish before the fixture deadline")
                time.sleep(0.01)
        return webapp.app(environ, start_response)

    with make_server("127.0.0.1", 0, observe) as server:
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


def stage_release(root, manifest_path, manifest, node):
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
    for name in ("searxng-release-check.py", "searxng-protection-state.py", "release.py"):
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
    write_json(tx / "state.json", {"schema": 1, "status": "activated", "root": str(root), "release_id": RELEASE_ID,
              "unit_dir": str(units), "inventory": {name: {"sha256": digest(root / name)} for name in paths},
              "protection": binding})
    (root / ".release-pending").write_text(f"{tx}\n", encoding="utf-8")
    return tx


def replay(node, root, tx, store, manifest_path, environment):
    code = """
import { readFileSync } from 'node:fs';
import { createOutboundProtectionState } from './outbound-protection.mjs';
import { replayReleaseSearch } from './release-search-evidence.mjs';
const { store, manifestPath, pythonPath, ...request } = JSON.parse(readFileSync(0, 'utf8'));
const protectionState = createOutboundProtectionState({ root: store, manifestPath, pythonPath, synthetic: true });
const answer = await replayReleaseSearch({ ...request, protectionState });
if (!answer.evidence_reused || answer.release_search_status !== 'passed') throw new Error('invalid replay');
process.stdout.write(JSON.stringify({ backend_transactions: answer.backend_transactions, results: answer.payload.results.length }));
"""
    result = subprocess.run([node, "--input-type=module", "--eval", code], cwd=root / "runtime/gateway",
                            input=json.dumps({"store": str(store), "manifestPath": str(manifest_path),
                                              "pythonPath": sys.executable, "root": str(root), "transaction": str(tx),
                                              "releaseId": RELEASE_ID, "query": QUERY, "expectedDomain": DOMAIN}),
                            env=environment, capture_output=True, text=True, check=True, timeout=8)
    return json.loads(result.stdout)


def duplicate_mcp_checks(node, root, environment):
    code = """
import { readFileSync } from 'node:fs';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';
const { releaseId, query } = JSON.parse(readFileSync(0, 'utf8'));
const endpoint = new URL(process.env.GATEWAY_EVAL_URL);
const clients = Array.from({ length: 2 }, (_, index) =>
  new Client({ name: `native-duplicate-${index}`, version: '1.0.0' }));
const signal = AbortSignal.timeout(4000);
try {
  await Promise.all(clients.map(client => client.connect(new StreamableHTTPClientTransport(endpoint, {
    requestInit: { headers: { authorization: `Bearer ${process.env.GATEWAY_TOKEN}`, 'X-WAG-Release-Attempt': releaseId } }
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
  if (!reasons.includes('release_consumed')) throw new Error('duplicate ingress was not observed');
  process.stdout.write(JSON.stringify(reasons.sort()));
} finally {
  await Promise.allSettled(clients.map(client => client.close()));
}
"""
    result = subprocess.run([node, "--input-type=module", "--eval", code], cwd=root / "runtime/gateway",
                            input=json.dumps({"releaseId": RELEASE_ID, "query": QUERY}), env=environment,
                            stdout=subprocess.PIPE, text=True, check=True, timeout=5)
    return json.loads(result.stdout)


def simultaneous_check(command, environment, lock, observations, resume_search, duplicate_checks):
    with running(command, env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as first:
        deadline = time.monotonic() + 5
        while first.poll() is None and time.monotonic() < deadline:
            if lock.exists():
                with lock.open("rb") as handle:
                    try:
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        break
            time.sleep(0.01)
        else:
            raise RuntimeError("did not observe the first native release acquiring its lock")
        second = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=8)
        try:
            while first.poll() is None and time.monotonic() < deadline:
                if observations.exists() and observations.read_text(encoding="utf-8") == "search\n":
                    break
                time.sleep(0.01)
            else:
                raise RuntimeError("did not observe the admitted native search")
            duplicate_reasons = duplicate_checks()
            if first.poll() is not None:
                raise RuntimeError("the admitted release did not stay in flight")
        finally:
            resume_search.touch()
        output, _ = first.communicate(timeout=12)
        if first.returncode != 0 or second.returncode != 1:
            raise RuntimeError(f"native release concurrency check failed: {output} {second.stdout}")
        return json.loads(output), json.loads(second.stdout), duplicate_reasons


def stage_attempt(command, tx, name, release_id):
    pending = tx.parent / name
    pending.mkdir()
    state = json.loads((tx / "state.json").read_text(encoding="utf-8"))
    write_json(pending / "state.json", {**state, "release_id": release_id})
    (tx.parent.parent / ".release-pending").write_text(f"{pending}\n", encoding="utf-8")
    return pending, [str(pending) if argument == str(tx) else argument for argument in command]


def timeout_check(command, env, tx, observations, resume_search, ledger):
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
            or refused["backend_transactions"] != 0 or row != ("unknown", 1, None, None) or attempts != 2
            or observations.read_text(encoding="utf-8").splitlines() != ["search", "search"]
            or (pending / "search-evidence.json").exists()):
        raise RuntimeError(f"native deadline or same-ID refusal disagreed: {expired}, {refused}, {row is not None}")
    return {"status": expired["status"], "reason": expired["reason"], "elapsed_ms": expired["elapsed_ms"],
            "backend_searches": 1, "same_id_repeat_transactions": refused["backend_transactions"]}


def stall_after_claim(script, args):
    main = runpy.run_path(script)["main"]
    adapter = main.__globals__["adapter"]
    load_package = adapter["load_package"]

    def load_for_fixture(*args, **kwargs):
        loaded = load_package(*args, **kwargs)
        from wag_protection.ledger import Store

        claim = Store.claim_release

        def claim_then_wait(self, *args):
            receipt = claim(self, *args)
            if not isinstance(receipt, loaded[0].Refusal):
                # Exercise a real, already committed claim before the callback can send.
                time.sleep(12)
            return receipt

        Store.claim_release = claim_then_wait
        return loaded

    adapter["load_package"] = load_for_fixture
    sys.argv = [script, *args]
    return main()


def claim_timeout_check(command, env, tx, observations, ledger):
    before = observations.read_bytes()
    pending, command = stage_attempt(command, tx, "runtime-claim-timeout", CLAIM_RELEASE_ID)
    slowed = [*command[:4], __file__, "--stall-after-claim", *command[4:]]
    first = subprocess.run(slowed, env=env, capture_output=True, text=True, timeout=14)
    repeat = subprocess.run(command, env=env, capture_output=True, text=True, timeout=5)
    expired, refused = json.loads(first.stdout), json.loads(repeat.stdout)
    with sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("SELECT state, ingress_used, finished_mono, evidence_json FROM release_checks WHERE release_id=?",
                         (CLAIM_RELEASE_ID,)).fetchone()
        attempts = db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
    if (first.returncode != 1 or expired.get("status") != "unknown" or expired.get("reason") != "deadline_exceeded"
            or expired.get("release_id") != CLAIM_RELEASE_ID or expired["backend_transactions"] != 0
            or not 9000 <= expired["elapsed_ms"] <= 11500
            or repeat.returncode != 1 or refused.get("reason") != "release_consumed"
            or refused["backend_transactions"] != 0 or row != ("claimed", 0, None, None) or attempts != 2
            or observations.read_bytes() != before or (pending / "search-evidence.json").exists()):
        raise RuntimeError(f"native claim deadline or same-ID refusal disagreed: {expired}, {refused}, {row is not None}")
    return {"status": expired["status"], "reason": expired["reason"], "elapsed_ms": expired["elapsed_ms"],
            "backend_searches": expired["backend_transactions"], "same_id_repeat_transactions": refused["backend_transactions"],
            "ledger_state": row[0], "ingress_used": row[1]}


def exercise(fixture, scratch, settings_file, manifest_path, manifest):
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("the installed native gate requires Node")
    node_version = subprocess.check_output([node, "--version"], text=True, timeout=3).strip()
    root = scratch / "mcp-release"
    tx = stage_release(root, manifest_path, manifest, node)
    interpreter = scratch / "synthetic-python"
    interpreter.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@" --synthetic\n', encoding="utf-8")
    interpreter.chmod(0o700)
    server_log, gateway_log = scratch / "native-backend.log", scratch / "native-gateway.log"
    observations = scratch / "native-backend-events.txt"
    resume_search = scratch / "resume-native-search"
    worker = [sys.executable, "-I", "-B", __file__, "--serve-backend", settings_file,
              fixture.tls_server.server_port, observations, resume_search]
    with server_log.open("w", encoding="utf-8") as backend_output, running(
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
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        store = manifest["root"]
        env = {key: os.environ[key] for key in ("PATH", "LD_LIBRARY_PATH", "HOME") if key in os.environ}
        env.update(GATEWAY_HOST="127.0.0.1", GATEWAY_BIND_HOST="127.0.0.1", GATEWAY_ALLOWED_HOSTS="127.0.0.1",
                   GATEWAY_PORT=str(port), GATEWAY_TOKEN="synthetic-native-mcp-acceptance-token",
                   GATEWAY_EVAL_URL=f"http://127.0.0.1:{port}/mcp", ARTIFACT_DIR=str(root / "artifacts"),
                   WAG_PROTECTION_MANIFEST=str(manifest_path), SEARXNG_PYTHON=str(interpreter),
                   SEARXNG_PROTECTION_STORE=store, SEARXNG_URL=f"http://127.0.0.1:{backend_port}")
        command = [sys.executable, "-I", "-S", "-B", str(root / "scripts/searxng-release-check.py"),
                   str(tx), "--store", store, "--synthetic"]
        with gateway_log.open("w", encoding="utf-8") as gateway_output, running(
            [node, root / "runtime/gateway/server.mjs"], env=env, stdout=gateway_output, stderr=gateway_output,
        ) as gateway:
            wait_for_gateway(gateway, gateway_log)
            first, concurrent, duplicates = simultaneous_check(
                command, env, root / ".release-lock", observations, resume_search,
                lambda: duplicate_mcp_checks(node, root, env))
            reused = replay(node, root, tx, store, manifest_path, env)
            repeat = subprocess.run(command, env=env, capture_output=True, text=True, timeout=8)
            repeated = json.loads(repeat.stdout)
            with sqlite3.connect((Path(store) / "ledger.sqlite").as_uri() + "?mode=ro", uri=True) as db:
                rows = db.execute("SELECT engine,outcome,http_attempted FROM attempts ORDER BY engine").fetchall()
            if (first["status"] != "recorded" or first["search_status"] != "passed"
                    or first["backend_transactions"] != 1 or first["egress_status"] != "not_checked"
                    or concurrent["backend_transactions"] != 0 or repeated["backend_transactions"] != 0
                    or repeat.returncode != 1 or repeated["reason"] != "release_consumed"
                    or reused != {"backend_transactions": 0, "results": 2}
                    or backend.poll() is not None or gateway.poll() is not None
                    or observations.read_text(encoding="utf-8").splitlines() != ["search"]
                    or fixture.tls_server.headers != 2 or rows != [("bing", "ok", 1), ("quark", "ok", 1)]):
                raise RuntimeError("native MCP release search, wire, ledger, or reentry disagreed")
            expired = timeout_check(command, env, tx, observations, resume_search, Path(store) / "ledger.sqlite")
            claim_expired = claim_timeout_check(command, env, tx, observations, Path(store) / "ledger.sqlite")
            if fixture.tls_server.headers != 2:
                raise RuntimeError("the parked timeout request must not reach an upstream engine")
    return {"status": "passed", "backend_searches": 1, "upstream_headers": 2, "ledger_rows": len(rows),
            "same_id_repeat_transactions": 0, "concurrent_transactions": 0, "replay_transactions": 0,
            "duplicate_mcp_refusals": duplicates, "duplicate_mcp_transactions": 0,
            "deadline_fixture": expired,
            "claim_deadline_fixture": claim_expired,
            "sealed_results": reused["results"], "search_elapsed_ms": first["elapsed_ms"],
            "evidence_sha256": digest(tx / "search-evidence.json"), "node": node_version,
            "node_sha256": digest(Path(node).resolve())}


def run(fork, template_path, scratch):
    import yaml
    from wag_protection import contract

    fixture_support = scratch / "fork-test-support"
    shutil.copytree(fork / "tests", fixture_support / "tests", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    sys.path.insert(0, str(fixture_support))
    os.environ["TMPDIR"] = str(scratch)
    from tests.unit import test_wag_protection as support
    from tests.unit.network import test_protected as native

    template = json.loads(template_path.read_text(encoding="utf-8"))
    support.WORKSPACE = Path(template["module_root"])
    native.WORKSPACE = fixture_support

    def installed_manifest(root, registry):
        manifest = {**template, "root": str(root), "registry": registry, "registry_digest": contract.json_digest(registry)}
        manifest["artifact_digest"] = contract.json_digest({key: manifest[key] for key in contract.ARTIFACT_FIELDS})
        return manifest

    native.fixture_manifest = installed_manifest
    fixture = native.ProtectedTransportTest()
    try:
        fixture.setUp()
        _, _, manifest = fixture.native_search_fixture()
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
        return exercise(fixture, scratch, settings_file, manifest_path, manifest)
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    require_loopback()
    if sys.argv[1] == "--serve-backend":
        serve_backend(Path(sys.argv[2]), int(sys.argv[3]), Path(sys.argv[4]), Path(sys.argv[5]))
    elif sys.argv[1] == "--stall-after-claim":
        sys.exit(stall_after_claim(sys.argv[2], sys.argv[3:]))
    else:
        print(json.dumps(run(*(Path(argument) for argument in sys.argv[1:]))))
