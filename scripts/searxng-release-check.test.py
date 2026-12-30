"""Focused checks for the transport and egress phases of a one-shot release check."""
from contextlib import nullcontext, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import signal
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


CHECK = Path(__file__).with_name("searxng-release-check.py")


class NativeClaimDiagnosticsTests(unittest.TestCase):
    def test_claim_barrier_gates_only_the_first_lock_and_restores_on_failure(self):
        boundary = runpy.run_path(str(CHECK.with_name("spec103-native-mcp-acceptance-test.py")))["claim_lock_boundary"]
        original = Mock(return_value=42)
        ledger = SimpleNamespace(_open_lock=original)
        ready, start = Mock(), Mock()
        start.is_file.side_effect = [False, True]
        with boundary(ledger, ready, start):
            ready.touch.assert_not_called()
            self.assertEqual(ledger._open_lock("lock"), 42)
            self.assertIs(ledger._open_lock, original)
            self.assertEqual(ledger._open_lock("lock"), 42)
        ready.touch.assert_called_once_with()
        self.assertEqual(original.call_count, 2)
        start.is_file.side_effect = None
        start.is_file.return_value = False
        with patch("time.monotonic", side_effect=[0, 6]), self.assertRaisesRegex(RuntimeError, "timed out"):
            with boundary(ledger, ready, start):
                ledger._open_lock("lock")
        self.assertIs(ledger._open_lock, original)
        self.assertEqual(original.call_count, 2)

    def test_early_exits_report_only_bounded_claim_fields(self):
        describe = runpy.run_path(str(CHECK.with_name("spec103-native-mcp-acceptance-test.py")))["claim_exit"]
        child = Mock(returncode=1)
        child.communicate.return_value = (json.dumps({
            "status": "unknown", "reason": "lock_busy", "backend_transactions": 0,
            "elapsed_ms": 412, "release_id": "not for logs", "payload": "not for logs",
        }), "not for logs")
        self.assertEqual(describe(child), {"exit": 1, "status": "unknown", "reason": "lock_busy",
                                           "backend_transactions": 0, "elapsed_ms": 412})
        child.returncode = 47
        for output in ("", "non-json", "[]", '{"status":"detail","reason":"detail","elapsed_ms":true}',
                       '{"backend_transactions":false}', '{"backend_transactions":0.0}'):
            child.communicate.return_value = (output, "not for logs")
            self.assertEqual(describe(child), {"exit": 47})


class ReleaseCheckTests(unittest.TestCase):
    def setUp(self):
        self.scope = runpy.run_path(str(CHECK))["check"].__globals__

    def release_fixture(self, root):
        (root / "eval").mkdir()
        (root / "eval/samples.json").write_text('{"search":{"query":"fixture","expected_domain":"example.invalid"}}')
        node = root / "runtime/node/bin/node"
        node.parent.mkdir(parents=True)
        node.touch()
        binding = {"artifact_digest": "a" * 64, "registry_digest": "b" * 64, "config_digest": "c" * 64,
                   "manifest": str(root / "manifest.json"), "manifest_sha256": "d" * 64}
        state = {"release_id": "1" * 32, "status": "activated", "protection": binding,
                 "inventory": {"eval/samples.json": {}, "runtime/gateway/release-search-once.mjs": {}}}
        release = {**self.scope["release"],
                   "transaction": lambda _: (root, state, root, None), "root_lock": lambda _: nullcontext(),
                   "pending": Mock(), "verify": Mock(), "protection_binding": lambda _: binding}
        refusal = type("Refusal", (), {"reason": "release_consumed"})
        store = SimpleNamespace(claim_release=Mock(return_value=object()),
                                run_release_check=Mock(side_effect=lambda receipt, operation: operation()))
        package = SimpleNamespace(open_store=lambda *args, **kwargs: store, Refusal=refusal)
        patches = {"release": release, "adapter": {**self.scope["adapter"],
                   "load_package": lambda *args, **kwargs: (package, binding, root, "synthetic")},
                   "endpoint_for": lambda _: "http://127.0.0.1:8930/mcp", "verify_running_gateway": Mock(),
                   "write_evidence": Mock(return_value="a" * 64),
                   "egress_diagnostic": Mock(return_value={"status": "passed", "reason": None})}
        return state, store, patches, refusal

    def test_gateway_binding_mismatch_stops_before_claim(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state, store, patches, _ = self.release_fixture(root)
            patches["HERE"] = root / "scripts"
            release = patches["release"]
            verify = Mock(side_effect=release["ReleaseError"]("gateway manifest differs"))
            release["verify_transaction_binding"] = verify
            args = SimpleNamespace(transaction=str(root), synthetic=False)
            with patch.dict(self.scope, patches), self.assertRaises(release["ReleaseError"]):
                self.scope["check"](args, time.monotonic() + 5, {})
            verify.assert_called_once_with(root, state, root)
            store.claim_release.assert_not_called()
            store.run_release_check.assert_not_called()

    def test_running_gateway_mismatch_never_consumes_claim(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state, store, patches, _ = self.release_fixture(root)
            patches["verify_running_gateway"].side_effect = ValueError
            args = SimpleNamespace(transaction=str(root), synthetic=True, store=str(root), fixture_egress_ca=None)
            observed = {}
            with patch.dict(self.scope, patches), self.assertRaises(ValueError):
                self.scope["check"](args, time.monotonic() + 5, observed)
            patches["verify_running_gateway"].assert_called_once()
            self.assertNotIn("release_id", observed)
            store.claim_release.assert_not_called()

    def test_only_uncertain_claim_storage_keeps_the_attempt_for_read_only_audit(self):
        for reason in ("storage_error", "lock_busy", "release_consumed"):
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                state, store, patches, refusal = self.release_fixture(root)
                receipt = refusal()
                receipt.reason = reason
                store.claim_release.return_value = receipt
                patches["one_search"] = Mock(side_effect=AssertionError("unexpected dispatch"))
                output = StringIO()
                with (patch.dict(self.scope, patches),
                      patch("sys.argv", [str(CHECK), str(root), "--synthetic", "--check-egress"]),
                      patch("signal.signal"), patch("signal.setitimer"), redirect_stdout(output)):
                    self.assertEqual(self.scope["main"](), 1)
                result = json.loads(output.getvalue())
                uncertain = reason == "storage_error"
                self.assertEqual(result["status"], "unknown" if uncertain else "refused")
                self.assertEqual(result.get("release_id"), state["release_id"] if uncertain else None)
                self.assertEqual(result["reason"], reason)
                self.assertEqual(result["backend_transactions"], 0)
                store.claim_release.assert_called_once()
                store.run_release_check.assert_not_called()
                patches["one_search"].assert_not_called()
                patches["egress_diagnostic"].assert_not_called()
                patches["write_evidence"].assert_not_called()

    def test_deadline_reports_search_count_at_each_native_boundary(self):
        expired = self.scope["DeadlineExceeded"]
        for phase, expected_status, expected_count in (
            ("before_claim", "not_checked", 0),
            ("claim", "unknown", 0),
            ("before_callback", "unknown", 0),
            ("search", "unknown", None),
            ("report", "unknown", 1),
        ):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                state, store, patches, _ = self.release_fixture(root)
                search = Mock(return_value={"search": {"status": "passed"}, "payload": {}, "total_ms": 1})
                patches["one_search"] = search
                if phase == "before_claim":
                    patches["endpoint_for"] = Mock(side_effect=expired)
                elif phase == "claim":
                    store.claim_release.side_effect = expired
                elif phase == "before_callback":
                    store.run_release_check.side_effect = expired
                elif phase == "search":
                    search.side_effect = expired
                else:
                    patches["write_evidence"].side_effect = expired

                output = StringIO()
                with (patch.dict(self.scope, patches), patch("sys.argv", [str(CHECK), str(root), "--synthetic"]),
                      patch("signal.signal"), patch("signal.setitimer"), redirect_stdout(output)):
                    self.assertEqual(self.scope["main"](), 1)
                result = json.loads(output.getvalue())
                self.assertEqual(result["status"], expected_status)
                self.assertEqual(result["reason"], "deadline_exceeded")
                self.assertEqual(result["backend_transactions"], expected_count)
                self.assertEqual(result.get("release_id"), state["release_id"] if expected_status == "unknown" else None)
                self.assertGreaterEqual(result["elapsed_ms"], 0)
                self.assertEqual(search.call_count, int(phase in ("search", "report")))

    def test_client_receipt_requires_consistent_release_and_search_counts(self):
        request = {"releaseId": "1" * 32, "search": {"query": "fixture"}}
        payload = {"release_id": request["releaseId"], "query": "fixture", "backend_transactions": 1,
                   "results": [{"url": "https://example.invalid/"}]}
        search = {"status": "passed", "result_count": 1, "responsive_engine_count": 2,
                  "protection_status": "complete", "reason": None}
        passed = {"search": search, "payload": payload, "total_ms": 80}
        degraded = {**passed, "search": {**search, "status": "degraded", "result_count": 0, "reason": "empty"},
                    "payload": {**payload, "results": []}}
        refused = {"release_id": request["releaseId"], "backend_transactions": 1,
                   "search": {"status": "refused", "result_count": None, "responsive_engine_count": 0,
                              "protection_status": "refused", "reason": "operation_failed"}}
        validate = self.scope["validate_client_result"]
        for valid in (passed, degraded, refused):
            self.assertIs(validate(valid, request), valid)
        for invalid in ({"search": refused["search"]}, {**refused, "release_id": "2" * 32},
                        {**refused, "backend_transactions": True}, {**refused, "backend_transactions": 0}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate(invalid, request)
        for change in ({"payload": {**payload, "release_id": "2" * 32}}, {"payload": {**payload, "query": "other"}},
                       {"payload": {**payload, "backend_transactions": True}}, {"total_ms": 10001},
                       {"search": {**search, "result_count": 2}}, {"search": {**search, "responsive_engine_count": 1}},
                       {"search": {**search, "protection_status": "partial"}}, refused):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate({**passed, **change}, request)

    def test_ambiguous_client_receipts_never_assert_dispatch_or_start_egress(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state, _, patches, _ = self.release_fixture(root)
            args = SimpleNamespace(transaction=str(root), store=str(root), synthetic=True,
                                   fixture_egress_ca=None, check_egress=True)
            for raw, count in (
                (b'{"backend_transactions":0}', 0),
                (b'{"backend_transactions":false}', None),
                (b'{"backend_transactions":0.0}', None),
                (b'{"backend_transactions":1,"backend_transactions":0}', None),
                (b'{"backend_transactions":0,"search":{}}', None),
                (b'{"search":{"status":"passed"},"payload":{},"total_ms":1}', None),
            ):
                runner = Mock(return_value=(0, raw))
                observed = {"backend_transactions": 0}
                with (self.subTest(raw=raw), patch.dict(os.environ, {"GATEWAY_TOKEN": "fixture"}),
                      patch.dict(self.scope, {**patches, "run_bounded": runner})):
                    with self.assertRaises(ValueError):
                        self.scope["check"](args, time.monotonic() + 5, observed)
                    self.assertEqual(observed["release_id"], state["release_id"])
                    self.assertIs(observed["backend_transactions"], count)
                    runner.assert_called_once()
                    patches["write_evidence"].assert_not_called()
                    patches["egress_diagnostic"].assert_not_called()

    def test_mcp_timeout_escapes_the_native_callback_exception_handler(self):
        expired = self.scope["DeadlineExceeded"]
        for child_outcome in (Mock(side_effect=subprocess.TimeoutExpired("node", 0.5)),
                              Mock(return_value=(124, b""))):
            with self.subTest(child_outcome=child_outcome), patch.dict(self.scope, {"run_bounded": child_outcome}):
                with patch.dict("os.environ", {"GATEWAY_TOKEN": "fixture-release-token"}), self.assertRaises(expired):
                    try:
                        self.scope["one_search"]("node", "client.mjs", {}, time.monotonic() + 1)
                    except Exception as error:
                        self.fail(f"Native release callback would swallow {type(error).__name__}")
                child_outcome.assert_called_once()

    def test_interruption_during_spawn_reaps_the_new_process(self):
        spawn = subprocess._fork_exec
        for event in (signal.SIGALRM, signal.SIGTERM):
            with self.subTest(event=event):
                pid = None

                def spawn_then_interrupt(*args):
                    nonlocal pid
                    # Popen does not yet have the PID when the handler runs.
                    pid = spawn(*args)
                    os.kill(os.getpid(), event)
                    return pid

                previous = signal.signal(event, self.scope["expire"])
                try:
                    with patch.object(subprocess, "_fork_exec", spawn_then_interrupt):
                        with self.assertRaises(self.scope["DeadlineExceeded"]):
                            self.scope["run_bounded"]([sys.executable, "-c", "import time; time.sleep(5)"],
                                                      time.monotonic() + 3)
                    self.assertIsNotNone(pid)
                    self.assertIs(signal.getsignal(event), self.scope["expire"])
                    with self.assertRaises(ChildProcessError):
                        os.waitpid(pid, os.WNOHANG)
                finally:
                    signal.signal(event, previous)
                    if pid is not None:
                        try:
                            if os.waitpid(pid, os.WNOHANG)[0] == 0:
                                os.kill(pid, signal.SIGKILL)
                                os.waitpid(pid, 0)
                        except (ProcessLookupError, ChildProcessError):
                            pass

    def test_dispatch_counts_require_matching_release_and_consistent_refusal(self):
        release_id = "f" * 32
        empty = {"error": {"kind": "search_engine_pool_empty"}, "retryable": False,
                 "release_id": release_id, "backend_transactions": 0}
        native = {"version": 2, "contract": "wag.outbound.v2", "enabled": True, "status": "refused",
                  "artifact_digest": "b" * 64, "registry_digest": "a" * 64, "config_digest": "c" * 64,
                  "retryable": False, "engines": [{"engine": "bing", "category": "general", "status": "refused",
                      "reason": "engine_rate", "outcome": None, "reservations": 0, "connection_attempts": None,
                      "http_attempts": None, "result_count": None, "elapsed_s": None, "deadline_exceeded": False}]}
        refused = {**empty, "error": {"kind": "outbound_protection_refused"}, "backend_transactions": 1,
                   "outbound_protection": native}

        class Fixture(BaseHTTPRequestHandler):
            def do_POST(self):
                message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if "id" not in message:
                    self.send_response(202)
                    self.end_headers()
                    return
                if message["method"] == "initialize":
                    result = {"protocolVersion": message["params"]["protocolVersion"],
                              "capabilities": {"tools": {}}, "serverInfo": {"name": "fixture", "version": "1"}}
                else:
                    self.server.calls.append(message["method"])
                    result = {"content": [], "isError": True, "structuredContent": self.server.error}
                data = json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                for response, valid in (
                    (empty, True), ({**empty, "release_id": "b" * 32}, False),
                    ({**empty, "retryable": True}, False), ({**empty, "backend_transactions": 1}, False),
                    (refused, True), ({**refused, "release_id": "b" * 32}, False),
                    ({k: v for k, v in refused.items() if k != "release_id"}, False),
                    ({**refused, "backend_transactions": 0}, False),
                    ({**refused, "backend_transactions": True}, False),
                ):
                    with self.subTest(response=response):
                        server.calls = []
                        server.error = response
                        result = subprocess.run(["node", str(CHECK.parent.parent / "gateway/release-search-once.mjs")],
                            input=json.dumps({"endpoint": f"http://127.0.0.1:{server.server_port}/mcp",
                                "releaseId": release_id, "budgetMs": 3000, "manifestProof": "a" * 64,
                                "search": {"query": "fixture", "expected_domain": "example.invalid"}}),
                            capture_output=True, text=True, timeout=6,
                            env={**os.environ, "GATEWAY_TOKEN": "synthetic-native-mcp-acceptance-token"})
                        self.assertEqual(server.calls, ["tools/call"])
                        self.assertEqual(result.returncode, 0 if valid else 1, result.stderr)
                        if not valid:
                            self.assertEqual(result.stdout, "")
                        elif response is empty:
                            self.assertEqual(json.loads(result.stdout), {"backend_transactions": 0})
                        else:
                            receipt = self.scope["validate_client_result"](json.loads(result.stdout), {"releaseId": release_id})
                            self.assertEqual(receipt["search"]["status"], "refused")
            finally:
                server.shutdown()
                thread.join()

    def test_mcp_process_reports_deadline_separately_from_http_failure(self):
        release_response = Event()
        request_received = Event()

        class Fixture(BaseHTTPRequestHandler):
            def do_POST(self):
                request_received.set()
                if self.server.stall:
                    release_response.wait(timeout=5)
                    return
                self.send_error(403)

            def log_message(self, *_):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                client = CHECK.parent.parent / "gateway/release-search-once.mjs"
                for stall, code in ((True, 124), (False, 1)):
                    with self.subTest(stall=stall):
                        server.stall = stall
                        request_received.clear()
                        result = subprocess.run(["node", str(client)], input=json.dumps({
                            "endpoint": f"http://127.0.0.1:{server.server_port}/mcp",
                            "releaseId": "f" * 32, "budgetMs": 700, "manifestProof": "b" * 64,
                            "search": {"query": "fixture", "expected_domain": "example.invalid"},
                        }), capture_output=True, text=True, timeout=6,
                            env={**os.environ, "GATEWAY_TOKEN": "synthetic-native-mcp-acceptance-token"})
                        self.assertTrue(request_received.is_set())
                        self.assertEqual(result.returncode, code, result.stderr)
                        self.assertEqual(result.stdout, "")
                        release_response.set()
            finally:
                release_response.set()
                server.shutdown()
                thread.join()

    def test_egress_is_one_fixed_https_head_with_its_own_bounded_deadline(self):
        method = self.scope["egress_diagnostic"]
        for reply, expected in (
            ((0, b"200"), {"status": "passed", "reason": None}),
            ((0, b"302"), {"status": "degraded", "reason": "connect_failed"}),
            ((28, b"000"), {"status": "degraded", "reason": "deadline_exceeded"}),
        ):
            with self.subTest(reply=reply), patch.dict(self.scope, {"run_bounded": Mock(return_value=reply)}):
                self.assertEqual(method(time.monotonic() + 6), expected)
                runner = self.scope["run_bounded"]
                runner.assert_called_once()
                command, deadline = runner.call_args.args
                self.assertEqual(command[:2], ["/usr/bin/curl", "--disable"])
                self.assertEqual(command[-1], "https://example.com/")
                self.assertEqual(command[command.index("--proxy") + 1], "http://127.0.0.1:7895")
                self.assertIn("--head", command)
                self.assertNotIn("--location", command)
                self.assertLessEqual(deadline - time.monotonic(), 1.5)
                self.assertEqual(runner.call_args.kwargs["env"], {})
        with patch.dict(self.scope, {"run_bounded": Mock(side_effect=subprocess.TimeoutExpired("curl", 0.3))}):
            self.assertEqual(method(time.monotonic() + 0.6)["reason"], "deadline_exceeded")
            self.assertEqual(method(time.monotonic() + 0.2)["status"], "not_checked")
            self.scope["run_bounded"].assert_called_once()

    def test_partial_cooldown_receipt_diagnoses_supply_without_replay_or_egress(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state, store, patches, refusal = self.release_fixture(root)
            args = SimpleNamespace(transaction=str(root), store=str(root), synthetic=True,
                                   fixture_egress_ca=None, check_egress=True)
            search = dict(status="degraded", protection_status="partial", reason="quality_failed",
                          responsive_engine_count=1, result_count=6)
            payload = dict(query="fixture", release_id=state["release_id"], backend_transactions=1,
                           results=[{"url": "https://example.invalid/private"}] * 6,
                           outbound_protection={"engines": [
                               dict(engine="bing", status="refused", reason="cooldown"),
                               dict(engine="yandex", status="admitted", reason=None)]})
            patches["run_bounded"] = Mock(return_value=(0, json.dumps(
                dict(search=search, payload=payload, total_ms=42)).encode()))
            with patch.dict(self.scope, patches), patch.dict(os.environ, GATEWAY_TOKEN="x" * 32):
                result = self.scope["check"](args, time.monotonic() + 8, {})
                self.assertEqual(result, dict(status="recorded", search_status="degraded",
                    egress_status="not_checked", search_reason="quality_failed", protection_status="partial",
                    responsive_engine_count=1, result_count=6, cooldown_refusals=1))
                patches["run_bounded"].assert_called_once()
                patches["egress_diagnostic"].assert_not_called()
                self.assertEqual(patches["write_evidence"].call_args.args[1]["payload"], payload)

                def fail_after_callback(receipt, operation):
                    operation()
                    failure = refusal()
                    failure.reason = "storage_error"
                    return failure

                store.run_release_check.side_effect = fail_after_callback
                patches["run_bounded"].reset_mock()
                self.assertEqual(self.scope["check"](args, time.monotonic() + 8, {}),
                                 {"status": "unknown", "reason": "storage_error"})
                patches["run_bounded"].assert_called_once()
                patches["egress_diagnostic"].assert_not_called()

    def test_egress_is_opt_in_and_a_consumed_receipt_cannot_repeat_it(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            _, store, patches, refusal = self.release_fixture(root)
            outcomes = ((False, "passed", {}, "not_checked"), (True, "degraded", {}, "not_checked"),
                        (True, "passed", None, "not_checked"), (True, "passed", {}, "passed"))
            with patch.dict(self.scope, patches):
                for option, search_status, payload, expected in outcomes:
                    with self.subTest(option=option, search_status=search_status, payload=payload):
                        args = SimpleNamespace(transaction=str(root), store=str(root), synthetic=True,
                                               fixture_egress_ca=None, check_egress=option)
                        search = Mock(return_value={"search": {"status": search_status}, "payload": payload, "total_ms": 1})
                        if search_status == "degraded":
                            search.return_value["search"].update(reason="empty", protection_status="complete",
                                                                 result_count=0, responsive_engine_count=2)
                        with patch.dict(self.scope, {"one_search": search}):
                            result = self.scope["check"](args, time.monotonic() + 8, {})
                            self.assertEqual(result["egress_status"], expected)
                            search.assert_called_once()
                store.claim_release.return_value = refusal()
                with patch.dict(self.scope, {"one_search": Mock(side_effect=AssertionError("replayed search"))}):
                    result = self.scope["check"](args, time.monotonic() + 8, {})
                    self.assertEqual(result, {"status": "refused", "reason": "release_consumed"})
                patches["egress_diagnostic"].assert_called_once()


if __name__ == "__main__":
    unittest.main()
