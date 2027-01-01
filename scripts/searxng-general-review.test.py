"""Exercise offline grouping without importing the fork."""
from pathlib import Path
import runpy
import tempfile
import unittest

review = runpy.run_path(str(Path(__file__).with_name("searxng-general-review.py")))["review"]


class ReviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "searx/engines").mkdir(parents=True)
        (self.root / "searx/settings.yml").write_text(
            "engines:\n  - {name: sample, engine: demo, categories: general}\n"
            "  - {name: other, engine: demo, categories: images}\n")
        self.hit = dict(engine="sample", status=200, results=15, sources=["sample"],
                        unresponsive=[], elapsed=1.5, domain_hits=1, domain_ranks=[3])

    def check_group(self, expected, *samples):
        result = review(self.root, [list(samples)])
        self.assertEqual(result["general_definitions"], 1)
        self.assertEqual(list(result["groups"]), [expected])
        return result["groups"][expected][0]

    def test_preserves_adverse_history(self):
        self.check_group("unobserved")
        setup = dict(engine="sample", status=403, stage="setup")
        self.check_group("adverse_or_unattributed", setup)
        self.check_group("adverse_or_unattributed", setup, self.hit)
        for delta in [dict(error="ConnectTimeout"), dict(status=403),
                      dict(results=0, sources=[], domain_hits=0, domain_ranks=[]), dict(sources=["other"])]:
            self.check_group("adverse_or_unattributed", self.hit, dict(self.hit, **delta))
        self.check_group("suspension_recorded", self.hit,
                         dict(self.hit, unresponsive=[["sample", "Suspended: CAPTCHA"]]))

    def test_no_content_response_has_no_rank_or_measured_success(self):
        result = self.check_group("adverse_or_unattributed", dict(engine="sample", status=204, elapsed=0.957))
        self.assertEqual(result["observations"], {"failed_or_unknown": 1})
        self.assertEqual((result["attributed_nonempty"], result["measured"], result["fast_top10_hits"]), (0, 0, 0))

    def test_multiple_fast_hits_retain_distinct_outcomes_and_counts(self):
        result = self.check_group("review_history", self.hit, dict(self.hit, elapsed=2.9))
        self.assertEqual(result["slowest_local_seconds"], 2.9)
        self.assertEqual((result["measured"], result["fast_top10_hits"]), (2, 2))

    def test_duplicate_attempt_across_files_cannot_inflate_history(self):
        sample = dict(self.hit, utc="2027-01-01T04:41:46.329566+00:00")
        for copy in (dict(sample), dict(sample, status=403), dict(sample, utc=" " + sample["utc"])):
            with self.subTest(status=copy["status"]), self.assertRaisesRegex(ValueError, "duplicate engine"):
                review(self.root, [[sample], [copy]])

    def test_equal_response_bodies_at_different_times_remain_distinct(self):
        sample = dict(self.hit, utc="2027-01-01T04:41:46+00:00", sha256="a" * 64)
        later = dict(sample, utc="2027-01-01T04:42:46+00:00")
        result = self.check_group("review_history", sample, later, dict(sample, engine="other", sources=["other"]))
        self.assertEqual(result["attributed_nonempty"], 2)

    def test_missing_fields_and_time_boundary(self):
        for key in ("status", "sources"):
            self.check_group("missing_http_or_source", {k: v for k, v in self.hit.items() if k != key})
        self.check_group("missing_elapsed", dict(self.hit, elapsed=None))
        self.check_group("reached_time_limit", self.hit, dict(self.hit, elapsed=3))

    def test_does_not_combine_latency_and_rank_across_requests(self):
        late = dict(self.hit, domain_ranks=[11])
        self.check_group("no_documented_fast_top10_hit", late)
        result = self.check_group("reached_time_limit", late, dict(self.hit, elapsed=3.845))
        self.assertEqual(result["fast_top10_hits"], 0)
        result = self.check_group("review_history", self.hit, late)
        self.assertEqual((result["attributed_nonempty"], result["fast_top10_hits"]), (2, 1))


if __name__ == "__main__":
    unittest.main()
