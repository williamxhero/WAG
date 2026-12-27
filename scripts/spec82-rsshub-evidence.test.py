"""Offline consistency checks for dated RSSHub source and robots evidence."""
import hashlib
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP_PATH = ROOT / "docs/spec82-rsshub-source-map-20261228.json"
MAP_MD_PATH = ROOT / "docs/spec82-rsshub-source-map-20261228.md"
ROBOTS_PATH = ROOT / "docs/spec82-rsshub-robots-review-20261228.json"
ROBOTS_MD_PATH = ROOT / "docs/spec82-rsshub-robots-review-20261228.md"


class RSSHubEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source_map = json.loads(MAP_PATH.read_text(encoding="utf-8"))
        cls.robots = json.loads(ROBOTS_PATH.read_text(encoding="utf-8"))

    def test_source_map_matches_catalog_and_pinned_revision(self):
        catalog_path = ROOT / self.source_map["catalog_path"]
        self.assertEqual(
            hashlib.sha256(catalog_path.read_bytes()).hexdigest(),
            self.source_map["catalog_sha256"],
        )
        self.assertEqual(self.source_map["rsshub_repository"], "DIYgod/RSSHub")
        self.assertEqual(len(self.source_map["rsshub_commit"]), 40)
        self.assertEqual(len(self.source_map["routes"]), 91)
        self.assertEqual(len({row["source_line"] for row in self.source_map["routes"]}), 91)
        self.assertTrue(all(row["namespace_source"] and row["route_handler_source"] for row in self.source_map["routes"]))

    def test_radar_pattern_summary_matches_route_rows(self):
        routes = self.source_map["routes"]
        with_patterns = [row for row in routes if row.get("radar_source_urls")]
        pattern_count = sum(len(row["radar_source_urls"]) for row in routes)
        handler_count = len({row["route_handler_source"] for row in with_patterns})
        self.assertEqual(len(with_patterns), self.source_map["matched_radar_source_route_count"])
        self.assertEqual(pattern_count, self.source_map["radar_source_reference_count"])
        self.assertEqual((len(with_patterns), handler_count, pattern_count), (64, 62, 357))

    def test_documented_map_digest_matches_bytes(self):
        digest = hashlib.sha256(MAP_PATH.read_bytes()).hexdigest()
        markdown = MAP_MD_PATH.read_text(encoding="utf-8")
        self.assertIn(f"map JSON SHA-256 is `{digest}`", markdown)
        self.assertIn(digest, self.robots["source_map_sha256"])

    def test_robots_report_covers_candidate_routes_and_is_bound_to_map(self):
        routes = self.robots["routes"]
        mapped = {row["route"] for row in self.source_map["routes"]}
        reviewed = [route for host in routes for route in host["candidate_routes"]]
        self.assertEqual(self.robots["route_count"], len(mapped))
        self.assertEqual(set(reviewed), mapped)
        self.assertEqual(self.robots["host_count"], len(routes))
        self.assertEqual(
            hashlib.sha256(MAP_PATH.read_bytes()).hexdigest(),
            self.robots["source_map_sha256"],
        )
        self.assertTrue(self.robots["all_routes_remain_disabled"])
        self.assertTrue(all(host["admission_status"] == "disabled" for host in routes))
        outcomes = {}
        for host in routes:
            outcomes[host["outcome"]] = outcomes.get(host["outcome"], 0) + 1
        self.assertEqual(outcomes, self.robots["status_counts"])

    def test_explicit_wildcard_denials_remain_disabled(self):
        denied = {
            host["host"]: set(host["candidate_routes"])
            for host in self.robots["routes"]
            if host["outcome"] == "robots_disallow_all"
        }
        self.assertEqual(
            denied,
            {
                "weibo.com": {"/weibo/search/hot"},
                "www.baidu.com": {"/baidu/top"},
                "www.zhihu.com": {"/zhihu/hot", "/zhihu/daily"},
            },
        )
        for host in self.robots["routes"]:
            if host["outcome"] == "robots_disallow_all":
                self.assertEqual(host["admission_status"], "disabled")

    def test_summary_does_not_claim_terms_or_route_permission(self):
        summary = ROBOTS_MD_PATH.read_text(encoding="utf-8").lower()
        self.assertIn("terms of service and content-license review has not been completed", summary)
        self.assertIn("all routes remain disabled", summary)
        self.assertRegex(summary, re.compile(r"robots observations alone do not establish permission"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
