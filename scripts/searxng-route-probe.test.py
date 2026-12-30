"""Offline seam acceptance; never requests a public engine."""
import asyncio
import copy
import importlib.util
import os
import subprocess
import socket
import json
import io
from contextlib import redirect_stdout
import time
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]


def helper():
    spec = importlib.util.spec_from_file_location("route_probe", ROOT / "scripts/searxng-route-probe.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CandidateTests(unittest.TestCase):
    def test_category_defaults_only_apply_to_absent_unconfigured_keys(self):
        probe = helper()
        module = SimpleNamespace(categories=["general", "web"])
        entry = {"name": "bing"}
        result = probe.resolve_categories(entry, {}, module)
        self.assertEqual(result["categories"], ["general", "web"])
        result["categories"].append("news")
        self.assertEqual(module.categories, ["general", "web"])
        self.assertNotIn("categories", entry)
        for categories in ([], ["news"]):
            explicit = dict(entry, categories=categories)
            self.assertEqual(probe.resolve_categories(explicit, {}, module), explicit)
        for malformed in (None, "general", [None], [""]):
            with self.assertRaisesRegex(probe.ProbeError, "settings_unresolved"):
                probe.resolve_categories(dict(entry, categories=malformed), {}, module)
        with self.assertRaisesRegex(probe.ProbeError, "settings_unresolved"):
            probe.resolve_categories(entry, {"categories": ["news"]}, module)
        with self.assertRaisesRegex(probe.ProbeError, "settings_unresolved"):
            probe.resolve_categories(entry, {}, SimpleNamespace(categories=[]))

    def test_candidate_only_changes_existing_enabled_domestic_engine(self):
        probe = helper()
        base = {"engines": [{"name": "quark", "disabled": False},
                            {"name": "chinaso news", "disabled": True},
                            {"name": "bing", "disabled": False}],
                "outgoing": {"request_timeout": 3, "max_request_timeout": 3}}
        original = copy.deepcopy(base)
        template = {"engines": [{"name": "quark", "proxies": {}},
                                {"name": "chinaso news", "proxies": {}}]}
        result = probe.generate_candidate(base, template)
        self.assertEqual(result["overlay"], {"engines": [{"name": "quark", "proxies": {}}]})
        self.assertEqual(result["changes"][1]["reason"], "disabled")
        self.assertEqual(base, original)
        absent = probe.generate_candidate({"engines": []}, template)
        self.assertEqual(absent["overlay"], {"engines": []})

    def test_explicit_proxy_choices_are_not_changed_or_misreported(self):
        probe = helper()
        template = {"engines": [{"name": n, "proxies": {}} for n in probe.DOMESTIC]}
        for field in ({"proxies": {"all://": "http://dummy-secret@localhost:9"}},
                      {"proxies": {}}, {"proxies": None},
                      {"network": {"proxies": {}}}, {"network": "operator-network"}):
            with self.subTest(field=field):
                result = probe.generate_candidate({"engines": [{"name": "quark", "disabled": False, **field}]}, template)
                self.assertEqual(result["overlay"], {"engines": []})
                self.assertEqual(result["changes"][0]["status"], "not_changed")
                self.assertNotIn("dummy-secret", str(result))

    def test_candidate_rejects_ambiguous_settings_and_input_drift(self):
        probe = helper()
        template = {"engines": [{"name": n, "proxies": {}} for n in probe.DOMESTIC]}
        for base in ({"engines": [{"name": "quark"}]},
                     {"use_default_settings": True, "engines": []},
                     {"engines": [{"name": "quark", "disabled": "false"}]},
                     {"engines": [{"name": "quark", "disabled": False}] * 2}):
            with self.assertRaises(probe.ProbeError):
                probe.generate_candidate(base, template)
        base = {"engines": [{"name": "quark", "disabled": False}], "outgoing": {"request_timeout": 3}}
        proposal = probe.generate_candidate(base, template)
        merged = probe.validate_candidate(base, proposal, template)
        self.assertEqual(merged["outgoing"], base["outgoing"])
        self.assertEqual(probe.generate_candidate(merged, template)["overlay"], {"engines": []})
        with self.assertRaises(probe.ProbeError):
            probe.validate_candidate({"engines": []}, proposal, template)

    def test_inactive_or_malformed_network_entries_never_become_candidate_routes(self):
        probe = helper()
        template = {"engines": [{"name": n, "proxies": {}} for n in probe.DOMESTIC]}
        result = probe.generate_candidate({"engines": [{"name": "chinaso news", "disabled": False, "inactive": True}]}, template)
        self.assertEqual(result["overlay"], {"engines": []})
        self.assertEqual(result["changes"][1]["reason"], "inactive")
        for field in ({"network": []}, {"network": 9}, {"proxies": "bad"}):
            with self.assertRaises(probe.ProbeError):
                probe.generate_candidate({"engines": [{"name": "quark", "disabled": False, **field}]}, template)

    def test_network_mapping_without_proxies_is_not_falsely_reported_direct(self):
        probe = helper()
        template = {"engines": [{"name": n, "proxies": {}} for n in probe.DOMESTIC]}
        settings = {"engines": [{"name": "quark", "disabled": False, "network": {"retries": 0}}]}
        result = probe.generate_candidate(settings, template)
        self.assertEqual(result["overlay"], {"engines": []})
        self.assertEqual(result["changes"][0]["reason"], "operator_choice")

    def test_global_proxy_inheritance_generates_direct_override(self):
        probe = helper()
        template = {"engines": [{"name": n, "proxies": {}} for n in probe.DOMESTIC]}
        base = {"outgoing": {"proxies": {"all://": ["http://proxy.invalid:7890"]}},
                "engines": [{"name": "chinaso news", "engine": "chinaso", "disabled": False,
                             "inactive": False}]}
        proposal = probe.generate_candidate(base, template)
        self.assertEqual(proposal["overlay"], {"engines": [{"name": "chinaso news", "proxies": {}}]})
        merged = probe.validate_candidate(base, proposal, template)
        self.assertEqual(merged["engines"][0]["proxies"], {})

    def test_probe_arms_use_only_the_reviewed_proxy_map(self):
        probe = helper()
        proxy = "http://proxy.invalid:7890"
        transport = probe.OneSendTransport({"https://": proxy, "all://": "http://fallback.invalid:8123"})
        transport.loop = None
        transport.httpx = SimpleNamespace(Headers=dict, AsyncClient=Mock(), TimeoutException=TimeoutError, HTTPError=OSError)
        context = SimpleNamespace(run_async=lambda exchange, loop: asyncio.run(exchange()))
        name = "chinaso news"
        request = {"method": "GET", "url": f"https://{probe.ENGINE_HOSTS[name]}/"}
        override = {"all://": "http://operator.invalid:8123"}
        for fields in ({"proxies": {}}, {"proxies": None}, {"proxies": override},
                       {"network": {"proxies": override}}, {"network": "custom"}, {}):
            runtime = SimpleNamespace(entry={"name": name, **fields}, package=probe)
            for arm, expected in (("direct", None), ("proxy", proxy)):
                with self.subTest(fields=fields, arm=arm):
                    transport.transport = Mock(side_effect=RuntimeError("stop before network"))
                    with self.assertRaisesRegex(RuntimeError, "stop before network"):
                        transport.send(context, request, runtime, arm)
                    transport.transport.assert_called_once_with(proxy=expected)


def plan(*engines):
    return [{"engine": name, "case": "general", "sample": 1} for name in engines]


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.probe = helper()

    def test_pair_reuses_request_and_counts_native_rows(self):
        probe = self.probe
        builds, requests, reports = [], [], []

        class Runtime:
            package = SimpleNamespace(Refusal=type("Refusal", (), {}))
            entry = {"name": "bing"}

            def build(self, case):
                builds.append(case)
                return {"cookies": {"nonce": "one"}}

            def parse(self, response, request):
                self.assertion(response, request)
                return ["fixture"]

            def assertion(self, response, request):
                if response != "response" or request["cookies"]["nonce"] != "mutated in transport":
                    raise AssertionError("native response was separated from its request")

        class Store:
            def run_engine(self, name, *, caller, deadline_mono, build, send, parse):
                self_test.assertEqual((name, caller), ("bing", "probe"))
                self_test.assertLessEqual(deadline_mono - time.monotonic(), 3.0)
                request = build()
                self_test.assertEqual(parse(send(self, request)), ["fixture"])
                rows = 1 if len(requests) == 1 else 2
                return SimpleNamespace(outcome="ok", reservations=rows, connection_attempts=1,
                                       http_attempts=rows, elapsed_s=0.02, deadline_exceeded=False, result_count=1)

        class Transport:
            def send(self, context, request, runtime, arm):
                self_test.assertIs(context, store)
                requests.append((arm, copy.deepcopy(request)))
                request["cookies"]["nonce"] = "mutated in transport"
                return "response"

        self_test, store = self, Store()
        probe.run_probe(plan("bing"), {"bing": Runtime()}, store, Transport(), lambda *record: reports.append(record))
        self.assertEqual(builds, ["general"])
        self.assertEqual(requests, [(arm, {"cookies": {"nonce": "one"}}) for arm in ("direct", "proxy")])
        samples = [entry[1] for entry in reports if entry[0] == "result"]
        self.assertEqual([sample["http_attempts"] for sample in samples], [1, 2])
        for sample in samples:
            self.assertRegex(sample["started_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$")
        self.assertNotIn("nonce", str(samples))

    def test_native_unknown_connection_count_stays_unknown_and_stops_probe(self):
        probe = self.probe
        outcome = SimpleNamespace(outcome="error", reservations=1, connection_attempts=None, http_attempts=None,
                                  elapsed_s=0.02, deadline_exceeded=False, result_count=None)
        store = SimpleNamespace(run_engine=lambda *args, **kwargs: outcome)
        runtime = SimpleNamespace(build=lambda case: {}, entry={"name": "bing"},
                                  package=SimpleNamespace(Refusal=type("Refusal", (), {})))
        reports = []
        probe.run_probe(plan("bing"), {"bing": runtime}, store, None, lambda *record: reports.append(record))
        direct, proxy = [entry[1] for entry in reports if entry[0] == "result"]
        self.assertTrue(direct["reserved"])
        self.assertEqual(direct["reservations"], 1)
        self.assertIsNone(direct["attempted"])
        self.assertIsNone(direct["http_attempts"])
        self.assertEqual(proxy["status"], "aborted")

    def test_native_refusal_stops_both_routes_and_remaining_engines(self):
        class Refusal:
            def __init__(self, reason):
                self.reason = reason

        for reason in ("lock_busy", "engine_rate", "domestic_rate", "operator_hold",
                       "provenance_error", "future_refusal"):
            with self.subTest(reason=reason):
                invoked, reports = [], []
                def refuse(name, **kwargs):
                    invoked.append(name)
                    return Refusal(reason)
                runtimes = {name: SimpleNamespace(build=lambda case: {}, entry={"name": name},
                            package=SimpleNamespace(Refusal=Refusal)) for name in ("bing", "yandex")}
                self.probe.run_probe(plan("bing", "yandex"), runtimes, SimpleNamespace(run_engine=refuse),
                                     None, lambda *record: reports.append(record))
                self.assertEqual(invoked, ["bing"])
                samples = [item[1] for item in reports if item[0] == "result"]
                self.assertEqual([s["status"] for s in samples], [reason] + ["aborted"] * 3)
                self.assertTrue(all(s["attempted"] is False for s in samples))

    def test_challenge_skips_second_arm_and_unknown_does_not_become_known_zero(self):
        probe = self.probe
        for status in ("access_denied", "rate_limited", "captcha", "challenge_unknown", "unfinished_attempt"):
            with self.subTest(status=status):
                runtime = SimpleNamespace(build=lambda case: {"cookies": {}}, entry={"name": "bing"})
                known = status != "unfinished_attempt"
                reports = []
                with patch.object(probe, "attempt_arm", return_value={
                    "status": status, "attempted": True if known else None, "reserved": True if known else None,
                }) as attempt:
                    probe.run_probe(plan("bing", "quark"), {"bing": runtime, "quark": runtime}, None, None,
                                    lambda *entry: reports.append(entry))
                    self.assertEqual(attempt.call_count, 1)
                samples = [entry[1] for entry in reports if entry[0] == "result"]
                report = probe.summarize(plan("bing", "quark"), samples)
                self.assertEqual(report["counts"]["unknown"], int(not known))
                self.assertEqual(samples[1]["status"], "cooldown" if known else "aborted")

    def test_helpers_cannot_resolve_or_connect(self):
        probe = self.probe
        runtime = probe.EngineRuntime(None, SimpleNamespace(request=lambda query, params: socket.getaddrinfo("127.0.0.1", 80)),
                                      {"categories": ["general"]}, {})
        with self.assertRaisesRegex(probe.ProbeError, "helper_network_refused"):
            runtime.build("general")

    def test_wrong_host_and_method_cannot_reach_native_socket(self):
        probe = self.probe
        runtime = SimpleNamespace(entry={"name": "bing"}, package=SimpleNamespace(EngineFailure=probe.ProbeError))
        context = SimpleNamespace(run_async=Mock(side_effect=AssertionError("transport invoked")))
        transport = probe.OneSendTransport({"all://": "http://127.0.0.1:9"})
        for request in ({"url": "https://example.invalid/", "method": "GET"},
                        {"url": "https://www.bing.com/", "method": "POST"}):
            with self.assertRaisesRegex(probe.ProbeError, "request_refused"):
                transport.send(context, request, runtime, "direct")
        context.run_async.assert_not_called()

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux fork watchdog")
    def test_worker_drops_inherited_lock_descriptors_before_loading_the_adapter(self):
        import fcntl

        with tempfile.NamedTemporaryFile() as parent, open(parent.name, "rb") as independent:
            fcntl.flock(parent, fcntl.LOCK_EX | fcntl.LOCK_NB)
            high = fcntl.fcntl(parent, fcntl.F_DUPFD_CLOEXEC, 64)
            try:
                def inspect(writer, args, items, **kwargs):
                    if any(not os.path.samestat(os.fstat(fd), os.stat(os.devnull)) for fd in (0, 1, 2)):
                        writer.send_bytes(b'["error","inherited_stdio"]')
                        return
                    for fd in (parent.fileno(), high):
                        try:
                            os.fstat(fd)
                        except OSError:
                            continue
                        writer.send_bytes(b'["error","inherited"]')
                        return
                    writer.send_bytes(b'["error","isolated"]')

                with patch.object(self.probe, "probe_worker", inspect):
                    report = self.probe.watch_probe(None, plan("bing"))
                self.assertEqual(report["status"], "isolated")
                self.assertEqual(os.fstat(high).st_ino, os.fstat(parent.fileno()).st_ino)
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(independent, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(high)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux fork watchdog")
    def test_report_pipe_cannot_alias_a_closed_standard_stream(self):
        code = """
import os, runpy, sys
probe = runpy.run_path(sys.argv[1])
watch = probe["watch_probe"]
def unexpected(*args, **kwargs):
    raise AssertionError("must reject before fork")
os.fork = unexpected
for fd in map(int, sys.argv[2:]):
    os.close(fd)
report = watch(None, probe["corpus_pair"]("bing", "q002"))
sys.exit(0 if report["status"] == "runtime_contaminated" and report["counts"]["actual_attempted"] == 0 else 1)
"""
        for fds in (("0", "1"), ("0", "2"), ("1", "2")):
            with self.subTest(fds=fds):
                subprocess.run([sys.executable, "-I", "-B", "-c", code, self.probe.__file__, *fds],
                               stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=10)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux fork watchdog")
    def test_descriptor_isolation_failure_stops_before_worker_start(self):
        def unexpected(writer, args, items, **kwargs):
            writer.send_bytes(b'["error","unexpected_worker"]')

        with patch.object(self.probe, "probe_worker", unexpected), \
                patch.object(os, "listdir", side_effect=PermissionError("unavailable")):
            report = self.probe.watch_probe(None, plan("bing"))
        self.assertEqual(report["status"], "runtime_contaminated")
        self.assertEqual(report["counts"], {"planned": 2, "reserved": 0, "actual_attempted": 0,
                                            "skipped": 2, "unknown": 0})

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux fork watchdog")
    def test_watchdog_preserves_completed_sample_and_marks_in_flight_arm_unknown(self):
        probe = self.probe

        def stuck(writer, args, items, **kwargs):
            writer.send_bytes(json.dumps(["result", probe.sample_record(items[0], "direct", "ok",
                                                                         reserved=True, attempted=True)]).encode())
            writer.send_bytes(json.dumps(["arm", 0, "proxy", time.monotonic() + 0.08]).encode())
            time.sleep(10)

        with patch.object(probe, "probe_worker", stuck):
            report = probe.watch_probe(None, plan("bing", "quark"))
        self.assertEqual(report["status"], "unfinished_attempt")
        self.assertEqual(report["counts"], {"planned": 4, "reserved": 1, "actual_attempted": 1, "skipped": 2, "unknown": 1})
        self.assertEqual([sample["status"] for sample in report["samples"]],
                         ["ok", "unfinished_attempt", "unfinished_attempt", "unfinished_attempt"])


class BaselinePlanTests(unittest.TestCase):
    def test_installed_cli_can_read_the_deployed_frozen_baseline_without_search(self):
        script = ROOT / "scripts/searxng-route-probe.py"
        result = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(script), "baseline-plan", "--query-id", "q008"],
            capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertEqual(plan["corpus_sha256"], helper().BASELINE_CORPUS_SHA256)
        self.assertEqual(plan["queries"], [
            {"id": "q008", "type": "general", "native_case": "general",
             "reference_date": None, "requires_publisher_proof": False},
        ])

    def test_single_corpus_pair_has_stable_identity_on_refusal(self):
        script = ROOT / "scripts/searxng-route-probe.py"
        with tempfile.TemporaryDirectory() as folder:
            args = [sys.executable, str(script), "probe", "--isolated-dir", folder,
                    "--settings", "absent", "--manifest", "absent", "--manifest-digest", "0" * 64,
                    "--proxy-map", "absent", "--authorized-live", "--baseline-pair", "bing"]
            for suffix, reason in ((["q026"], "unsafe_interpreter"), (["q043"], "unsupported_historical_date"),
                                   (["q051"], "baseline_query_invalid"), (["q001", "--samples", "1"], "arguments_invalid")):
                result = subprocess.run([*args, *suffix], capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                report = json.loads(result.stdout)
                self.assertEqual(report["status"], reason)
                if reason == "unsafe_interpreter":
                    self.assertEqual(report["counts"]["skipped"], 2)
                    self.assertEqual([row["query_id"] for row in report["samples"]], ["q026", "q026"])
                    self.assertEqual(report["corpus_sha256"], helper().BASELINE_CORPUS_SHA256)

    def test_preflight_refusal_is_written_to_the_requested_report(self):
        script = ROOT / "scripts/searxng-route-probe.py"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            common = [sys.executable, "-I", "-S", "-B", str(script), "probe",
                      "--isolated-dir", str(root), "--settings", str(root / "settings.yml"),
                      "--manifest", str(root / "manifest.json"), "--manifest-digest", "0" * 64,
                      "--proxy-map", str(root / "proxies.yml"), "--authorized-live"]
            for name, extra, expected in (
                ("refused.json", ["--baseline-pair", "bing", "q051"], "baseline_query_invalid"),
                ("arguments.json", ["--baseline-pair", "bing", "q008", "--samples", "1"], "arguments_invalid"),
            ):
                output = root / name
                result = subprocess.run([*common, *extra, "--output", str(output)],
                                        capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertEqual(json.loads(output.read_text()), {"status": expected, "partial": True})

    def test_missing_frozen_corpus_is_written_as_a_sanitized_preflight_report(self):
        probe = helper()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            output = root / "input-error.json"
            probe.BASELINE_CORPUS = Path("missing-frozen-corpus.json")
            args = ["probe", "--isolated-dir", str(root), "--settings", str(root / "settings.yml"),
                    "--manifest", str(root / "manifest.json"), "--manifest-digest", "0" * 64,
                    "--proxy-map", str(root / "proxies.yml"), "--authorized-live",
                    "--baseline-pair", "bing", "q008", "--output", str(output)]
            self.assertEqual(probe.main(args), 2)
            self.assertEqual(json.loads(output.read_text()), {
                "status": "input_or_storage_error", "partial": True,
            })

    def test_offline_plan_accounts_for_the_frozen_queries_and_keeps_publisher_dates(self):
        probe = helper()
        root = Path(__file__).resolve().parents[1]
        installed_corpus = root / probe.BASELINE_CORPUS
        report_corpus = root / "reports/spec82-p0-baseline-20261028/test-queries.json"
        self.assertEqual(installed_corpus.read_bytes(), report_corpus.read_bytes())
        raw = installed_corpus.read_bytes()
        result = probe.baseline_plan(raw, [])
        self.assertEqual(result["mode"], "offline")
        self.assertEqual(result["coverage"], {"selected": 50, "native_category_queries": 40,
                                             "historical_date_queries": 10})
        self.assertEqual(result["design_reservation_ceiling"], {"per_engine": 120, "total": 480})
        subset = probe.baseline_plan(raw, ["q043", "q026"])
        self.assertEqual(subset["queries"], [
            {"id": "q026", "type": "news", "native_case": "news", "reference_date": None,
             "requires_publisher_proof": False},
            {"id": "q043", "type": "strict_day", "native_case": None, "reference_date": "2026-10-27",
             "requires_publisher_proof": True},
        ])
        for ids in (["q026", "q026"], ["q051"]):
            with self.subTest(ids=ids), self.assertRaises(probe.ProbeError):
                probe.baseline_plan(raw, ids)
        with self.assertRaisesRegex(probe.ProbeError, "baseline_corpus_mismatch"):
            probe.baseline_plan(raw + b" ", [])


class CliTests(unittest.TestCase):
    def test_cli_generates_only_new_isolated_candidate_and_rejects_ledger_override(self):
        script = ROOT / "scripts/searxng-route-probe.py"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            settings = root / "isolated.yml"
            settings.write_text("engines:\n  - name: quark\n    disabled: false\n")
            output = root / "candidate.json"
            args = [sys.executable, str(script), "candidate", "--isolated-dir", folder,
                    "--settings", str(settings), "--output", str(output)]
            result = subprocess.run(args, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(output.read_text())["overlay"], {"engines": [{"name": "quark", "proxies": {}}]})
            original = output.read_bytes()
            result = subprocess.run(args, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(output.read_bytes(), original)
            result = subprocess.run([sys.executable, str(script), "probe", "--ledger", "SECRET"], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("SECRET", result.stdout + result.stderr)
            self.assertEqual(json.loads(result.stdout)["status"], "arguments_invalid")

    def test_initialize_is_typed_and_alternative_store_is_rejected(self):
        script = ROOT / "scripts/searxng-route-probe.py"
        for args in (["init-ledger"], ["--initialize"], ["probe", "--initialize"]):
            result = subprocess.run([sys.executable, "-I", "-S", "-B", str(script), *args],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stdout), {"status": "initialization_refused", "partial": True,
                                                        "action": "use_controlled_wag_protection_migration"})

    def test_unavailable_artifact_preserves_plan_and_zero_sends(self):
        script = ROOT / "scripts/searxng-route-probe.py"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            args = [str(script), "probe", "--isolated-dir", folder, "--settings", str(root / "settings.yml"),
                    "--proxy-map", str(root / "proxies.yml"), "--manifest", str(root / "missing-manifest.json"),
                    "--manifest-digest", "0" * 64, "--authorized-live"]
            result = subprocess.run([sys.executable, "-I", "-S", "-B", *args], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["counts"], {"planned": 24, "reserved": 0, "actual_attempted": 0,
                                            "skipped": 24, "unknown": 0})
        self.assertTrue(report["partial"])
        self.assertNotIn(folder, result.stdout + result.stderr)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux production path check")
    def test_wrong_manifest_digest_is_rejected_before_loading_code(self):
        script = ROOT / "scripts/searxng-route-probe.py"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            manifest = root / "manifest.json"
            manifest.write_text("{}")
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(script), "probe", "--isolated-dir", str(root),
                 "--settings", str(root / "unused.yml"), "--proxy-map", str(root / "unused-proxies.yml"),
                 "--manifest", str(manifest), "--manifest-digest", "0" * 64, "--authorized-live"],
                capture_output=True, text=True,
            )
        self.assertEqual(result.returncode, 2, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "provenance_error")
        self.assertEqual(report["counts"]["actual_attempted"], 0)

    def test_report_output_collision_keeps_actual_counts_and_existing_file(self):
        probe = helper()
        report = {"mode": "offline_mock", "partial": False, "counts": {"planned": 2, "reserved": 2, "actual_attempted": 2, "skipped": 0}}
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "report.json"
            target.write_text("existing")
            captured = io.StringIO()
            with redirect_stdout(captured):
                self.assertEqual(probe.emit_report(report, target), 2)
            recovered = json.loads(captured.getvalue())
            self.assertEqual(recovered["counts"]["actual_attempted"], 2)
            self.assertTrue(recovered["partial"])
            self.assertEqual(target.read_text(), "existing")


@unittest.skipUnless(os.environ.get("WAG_ROUTE_ARTIFACT"), "separate native artifact gate")
class NativeParserTests(unittest.TestCase):
    def test_approved_native_parsers_and_denial_classification(self):
        probe = helper()
        manifest_path = Path(os.environ["WAG_ROUTE_ARTIFACT"])
        root = json.loads(manifest_path.read_text())["root"]
        package, manifest, _, _ = probe.load_adapter().load_package(
            SimpleNamespace(manifest=str(manifest_path), root=root, synthetic=True))
        check_native_parsers(self, probe, package, manifest)


def check_native_parsers(self, probe, package, manifest):
    fixtures = {
        "quark": (
            'general', '<script type="application/json" id="s-data-1" data-used-by="hydrate">'
            '{"data":{"initialData":{"title":{"content":"<b>中国</b>"},"source":{"url":"https://example.invalid/"},'
            '"summary":{"content":"政策"}}},"extraData":{"sc":"addition"}}</script>',
        ),
        "chinaso news": ('news-day', '{"data":{"data":[{"title":"<b>中国</b>","url":"https://example.invalid/",'
                                     '"snippet":"新闻"}]}}'),
        "bing": ('general', '<ol id="b_results"><li class="b_algo"><h2><a href="https://example.invalid/">中国'
                            '</a></h2><p>政策</p></li></ol>'),
        "yandex": ('general', '<li class="serp-item"><h3 class="b-serp-item__title">'
                               '<a class="b-serp-item__title-link" href="https://example.invalid/">'
                               '<span>中国</span></a></h3><div class="b-serp-item__content">'
                               '<div class="b-serp-item__text">政策</div></div></li>'),
    }
    with probe.native_settings(manifest), probe.no_network():
        import httpx

        for name, (case, text) in fixtures.items():
            with self.subTest(name=name):
                entry = {
                    "name": name, "engine": probe.ENGINE_MODULES[name], "disabled": False,
                    "categories": ["news" if name == "chinaso news" else "general"],
                }
                if name == "bing" and "categories" not in next(
                        item for item in manifest["registry"] if item["engine"] == name
                )["profile"].get("settings", {}):
                    del entry["categories"]
                result = probe.load_engine(package, manifest, entry)
                params = result.build(case)
                request = httpx.Request("GET", params["url"])
                response = probe.parser_response(200, text=text, request=request)
                self.assertEqual(len(result.parse(response, params)), 1)
                self.assertEqual(result.provenance["artifact_digest"], manifest["artifact_digest"])
                for code, outcome, headers in (
                    (403, "access_denied", {}), (429, "rate_limited", {}),
                    (200, "challenge_unknown", {"cf-mitigated": "challenge"}),
                ):
                    response = probe.parser_response(code, text=text, request=request, headers=headers)
                    with self.assertRaisesRegex(package.EngineFailure, outcome):
                        result.parse(response, params)


if __name__ == "__main__":
    unittest.main()
