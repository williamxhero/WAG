"""Verify discovery coverage without executing modules or exposing settings."""
import json
from pathlib import Path
import runpy
import tempfile
import unittest

import yaml


inventory = runpy.run_path(str(Path(__file__).with_name("searxng-inventory.py")))["inventory"]


class InventoryTests(unittest.TestCase):
    def test_local_elapsed_only_counts_attributed_top_ten_hits(self):
        base = dict(engine="site", status=200, results=12, sources=["site"],
                    unresponsive=[], domain_hits=1, domain_ranks=[10])
        report = self.report([dict(name="site", engine="shared")], [
            base, dict(base, elapsed=2.999), dict(base, elapsed=3), dict(base, elapsed=3.845),
            dict(base, elapsed=1, domain_ranks=[11]), dict(base, elapsed=1, sources=[]),
            dict(base, elapsed=1, status=403), dict(base, elapsed=1, domain_hits=0, domain_ranks=[])])
        self.assertEqual(report["engines"][0]["top10_local_elapsed"],
                         dict(below_3s=1, at_or_above_3s=2, unknown=1))

    def test_invalid_hit_times(self):
        for elapsed in (True, -1, "1", float("nan"), float("inf")):
            with self.subTest(elapsed=elapsed), self.assertRaisesRegex(ValueError, "invalid elapsed"):
                self.report([dict(name="site", engine="shared")], [
                    dict(engine="site", status=200, results=1, sources=["site"], unresponsive=[],
                         domain_hits=1, domain_ranks=[1], elapsed=elapsed)])

    def test_ranked_domains_count_queries_and_preserve_unknown_order(self):
        base = dict(engine="site", status=200, results=20, sources=["site"],
                    unresponsive=[], domain_hits=2)
        report = self.report([dict(name="site", engine="shared")], [
            base, dict(base, domain_ranks=[10, 15]), dict(base, domain_ranks=[11, 20]),
            dict(base, domain_hits=0), dict(base, status=403, domain_ranks=[1, 2])])
        self.assertEqual(report["engines"][0]["target_domain_ranking"],
                         dict(top10=1, later_only=1, no_hit=1, unknown=1))

    def test_invalid_target_positions_are_rejected(self):
        for ranks in (None, "12", [], [1], [True, 2], [0, 2], [1, 21], [2, 2], [3, 2], [1, 2.5]):
            with self.subTest(ranks=ranks), self.assertRaisesRegex(ValueError, "invalid target domain ranks"):
                self.report([dict(name="site", engine="shared")], [
                    dict(engine="site", status=200, results=20, sources=["site"],
                         unresponsive=[], domain_hits=2, domain_ranks=ranks)])

    def test_module_key_hint_does_not_execute_or_disclose_defaults(self):
        for declaration in ("api_key = 'private-marker'", "api_key: str = read_secret()"):
            with self.subTest(declaration=declaration):
                (self.modules / "keyed.py").write_text(declaration + "\nraise RuntimeError()\n")
                report = self.report([dict(name="site", engine="keyed")])
                self.assertTrue(report["engines"][0]["api_key_hint"])
                self.assertNotIn("private-marker", json.dumps(report))

    def test_local_key_variable_is_not_module_configuration(self):
        (self.modules / "local.py").write_text("def request():\n    api_key = 'local'\n")
        report = self.report([dict(name="site", engine="local")])
        self.assertFalse(report["engines"][0]["api_key_hint"])

    def test_domain_evidence_requires_explicit_counts_and_clean_attribution(self):
        config = [dict(name=name, engine="shared") for name in ("site", "unmeasured")]
        base = dict(engine="site", status=200, results=3, unresponsive=[], sources=["site"])
        report = self.report(config, [base, dict(base, domain_hits=2),
            dict(base, domain_hits=0, matching_titles=3), dict(base, results=0, domain_hits=0, sources=[]),
            dict(base, domain_hits=1, status=403), dict(base, domain_hits=1, sources=["other"]),
            dict(base, engine="unmeasured", sources=["unmeasured"], matching_titles=3)])
        self.assertEqual(report["engines"][0]["target_domain_queries"],
                         dict(hit=1, nonempty_miss=1, empty=1))
        self.assertIsNone(report["engines"][1]["target_domain_queries"])
        for bad in (True, -1, 4, "1", 1.5, None):
            with self.assertRaisesRegex(ValueError, "invalid target domain count"):
                self.report(config, [dict(base, domain_hits=bad)])

    def test_legacy_observations_do_not_imply_domain_measurements(self):
        base = dict(engine="site", results=2, unresponsive=[], domain_hits=1)
        report = self.report([dict(name="site", engine="shared")], [
            dict(base, status=200), dict(base, sources=["site"]),
            dict(base, status=200, results=0, domain_hits=0, sources=["other"]),
            dict(base, status=200, results=0, domain_hits=0)])
        self.assertIsNone(report["engines"][0]["target_domain_queries"])
        self.assertEqual(report["engines"][0]["observations"], dict(nonempty=2, empty=2))

    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.modules = self.root / "searx" / "engines"
        self.modules.mkdir(parents=True)
        (self.modules / "shared.py").write_text(
            "categories: list[str] = ['news']\nabout = {'require_api_key': True}\nraise RuntimeError()\n")
        (self.modules / "fallback.py").write_text("paging = True\n")
        (self.modules / "computed.py").write_text("categories = get_categories()\n")

    def report(self, rows, *observations):
        (self.modules.parent / "settings.yml").write_text(yaml.safe_dump({"engines": rows}))
        return inventory(self.root, observations)

    def test_setup_does_not_establish_a_search(self):
        config = [dict(name="site", engine="shared")]
        setup = dict(engine="site", stage="setup", status=403)
        report = self.report(config, [setup])
        row = report["engines"][0]
        self.assertEqual(row["observations"], {"setup_only": 1})
        self.assertEqual(row["setup_reasons"], {"denied": 1})
        self.assertEqual(row["failure_reasons"], {})
        self.assertIsNone(row["target_domain_queries"])
        for delta in (dict(results=0), dict(domain_hits=1), dict(stage="other")):
            with self.assertRaises(ValueError):
                self.report(config, [dict(setup, **delta)])

    def test_defaults_overrides_and_unknowns(self):
        report = self.report([
            dict(name="site news", engine="shared", disabled=True),
            dict(name="site images", engine="shared", categories="images, general", inactive=True),
            dict(name="fallback", engine="fallback", api_key="hidden-secret"),
            dict(name="computed", engine="computed"), dict(name="missing", engine="missing"),
        ])
        self.assertEqual(report["unobserved"], dict(news=["site news"], images=["site images"],
                                                    general=["fallback", "site images"]))
        self.assertEqual(report["unresolved_categories"], ["computed", "missing"])
        self.assertTrue(report["engines"][0]["disabled"])
        self.assertTrue(report["engines"][1]["inactive"])
        self.assertTrue(all(row["api_key_hint"] for row in report["engines"][:3]))
        self.assertNotIn("hidden-secret", json.dumps(report))

    def test_specialist_and_uncategorized_sources_remain_discoverable(self):
        report = self.report([
            dict(name="photo", engine="shared", categories=["stock images", "stock images", "web"]),
            dict(name="icon", engine="shared", categories=["icons"]),
            dict(name="unknown", engine="computed"),
            dict(name="empty", engine="shared", categories=[]),
        ], [dict(engine="icon", results=0, unresponsive=[])])
        self.assertEqual(report["unobserved"], {
            "general": [], "news": [], "images": [], "stock images": ["photo"], "web": ["photo"], "icons": []})
        self.assertEqual(report["unobserved_without_category"], ["empty", "unknown"])

    def test_keep_failures_and_never_credit_another_engine(self):
        sample = dict(engine="site", results=2, unresponsive=[])
        report = self.report([dict(name="site", engine="shared")],
                             [sample, dict(sample, sources=["other"]), dict(sample, results=0)],
                             [dict(sample, status=403), dict(sample, unresponsive=[["site", "timeout"]]),
                              dict(engine="site", error="private-body"), dict(sample, engine="unknown")])
        self.assertEqual(report["observed"], 1)
        self.assertEqual(report["outcome_counts"], {"mixed": 1})
        self.assertEqual(report["unmatched_receipt_count"], 1)
        self.assertEqual(report["engines"][0]["observations"],
                         dict(nonempty=1, unattributed=1, empty=1, failed_or_unknown=3))
        self.assertNotIn("private-body", json.dumps(report))

    def test_duplicate_and_unsafe_module(self):
        for rows in ([dict(name="a", engine="shared")] * 2, [dict(name="b", engine="../secret")]):
            with self.assertRaises(ValueError):
                self.report(rows)

    def test_failure_categories_are_bounded_and_engine_specific(self):
        rows = [dict(engine="site", **fields) for fields in (
            dict(status=403), dict(status=429), dict(error="ConnectError"), dict(error="ConnectTimeout"),
            dict(unresponsive=[["other", "timeout"]]),
            dict(unresponsive=[["site", "Suspended: CAPTCHA"]]),
            dict(unresponsive=[["site", "timeout"]]),
            dict(unresponsive=[["site", "private detail"]]),
            dict(status=["private detail"]), dict(unresponsive=[], results=0))]
        report = self.report([dict(name="site", engine="shared")], rows)
        self.assertEqual(report["engines"][0]["failure_reasons"],
                         dict(denied=1, rate_limited=1, connect=1, connect_timeout=1, unknown=3, timeout=1))
        self.assertEqual(report["engines"][0]["suspension_reasons"], {"captcha": 1})
        self.assertNotIn("private detail", json.dumps(report))

    def test_outcomes_count_names_once_and_retain_prior_suspensions(self):
        rows = [dict(name=name, engine="shared") for name in ("a", "b", "c", "missing")]
        ok = dict(engine="a", results=1, unresponsive=[])
        report = self.report(rows, [ok, ok, dict(ok, engine="b"), dict(ok, engine="unknown")],
                             [dict(engine="b", unresponsive=[["b", "Suspended: CAPTCHA"]]),
                              dict(engine="c", status=403)])
        self.assertEqual(report["outcome_counts"], dict(nonempty=1, mixed=1, failed_or_unknown=1))
        self.assertEqual(sum(report["outcome_counts"].values()), report["observed"])

    def test_challenge_on_201_is_attributed_only_to_the_matching_engine(self):
        rows = [dict(engine="site", status=201, unresponsive=[[name, "CAPTCHA"]]) for name in ("site", "other")]
        report = self.report([dict(name="site", engine="shared")], rows)
        self.assertEqual(report["engines"][0]["failure_reasons"], {"captcha": 1, "http": 1})

    def test_categories_count_names_once_and_keep_denial_separate_from_empty(self):
        rows = [dict(name="site", engine="shared", categories=["general", "news", "news"]),
                dict(name="other", engine="shared"), dict(name="pending", engine="fallback")]
        report = self.report(rows, [
            dict(engine="site", status=200, results=0, unresponsive=[["site", "access denied"]]),
            dict(engine="other", results=1, unresponsive=[]),
            dict(engine="other", unresponsive=[["other", "Suspended: timeout"]])])
        self.assertEqual(report["category_counts"], {
            "news": {"failed_or_unknown": 1, "mixed": 1},
            "general": {"failed_or_unknown": 1, "unobserved": 1}})
        self.assertEqual(report["engines"][0]["failure_reasons"], {"denied": 1})

    def test_suspension_is_not_a_success_or_empty_result(self):
        report = self.report([dict(name="test", engine="shared")],
                             [dict(engine="test", results=0, unresponsive=[["test", "Suspended: CAPTCHA"]])])
        self.assertEqual(report["suspended_only"], ["test"])
        self.assertEqual(report["engines"][0]["observations"], {"suspended": 1})


if __name__ == "__main__":
    unittest.main()
