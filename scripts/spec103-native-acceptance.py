#!/usr/bin/env python3
"""Run the installed SPEC103 A/B gate in a private loopback-only network."""

import argparse
from contextlib import contextmanager, redirect_stdout
import hashlib
import importlib.machinery
import importlib.metadata
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import runpy
import select
import selectors
import signal
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
import zipfile


HERE = Path(__file__).resolve().parent
BING_BODY = b'<ol id="b_results"><li class="b_algo"><h2><a href="https://example.invalid/">Fixture</a></h2><p>Policy</p></li></ol>'
EXPECTED_ROWS = [
    ("probe", "engine_http", "ok", 1, 1),
    ("probe", "proxy_connect", "ok", 1, 1),
    ("probe", "engine_http", "ok", 0, 1),
]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(*args, timeout=45, **kwargs):
    return subprocess.run([str(arg) for arg in args], check=True, timeout=timeout, **kwargs)


def run_mcp_fixture(*args, timeout):
    """Keep the gateway and native backend in the fixture's own process group."""
    command = [sys.executable, "-I", "-B", HERE / "spec103-native-mcp-acceptance-test.py", *args]
    with subprocess.Popen(command, stdout=subprocess.PIPE, start_new_session=True) as child:
        try:
            output, _ = child.communicate(timeout=timeout)
        except BaseException:
            # The timed-out driver cannot run its context manager cleanup.
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait(timeout=5)
            raise
        if child.returncode:
            raise subprocess.CalledProcessError(child.returncode, command)
        return json.loads(output)


def require_loopback():
    links = json.loads(run("ip", "-j", "link", "show", capture_output=True).stdout)
    if len(links) != 1 or links[0]["ifname"] != "lo" or not {"LOOPBACK", "UP"} <= set(links[0]["flags"]):
        raise RuntimeError("native acceptance requires a loopback-only namespace")


def probe_module():
    spec = importlib.util.spec_from_file_location("wag_acceptance_probe", HERE / "searxng-route-probe.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ObservedImports:
    def __init__(self, module_root):
        self.root = module_root
        self.files = set()

    def record(self, origin):
        if isinstance(origin, str):
            path = Path(origin)
            if path.is_relative_to(self.root) and path.is_file():
                self.files.add(path.relative_to(self.root).as_posix())

    def find_spec(self, fullname, path=None, target=None):
        spec = importlib.machinery.PathFinder.find_spec(fullname, path, target)
        if spec is not None:
            self.record(spec.origin)
        return spec


def create_fixture(fork, wheel, scratch):
    import wag_protection as protection
    from wag_protection import contract
    from wag_protection.ledger import _clock

    root = Path(protection.__file__).resolve().parent.parent
    if not root.is_relative_to(Path(sys.prefix)) or root.is_relative_to(fork):
        raise RuntimeError("the native test requires the wheel-installed package")
    sources = runpy.run_path(str(fork / "tests/unit/test_wag_protection.py"))
    registry = sources["registry"]()
    ledger = scratch / "state"
    manifest = sources["fixture_manifest"](ledger, registry)
    with zipfile.ZipFile(wheel) as archive:
        for relative in manifest["files"]:
            installed = (root / relative).read_bytes()
            if installed != archive.read(relative) or hashlib.sha256(installed).hexdigest() != manifest["files"][relative]:
                raise RuntimeError("installed native bytes differ from the pinned wheel or checkout")

    manifest.update(module_root=str(root), fork_commit=git_head(fork))
    imports = ObservedImports(root)
    sys.meta_path.insert(sys.meta_path.index(importlib.machinery.PathFinder), imports)
    probe = probe_module()
    try:
        with probe.native_settings(manifest), probe.no_network():
            for name, module in probe.ENGINE_MODULES.items():
                runtime = probe.load_engine(protection, manifest, {
                    "name": name, "engine": module, "disabled": False, "categories": ["general", "news"],
                })
                runtime.build("news" if module == "chinaso" else "general")
            from searx.network.raise_for_httperror import raise_for_httperror
            imports.record(sys.modules[raise_for_httperror.__module__].__file__)
    finally:
        sys.meta_path.remove(imports)
    for module in tuple(sys.modules.values()):
        imports.record(getattr(module, "__file__", None))
    # Lazy HTTP transport modules may first load during TLS or CONNECT.
    for name in ("httpcore", "httpx", "anyio", "httpx_socks", "python_socks", "searx/network"):
        imports.files.update(file.relative_to(root).as_posix() for file in (root / name).rglob("*.py"))
    manifest["files"].update({name: digest(root / name) for name in sorted(imports.files)})
    manifest["artifact_digest"] = contract.json_digest({key: manifest[key] for key in contract.ARTIFACT_FIELDS})
    path = scratch / "manifest.json"
    path.write_text(contract.canonical_json(manifest), encoding="utf-8")
    if path.stat().st_size > 128 * 1024:
        raise RuntimeError("native fixture manifest exceeds the adapter limit")
    protection.initialize_fixture(ledger, registry=registry, clock=_clock)
    return path


def serve(scratch):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from socketserver import StreamRequestHandler, ThreadingTCPServer
    import select
    import threading

    def event(value):
        with (scratch / "events.txt").open("a", encoding="utf-8") as file:
            print(value, file=file)

    class Origin(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            from urllib.parse import parse_qs, urlsplit
            if parse_qs(urlsplit(self.path).query).get("q") != ["人工智能"]:
                self.send_error(400)
                return
            event("GET")
            self.send_response(200)
            self.send_header("Content-Length", str(len(BING_BODY)))
            self.end_headers()
            self.wfile.write(BING_BODY)

        def do_HEAD(self):
            if self.headers.get("Host") != "example.com" or self.path != "/":
                self.send_error(400)
                return
            event("HEAD")
            self.send_response(200)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Origin) as origin:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(scratch / "cert.pem", scratch / "key.pem")
        origin.socket = tls.wrap_socket(origin.socket, server_side=True)

        class Proxy(StreamRequestHandler):
            def handle(self):
                if tuple(self.rfile.readline(4096).split()[:2]) not in (
                    (b"CONNECT", b"www.bing.com:443"), (b"CONNECT", b"example.com:443"),
                ):
                    return
                while self.rfile.readline(4096).strip():
                    pass
                event("CONNECT")
                with socket.create_connection(("127.0.0.1", origin.server_port), timeout=3) as upstream:
                    self.wfile.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                    sockets = (upstream, self.connection)
                    while True:
                        ready, _, _ = select.select(sockets, [], [], 4)
                        if not ready:
                            return
                        for connection in ready:
                            data = connection.recv(65536)
                            if not data:
                                return
                            sockets[connection is upstream].sendall(data)

        class FixtureProxy(ThreadingTCPServer):
            # The next isolated MCP phase binds a rejecting observer on this port
            # after this server exits. Completed CONNECTs may still be in TIME_WAIT.
            allow_reuse_address = True

            def get_request(self):
                connection = super().get_request()
                with (scratch / "proxy-accepts.txt").open("a", encoding="ascii") as log:
                    log.write("accept\n")
                return connection

        with FixtureProxy(("127.0.0.1", 7895), Proxy) as proxy:
            threading.Thread(target=origin.serve_forever, daemon=True).start()
            print(origin.server_port, proxy.server_address[1], flush=True)
            proxy.serve_forever()


def run_probe(manifest_path, origin_port, proxy_port, *, second_pair=False):
    manifest = json.loads(manifest_path.read_text())
    scratch = manifest_path.parent
    probe = probe_module()
    resolver = socket.getaddrinfo

    def loopback_resolver(host, port, *args, **kwargs):
        if host == "www.bing.com":
            return resolver("127.0.0.1", origin_port, *args, **kwargs)
        if host != "127.0.0.1":
            raise RuntimeError("non-fixture DNS refused")
        return resolver(host, port, *args, **kwargs)

    socket.getaddrinfo = loopback_resolver
    original_runtime = probe.OneSendTransport.runtime

    @contextmanager
    def tls_runtime(transport):
        with original_runtime(transport):
            guarded = transport.transport
            trust = ssl.create_default_context(cafile=str(scratch / "cert.pem"))
            transport.transport = lambda **kwargs: guarded(verify=trust, **kwargs)
            yield transport

    probe.OneSendTransport.runtime = tls_runtime
    if not second_pair:
        (scratch / "settings.yml").write_text("engines:\n  - {name: bing, engine: bing, disabled: false, categories: [general]}\n")
        (scratch / "proxies.yml").write_text(f"all://: http://127.0.0.1:{proxy_port}\n")
    args = SimpleNamespace(manifest=str(manifest_path), manifest_digest=digest(manifest_path), isolated_dir=str(scratch),
                           settings=str(scratch / "settings.yml"), proxy_map=str(scratch / "proxies.yml"))
    ledger = Path(manifest["root"])
    plan = probe.corpus_pair("bing", "q002")
    report = probe.watch_probe(args, plan, fixture_root=ledger)
    samples = report["samples"]
    if (report["partial"] or [s["result_count"] for s in samples] != [1, 1]
            or [s["http_attempts"] for s in samples] != [1, 2]):
        raise RuntimeError("required direct and CONNECT positives failed")
    if second_pair:
        return
    with sqlite3.connect((ledger / "ledger.sqlite").as_uri() + "?mode=ro", uri=True, timeout=0) as db:
        rows = db.execute("SELECT caller,phase,outcome,connection_attempted,http_attempted FROM attempts ORDER BY attempt_id").fetchall()
    events = (scratch / "events.txt").read_text().splitlines()
    if rows != EXPECTED_ROWS or events != ["GET", "CONNECT", "GET"]:
        raise RuntimeError("ledger counts do not match the loopback wire")
    saved = json.dumps(report, sort_keys=True, allow_nan=False)
    if (report.get("corpus_sha256") != probe.BASELINE_CORPUS_SHA256
            or [sample.get("query_id") for sample in samples] != ["q002", "q002"]
            or "人工智能" in json.dumps(report, ensure_ascii=False)):
        raise RuntimeError("protected corpus identity or report projection differs")
    score = runpy.run_path(str(HERE / "spec82-p0-baseline-score.py"))["score"]
    baseline = score(saved.encode("utf-8"))
    if (baseline.get("query_id") != "q002" or baseline.get("corpus_sha256") != probe.BASELINE_CORPUS_SHA256
            or baseline["mode"] != "synthetic" or baseline["partial"] or baseline["pairs"]["both_nonempty"] != 1
            or any(baseline["arms"][arm]["elapsed_samples"] != 1 for arm in ("direct", "proxy"))):
        raise RuntimeError("protected direct/proxy baseline does not match the native fixture")
    for arm, http_count in (("direct", 1), ("proxy", 2)):
        expected = {key: {"confirmed": count, "unknown_arms": 0} for key, count in
                    (("reservations", http_count), ("connection_attempts", 1), ("http_attempts", http_count))}
        if baseline["arms"][arm]["wire"] != expected:
            raise RuntimeError("protected baseline accounting does not match the ledger and wire")
    verify_release_egress(manifest_path, manifest)
    shared = verify_shared_limit(manifest_path, manifest, origin_port, proxy_port)
    print(json.dumps({"positive_arms": 2, "connection_attempts": 2, "http_headers": 3, "ledger_rows": len(rows),
                      "shared_limit": shared,
                      "release_egress": "passed", "release_egress_connects": 1, "release_egress_heads": 1,
                      "route_probe_report": saved, "route_probe_baseline": baseline}))


def quark_floor_seconds(db):
    """Compare the stored deadline with the exact expression used by the installed ledger."""
    pause = db.execute("SELECT strikes, finished_mono, until FROM pauses JOIN attempts USING(engine) "
                       "WHERE engine='quark' AND outcome='captcha'").fetchall()
    if len(pause) != 1 or pause[0][0] != 1:
        raise RuntimeError("expected one Quark challenge and first strike")
    _, finished, until = pause[0]
    # Subtracting two rounded values can lose a bit and falsely shorten a correct pause.
    floor = 1800
    if (not all(type(value) in (int, float) and math.isfinite(value) for value in (finished, until))
            or until <= finished or until != finished + floor):
        raise RuntimeError("Quark challenge deadline differs from the first-strike suspension floor")
    return floor


def accounting_gate(fork, wheel, scratch):
    """Exercise parser suspension and transport failure accounting on disposable state."""
    with redirect_stdout(io.StringIO()):
        manifest = json.loads(create_fixture(fork, wheel, scratch).read_bytes())
    import httpx
    import wag_protection as package
    from unittest.mock import patch

    probe = probe_module()
    root = Path(manifest["root"])

    def open_fixture():
        return package.open_store(str(root), manifest=manifest, mode="synthetic")

    with probe.native_settings(manifest):
        quark, bing = [probe.load_engine(package, manifest, {
            "name": name, "engine": name, "disabled": False, "categories": ["general", "news"],
        }) for name in ("quark", "bing")]
    request = quark.build("general")
    response = probe.parser_response(200, request=httpx.Request("GET", request["url"]),
                                     text='{"action":"captcha","url":"https://example.invalid/"}')
    try:
        quark.parse(response, request)
    except package.EngineFailure as error:
        if error.outcome != "captcha" or error.suspension_s != 900:
            raise
    else:
        raise RuntimeError("native Quark challenge not detected")
    challenge = SimpleNamespace(send=lambda *args: response)
    first, repeat = [probe.attempt_arm(open_fixture(), quark, challenge, request, arm, time.monotonic() + 3)
                     for arm in ("direct", "proxy")]
    if first["status"] != "captcha" or repeat["status"] != "cooldown" or repeat["reserved"] is not False:
        raise RuntimeError("Quark pause did not survive store reopen and route change")

    # The first address is reserved locally but not listening. The second accepts
    # TCP but must never receive a fallback. Audit real socket calls independently of the ledger.
    connects = []
    sys.addaudithook(lambda event, args: connects.append(args[1]) if event == "socket.connect" else None)
    with socket.socket() as refused, socket.socket() as silent:
        refused.bind(("127.0.0.1", 0))
        silent.bind(("127.0.0.1", 0))
        silent.listen()
        bad, good = refused.getsockname(), silent.getsockname()
        addresses = [bad, good]

        def resolve(host, port, *args, **kwargs):
            if (host, port) != ("www.bing.com", 443):
                raise RuntimeError("unexpected fixture host")
            return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", addr) for addr in addresses]

        with patch.object(socket, "getaddrinfo", resolve), probe.OneSendTransport(
                {"all://": "http://127.0.0.1:7895"}).runtime() as transport:
            for index, category in enumerate(("general", "news") * 3 + ("general",)):
                params = bing.build(category)
                result = probe.attempt_arm(open_fixture(), bing, transport, params, "direct", time.monotonic() + 3)
                expected = "engine_rate" if index == 6 else "error"
                if params["category"] != category or result["status"] != expected:
                    raise RuntimeError(f"unexpected {category} admission {index}: {result['status']}")
        if connects != [bad] * 6:
            raise RuntimeError("unexpected address fallback or retry")

    with sqlite3.connect((root / "ledger.sqlite").as_uri() + "?mode=ro", uri=True, timeout=0) as db:
        floor = quark_floor_seconds(db)
        rows = db.execute("SELECT outcome,connection_attempted,http_attempted FROM attempts "
                          "WHERE engine='bing' ORDER BY attempt_id").fetchall()
    if rows != [("error", 1, 0)] * 6:
        raise RuntimeError("failed connects not charged exactly once")
    print(json.dumps({"quark_floor_seconds": floor, "reopened": repeat["status"],
                      "connections": len(connects), "charged": len(rows),
                      "cross_category": result["status"]}))


def timeout_gate(fork, wheel, scratch, arm):
    """Let a silent peer exhaust the actual protected deadline without retrying."""
    from unittest.mock import patch
    with redirect_stdout(io.StringIO()):
        manifest = json.loads(create_fixture(fork, wheel, scratch).read_bytes())
    import wag_protection as package

    probe = probe_module()
    root = Path(manifest["root"])
    store = package.open_store(str(root), manifest=manifest, mode="synthetic")
    with probe.native_settings(manifest):
        runtime = probe.load_engine(package, manifest, {
            "name": "bing", "engine": "bing", "disabled": False, "categories": ["general"],
        })
    request = runtime.build("general")
    proxy = arm == "proxy"
    with socket.socket() as silent:
        silent.bind(("127.0.0.1", 0))
        silent.listen()

        def resolve(host, port, *args, **kwargs):
            if (host, port) != (("127.0.0.1", 7895) if proxy else ("www.bing.com", 443)):
                raise RuntimeError("unexpected timeout host")
            return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", silent.getsockname())]

        with patch.object(socket, "getaddrinfo", resolve), probe.OneSendTransport(
                {"all://": "http://127.0.0.1:7895"}).runtime() as transport:
            end = time.monotonic() + 2
            result = probe.attempt_arm(store, runtime, transport, request, arm, end)
            if not end <= time.monotonic() <= end + 3:
                raise RuntimeError("timeout did not terminate near the protected deadline")
        silent.settimeout(2)
        with silent.accept()[0] as peer:
            peer.settimeout(2)
            prefix = b"CONNECT www.bing.com:443 " if proxy else b"\x16\x03"
            if peer.recv(len(prefix), socket.MSG_WAITALL) != prefix:
                raise RuntimeError("missing CONNECT or TLS handshake")
        if select.select([silent], [], [], 0)[0]:
            raise RuntimeError("unexpected retry after timeout")

    # Deadline cancellation can race the transport timeout. A confirmed timeout
    # keeps its charge. Uncertain completion must also block later admission.
    status = result["status"]
    if status == "unfinished_attempt":
        denied = store.check_admission()
        if not isinstance(denied, package.Refusal) or denied.reason != status:
            raise RuntimeError("unfinished timeout did not block admission")
    elif status != "timeout":
        raise RuntimeError(f"unexpected timeout outcome: {status}")
    with sqlite3.connect((root / "ledger.sqlite").as_uri() + "?mode=ro", uri=True, timeout=0) as db:
        rows = db.execute("SELECT outcome,connection_attempted,http_attempted,phase FROM attempts").fetchall()
    if rows != [("timeout" if status == "timeout" else None, 1, int(proxy),
                 "proxy_connect" if proxy else "engine_http")]:
        raise RuntimeError("timeout reservation or wire counts differ")
    print(json.dumps({"status": status, "charged": len(rows), "connections": 1, "headers": int(proxy)}))


def crash_supervisor(fork, wheel, scratch):
    """Keep the synthetic dispatch alive in parse while its supervisor exits."""
    with redirect_stdout(io.StringIO()):
        path = create_fixture(fork, wheel, scratch)
    import wag_protection as package

    manifest = json.loads(path.read_bytes())
    reader, writer = os.pipe()
    if os.fork():
        os.close(writer)
        os._exit(0 if os.read(reader, 1) == b"P" else 1)
    os.close(reader)

    def parse(response, request):
        os.write(1, f"{os.getpid()}\n".encode())
        os.write(writer, b"P")
        os.close(writer)
        # The independent observer closes stdin after verifying lock ownership.
        with selectors.DefaultSelector() as ready:
            ready.register(0, selectors.EVENT_READ)
            if ready.select(timeout=15) and not os.read(0, 1):
                os.write(1, b"crash")
                os._exit(17)
        os._exit(18)

    store = package.open_store(manifest["root"], manifest=manifest, mode="synthetic")
    runtime = SimpleNamespace(entry={"name": "bing"}, package=package, parse=parse)
    transport = SimpleNamespace(send=lambda *args: object())
    probe_module().attempt_arm(store, runtime, transport, {}, "direct", time.monotonic() + 20)
    os._exit(19)


def verify_worker_crash(fork, wheel, scratch):
    from wag_protection import Refusal, open_store

    scratch.mkdir()
    command = [sys.executable, "-I", "-B", __file__, "--crash", fork, wheel, scratch]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as supervisor:
        try:
            if supervisor.wait(timeout=30):
                raise RuntimeError("probe did not reach parse")
            manifest = json.loads((scratch / "manifest.json").read_bytes())
            root = manifest["root"]
            worker_pid = int(supervisor.stdout.readline())
            locked = open_store(root, manifest=manifest, mode="synthetic")
            if not isinstance(locked, Refusal) or locked.reason != "lock_busy":
                raise RuntimeError("probe lost lock after supervisor exit")
            with os.fdopen(os.pidfd_open(worker_pid), "rb", buffering=0) as worker, selectors.DefaultSelector() as exited:
                exited.register(worker, selectors.EVENT_READ)
                supervisor.stdin.close()
                if not exited.select(timeout=5):
                    raise RuntimeError("probe worker did not exit")
        finally:
            supervisor.stdin.close()
            if supervisor.poll() is None:
                supervisor.kill()
        if supervisor.stdout.read() != b"crash":
            raise RuntimeError("probe did not exit in parse")

    callbacks = []

    def unexpected(*args):
        callbacks.append(True)

    store = open_store(root, manifest=manifest, mode="synthetic")
    result = store if isinstance(store, Refusal) else store.run_engine(
        "bing", caller="native_search", deadline_mono=time.monotonic() + 3,
        build=unexpected, send=unexpected, parse=unexpected)
    with sqlite3.connect((Path(root) / "ledger.sqlite").as_uri() + "?mode=ro", uri=True, timeout=0) as db:
        rows = db.execute("SELECT caller, outcome, connection_attempted, http_attempted FROM attempts").fetchall()
    if (not isinstance(result, Refusal) or result.reason != "unfinished_attempt" or callbacks
            or rows != [("probe", None, 0, 0)]):
        raise RuntimeError("unfinished probe dispatch did not block native admission")
    return {"during_parse": locked.reason, "after_exit": result.reason, "unfinished_rows": len(rows)}


def verify_shared_limit(manifest_path, manifest, origin_port, proxy_port):
    """Two probe workers exhaust one synthetic engine budget before native admission."""
    from wag_protection import Refusal, open_store

    # A clean interpreter keeps the probe supervisor free of native imports.
    run(sys.executable, "-I", "-S", "-B", __file__, "--second-pair", manifest_path, origin_port, proxy_port)
    root = Path(manifest["root"])
    events = manifest_path.parent / "events.txt"
    expected = ["GET", "CONNECT", "GET", "CONNECT", "HEAD", "GET", "CONNECT", "GET"]
    callbacks = []

    def unexpected(*args):
        callbacks.append(True)
        raise RuntimeError("native caller crossed the shared rate limit")

    store = open_store(str(root), manifest=manifest, mode="synthetic")
    result = store.run_engine("bing", caller="native_search", deadline_mono=time.monotonic() + 3,
                              build=unexpected, send=unexpected, parse=unexpected)
    with sqlite3.connect((root / "ledger.sqlite").as_uri() + "?mode=ro", uri=True, timeout=0) as db:
        rows = db.execute("SELECT caller,phase,outcome,connection_attempted,http_attempted "
                          "FROM attempts ORDER BY attempt_id").fetchall()
    if (not isinstance(result, Refusal) or result.reason != "engine_rate" or callbacks
            or rows != EXPECTED_ROWS * 2 or events.read_text().splitlines() != expected):
        raise RuntimeError("cross-process probe and native engine accounting disagreed")
    return {"probe_pairs": 2, "ledger_rows": len(rows), "native_refusal": result.reason,
            "native_callbacks": len(callbacks)}


def verify_release_egress(manifest_path, manifest):
    check = runpy.run_path(str(HERE / "searxng-release-check.py"))["check"]
    scratch = manifest_path.parent
    root = scratch / "release"
    tx = root / "releases" / "fixture"
    units = scratch / "units"
    tx.mkdir(parents=True)
    units.mkdir()
    artifacts = {
        "runtime/node/bin/node": b"not executed by the fixture MCP boundary",
        "runtime/gateway/release-search-once.mjs": (HERE.parent / "gateway/release-search-once.mjs").read_bytes(),
        "eval/samples.json": b'{"search":{"query":"offline fixture","expected_domain":"example.invalid"}}',
    }
    for name, body in artifacts.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
    attempt = "c" * 32
    state = {"schema": 1, "status": "activated", "release_id": attempt, "root": str(root), "unit_dir": str(units),
             "protection": check.__globals__["release"]["protection_binding"](str(manifest_path)),
             "inventory": {name: {"sha256": digest(root / name)} for name in artifacts}}
    (tx / "state.json").write_text(json.dumps(state))
    (root / ".release-pending").write_text(str(tx))
    deadline = time.monotonic() + 10
    store = None

    def fixture_search(node, script, request, operation_deadline):
        nonlocal store
        from wag_protection import open_store

        store = open_store(manifest["root"], manifest=manifest, mode="synthetic")
        if store.consume_release_ingress(request["releaseId"], manifest["artifact_digest"], manifest["config_digest"]) is not True:
            raise RuntimeError("fixture MCP boundary did not consume native ingress")
        return {"search": {"status": "passed", "result_count": 2, "responsive_engine_count": 2,
                           "protection_status": "complete", "reason": None},
                "payload": {"results": [{"url": "https://example.invalid/one"}, {"url": "https://example.invalid/two"}]},
                "total_ms": 1}

    # This egress-only fixture has no gateway process. The lifecycle gate below
    # exercises the real authenticated health check and MCP search together.
    def fixture_gateway(endpoint, binding, operation_deadline):
        if (endpoint != "http://127.0.0.1:8930/mcp" or binding["manifest"] != str(manifest_path)
                or binding["manifest_sha256"] != digest(manifest_path) or operation_deadline != deadline):
            raise RuntimeError("egress fixture received a different gateway binding")

    check.__globals__["verify_running_gateway"] = fixture_gateway
    check.__globals__["one_search"] = fixture_search
    os.environ.update(GATEWAY_TOKEN="fixture-release-token-padded-to-32-chars", GATEWAY_EVAL_URL="http://127.0.0.1:8930/mcp")
    args = SimpleNamespace(transaction=str(tx), store=manifest["root"], synthetic=True, check_egress=True,
                           fixture_egress_ca=scratch / "cert.pem")
    result = check(args, deadline, {})
    if result != {"status": "recorded", "search_status": "passed", "egress_status": "passed"}:
        raise RuntimeError("explicit release egress was not recorded")
    snapshot = store.public_snapshot(manifest["artifact_digest"], manifest["config_digest"])
    if snapshot["release_id"] != attempt or snapshot["egress"] != {"status": "passed", "reason": None}:
        raise RuntimeError("A did not persist the egress outcome for the claimed release")
    repeat = store.claim_release(attempt, manifest["artifact_digest"], manifest["config_digest"], deadline)
    if getattr(repeat, "reason", None) != "release_consumed":
        raise RuntimeError("repeat release did not fail closed")
    if (scratch / "events.txt").read_text().splitlines() != ["GET", "CONNECT", "GET", "CONNECT", "HEAD"]:
        raise RuntimeError("explicit release egress did not use exactly one HTTPS HEAD")


def parser_gate(manifest):
    os.environ["WAG_ROUTE_ARTIFACT"] = str(manifest)
    tests = runpy.run_path(str(HERE / "searxng-route-probe.test.py"))
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(tests["NativeParserTests"])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or result.skipped or result.testsRun != 1:
        raise RuntimeError("mandatory native parser suite failed or skipped")


def git_head(path, revision="HEAD"):
    return run("git", "-C", path, "rev-parse", revision, capture_output=True, text=True).stdout.strip()


def run_gate(fork, wheel, evidence, profile="native"):
    checks = runpy.run_path(str(HERE / "spec103-wheel.py"))
    pinned = checks["ci_pin"](profile)
    lock = digest(fork / "requirements-protection.lock")
    tree = git_head(fork, "HEAD^{tree}")
    if (git_head(fork) != pinned["fork_commit"] or tree != pinned["fork_tree"]
            or lock != pinned["dependency_lock_sha256"]):
        raise RuntimeError("fork or lock differs from the pinned native acceptance input")
    verified = checks["verify_wheel"](wheel, pinned["wheel_sha256"])
    run("git", "-C", fork, "diff", "--quiet", "HEAD", "--")
    evidence = evidence.absolute()
    os.chdir(fork)
    with tempfile.TemporaryDirectory(prefix="wag-native-ci-") as folder:
        scratch = Path(folder).resolve()
        with redirect_stdout(io.StringIO()):
            manifest = create_fixture(fork, wheel, scratch)
        child = [sys.executable, "-I", "-S", "-B", __file__]
        run(*child, "--parser-gate", manifest)
        with tempfile.TemporaryDirectory(prefix="wag-probe-accounting-") as accounting_root:
            accounting = json.loads(run(sys.executable, "-I", "-B", __file__, "--accounting", fork, wheel,
                                        accounting_root, stdout=subprocess.PIPE).stdout)
        for arm in (("proxy", "direct") if profile in ("claim", "image") else ("proxy",)):
            with tempfile.TemporaryDirectory(prefix="wag-probe-timeout-") as timeout_root:
                accounting[arm] = json.loads(run(sys.executable, "-I", "-B", __file__, "--timeout", fork,
                                                 wheel, timeout_root, arm, stdout=subprocess.PIPE, timeout=18).stdout)
        run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=www.bing.com",
            "-addext", "subjectAltName=DNS:www.bing.com,DNS:example.com", "-keyout", scratch / "key.pem", "-out", scratch / "cert.pem",
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with subprocess.Popen([*child, "--serve", scratch], stdout=subprocess.PIPE, text=True) as server:
            try:
                with selectors.DefaultSelector() as ready:
                    ready.register(server.stdout, selectors.EVENT_READ)
                    if not ready.select(timeout=8):
                        raise RuntimeError("loopback fixtures did not start")
                origin, proxy = server.stdout.readline().split()
                wire = json.loads(run(*child, "--probe-gate", manifest, origin, proxy, stdout=subprocess.PIPE).stdout)
                # Keep the TLS fixture alive for a separate disposable ledger and a real MCP release.
                lifecycle = scratch / "lifecycle"
                lifecycle.mkdir()
                restart = run_mcp_fixture("--lifecycle", fork, manifest, lifecycle, timeout=120)
            finally:
                server.terminate()
                server.wait(timeout=5)
        proxy_scratch = scratch / "proxy-observer"
        proxy_scratch.mkdir()
        observer = run_mcp_fixture("--proxy-observer", fork, manifest, proxy_scratch, timeout=45)
        mcp = run_mcp_fixture(fork, manifest, scratch, timeout=75)
        # The interrupted dispatch must never share the positive fixture directory.
        with tempfile.TemporaryDirectory(prefix="wag-probe-crash-") as crash_root:
            crash = verify_worker_crash(fork, wheel, Path(crash_root) / "crash")
        document = {"schema": "wag.spec103.native-ci.v1", "probe_accounting": accounting, "scope": "offline-only",
                    "wag_commit": git_head(HERE.parent), "fork_commit": pinned["fork_commit"], "fork_tree": tree,
                    "dependency_lock_sha256": lock, "wheel_sha256": digest(wheel), "verified_wheel_files": verified,
                    **checks["runtime_identity"](), "httpx": importlib.metadata.version("httpx"),
                    "httpcore": importlib.metadata.version("httpcore"), "parser_tests": 1, "parser_skips": 0,
                    "proxy_observer": observer, "release_mcp": mcp,
                    "release_lifecycle": restart, "worker_crash": crash, **wire}
        with evidence.open("x", encoding="utf-8") as stream:
            json.dump(document, stream, indent=2, sort_keys=True)
            stream.write("\n")
        print(json.dumps(document, sort_keys=True))


def main():
    require_loopback()
    if len(sys.argv) == 6 and sys.argv[1] == "--timeout" and sys.argv[5] in ("proxy", "direct"):
        return timeout_gate(*map(Path, sys.argv[2:5]), sys.argv[5])
    if len(sys.argv) == 5 and sys.argv[1] == "--accounting":
        return accounting_gate(*map(Path, sys.argv[2:]))
    if len(sys.argv) == 5 and sys.argv[1] == "--crash":
        return crash_supervisor(*map(Path, sys.argv[2:]))
    if len(sys.argv) == 3 and sys.argv[1] == "--serve":
        return serve(Path(sys.argv[2]))
    if len(sys.argv) == 3 and sys.argv[1] == "--parser-gate":
        return parser_gate(Path(sys.argv[2]))
    if len(sys.argv) == 5 and sys.argv[1] == "--probe-gate":
        return run_probe(Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]))
    if len(sys.argv) == 5 and sys.argv[1] == "--second-pair":
        return run_probe(Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), second_pair=True)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fork-source", type=Path, required=True)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--profile", choices=("native", "claim", "image"), default="native")
    args = parser.parse_args()
    run_gate(args.fork_source.resolve(strict=True), args.wheel.resolve(strict=True), args.evidence, args.profile)


if __name__ == "__main__":
    main()
