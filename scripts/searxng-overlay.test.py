"""Offline acceptance for the reviewed SearXNG engine set and timeout budget.

Two layers:

* ``OverlayReviewTests`` merges the reviewed overlay into a disposable fixture
  copy of a settings.yml and checks the resulting engine pool, the shared query
  budget and the sanitized provenance projection.  It needs no host access and
  runs everywhere.
* ``OverlayCliTests`` drives the real ``searxng-apply-overlay.sh`` wrapper twice
  over a disposable settings file with stubbed ``systemctl``/``ss``/``curl`` to
  prove the apply step is idempotent.  It skips itself unless the stub directory
  actually shadows those commands, so it can never touch a real service.

Every number asserted here was measured against the live instance and is
recorded in docs/searxng-engine-pool-timeouts-20261008.md.
"""
import copy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

SOURCE = Path(__file__).resolve().parents[1]
HELPER = SOURCE / "scripts" / "searxng-overlay.py"
WRAPPER = SOURCE / "scripts" / "searxng-apply-overlay.sh"
OVERLAY = SOURCE / "config" / "searxng" / "settings-overlay.yml"

IMAGE_ENGINES = {
    "artic", "devicons", "findthatmeme", "flickr", "frinkiac", "iconify", "imgur",
    "naver images", "openclipart", "pinterest", "selfhst icons", "uxwing", "wikicommons.images",
}
ENABLED = {"yandex", "bing", "chinaso news"} | IMAGE_ENGINES
# Engines the reviewed overlay keeps off, with the measured failure mode that
# justifies it.  google news is listed on purpose: it is not a workaround for
# google in this SearXNG release, it answers 403 from the same retired endpoint.
DISABLED = {
    "quark", "google", "google news", "brave", "mojeek", "duckduckgo", "qwant",
    "baidu", "sogou", "360search", "startpage", "crowdview", "mwmbl",
    "naver", "privacywall", "openverse", "artstation", "baidu images", "giphy", "pixiv", "quark images",
}
BUDGET = 5.0
CURRENT_A_ARTIFACT = "ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c"

# A fixture shaped like the live file: unrelated sections, a secret_key, an
# operator backend engine with an api key and an operator proxy map that the
# overlay must never overwrite.
BASE = """\
use_default_settings: true
general:
  instance_name: fixture
server:
  secret_key: dummy-settings-secret
search:
  default_lang: zh-CN
outgoing:
  proxies:
    all://: [http://dummy-user:dummy-password@127.0.0.1:7999]
  unrelated: keep
  request_timeout: 8.0
engines:
  - name: google
    engine: operator-google-backend
    disabled: true
    api_key: dummy-engine-secret
  - name: operator-engine
    engine: custom
    disabled: false
  - name: yandex
    disabled: false
    timeout: 8.0
"""


def load_helper():
    spec = importlib.util.spec_from_file_location("wag_searxng_overlay", HELPER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(HELPER.parent))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(HELPER.parent))
    return module


class OverlayReviewTests(unittest.TestCase):
    def setUp(self):
        self.helper = load_helper()
        self.base = yaml.safe_load(BASE)
        self.overlay = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))
        self.merged = self.helper.merge(self.base, self.overlay)
        self.names = sorted(e["name"] for e in self.overlay["engines"])

    def engines(self, settings):
        return {e["name"]: e for e in settings["engines"]}

    def test_every_declared_engine_is_a_named_mapping(self):
        declared = [e["name"] for e in self.overlay["engines"]]
        self.assertEqual(len(declared), len(set(declared)), "engine names must be unique")
        self.assertTrue(ENABLED | DISABLED <= set(declared), "reviewed pool must be declared in the overlay")
        for engine in self.overlay["engines"]:
            self.assertIsInstance(engine.get("disabled"), bool, engine["name"])

    def test_reviewed_enabled_and_disabled_pool_is_exactly_what_was_measured(self):
        merged = self.engines(self.merged)
        enabled = {name for name in self.names if not merged[name]["disabled"]
                   and not merged[name].get("inactive", False)}
        disabled = {name for name in self.names if merged[name]["disabled"]
                    or merged[name].get("inactive", False)}
        self.assertEqual(enabled, ENABLED)
        self.assertEqual(disabled, DISABLED)
        # Explicit regression guard: switching google to google news would only
        # trade one 403 engine for another in this SearXNG release.
        self.assertTrue(merged["google news"]["disabled"])

    def test_live_hold_remains_inactive(self):
        quark = self.engines(self.merged)["quark"]
        self.assertTrue(quark["inactive"])
        self.assertTrue(quark["disabled"])

    def test_overlay_re_disables_a_stale_local_setting(self):
        stale = self.helper.merge({"engines": []}, yaml.safe_load(BASE))
        for engine in stale["engines"]:
            if engine["name"] in DISABLED:
                engine["disabled"] = False
        merged = self.engines(self.helper.merge(stale, self.overlay))
        for name in DISABLED:
            self.assertTrue(merged[name]["disabled"], name)

    def test_shared_query_budget_allows_cancellation_grace(self):
        outgoing = self.merged["outgoing"]
        self.assertEqual(outgoing["request_timeout"], BUDGET)
        self.assertEqual(outgoing["max_request_timeout"], BUDGET)
        self.assertLessEqual(outgoing["request_timeout"], outgoing["max_request_timeout"])
        # A budget above the ceiling would be silently clamped; a budget below it
        # would let one engine's `timeout:` raise the whole query again.
        self.assertEqual(outgoing["retries"], 1)
        self.assertIs(outgoing["retry_on_http_error"], False)

    def test_native_protection_binds_the_current_a_artifact(self):
        protection = self.overlay["outgoing"]["wag_protection"]
        self.assertIs(protection["enabled"], True)
        self.assertEqual(protection["root"], "/var/lib/wag-route-probe")
        self.assertEqual(
            protection["artifact_manifest"],
            f"/opt/wag-searxng/artifacts/{CURRENT_A_ARTIFACT}/review.json",
        )

    def test_candidate_registry_matches_overlay_and_gateway_image_pool(self):
        from release import CHINASO_ROUTE, IMAGE_TARGET, REVIEWED_IMAGE_ADDITIONS
        review = json.loads((OVERLAY.parent / "image-additions.json").read_text())
        self.assertEqual(review["config_digest"], IMAGE_TARGET[1])
        names = tuple(row["engine"] for row in review["additions"])
        self.assertEqual(names, REVIEWED_IMAGE_ADDITIONS[CHINASO_ROUTE[1], IMAGE_TARGET])
        self.assertEqual(names, tuple(sorted(IMAGE_ENGINES)))
        template = (SOURCE / "config/gateway.env.template").read_text(encoding="utf8")
        # Candidate registration alone does not qualify a source for live use.
        self.assertTrue({"iconify", "selfhst icons", "uxwing", "frinkiac", "findthatmeme"}.issubset(names))
        self.assertEqual([line for line in template.splitlines() if "WAG_SEARCH_ENGINE_POOL_IMAGES=" in line],
                         ['# WAG_SEARCH_ENGINE_POOL_IMAGES="iconify,selfhst icons,uxwing,frinkiac,findthatmeme"'])
        self.assertEqual([line for line in template.splitlines() if "WAG_SEARCH_DEFAULT_IMAGES=" in line],
                         ['# WAG_SEARCH_DEFAULT_IMAGES="iconify"'])
        for row in review["additions"]:
            self.assertEqual(row["profile"]["settings"]["categories"], ["images"])
            self.assertIs(row["profile"]["live_hold"], False)
            self.assertEqual(row["capability"], "online_one_send")
            self.assertEqual(self.engines(self.merged)[row["engine"]]["categories"], ["images"])

    def test_web_candidates_require_pinned_installation_and_preserve_image_settings_on_rollback(self):
        from release import (IMAGE_TARGET, WEB_TARGET, WEB_ROLLBACK, WEB_ARTIFACT, WEB_PINS,
                             WEB_CATEGORIES, manifest_filename, reviewed_additions)
        review = json.loads((OVERLAY.parent / "web-additions.json").read_text())
        self.assertEqual(review["config_digest"], WEB_TARGET[1])
        self.assertEqual({row["engine"]: row["profile"]["settings"]["categories"]
                          for row in review["additions"]}, {k: [v] for k, v in WEB_CATEGORIES.items()})
        original = dict(registry_digest=IMAGE_TARGET[0], config_digest=IMAGE_TARGET[1], manifest="/old/review.json")
        candidate, prior = [dict(registry_digest=key[0], config_digest=key[1], artifact_digest=WEB_ARTIFACT,
                                 manifest_sha256=WEB_PINS[key], manifest=path)
                            for key, path in ((WEB_TARGET, "/new/review.json"), (WEB_ROLLBACK, "/new/prior-supply.json"))]
        self.assertEqual(manifest_filename(prior), "prior-supply.json")
        self.assertEqual(reviewed_additions(original, candidate), tuple(sorted(WEB_CATEGORIES)))
        base = {"use_default_settings": {"engines": {"keep_only": ["iconify", "quark"]}},
                "outgoing": {"request_timeout": 5.0, "max_request_timeout": 5.0,
                             "wag_protection": {"enabled": True, "root": "/var/lib/wag-route-probe",
                                                "artifact_manifest": original["manifest"]}},
                "engines": [{"name": "iconify", "categories": ["images"]}, {"name": "quark", "disabled": True}]}
        active = self.helper.switched_settings(base, original, candidate)
        self.assertEqual(active["engines"][:2], base["engines"])
        self.assertEqual(active["engines"][2:], [
            {"name": name, "categories": [category], "disabled": False, "inactive": False}
            for name, category in sorted(WEB_CATEGORIES.items())])
        fallback = self.helper.switched_settings(active, candidate, prior)
        expected = copy.deepcopy(base)
        expected["outgoing"]["wag_protection"]["artifact_manifest"] = prior["manifest"]
        self.assertEqual(fallback, expected)
        self.assertEqual(self.helper.switched_settings(fallback, prior, candidate), active)
        for field in ("manifest_sha256", "artifact_digest"):
            with self.assertRaises(self.helper.ReleaseError):
                self.helper.switched_settings(base, original, dict(candidate, **{field: "0" * 64}))
            with self.assertRaises(self.helper.ReleaseError):
                self.helper.switched_settings(active, candidate, dict(prior, **{field: "0" * 64}))

    def test_sogou_addition_is_reversible_and_keeps_news_routes(self):
        from release import (YACY_ROLLBACK, YACY_ARTIFACT, YACY_PINS, SOGOU_TARGET,
                             SOGOU_ROLLBACK, SOGOU_ARTIFACT, SOGOU_PINS, manifest_filename)
        review = json.loads((OVERLAY.parent / "sogou-additions.json").read_text())
        self.assertEqual(review["config_digest"], SOGOU_TARGET[1])
        self.assertEqual(review["source_updates"], {})
        original = dict(registry_digest=YACY_ROLLBACK[0], config_digest=YACY_ROLLBACK[1], manifest="/old/prior-supply.json",
                        artifact_digest=YACY_ARTIFACT, manifest_sha256=YACY_PINS[YACY_ROLLBACK])
        target, prior = [dict(registry_digest=k[0], config_digest=k[1], artifact_digest=SOGOU_ARTIFACT,
                              manifest_sha256=SOGOU_PINS[k], manifest=path)
                         for k, path in ((SOGOU_TARGET, "/new/review.json"),
                                         (SOGOU_ROLLBACK, "/new/prior-supply.json"))]
        self.assertEqual(manifest_filename(prior), "prior-supply.json")
        base = {"use_default_settings": {"engines": {"keep_only": ["s1search", "sina"]}},
                "outgoing": {"request_timeout": 5.0, "max_request_timeout": 5.0,
                             "wag_protection": {"enabled": True, "root": "/var/lib/wag-route-probe",
                                                "artifact_manifest": original["manifest"]}},
                "engines": [{"name": "s1search"}, {"name": "sina", "proxies": {}}]}
        switch = self.helper.switched_settings
        active = switch(base, original, target)
        self.assertEqual(active["engines"], base["engines"] + [
            dict(name="sogou images", categories=["images"], disabled=False, inactive=False, proxies={}, timeout=3.0)])
        restored = switch(active, target, prior)
        self.assertEqual(restored["outgoing"]["request_timeout"], 5.0)
        self.assertEqual(restored["engines"], base["engines"])
        self.assertEqual(restored["use_default_settings"], base["use_default_settings"])
        self.assertEqual(switch(restored, prior, target), active)
        for key in ("artifact_digest", "manifest_sha256"):
            for source, before, after in [(base, original, target), (active, target, prior)]:
                for bad_before, bad_after in [(dict(before, **{key: "0" * 64}), after),
                                              (before, dict(after, **{key: "0" * 64}))]:
                    with self.assertRaises(self.helper.ReleaseError):
                        switch(source, bad_before, bad_after)

    def test_yacy_addition_is_reversible_and_keeps_news_routes(self):
        from release import (PARSER_TARGET, PARSER_ARTIFACT, PARSER_MANIFEST, YACY_TARGET,
                             YACY_ROLLBACK, YACY_ARTIFACT, YACY_PINS, manifest_filename)
        review = json.loads((OVERLAY.parent / "yacy-additions.json").read_text())
        self.assertEqual(review["config_digest"], YACY_TARGET[1])
        self.assertEqual(review["source_updates"], {})
        original = dict(registry_digest=PARSER_TARGET[0], config_digest=PARSER_TARGET[1], manifest="/old/review.json",
                        artifact_digest=PARSER_ARTIFACT, manifest_sha256=PARSER_MANIFEST)
        target, prior = [dict(registry_digest=k[0], config_digest=k[1], artifact_digest=YACY_ARTIFACT,
                              manifest_sha256=YACY_PINS[k], manifest=path)
                         for k, path in ((YACY_TARGET, "/new/review.json"),
                                         (YACY_ROLLBACK, "/new/prior-supply.json"))]
        self.assertEqual(manifest_filename(prior), "prior-supply.json")
        base = {"use_default_settings": {"engines": {"keep_only": ["s1search", "sina"]}},
                "outgoing": {"request_timeout": 5.0, "max_request_timeout": 5.0,
                             "wag_protection": {"enabled": True, "root": "/var/lib/wag-route-probe",
                                                "artifact_manifest": original["manifest"]}},
                "engines": [{"name": "s1search"}, {"name": "sina", "proxies": {}}]}
        switch = self.helper.switched_settings
        active = switch(base, original, target)
        self.assertEqual(active["engines"], base["engines"] + [
            dict(name="yacy", categories=["general"], disabled=False, inactive=False)])
        restored = switch(active, target, prior)
        self.assertEqual(restored["outgoing"]["request_timeout"], 5.0)
        self.assertEqual(restored["engines"], base["engines"])
        self.assertEqual(restored["use_default_settings"], base["use_default_settings"])
        self.assertEqual(switch(restored, prior, target), active)
        for key in ("artifact_digest", "manifest_sha256"):
            for source, before, after in [(base, original, target), (active, target, prior)]:
                for bad_before, bad_after in [(dict(before, **{key: "0" * 64}), after),
                                              (before, dict(after, **{key: "0" * 64}))]:
                    with self.assertRaises(self.helper.ReleaseError):
                        switch(source, bad_before, bad_after)

    def test_photo_addition_is_reversible_and_keeps_news_routes(self):
        from release import (KOZMONAVT_TARGET, KOZMONAVT_ARTIFACT, KOZMONAVT_PINS, PHOTO_TARGET,
                             PHOTO_ROLLBACK, PHOTO_ARTIFACT, PHOTO_PINS, manifest_filename)
        review = json.loads((OVERLAY.parent / "500px-additions.json").read_text())
        self.assertEqual(review["config_digest"], PHOTO_TARGET[1])
        self.assertEqual(review["source_updates"], {})
        original = dict(registry_digest=KOZMONAVT_TARGET[0], config_digest=KOZMONAVT_TARGET[1], manifest="/old/review.json",
                        artifact_digest=KOZMONAVT_ARTIFACT, manifest_sha256=KOZMONAVT_PINS[KOZMONAVT_TARGET])
        target, prior = [dict(registry_digest=k[0], config_digest=k[1], artifact_digest=PHOTO_ARTIFACT,
                              manifest_sha256=PHOTO_PINS[k], manifest=path)
                         for k, path in ((PHOTO_TARGET, "/new/review.json"),
                                         (PHOTO_ROLLBACK, "/new/prior-supply.json"))]
        self.assertEqual(manifest_filename(prior), "prior-supply.json")
        base = {"use_default_settings": {"engines": {"keep_only": ["s1search", "sina"]}},
                "outgoing": {"request_timeout": 5.0, "max_request_timeout": 5.0,
                             "wag_protection": {"enabled": True, "root": "/var/lib/wag-route-probe",
                                                "artifact_manifest": original["manifest"]}},
                "engines": [{"name": "s1search"}, {"name": "sina", "proxies": {}}]}
        switch = self.helper.switched_settings
        active = switch(base, original, target)
        self.assertEqual(active["engines"], base["engines"] + [
            dict(name="500px", engine="photo500px", categories=["images"], disabled=False, inactive=False)])
        restored = switch(active, target, prior)
        self.assertEqual(restored["outgoing"]["request_timeout"], 5.0)
        self.assertEqual(restored["engines"], base["engines"])
        self.assertEqual(restored["use_default_settings"], base["use_default_settings"])
        self.assertEqual(switch(restored, prior, target), active)
        for key in ("artifact_digest", "manifest_sha256"):
            for source, before, after in [(base, original, target), (active, target, prior)]:
                for bad_before, bad_after in [(dict(before, **{key: "0" * 64}), after),
                                              (before, dict(after, **{key: "0" * 64}))]:
                    with self.assertRaises(self.helper.ReleaseError):
                        switch(source, bad_before, bad_after)

    def test_kozmonavt_addition_is_reversible_and_keeps_news_routes(self):
        from release import (SINA_TARGET, SINA_ARTIFACT, SINA_PINS, KOZMONAVT_TARGET,
                             KOZMONAVT_ROLLBACK, KOZMONAVT_ARTIFACT, KOZMONAVT_PINS, manifest_filename)
        review = json.loads((OVERLAY.parent / "kozmonavt-additions.json").read_text())
        self.assertEqual(review["config_digest"], KOZMONAVT_TARGET[1])
        self.assertEqual(set(review["source_updates"]), {"chinaso news", "sina"})
        original = dict(registry_digest=SINA_TARGET[0], config_digest=SINA_TARGET[1], manifest="/old/review.json",
                        artifact_digest=SINA_ARTIFACT, manifest_sha256=SINA_PINS[SINA_TARGET])
        target, prior = [dict(registry_digest=k[0], config_digest=k[1], artifact_digest=KOZMONAVT_ARTIFACT,
                              manifest_sha256=KOZMONAVT_PINS[k], manifest=path)
                         for k, path in ((KOZMONAVT_TARGET, "/new/review.json"),
                                         (KOZMONAVT_ROLLBACK, "/new/prior-supply.json"))]
        self.assertEqual(manifest_filename(prior), "prior-supply.json")
        from unittest.mock import patch
        import release
        receipt = dict(verified=True, old_registry_digest=original["registry_digest"],
                       new_registry_digest=target["registry_digest"], engines=["chinaso news", "sina", "kozmonavt"])
        with patch.object(release, "load", return_value={"python_executable": sys.executable}), \
                patch.object(release, "run", return_value=(json.dumps(receipt), "")) as native:
            release.verify_artifact_registry_transition(original, target, OVERLAY.parent)
            for names in (["kozmonavt"], ["chinaso news", "sina", "other"]):
                native.return_value = json.dumps(dict(receipt, engines=names)), ""
                with self.assertRaises(release.ReleaseError):
                    release.verify_artifact_registry_transition(original, target, OVERLAY.parent)
        base = {"use_default_settings": {"engines": {"keep_only": ["s1search", "sina"]}},
                "outgoing": {"request_timeout": 5.0, "max_request_timeout": 5.0,
                             "wag_protection": {"enabled": True, "root": "/var/lib/wag-route-probe",
                                                "artifact_manifest": original["manifest"]}},
                "engines": [{"name": "s1search"}, {"name": "sina", "proxies": {}}]}
        switch = self.helper.switched_settings
        active = switch(base, original, target)
        self.assertEqual(active["engines"], base["engines"] + [
            dict(name="kozmonavt", categories=["general"], disabled=False, inactive=False)])
        restored = switch(active, target, prior)
        self.assertEqual(restored["engines"], base["engines"])
        self.assertEqual(restored["use_default_settings"], base["use_default_settings"])
        self.assertEqual(switch(restored, prior, target), active)
        for key in ("artifact_digest", "manifest_sha256"):
            for source, before, after in [(base, original, target), (active, target, prior)]:
                for bad_before, bad_after in [(dict(before, **{key: "0" * 64}), after),
                                              (before, dict(after, **{key: "0" * 64}))]:
                    with self.assertRaises(self.helper.ReleaseError):
                        switch(source, bad_before, bad_after)

    def test_sina_additions_preserve_prior_routes_and_rollback(self):
        from release import FYND_TARGET, SINA_TARGET, SINA_ROLLBACK, SINA_ARTIFACT, SINA_PINS, manifest_filename
        review = json.loads((OVERLAY.parent / "sina-additions.json").read_text())
        self.assertEqual(review["config_digest"], SINA_TARGET[1])
        original = dict(registry_digest=FYND_TARGET[0], config_digest=FYND_TARGET[1], manifest="/old/review.json")
        target, prior = [dict(registry_digest=k[0], config_digest=k[1], artifact_digest=SINA_ARTIFACT,
                              manifest_sha256=SINA_PINS[k], manifest=path)
                         for k, path in ((SINA_TARGET, "/new/review.json"), (SINA_ROLLBACK, "/new/prior-supply.json"))]
        self.assertEqual(manifest_filename(prior), "prior-supply.json")
        base = {"use_default_settings": {"engines": {"keep_only": ["360search", "s1search"]}},
                "outgoing": {"request_timeout": 5.0, "max_request_timeout": 5.0,
                             "wag_protection": {"enabled": True, "root": "/var/lib/wag-route-probe",
                                                "artifact_manifest": original["manifest"]}},
                "engines": [{"name": "360search", "proxies": {}}, {"name": "s1search"}]}
        switch = self.helper.switched_settings
        active = switch(base, original, target)
        added = active["engines"][2:]
        self.assertEqual([e["name"] for e in added], ["sina"])
        self.assertEqual([r["engine"] for r in review["additions"]], [e["name"] for e in added])
        for entry in added:
            self.assertEqual(entry, dict(name=entry["name"], categories=["news"], disabled=False, inactive=False,
                                         proxies={}, timeout=3.0))
        restored = switch(active, target, prior)
        self.assertEqual(restored["engines"], base["engines"])
        self.assertEqual(restored["use_default_settings"], base["use_default_settings"])
        self.assertEqual(restored["outgoing"]["max_request_timeout"], 5.0)
        self.assertEqual(switch(restored, prior, target), active)
        for key in ("artifact_digest", "manifest_sha256"):
            with self.assertRaises(self.helper.ReleaseError):
                switch(base, original, dict(target, **{key: "0" * 64}))
            with self.assertRaises(self.helper.ReleaseError):
                switch(active, target, dict(prior, **{key: "0" * 64}))

    def test_fynd_additions_preserve_prior_routes_and_rollback(self):
        from release import FYND_BASE, FYND_TARGET, FYND_ROLLBACK, FYND_ARTIFACT, FYND_PINS, manifest_filename
        review = json.loads((OVERLAY.parent / "fynd-additions.json").read_text())
        self.assertEqual(review["config_digest"], FYND_TARGET[1])
        original = dict(registry_digest=FYND_BASE[0], config_digest=FYND_BASE[1], manifest="/old/review.json")
        target, prior = [dict(registry_digest=k[0], config_digest=k[1], artifact_digest=FYND_ARTIFACT,
                              manifest_sha256=FYND_PINS[k], manifest=path)
                         for k, path in ((FYND_TARGET, "/new/review.json"), (FYND_ROLLBACK, "/new/prior-supply.json"))]
        self.assertEqual(manifest_filename(prior), "prior-supply.json")
        base = {"use_default_settings": {"engines": {"keep_only": ["360search", "s1search"]}},
                "outgoing": {"request_timeout": 5.0, "max_request_timeout": 5.0,
                             "wag_protection": {"enabled": True, "root": "/var/lib/wag-route-probe",
                                                "artifact_manifest": original["manifest"]}},
                "engines": [{"name": "360search", "proxies": {}}, {"name": "s1search"}]}
        switch = self.helper.switched_settings
        active = switch(base, original, target)
        added = active["engines"][2:]
        self.assertEqual([e["name"] for e in added], ["fynd"])
        self.assertEqual([r["engine"] for r in review["additions"]], [e["name"] for e in added])
        for entry in added:
            self.assertEqual(entry, dict(name=entry["name"], categories=["general"], disabled=False, inactive=False))
        restored = switch(active, target, prior)
        self.assertEqual(restored["engines"], base["engines"])
        self.assertEqual(restored["use_default_settings"], base["use_default_settings"])
        self.assertEqual(restored["outgoing"]["max_request_timeout"], 5.0)
        self.assertEqual(switch(restored, prior, target), active)
        for key in ("artifact_digest", "manifest_sha256"):
            with self.assertRaises(self.helper.ReleaseError):
                switch(base, original, dict(target, **{key: "0" * 64}))
            with self.assertRaises(self.helper.ReleaseError):
                switch(active, target, dict(prior, **{key: "0" * 64}))

    def test_general_additions_preserve_prior_routes_and_rollback(self):
        from release import SO_TARGET, GENERAL_TARGET, GENERAL_ROLLBACK, GENERAL_ARTIFACT, GENERAL_PINS, manifest_filename
        review = json.loads((OVERLAY.parent / "general-additions.json").read_text())
        self.assertEqual(review["config_digest"], GENERAL_TARGET[1])
        original = dict(registry_digest=SO_TARGET[0], config_digest=SO_TARGET[1], manifest="/old/review.json")
        target, prior = [dict(registry_digest=k[0], config_digest=k[1], artifact_digest=GENERAL_ARTIFACT,
                              manifest_sha256=GENERAL_PINS[k], manifest=path)
                         for k, path in ((GENERAL_TARGET, "/new/review.json"), (GENERAL_ROLLBACK, "/new/prior-supply.json"))]
        self.assertEqual(manifest_filename(prior), "prior-supply.json")
        base = {"use_default_settings": {"engines": {"keep_only": ["360search", "s1search"]}},
                "outgoing": {"request_timeout": 5.0, "max_request_timeout": 5.0,
                             "wag_protection": {"enabled": True, "root": "/var/lib/wag-route-probe",
                                                "artifact_manifest": original["manifest"]}},
                "engines": [{"name": "360search", "proxies": {}}, {"name": "s1search"}]}
        switch = self.helper.switched_settings
        active = switch(base, original, target)
        added = active["engines"][2:]
        self.assertEqual([e["name"] for e in added], ["grokipedia", "yahoo"])
        self.assertEqual([r["engine"] for r in review["additions"]], [e["name"] for e in added])
        for entry in added:
            self.assertEqual(entry, dict(name=entry["name"], categories=["general"], disabled=False, inactive=False))
        restored = switch(active, target, prior)
        self.assertEqual(restored["engines"], base["engines"])
        self.assertEqual(restored["use_default_settings"], base["use_default_settings"])
        self.assertEqual(restored["outgoing"]["max_request_timeout"], 5.0)
        self.assertEqual(switch(restored, prior, target), active)
        for key in ("artifact_digest", "manifest_sha256"):
            with self.assertRaises(self.helper.ReleaseError):
                switch(base, original, dict(target, **{key: "0" * 64}))
            with self.assertRaises(self.helper.ReleaseError):
                switch(active, target, dict(prior, **{key: "0" * 64}))

    def test_domestic_single_send_candidate_preserves_existing_routes_and_timeouts(self):
        from release import WEB_TARGET, SO_TARGET, SO_ROLLBACK, SO_ARTIFACT, SO_PINS, manifest_filename
        review = json.loads((OVERLAY.parent / "so-additions.json").read_text())
        self.assertEqual(review["config_digest"], SO_TARGET[1])
        row, = review["additions"]
        self.assertEqual(row["engine"], "360search")
        self.assertIs(row["domestic"], True)
        original = dict(registry_digest=WEB_TARGET[0], config_digest=WEB_TARGET[1], manifest="/old/review.json")
        target, prior = [dict(registry_digest=key[0], config_digest=key[1], artifact_digest=SO_ARTIFACT,
                              manifest_sha256=SO_PINS[key], manifest=path)
                         for key, path in ((SO_TARGET, "/new/review.json"), (SO_ROLLBACK, "/new/prior-supply.json"))]
        self.assertEqual(manifest_filename(prior), "prior-supply.json")
        base = {"use_default_settings": {"engines": {"keep_only": ["s1search"]}},
                "outgoing": {"request_timeout": 5.0, "max_request_timeout": 5.0,
                             "wag_protection": {"enabled": True, "root": "/var/lib/wag-route-probe",
                                                "artifact_manifest": original["manifest"]}},
                "engines": [{"name": "s1search"}]}
        switch = self.helper.switched_settings
        active = switch(base, original, target)
        self.assertEqual(active["engines"][-1], {"name": "360search", "disabled": False, "inactive": False,
                                                 "categories": ["general"], "timeout": 3.0, "proxies": {}})
        self.assertEqual(active["outgoing"]["request_timeout"], 5.0)
        restored = switch(active, target, prior)
        self.assertEqual(restored["engines"], base["engines"])
        self.assertEqual(restored["use_default_settings"], base["use_default_settings"])
        self.assertEqual(restored["outgoing"]["max_request_timeout"], 5.0)
        self.assertEqual(switch(restored, prior, target), active)
        for key in ("artifact_digest", "manifest_sha256"):
            with self.assertRaises(self.helper.ReleaseError):
                switch(base, original, dict(target, **{key: "0" * 64}))
            with self.assertRaises(self.helper.ReleaseError):
                switch(active, target, dict(prior, **{key: "0" * 64}))

    def test_image_config_rollback_retains_registry_and_reverses_settings(self):
        from release import IMAGE_INSTALLATIONS
        for artifact, pins in IMAGE_INSTALLATIONS.items():
            with self.subTest(artifact=artifact):
                self.check_image_rollback(artifact, pins)

    def check_image_rollback(self, artifact, pins):
        from release import (IMAGE_TARGET, IMAGE_ROLLBACK, IMAGE_INSTALLATIONS, manifest_filename,
                             verify_artifact_registry_transition)
        images, text = [dict(registry_digest=key[0], config_digest=key[1], artifact_digest=artifact,
                             manifest_sha256=pins[key], manifest=path)
                        for key, path in ((IMAGE_TARGET, "/review.json"), (IMAGE_ROLLBACK, "/text-only.json"))]
        base = {"use_default_settings": {"engines": {"keep_only": ["quark"]}},
                "outgoing": {"request_timeout": 3.0, "max_request_timeout": 3.0,
                             "wag_protection": {"enabled": True, "root": "/var/lib/wag-route-probe",
                                                "artifact_manifest": text["manifest"]}},
                "engines": [{"name": "quark", "disabled": True, "inactive": True}]}
        self.assertEqual(manifest_filename(text), "text-only.json")
        for other in IMAGE_INSTALLATIONS.keys() - {artifact}:
            mixed = dict(text, manifest_sha256=IMAGE_INSTALLATIONS[other][IMAGE_ROLLBACK])
            self.assertEqual(manifest_filename(mixed), "review.json")
            with self.assertRaises(self.helper.ReleaseError):
                verify_artifact_registry_transition(images, mixed, SOURCE)
        verify_artifact_registry_transition(text, images, SOURCE)
        verify_artifact_registry_transition(images, text, SOURCE)
        active = self.helper.switched_settings(base, text, images)
        self.assertEqual(len(active["engines"]), 1 + len(IMAGE_ENGINES))
        self.assertEqual(self.helper.switched_settings(active, images, text), base)
        for changed in (dict(text, manifest_sha256="0" * 64), dict(text, artifact_digest="b" * 64)):
            with self.assertRaises(self.helper.ReleaseError):
                self.helper.switched_settings(active, images, changed)

    def test_image_switch_is_directional_and_preserves_existing_holds(self):
        from unittest.mock import patch
        from release import REVIEWED_IMAGE_ADDITIONS
        pair = (("prior", "before"), ("candidate", "after"))
        old, new = [dict(registry_digest=r, config_digest=c, manifest=f"/{r}/review.json") for r, c in pair]
        base = {"use_default_settings": {"engines": {"keep_only": ["quark"]}},
                "outgoing": {"wag_protection": {"enabled": True, "root": "/var/lib/wag-route-probe",
                                                "artifact_manifest": old["manifest"]}},
                "engines": [{"name": "quark", "disabled": True, "inactive": True}]}
        original = copy.deepcopy(base)
        with self.assertRaises(self.helper.ReleaseError):
            self.helper.switched_settings(base, old, new)
        with patch.dict(REVIEWED_IMAGE_ADDITIONS, {pair: ("demo images",)}):
            result = self.helper.switched_settings(base, old, new)
            self.assertEqual(result["outgoing"]["max_request_timeout"], BUDGET)
            self.assertEqual(result["outgoing"]["request_timeout"], BUDGET)
            self.assertEqual(base, original)
            self.assertEqual(result["engines"][0], original["engines"][0])
            self.assertEqual(result["engines"][1], {"name": "demo images", "categories": ["images"],
                                                   "disabled": False, "inactive": False})
            self.assertEqual(result["use_default_settings"]["engines"]["keep_only"], ["demo images", "quark"])
            with self.assertRaises(self.helper.ReleaseError):
                self.helper.switched_settings(result, new, old)
            base["use_default_settings"]["engines"]["keep_only"].append("other")
            with self.assertRaises(self.helper.ReleaseError):
                self.helper.switched_settings(base, old, new)

    def test_reviewed_native_route_switch_is_narrow_and_immutable(self):
        from release import CHINASO_ROUTE
        previous, candidate = [dict(registry_digest=r, config_digest=c, manifest=f"/{r}/review.json")
                               for r, c in CHINASO_ROUTE]
        proxy = {"all://": ["http://127.0.0.1:7890"]}
        base = {"use_default_settings": {"engines": {"keep_only": ["bing", "chinaso news", "quark", "yandex"]}},
                "outgoing": {"proxies": proxy, "wag_protection": {
                    "enabled": True, "root": "/var/lib/wag-route-probe", "artifact_manifest": previous["manifest"]}},
                "engines": [{"name": "bing", "proxies": proxy}, {"name": "yandex", "proxies": proxy},
                            {"name": "quark", "disabled": True},
                            {"name": "chinaso news", "engine": "chinaso", "inactive": False, "disabled": False}]}
        original = copy.deepcopy(base)
        actual = self.helper.switched_settings(base, previous, candidate)
        self.assertEqual(base, original)
        self.assertEqual(actual["engines"][-1].pop("proxies"), {})
        self.assertEqual(actual["outgoing"]["wag_protection"].pop("artifact_manifest"), candidate["manifest"])
        actual["outgoing"]["wag_protection"]["artifact_manifest"] = previous["manifest"]
        self.assertEqual(actual, original)
        for index, override in ((0, {"proxies": {}}), (1, {"network": "default"}), (2, {"disabled": False}),
                                (3, {"proxies": None}), (3, {"inactive": True}), (3, {"engine": "bing"})):
            changed = copy.deepcopy(base)
            changed["engines"][index].update(override)
            with self.subTest(override=override), self.assertRaises(self.helper.ReleaseError):
                self.helper.switched_settings(changed, previous, candidate)
        with self.assertRaises(self.helper.ReleaseError):
            self.helper.switched_settings(base, previous, dict(candidate, config_digest="a" * 64))

    def test_chinaso_parser_only_artifact_revision_preserves_settings_and_rolls_back(self):
        import release
        from unittest.mock import patch

        previous = dict(
            registry_digest="93b7a41e24f83aafdabee08aa959cf0533c462eeddffb08dac294062a45a1436",
            config_digest="21cbed0c08e6944d8ea0b63f080112e47f55357e5259fa7b371dc0c4c545233a",
            artifact_digest="9f2960033eeb87a26a42091831b762c69bdbc4dc0b837b8faa2494385161529a",
            manifest_sha256="cfa52aef0847d8fe082ab8eb5f45b4715ac671a70ff322ea842034a40f54264d",
            manifest="/old/review.json",
        )
        candidate = dict(
            registry_digest="e7801f06002f791f6992b617fd51761753277474ff1cbff3b82668120aa2b79b",
            config_digest=previous["config_digest"],
            artifact_digest="98887c24d0383e3e2c592452efd4454dc6229dd3d8a218c988aabe049362f9e7",
            manifest_sha256="335975d4a0c185106eaf270099bbc6ce36c61bf88943aa7ac835c380bd4dd8df",
            manifest="/new/review.json",
        )
        receipt = dict(verified=True, old_registry_digest=previous["registry_digest"],
                       new_registry_digest=candidate["registry_digest"], engines=["chinaso news"])
        with patch.object(release, "load", return_value={"python_executable": sys.executable}), \
                patch.object(release, "run", return_value=(json.dumps(receipt), "")) as native:
            release.verify_artifact_registry_transition(previous, candidate, SOURCE)
            native.return_value = json.dumps(dict(receipt, new_registry_digest="0" * 64)), ""
            with self.assertRaises(release.ReleaseError):
                release.verify_artifact_registry_transition(previous, candidate, SOURCE)

        base = {"use_default_settings": {"engines": {"keep_only": ["chinaso news"]}},
                "outgoing": {"wag_protection": {"enabled": True, "root": "/var/lib/wag-route-probe",
                                                 "artifact_manifest": previous["manifest"]}},
                "engines": [{"name": "chinaso news", "engine": "chinaso", "disabled": False, "inactive": False}]}
        active = self.helper.switched_settings(base, previous, candidate)
        expected = copy.deepcopy(base)
        expected["outgoing"]["wag_protection"]["artifact_manifest"] = candidate["manifest"]
        self.assertEqual(active, expected)
        self.assertEqual(self.helper.switched_settings(active, candidate, previous), base)

    def test_approved_native_projection_is_preserved(self):
        base = yaml.safe_load(BASE)
        with tempfile.TemporaryDirectory() as folder:
            manifest = Path(folder) / "approved-manifest.json"
            base["outgoing"]["wag_protection"] = {
                "enabled": True,
                "root": "/var/lib/wag-route-probe",
                "artifact_manifest": str(manifest),
            }
            old = os.environ.get("WAG_UWSGI_CONFIG")
            os.environ["WAG_UWSGI_CONFIG"] = str(Path(folder) / "missing.ini")
            try:
                expected = self.helper.digest(self.helper.canonical(
                    self.helper.native_digest_projection(base)))
                manifest.write_text(json.dumps({"config_digest": expected}), encoding="utf-8")
                self.assertTrue(self.helper.preserve_approved_native_config(base))
            finally:
                if old is None:
                    os.environ.pop("WAG_UWSGI_CONFIG", None)
                else:
                    os.environ["WAG_UWSGI_CONFIG"] = old

    def test_enabled_engine_timeouts_cannot_raise_the_budget(self):
        merged = self.engines(self.merged)
        for name in ENABLED:
            self.assertLessEqual(merged[name].get("timeout", BUDGET), BUDGET, name)

    def test_chinaso_direct_route_is_explicit_when_no_operator_override_exists(self):
        merged = self.engines(self.merged)
        self.assertEqual(merged["chinaso news"].get("proxies"), {})

    def test_chinaso_operator_proxy_override_survives_overlay(self):
        base = yaml.safe_load(BASE)
        base["engines"].append({
            "name": "chinaso news",
            "disabled": False,
            "proxies": {"https://": ["http://operator-proxy.invalid:8080"]},
        })
        merged = self.engines(self.helper.merge(base, self.overlay))
        self.assertEqual(
            merged["chinaso news"]["proxies"],
            {"https://": ["http://operator-proxy.invalid:8080"]},
        )

    def test_operator_proxy_map_and_unrelated_settings_survive_the_merge(self):
        self.assertEqual(self.merged["outgoing"]["proxies"], self.base["outgoing"]["proxies"])
        self.assertEqual(self.merged["outgoing"]["unrelated"], "keep")
        self.assertEqual(self.merged["search"]["default_lang"], "zh-CN")
        self.assertEqual(self.engines(self.merged)["google"]["engine"], "operator-google-backend")

    def test_projection_covers_the_reviewed_fields_and_hides_secrets(self):
        projection = self.helper.effective(self.merged, self.names)
        self.assertEqual(projection["outgoing"]["request_timeout"], BUDGET)
        self.assertEqual(projection["outgoing"]["max_request_timeout"], BUDGET)
        engines = {e["name"]: e for e in projection["engines"]}
        self.assertEqual(set(engines), set(self.names))
        for name in ENABLED:
            self.assertEqual(engines[name]["disabled"], False, name)
            self.assertLessEqual(engines[name].get("timeout", BUDGET), BUDGET, name)
            self.assertTrue(engines[name]["categories"], name)
        self.assertTrue(engines["quark"]["inactive"])
        self.assertEqual(engines["chinaso news"]["categories"], ["news"])
        blob = json.dumps(projection, sort_keys=True)
        for secret in ("dummy-settings-secret", "dummy-engine-secret", "dummy-user", "dummy-password"):
            self.assertNotIn(secret, blob)

    def test_projection_digest_tracks_every_reviewed_field(self):
        baseline = self.helper.provenance(self.helper.effective(self.merged, self.names))
        mutations = {
            "budget": lambda s: s["outgoing"].__setitem__("request_timeout", 8.0),
            "ceiling": lambda s: s["outgoing"].__setitem__("max_request_timeout", 8.0),
            "engine state": lambda s: self.engines(s)["quark"].__setitem__("disabled", False),
            "engine activity": lambda s: self.engines(s)["quark"].__setitem__("inactive", False),
            "engine timeout": lambda s: self.engines(s)["bing"].__setitem__("timeout", 4.0),
            "engine categories": lambda s: self.engines(s)["chinaso news"].__setitem__("categories", ["general"]),
        }
        for label, mutate in mutations.items():
            with self.subTest(label):
                drifted = yaml.safe_load(yaml.safe_dump(self.merged, sort_keys=False))
                mutate(drifted)
                self.assertNotEqual(self.helper.provenance(self.helper.effective(drifted, self.names)), baseline)

    def test_invalid_engine_timeout_is_rejected(self):
        for value in ("3.0", True, 0, -1.0, None):
            with self.subTest(value):
                drifted = yaml.safe_load(yaml.safe_dump(self.merged, sort_keys=False))
                self.engines(drifted)["yandex"]["timeout"] = value
                with self.assertRaises(self.helper.ReleaseError):
                    self.helper.effective(drifted, self.names)

    def test_merge_is_idempotent_and_byte_stable(self):
        once = self.helper.merge(self.base, self.overlay)
        twice = self.helper.merge(once, self.overlay)
        self.assertEqual(once, twice, "re-applying the reviewed overlay must be a no-op")
        again = self.helper.merge(self.base, self.overlay)
        dump = lambda value: yaml.safe_dump(value, sort_keys=False, allow_unicode=True)
        self.assertEqual(dump(once), dump(twice))
        self.assertEqual(dump(once), dump(again))
        self.assertEqual(once, self.merged)

class OverlayCliTests(unittest.TestCase):
    """Apply the reviewed overlay twice over a disposable file, with stubs only."""

    def setUp(self):
        if not sys.platform.startswith("linux"):
            self.skipTest("the overlay CLI relies on Linux chown/fsync semantics")
        if not shutil.which("bash") or not os.path.exists("/usr/bin/env"):
            self.skipTest("bash is required to drive the overlay wrapper")
        self.temp = tempfile.TemporaryDirectory(prefix="wag-overlay-")
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        if root.resolve() != root:
            self.skipTest("overlay roots must be canonical directories")
        self.bin = root / "bin"
        self.bin.mkdir()
        self.effects = root / "effects"
        self.effects.touch()
        self.stub("systemctl", 'printf "systemctl %s\\n" "$*" >> "$WAG_TEST_EFFECTS"\n'
                               'if [[ "$1" == "is-active" ]]; then '
                               'if [[ "${OVERLAY_INACTIVE:-}" == 1 ]]; then printf "inactive\\n"; exit 3; fi; '
                               'printf "active\\n"; fi\nexit 0\n')
        self.stub("ss", "printf 'LISTEN 0 128 127.0.0.1:8801 0.0.0.0:*\\n'\n")
        self.stub("curl", 'out=""\nconfig=0\nwhile (($#)); do case "$1" in '
                          '--output) out="$2"; shift 2;; */config) config=1; shift;; */search*) exit 19;; *) shift;; esac; done\n'
                          '[[ "$config" == 1 ]] || exit 20\n'
                          '[[ "${OVERLAY_INACTIVE:-}" != 1 ]] || exit 7\n'
                          'printf \'config\\n\' >> "$WAG_TEST_EFFECTS"\n'
                          'printf \'%s\\n\' \'{"categories":["general"],"engines":[{"name":"bing"}]}\' > "$out"\n')
        self.env = {**os.environ, "PATH": str(self.bin) + os.pathsep + os.environ.get("PATH", ""),
                    "WAG_TEST_EFFECTS": str(self.effects), "WAG_OVERLAY_ATTEMPTS": "1", "WAG_OVERLAY_DELAY": "0"}
        self.settings = root / "settings.yml"
        self.settings.write_text(BASE, encoding="utf-8")
        self.settings.chmod(0o640)

    def stub(self, name, body):
        file = self.bin / name
        file.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
        file.chmod(0o755)

    def apply(self, stamp):
        command = [str(WRAPPER), "--settings", str(self.settings),
                   "--backup-root", str(Path(self.temp.name) / ("backups-" + stamp)), "--stamp", stamp]
        result = subprocess.run(["bash", *command], capture_output=True, text=True, env=self.env, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def test_apply_is_idempotent_over_a_disposable_settings_file(self):
        # The stubs must really shadow the host commands before anything runs.
        for name in ("systemctl", "ss", "curl"):
            with self.subTest(name):
                resolved = shutil.which(name, path=self.env["PATH"])
                self.assertEqual(Path(resolved).resolve() if resolved else None, (self.bin / name).resolve())
        self.apply("t1")
        first = self.settings.read_bytes()
        merged = yaml.safe_load(first.decode("utf-8"))
        engines = {e["name"]: e for e in merged["engines"]}
        self.assertEqual(merged["outgoing"]["request_timeout"], BUDGET)
        self.assertEqual(merged["outgoing"]["max_request_timeout"], BUDGET)
        self.assertTrue(engines["quark"]["disabled"])
        self.assertTrue(engines["quark"]["inactive"])
        self.assertTrue(engines["brave"]["disabled"])
        # A secret-bearing key of an operator engine entry is left untouched.
        self.assertEqual(engines["google"]["api_key"], "dummy-engine-secret")
        self.assertIn("systemctl restart searxng.service", self.effects.read_text())
        self.apply("t2")
        self.assertEqual(self.settings.read_bytes(), first, "a repeated apply must produce identical settings")
        attempts = []
        for stamp in ("t1", "t2"):
            state = Path(self.temp.name) / f"backups-{stamp}" / f"overlay-{stamp}" / "state.json"
            attempts.append(json.loads(state.read_text())["release_id"])
        for attempt in attempts:
            self.assertRegex(attempt, r"^[0-9a-f]{32}$")
        self.assertNotEqual(*attempts)
        self.assertIn("config", self.effects.read_text().splitlines())

    def test_held_apply_writes_settings_without_restarting_native(self):
        backup = Path(self.temp.name) / "held-backup"
        stopped_env = {**self.env, "OVERLAY_INACTIVE": "1"}
        prepare = subprocess.run(
            [sys.executable, str(HELPER), "prepare", str(self.settings), str(OVERLAY), "--backup", str(backup)],
            capture_output=True, text=True, env=self.env, timeout=30,
        )
        self.assertEqual(prepare.returncode, 0, prepare.stdout + prepare.stderr)

        apply = subprocess.run(
            [sys.executable, str(HELPER), "apply", str(backup), "--hold-native"],
            capture_output=True, text=True, env=stopped_env, timeout=30,
        )
        self.assertEqual(apply.returncode, 0, apply.stdout + apply.stderr)
        self.assertTrue(yaml.safe_load(self.settings.read_text())["outgoing"]["wag_protection"]["enabled"])
        self.assertTrue(json.loads((backup / "state.json").read_text())["native_held"])
        self.assertIn("systemctl stop searxng.service", self.effects.read_text())
        self.assertNotIn("systemctl restart searxng.service", self.effects.read_text())
        self.assertNotIn("config", self.effects.read_text().splitlines())

        verify_held = subprocess.run(
            [sys.executable, str(HELPER), "verify", str(backup), "--hold-native"],
            capture_output=True, text=True, env=stopped_env, timeout=30,
        )
        self.assertEqual(verify_held.returncode, 0, verify_held.stdout + verify_held.stderr)
        self.assertNotIn("config", self.effects.read_text().splitlines())

        verify_active = subprocess.run(
            [sys.executable, str(HELPER), "verify", str(backup), "--hold-native"],
            capture_output=True, text=True, env=self.env, timeout=30,
        )
        self.assertNotEqual(verify_active.returncode, 0)

        verify_live = subprocess.run(
            [sys.executable, str(HELPER), "verify", str(backup)],
            capture_output=True, text=True, env=stopped_env, timeout=30,
        )
        self.assertNotEqual(verify_live.returncode, 0)
        self.assertNotIn("config", self.effects.read_text().splitlines())

        restore = subprocess.run(
            [sys.executable, str(HELPER), "restore", str(backup)],
            capture_output=True, text=True, env=self.env, timeout=30,
        )
        self.assertEqual(restore.returncode, 0, restore.stdout + restore.stderr)
        self.assertEqual(self.settings.read_bytes(), BASE.encode())
        self.assertNotIn("systemctl restart searxng.service", self.effects.read_text())

    def test_artifact_rotation_and_interrupted_restore(self):
        helper = load_helper()
        root = self.settings.parent
        ini = root / "uwsgi-wag-artifact.ini"
        def fixture(label):
            manifest = root / (label + ".json")
            manifest.write_text(json.dumps({"module_root": "/" + label}))
            return {"manifest": str(manifest), "config_digest": "c"*64}
        previous, candidate = fixture("old"), fixture("new")
        base = helper.merge(yaml.safe_load(BASE), helper.mapping(OVERLAY))
        base["outgoing"]["wag_protection"]["artifact_manifest"] = previous["manifest"]
        self.settings.write_text(yaml.safe_dump(base))
        ini.write_text(f"[uwsgi]\nenv = SEARXNG_SETTINGS_PATH={self.settings}\n"
                       "chdir = /old/searx\npythonpath = /old\nworkers = 2\n")
        original = self.settings.read_bytes(), ini.read_bytes()
        for attempt in ("interrupted", "complete"):
            tx = root / attempt
            tx.mkdir()
            backup = tx / "searxng"
            release = dict(release_id="a"*32, switch_settings=str(self.settings), switch_uwsgi=str(ini),
                           protection=candidate, switch_from=previous)
            for name in ("state.json", "provenance.json"):
                helper.save(tx / name, release)
            with patch.dict(os.environ, dict(self.env, OVERLAY_INACTIVE="1")), patch.object(
                    helper, "resolved_native_digest", return_value="c"*64):
                helper.prepare(self.settings, OVERLAY, backup, tx)
                self.assertEqual((self.settings.read_bytes(), ini.read_bytes()), original)
                with self.assertRaises(helper.ReleaseError):
                    helper.operate("apply", backup)
                ini.write_bytes(original[1] + b"pythonpath = /other\n")
                with self.assertRaises(helper.ReleaseError):
                    helper.operate("apply", backup, hold_native=True)
                ini.write_bytes(original[1])
                if attempt == "interrupted":
                    real = helper.replace
                    def fail_settings(source, target, *args):
                        if target == self.settings:
                            raise OSError("interrupted")
                        real(source, target, *args)
                    with patch.object(helper, "replace", side_effect=fail_settings), self.assertRaises(OSError):
                        helper.operate("apply", backup, hold_native=True)
                    self.assertEqual(self.settings.read_bytes(), original[0])
                else:
                    helper.operate("apply", backup, hold_native=True)
                    self.assertEqual(helper.mapping(self.settings)["outgoing"]["wag_protection"]["artifact_manifest"],
                                     candidate["manifest"])
                    helper.operate("verify", backup, hold_native=True)
                    ini.write_bytes(original[1])
                    with self.assertRaises(helper.ReleaseError):
                        helper.operate("verify", backup, hold_native=True)
                    ini.write_bytes(original[1].replace(b"/old", b"/new"))
                self.assertEqual(ini.read_bytes(), original[1].replace(b"/old", b"/new"))
                helper.operate("restore", backup, hold_native=True)
                self.assertEqual((self.settings.read_bytes(), ini.read_bytes()), original)
                helper.operate("prove-rollback-settings", backup, expected_protection=previous)

    def test_nested_overlay_requires_parent_attempt_before_creating_backup(self):
        tx = Path(self.temp.name) / "runtime-transaction"
        tx.mkdir()
        (tx / "state.json").write_text('{"schema":1,"status":"prepared"}')
        command = [sys.executable, str(HELPER), "prepare", str(self.settings), str(OVERLAY),
                   "--backup", str(tx / "searxng"), "--transaction", str(tx)]
        result = subprocess.run(command, capture_output=True, text=True, env=self.env, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("valid attempt ID", result.stderr)
        self.assertFalse((tx / "searxng").exists())


if __name__ == "__main__":
    unittest.main()
