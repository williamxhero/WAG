"""Offline regression checks for the installed native artifact comparison."""

import base64
import hashlib
import json
import math
import os
from pathlib import Path
import runpy
import sqlite3
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch
import zipfile


checks = runpy.run_path(str(Path(__file__).with_name("spec103-wheel.py")))
verify = checks["verify_wheel"]


class ReceiptTests(unittest.TestCase):
    def test_chinaso_parser_review_preserves_other_engine_sources(self):
        config = Path(__file__).resolve().parents[1] / "config" / "searxng"

        def read(name):
            return json.loads((config / name).read_bytes())

        sources = read("chinaso-utc-review.json")["sources"]
        for name in ("fynd", "sina", "kozmonavt", "500px"):
            change = read(name + "-additions.json")
            for entry in change["additions"]:
                sources[entry["module"]] = entry["source_digest"]
            for engine, update in change.get("source_updates", {}).items():
                module = "chinaso" if engine == "chinaso news" else engine
                self.assertEqual(sources[module], update["previous"])
                sources[module] = update["replacement"]
        review = read("chinaso-parser-review.json")
        self.assertEqual(review["fork_commit"], "196b79ce1e717ede8bc953588a9c94a706f865b3")
        self.assertEqual(review["baseline_registry_digest"],
                         "93b7a41e24f83aafdabee08aa959cf0533c462eeddffb08dac294062a45a1436")
        self.assertEqual(review["sources"], dict(sources,
                         chinaso="09562fe39a17edd041f22f04b790fbf85f62a4e282b9344dfa54141fd3243cfa"))

    def test_news_review_covers_the_registered_modules(self):
        config = Path(__file__).resolve().parents[1] / "config" / "searxng"
        def read(name):
            return json.loads((config / name).read_bytes())

        pin = read("image-ci-artifact.json")
        previous = read("news-engine-review.json")
        review = read("chinaso-utc-review.json")
        self.assertEqual(review["sources"], dict(previous["sources"],
                         chinaso="10883ab07a188195f1c9ff4057c2510e431af09b1df2d1bf8bce3196b180870d"))
        self.assertTrue(checks["settles_body_timeout"](pin))
        transport = read("pre-send-review.json")
        self.assertEqual(read("cleanup-review.json"), dict(transport, fork_commit="9d36f95a3142057da4abbd8654f9936e3492ea65"))
        self.assertEqual(transport["sources"], review["sources"])
        self.assertEqual(transport["baseline_registry_digest"],
                         "b1044adafe0fa9e848bb717e29911c19e390917506b29ecd85926deb04ff1fbc")
        modules = {row["module"] for row in read("protection-artifact.json")["registry"]}
        for group in ("image", "web", "so", "general"):
            modules.update(row["module"] for row in read(group + "-additions.json")["additions"])
        self.assertEqual(set(review["sources"]), modules)
        self.assertEqual(review["sources"]["google_news"],
                         "09d89f5a4becf534eb4c14fff10ce8a73a6ad73616254b2e740aa061bff613df")

    def test_quark_floor_matches_the_stored_deadline_without_subtractive_roundoff(self):
        gate = runpy.run_path(str(Path(__file__).with_name("spec103-native-acceptance.py")))["quark_floor_seconds"]
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE pauses(engine TEXT, strikes INTEGER, until REAL)")
        db.execute("CREATE TABLE attempts(engine TEXT, outcome TEXT, finished_mono REAL)")
        with self.assertRaisesRegex(RuntimeError, "one Quark"):
            gate(db)
        db.execute("INSERT INTO attempts VALUES ('quark', 'captcha', NULL)")
        db.execute("INSERT INTO pauses VALUES ('quark', 1, NULL)")
        for finished in (7000.123456789, 3600.1, 1000.0):
            until = finished + 1800
            db.execute("UPDATE attempts SET finished_mono=?", (finished,))
            db.execute("UPDATE pauses SET until=?", (until,))
            if finished == 7000.123456789:
                duration, = db.execute("SELECT until - finished_mono FROM pauses JOIN attempts USING(engine)").fetchone()
                self.assertLess(duration, 1800)
            self.assertEqual(gate(db), 1800)
            for wrong in (math.nextafter(until, -math.inf), math.nextafter(until, math.inf),
                          finished + 900, math.inf, None):
                db.execute("UPDATE pauses SET until=?", (wrong,))
                with self.assertRaisesRegex(RuntimeError, "deadline"):
                    gate(db)
        db.execute("UPDATE pauses SET strikes=2,until=2800")
        with self.assertRaisesRegex(RuntimeError, "first strike"):
            gate(db)
        db.execute("UPDATE pauses SET strikes=1")
        db.execute("INSERT INTO attempts SELECT * FROM attempts")
        with self.assertRaisesRegex(RuntimeError, "one Quark"):
            gate(db)

    def stage_pin(self, stage, profile):
        pin = checks["ci_pin"](profile)
        wheel = stage / "wheels/fixture.whl"
        wheel.parent.mkdir()
        with zipfile.ZipFile(wheel, "w") as archive:
            archive.writestr("wag_protection/ledger.py", b"fixture ledger")
            archive.writestr("wag_protection/__init__.py", b"")
            archive.writestr("fixture.dist-info/RECORD", b"original")
        pin["wheel_sha256"] = hashlib.sha256(wheel.read_bytes()).hexdigest()
        self.enterContext(patch.dict(checks["verify_receipts"].__globals__, ci_pin=lambda name: pin))
        return pin

    def write_held_fixture(self, stage, common, pin):
        runtime = checks["runtime_identity"]()
        cases = [dict(caller=caller, outcome="confirmed", reason=None, attempts=2, audit_rows=2, recoveries=1, pauses=1,
                      holds_retained=True, maintenance_calls=1) for caller in ("native_search", "probe")]
        cases.append(dict(caller=None, outcome="refused", reason="no_unfinished_attempt",
                          attempts=0, audit_rows=0, recoveries=0, pauses=0,
                          holds_retained=True, maintenance_calls=1))
        held = {**runtime, "wag_commit": common["wag_commit"], "fork_commit": pin["fork_commit"],
                "wheel_sha256": pin["wheel_sha256"], "dependency_lock_sha256": pin["dependency_lock_sha256"],
                "fork_tree": pin["fork_tree"], "verified_wheel_files": 2,
                "ledger_sha256": hashlib.sha256(b"fixture ledger").hexdigest(),
                "schema": "wag.spec103.held-recovery.v1", "synthetic": True, "cases": cases}
        (stage / "held-recovery.json").write_text(json.dumps(held))

    def test_expiry_diagnostic_observes_the_installed_clock_decision_without_changing_the_store(self):
        fixture = runpy.run_path(str(Path(__file__).with_name("spec103-native-ledger-acceptance-test.py")))
        previous = {"wall": 1100.0, "mono": 100.0, "boot": "private-boot-value"}
        sample = {"wall": 4702.75, "mono": 3700.25, "boot": previous["boot"]}
        ledger = ModuleType("wag_protection.ledger")
        ledger._clock = lambda: sample
        decisions = []

        def matches(before, after):
            self.assertEqual((before, after), (previous, sample))
            decisions.append(True)
            return False

        ledger._clock_matches = matches
        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, {"wag_protection.ledger": ledger}):
            path = Path(directory) / "fixture.sqlite"
            db = sqlite3.connect(path)
            try:
                db.execute("CREATE TABLE state(checkpoint TEXT)")
                db.execute("INSERT INTO state VALUES (?)", (json.dumps(previous),))
                db.execute("CREATE TABLE poison(reason TEXT)")
                db.executemany("INSERT INTO poison VALUES (?)", [("clock_error",), ("other",)])
                db.commit()
            finally:
                db.close()
            before = path.read_bytes()
            result = fixture["expiry_clock_observation"](path)
            self.assertEqual(result, dict(same_boot=True, wall_seconds=3602.75, monotonic_seconds=3600.25,
                                          difference_seconds=2.5, clock_matches=False, clock_error_rows=1))
            self.assertEqual(decisions, [True])
            self.assertNotIn(previous["boot"], json.dumps(result))
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_candidate_checks_require_matching_claim_receipt(self):
        self.check_candidate_receipt("claim")

    def test_image_release_requires_its_own_matching_claim_receipt(self):
        self.assertNotEqual(checks["ci_pin"]("image")["fork_commit"], checks["ci_pin"]("claim")["fork_commit"])
        self.check_candidate_receipt("image")

    def check_candidate_receipt(self, profile):
        with self.assertRaises(ValueError):
            checks["ci_pin"]("../native")
        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory)
            pin = self.stage_pin(stage, profile)
            version = ".".join(checks["runtime_identity"]()["python"].split(".")[:2])
            cross = stage / f"wag-native-cross-uid.test/runtime/lib/python{version}/site-packages"
            common = {**checks["runtime_identity"](), "wag_commit": "a" * 40, "verified_wheel_files": 2,
                      **{k: pin[k] for k in ("fork_commit", "wheel_sha256", "dependency_lock_sha256")}}
            (stage / "native-evidence.json").write_text(json.dumps(common))
            (stage / "native-ledger-migration.json").write_text(json.dumps(dict(common, module_root=str(cross))))
            path = stage / "claim-evidence.json"
            claim = dict(common, fork_tree=pin["fork_tree"], scope="offline-synthetic",
                         ledger_unchanged_on_inspection=True, absent_refused=True, claimed=True,
                         interrupted_before_ingress=True, interrupted_after_ingress=True,
                         fresh_complete=True, historical_claim_isolated=True)
            args = stage, common["wag_commit"], stage, profile
            with self.assertRaises(FileNotFoundError):
                checks["verify_receipts"](*args)
            path.write_text(json.dumps(claim))
            self.write_held_fixture(stage, common, pin)
            checks["verify_receipts"](*args)
            for key in claim:
                with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, key):
                    path.write_text(json.dumps(dict(claim, **{key: None})))
                    checks["verify_receipts"](*args)

    def test_outcomes_require_actual_execution_and_no_repeat_dispatch(self):
        ready = dict(backend_searches=0, upstream_connections=0, upstream_headers=0, proxy_connections=0,
                     config_reads=1, crawler_ready_reads=1,
                     config_handlers=1, engine_initializations=0, network_helpers=0,
                     core_only_exit=0, full_exit=0, http_status=200, search_status="passed", egress_status="passed")
        expired = dict(ready, full_exit=1, http_status=503, search_status="not_checked", egress_status="not_checked")
        native = dict(schema="wag.spec103.native-ci.v1", scope="offline-only", fork_tree="tree",
                      verified_wheel_files=10, parser_tests=1, parser_skips=0, positive_arms=2,
                      proxy_observer=dict(tests=2, skips=0),
                      probe_accounting=dict(quark_floor_seconds=1800, reopened="cooldown", connections=6,
                                            charged=6, cross_category="engine_rate",
                                            proxy=dict(status="unfinished_attempt", charged=1, connections=1, headers=1),
                                            direct=dict(status="timeout", charged=1, connections=1, headers=0)),
                      worker_crash=dict(during_parse="lock_busy", after_exit="unfinished_attempt", unfinished_rows=1),
                      shared_limit=dict(probe_pairs=2, ledger_rows=6, native_refusal="engine_rate", native_callbacks=0),
                      connection_attempts=2, http_headers=3, ledger_rows=3, release_egress="passed",
                      release_egress_connects=1, release_egress_heads=1,
                      release_mcp=dict(status="passed", backend_searches=1, sealed_results=2, ledger_rows=2,
                                       duplicate_mcp_workers=2, duplicate_mcp_refusals=["release_consumed"] * 3,
                                       unused_ingress_fixture=dict(unknown_id="release_consumed", expired_id="release_consumed",
                                                                   backend_searches=0, connection_attempts=0, ingress_used=0),
                                       deadline_fixture=dict(status="unknown", reason="deadline_exceeded", elapsed_ms=10000,
                                                             backend_searches=1, same_id_repeat_transactions=0),
                                       report_deadline_fixture=dict(status="unknown", reason="deadline_exceeded",
                                                                   elapsed_ms=10000, backend_searches=1,
                                                                   same_id_repeat_transactions=0, ledger_state="unknown",
                                                                   ingress_used=1, retained_ledger_attempts=4,
                                                                   replay_reason="release_evidence_unavailable"),
                                       body_deadline_fixture=dict(status="unknown", ledger_state="unknown", ingress_used=1,
                                                                 ledger_outcome=None, upstream_headers=1, charged_attempts=1,
                                                                 retained_ledger_attempts=5,
                                                                 elapsed_ms=3700, reason="lock_busy", same_id_refusals=2,
                                                                 active_repeat_reason="unfinished_attempt",
                                                                 stopped_repeat_reason="unfinished_attempt",
                                                                 same_id_repeat_transactions=0),
                                       claim_deadline_fixture=dict(unauthenticated_http=401, status="unknown", elapsed_ms=10000,
                                                                   reason="deadline_exceeded", ledger_state="claimed",
                                                                   ingress_used=0, backend_searches=0,
                                                                   same_id_repeat_transactions=0),
                                       fresh_claim_fixture=dict(processes=2, completed_claims=1, winner_transactions=1,
                                                                loser_transactions=0, same_id_refusals=2, loser_reason="lock_busy"),
                                       preflight_refusal_fixture=dict(status="unknown", backend_searches=0, ingress_used=0,
                                                                      ledger_state="unknown", same_id_repeat_transactions=0),
                                       storage_claim_fixture=dict(status="unknown", reason="storage_error",
                                                                  retained_ledger_attempts=4,
                                                                  backend_searches=0, repeat_reason="release_consumed",
                                                                  same_id_repeat_transactions=0,
                                                                  ledger_state="claimed", ingress_used=0),
                                       concurrent_transactions=0, duplicate_mcp_transactions=0,
                                       same_id_repeat_transactions=0, replay_transactions=0),
                      release_lifecycle=dict(backend_searches=1, connection_attempts=2, ledger_rows=2,
                                             egress_connects=1, egress_heads=1, replay_transactions=0,
                                             repeat_reason="release_consumed", expired_replay="release_evidence_unavailable",
                                             quality_checks=["expected-domain", "has-results", "recorded-release-supply",
                                                             "search-provenance"],
                                             fresh=ready, restarted=ready, second_worker=dict(ready),
                                             overlapping_workers=2, expired=expired, expiry_elapsed_ms=61000,
                                             after_restore=dict(expired),
                                             rollback=dict(rollback_readiness="compatible", public_readiness="degraded",
                                                           drift_refused=True, config_reads=2, repeat_config_reads=0,
                                                           protected_files_unchanged=True, prior_runtime_restored=True,
                                                           service_manager="fixture", repeat_reason="release_consumed")))
        reasons = dict(permissive_mode="identity_error", readonly_mount="storage_error", replaced_identity="identity_error",
                       symlink="schema_error", wrong_group="storage_error", wrong_member="provenance_error")
        replacements = [dict(boundary=i, entry=name, migration="identity_error",
                             writer=dict(connections=0, status="identity_error" if i == 1 else "storage_error"))
                        for i in (1, 2) for name in ("identity", "anchor", "lock", "ledger.sqlite")]
        pause = dict(engine="yandex", first="captcha", control_results=1, pause_seconds=3600, native_uid=999,
                     probe_uid=1000, reopened_probe="cooldown", reopened_native="cooldown", charges=1,
                     http_attempts=1, refused_connections=0, refused_ledger_unchanged=True)
        migration = dict(scope="offline-synthetic", schema_version=2, verified_wheel_files=10, legacy_rows=3,
                         pause_preserved=True, identity_preserved=True, denied_ledger_unchanged=True,
                         mismatched_anchor_refused=True, authorized_reservations=3, http_attempts=2, cross_uid_pause=pause,
                         denied_status="provenance_error", wrong_group_status="storage_error",
                         same_byte_replacements=replacements,
                         loopback=dict(connections=1, http_attempts=1, outcome="ok", pre_response_charge=True,
                                       reader_confirmed_dispatch=True, refusals={
                                           key: dict(connections=0, status=value) for key, value in reasons.items()}))

        def verify_pair():
            checks["verify_outcomes"](native, migration, {"fork_tree": "tree", "wheel_code_repository": "williamxhero/searxng-ex"}, 10)

        mcp = native["release_mcp"]
        mcp["contended_claim_fixture"] = dict(mcp["storage_claim_fixture"], reason="lock_busy")
        verify_pair()
        for field in tuple(pause):
            with self.subTest(missing=field), patch.dict(pause), self.assertRaises(RuntimeError):
                del pause[field]
                verify_pair()
        resumed = dict(outcome="ok", http_attempts=1, pause_cleared=True, elapsed_seconds=3600.321)
        long_run = dict(migration, authorized_reservations=4, http_attempts=3, cross_uid_pause=dict(pause, after_expiry=resumed))
        checks["verify_migration"](long_run, 10, waited_for_expiry=True)
        with self.assertRaises(RuntimeError):
            checks["verify_migration"](long_run, 10)
        for name, value in (("outcome", "empty"), ("http_attempts", 2), ("pause_cleared", 1),
                            ("elapsed_seconds", 3599.999), ("elapsed_seconds", float("inf")),
                            ("elapsed_seconds", float("nan")), ("elapsed_seconds", True)):
            with self.subTest(expiry=name, value=value), patch.dict(resumed, {name: value}), self.assertRaises(RuntimeError):
                checks["verify_migration"](long_run, 10, waited_for_expiry=True)
        for stage in ("claim_deadline_fixture", "deadline_fixture", "report_deadline_fixture", "body_deadline_fixture"):
            for field, invalid in (("elapsed_ms", True), ("elapsed_ms", 0), ("elapsed_ms", 11501),
                                   ("same_id_repeat_transactions", 1), ("status", "passed")):
                with self.subTest(stage=stage, field=field, value=invalid), patch.dict(mcp[stage], {field: invalid}):
                    with self.assertRaises(RuntimeError):
                        verify_pair()
            with patch.dict(mcp):
                del mcp[stage]
                with self.assertRaises(RuntimeError):
                    verify_pair()
        body = mcp["body_deadline_fixture"]
        image = checks["ci_pin"]("image")
        with self.assertRaises(RuntimeError):
            checks["verify_deadlines"](mcp, image)
        with patch.dict(body):
            del body["reason"]
            body.update(status="recorded", search_status="refused", egress_status="not_checked",
                        ledger_state="complete", ledger_outcome="timeout", upstream_headers=2,
                        charged_attempts=2, retained_ledger_attempts=6,
                        active_repeat_reason="release_consumed", stopped_repeat_reason="release_consumed")
            checks["verify_deadlines"](mcp, image)
            with self.assertRaises(RuntimeError):
                verify_pair()
            for key in tuple(body):
                with self.subTest(missing=key), patch.dict(body), self.assertRaises(RuntimeError):
                    del body[key]
                    checks["verify_deadlines"](mcp, image)
        with patch.dict(body):
            del body["ledger_outcome"]
            with self.assertRaises(RuntimeError):
                verify_pair()
        for target, key, value in (
                (mcp["fresh_claim_fixture"], "winner_transactions", 0),
                (mcp["fresh_claim_fixture"], "loser_transactions", 1),
                (mcp["fresh_claim_fixture"], "loser_reason", "storage_error"),
                (mcp["contended_claim_fixture"], "ingress_used", 1),
                (mcp["contended_claim_fixture"], "retained_ledger_attempts", 3),
                (mcp["preflight_refusal_fixture"], "backend_searches", 1),
                (body, "ledger_outcome", "ok"), (body, "elapsed_ms", 10501), (body, "charged_attempts", 0),
                (body, "retained_ledger_attempts", 4),
                (body, "active_repeat_reason", "ok"), (body, "stopped_repeat_reason", "lock_busy"),
                (mcp["report_deadline_fixture"], "replay_reason", "passed"),
                (mcp["deadline_fixture"], "backend_searches", 0),
                (mcp["claim_deadline_fixture"], "elapsed_ms", 8999),
                (native, "parser_tests", True), (native, "parser_skips", 1), (native, "positive_arms", 0),
                (native, "proxy_observer", None), (native["proxy_observer"], "tests", 1),
                (native["proxy_observer"], "skips", 1),
                (native["probe_accounting"], "quark_floor_seconds", 900),
                (native["probe_accounting"], "reopened", "ok"),
                (native["probe_accounting"], "connections", 7),
                (native["probe_accounting"], "charged", 5),
                (native["probe_accounting"]["proxy"], "charged", 0),
                (native["probe_accounting"]["proxy"], "status", "error"),
                (native["probe_accounting"]["direct"], "headers", 1),
                (native["probe_accounting"], "cross_category", "error"),
                (native["worker_crash"], "during_parse", "unfinished_attempt"),
                (native["worker_crash"], "after_exit", "lock_busy"),
                (native["worker_crash"], "unfinished_rows", 0),
                (native["shared_limit"], "ledger_rows", 5),
                (native["shared_limit"], "native_refusal", "lock_busy"),
                (native["shared_limit"], "native_callbacks", 1),
                (native, "release_mcp", None), (native["release_mcp"], "replay_transactions", 1),
                (native["release_mcp"], "unused_ingress_fixture", None),
                (native["release_mcp"]["unused_ingress_fixture"], "unknown_id", "lock_busy"),
                (native["release_mcp"]["unused_ingress_fixture"], "expired_id", "lock_busy"),
                (native["release_mcp"]["unused_ingress_fixture"], "backend_searches", 1),
                (native["release_mcp"]["unused_ingress_fixture"], "connection_attempts", 1),
                (native["release_mcp"]["unused_ingress_fixture"], "ingress_used", 1),
                (native["release_mcp"]["claim_deadline_fixture"], "unauthenticated_http", 200),
                (native["release_mcp"]["claim_deadline_fixture"], "ingress_used", 1),
                (native["release_mcp"], "storage_claim_fixture", None),
                (native["release_mcp"]["storage_claim_fixture"], "status", "refused"),
                (native["release_mcp"]["storage_claim_fixture"], "ingress_used", 1),
                (native["release_mcp"]["storage_claim_fixture"], "backend_searches", 1),
                (native["release_mcp"], "duplicate_mcp_workers", 1),
                (native["release_mcp"], "duplicate_mcp_refusals", ["release_consumed"] * 2),
                (native["release_mcp"], "duplicate_mcp_refusals", ["lock_busy"] * 3),
                (native["release_mcp"], "duplicate_mcp_refusals", ["release_consumed", "lock_busy", "unknown"]),
                (native["release_lifecycle"], "quality_checks", ["has-results"]),
                (native["release_lifecycle"], "overlapping_workers", 1),
                (native["release_lifecycle"], "expiry_elapsed_ms", 59999),
                (native["release_lifecycle"], "rollback", None),
                (native["release_lifecycle"]["rollback"], "config_reads", 1),
                (native["release_lifecycle"]["rollback"], "repeat_config_reads", False),
                (native["release_lifecycle"]["rollback"], "protected_files_unchanged", 1),
                (native["release_lifecycle"]["rollback"], "drift_refused", False),
                (native["release_lifecycle"]["rollback"], "public_readiness", "passed"),
                (native["release_lifecycle"]["rollback"], "repeat_reason", "lock_busy"),
                (native["release_lifecycle"]["after_restore"], "backend_searches", 1),
                (native["release_lifecycle"]["after_restore"], "http_status", 200),
                (native["release_lifecycle"], "second_worker", None),
                (native["release_lifecycle"]["second_worker"], "config_reads", 0),
                (native["release_lifecycle"]["second_worker"], "config_handlers", 0),
                (native["release_lifecycle"]["second_worker"], "engine_initializations", 1),
                (native["release_lifecycle"]["second_worker"], "network_helpers", 1),
                (native["release_lifecycle"]["second_worker"], "crawler_ready_reads", 0),
                (native["release_lifecycle"]["second_worker"], "proxy_connections", 1),
                (expired, "http_status", 200), (ready, "backend_searches", 1),
                (migration, "pause_preserved", 1), (migration, "verified_wheel_files", 9),
                (migration, "authorized_reservations", 2), (migration, "http_attempts", 1),
                (migration, "cross_uid_pause", None), (pause, "engine", "quark"), (pause, "first", "empty"),
                (pause, "control_results", 0), (pause, "pause_seconds", 3599), (pause, "pause_seconds", 3601),
                (pause, "native_uid", 1000), (pause, "probe_uid", 999), (pause, "reopened_native", "ok"),
                (pause, "reopened_probe", "lock_busy"), (pause, "charges", True), (pause, "charges", 2),
                (pause, "http_attempts", 0), (pause, "refused_connections", 1), (pause, "refused_connections", False),
                (pause, "refused_ledger_unchanged", 1), (pause, "after_expiry", resumed),
                (migration["loopback"]["refusals"]["wrong_member"], "connections", 1),
                (migration, "same_byte_replacements", replacements[:-1]),
                (migration, "same_byte_replacements", replacements[:-1] + [replacements[0]])):
            with self.subTest(key=key), patch.dict(target, {key: value}), self.assertRaises(RuntimeError):
                verify_pair()

    def test_baseline_must_reproduce_from_saved_report(self):
        baseline = dict(mode="synthetic", query_id="q002", partial=False, pairs={"both_nonempty": 1})
        with patch("runpy.run_path", return_value={"score": lambda raw: baseline}):
            receipt = dict(route_probe_report="fixture", route_probe_baseline=baseline)
            checks["verify_baseline"](receipt)
            receipt["route_probe_baseline"] = dict(baseline, partial=0)
            with self.assertRaisesRegex(RuntimeError, "baseline"):
                checks["verify_baseline"](receipt)
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            json.loads('{"a":{"count":0,"count":1}}', object_pairs_hook=checks["unique_fields"])

    def test_missing_abi(self):
        with patch("sysconfig.get_config_var", return_value=None), self.assertRaisesRegex(RuntimeError, "SOABI"):
            checks["runtime_identity"]()

    def test_each_receipt_must_match_runtime_and_pin(self):
        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory)
            data = self.stage_pin(stage, "native")
            migration_base = stage / "tmp"
            version = ".".join(checks["runtime_identity"]()["python"].split(".")[:2])
            migration_root = migration_base / f"wag-native-cross-uid.test/runtime/lib/python{version}/site-packages"
            migration_root.mkdir(parents=True)
            common = {**checks["runtime_identity"](), "wag_commit": "a" * 40, "verified_wheel_files": 2,
                      "fork_commit": data["fork_commit"], "wheel_sha256": data["wheel_sha256"],
                      "dependency_lock_sha256": data["dependency_lock_sha256"]}
            paths = [stage / name for name in ("native-evidence.json", "native-ledger-migration.json")]
            receipts = [common, {**common, "module_root": str(migration_root)}]
            for path, receipt in zip(paths, receipts):
                path.write_text(json.dumps(receipt), encoding="utf-8")
            self.write_held_fixture(stage, common, data)
            args = stage, common["wag_commit"], migration_base
            checks["verify_receipts"](*args)
            held_path = stage / "held-recovery.json"
            held = json.loads(held_path.read_text())
            held_path.unlink()
            with self.assertRaises(FileNotFoundError):
                checks["verify_receipts"](*args)
            for field in held:
                with self.subTest(held_field=field):
                    held_path.write_text(json.dumps({**held, field: None}))
                    with self.assertRaisesRegex(RuntimeError, field):
                        checks["verify_receipts"](*args)
            first, second, empty = held["cases"]
            for bad_cases in ([first, second], [first, second, empty, first], [first, first, empty],
                              [dict(first, caller="other"), second, empty],
                              [first, second, {k: v for k, v in empty.items() if k != "caller"}],
                              [dict(first, recoveries=True), second, empty],
                              [first, dict(second, holds_retained=1), empty],
                              [first, dict(second, maintenance_calls=2), empty],
                              [first, second, dict(empty, reason="lock_busy")],
                              [first, second, dict(empty, audit_rows=False)]):
                held_path.write_text(json.dumps({**held, "cases": bad_cases}))
                with self.assertRaises(RuntimeError):
                    checks["verify_receipts"](*args)
            held_path.write_text(json.dumps(held))
            wheel = stage / "wheels/fixture.whl"
            original = wheel.read_bytes()
            wheel.write_bytes(original + b"drift")
            with self.assertRaisesRegex(RuntimeError, "review artifact"):
                checks["verify_receipts"](*args)
            wheel.write_bytes(original)
            extra = wheel.with_name("second.whl")
            extra.write_bytes(original)
            with self.assertRaisesRegex(RuntimeError, "exactly one"):
                checks["verify_receipts"](*args)
            extra.unlink()
            for path, receipt in zip(paths, receipts):
                for key in receipt:
                    with self.subTest(name=path.name, key=key):
                        path.write_text(json.dumps({**receipt, key: "mismatch"}), encoding="utf-8")
                        with self.assertRaisesRegex(RuntimeError, key):
                            checks["verify_receipts"](*args)
                path.write_text(json.dumps(receipt), encoding="utf-8")

            wrong_version = "3.99" if version != "3.99" else "3.98"
            incompatible = migration_base / f"wag-native-cross-uid.test/runtime/lib/python{wrong_version}/site-packages"
            paths[1].write_text(json.dumps({**receipts[1], "module_root": str(incompatible)}), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "Python .* venv"):
                checks["verify_receipts"](*args)

    def test_migration_module_root_must_stay_under_cross_uid_root(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            stage = base / "stage"
            stage.mkdir()
            pin = json.loads((Path(__file__).resolve().parents[1] / "config/searxng/native-ci-artifact.json").read_text())
            identity = {**checks["runtime_identity"](), "wag_commit": "a" * 40,
                        "fork_commit": pin["fork_commit"], "wheel_sha256": pin["wheel_sha256"],
                        "dependency_lock_sha256": pin["dependency_lock_sha256"]}
            (stage / "native-evidence.json").write_text(json.dumps(identity), encoding="utf-8")
            (stage / "native-ledger-migration.json").write_text(json.dumps({
                **identity, "module_root": str(base / "elsewhere/runtime/lib/python3.12/site-packages")}),
                encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "module_root"):
                checks["verify_receipts"](stage, identity["wag_commit"], base)


class WheelTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.wheel = self.root / "fixture.whl"
        self.record = self.root / "fixture.dist-info/RECORD"
        files = {"searx/__init__.py": b"", "wag_protection/__init__.py": b"",
                 "searx/engine.py": b"original", "fixture.dist-info/METADATA": b"fixture",
                 "fixture.dist-info/RECORD": b"archive"}
        with zipfile.ZipFile(self.wheel, "w") as archive:
            for name, data in files.items():
                archive.writestr(name, data)
                path = self.root / name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(data)
        self.sha = hashlib.sha256(self.wheel.read_bytes()).hexdigest()
        self.record.write_bytes(b"regenerated by installer")
        self.enterContext(patch("sysconfig.get_path", return_value=str(self.root)))
        self.enterContext(patch("importlib.util.find_spec", side_effect=self.resolve))

    def resolve(self, name):
        from types import SimpleNamespace
        return SimpleNamespace(origin=str(self.root / name / "__init__.py"))

    def test_regenerated_record_is_allowed_but_changed_archive_is_not(self):
        self.assertEqual(verify(self.wheel, self.sha), 4)
        with self.wheel.open("ab") as stream:
            stream.write(b"changed")
        with self.assertRaisesRegex(RuntimeError, "review artifact"):
            verify(self.wheel, self.sha)

    def test_rewritten_record_does_not_authorize_changed_installed_bytes(self):
        (self.root / "searx/engine.py").write_bytes(b"changed")
        digest = base64.urlsafe_b64encode(hashlib.sha256(b"changed").digest()).rstrip(b"=")
        self.record.write_bytes(b"searx/engine.py,sha256=" + digest + b",7\n")
        with self.assertRaisesRegex(RuntimeError, "installed SearXNG"):
            verify(self.wheel, self.sha)

    def test_extra_module_or_wrong_import_origin_fails(self):
        with patch("importlib.util.find_spec", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "resolves outside"):
                verify(self.wheel, self.sha)
        (self.root / "wag_protection/other.py").touch()
        with self.assertRaisesRegex(RuntimeError, "unexpected file"):
            verify(self.wheel, self.sha)

    def test_extra_bytecode_is_not_part_of_the_pinned_wheel(self):
        cache = self.root / "searx/__pycache__"
        cache.mkdir()
        (cache / "engine.cpython-312.pyc").touch()
        with self.assertRaisesRegex(RuntimeError, "unexpected file"):
            verify(self.wheel, self.sha)

    @unittest.skipUnless(os.name == "posix", "native acceptance runs on Linux")
    def test_extra_linked_subtree_is_rejected(self):
        other = self.root / "other"
        other.mkdir()
        (self.root / "wag_protection/extra").symlink_to(other, target_is_directory=True)
        with self.assertRaisesRegex(RuntimeError, "unexpected file"):
            verify(self.wheel, self.sha)


if __name__ == "__main__":
    unittest.main()
