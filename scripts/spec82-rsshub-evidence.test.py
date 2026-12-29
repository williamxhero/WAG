"""Offline consistency checks for dated RSSHub source and robots evidence."""
import hashlib
import json
import re
import unittest
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
MAP_PATH = ROOT / "docs/spec82-rsshub-source-map-20261228.json"
MAP_MD_PATH = ROOT / "docs/spec82-rsshub-source-map-20261228.md"
ROBOTS_PATH = ROOT / "docs/spec82-rsshub-robots-review-20261228.json"
ROBOTS_MD_PATH = ROOT / "docs/spec82-rsshub-robots-review-20261228.md"
TERMS_LINKS_PATH = ROOT / "docs/spec82-rsshub-terms-link-candidates-20261228.json"
TERMS_PATH = ROOT / "docs/spec82-rsshub-terms-review-20261228.json"
TERMS_MD_PATH = ROOT / "docs/spec82-rsshub-terms-review-20261228.md"
ROUTE_POLICY_PATH = ROOT / "docs/spec82-rsshub-route-source-robots-followup-20261228.json"
ROUTE_POLICY_MD_PATH = ROOT / "docs/spec82-rsshub-route-source-robots-followup-20261228.md"
REMAINING_LINKS_PATH = ROOT / "docs/spec82-rsshub-terms-link-candidates-remaining-20261228.json"
REMAINING_LINKS_MD_PATH = ROOT / "docs/spec82-rsshub-terms-link-candidates-remaining-20261228.md"
HANDLER_HOSTS_PATH = ROOT / "docs/spec82-rsshub-handler-host-inventory-20261228.json"
HANDLER_HOSTS_MD_PATH = ROOT / "docs/spec82-rsshub-handler-host-inventory-20261228.md"
HANDLER_ROBOTS_PATH = ROOT / "docs/spec82-rsshub-handler-robots-review-20261228.json"
UNOBSERVED_HOSTS_PATH = ROOT / "docs/spec82-rsshub-unobserved-handler-hosts-20261228.json"
UNOBSERVED_HOSTS_MD_PATH = ROOT / "docs/spec82-rsshub-unobserved-handler-hosts-20261228.md"
THEPAPER_FOLLOWUP_PATH = ROOT / "docs/spec82-rsshub-terms-review-thepaper-followup-20261228.json"
THEPAPER_FOLLOWUP_MD_PATH = ROOT / "docs/spec82-rsshub-terms-review-thepaper-followup-20261228.md"
NBS_FOLLOWUP_PATH = ROOT / "docs/spec82-rsshub-gov-stats-handler-policy-followup-20261229.json"
NBS_FOLLOWUP_MD_PATH = ROOT / "docs/spec82-rsshub-gov-stats-handler-policy-followup-20261229.md"
NPC_FOLLOWUP_PATH = ROOT / "docs/spec82-rsshub-gov-npc-handler-policy-followup-20261229.json"
NPC_FOLLOWUP_MD_PATH = ROOT / "docs/spec82-rsshub-gov-npc-handler-policy-followup-20261229.md"
CSRC_FOLLOWUP_PATH = ROOT / "docs/spec82-rsshub-gov-csrc-handler-policy-followup-20261229.json"
CSRC_FOLLOWUP_MD_PATH = ROOT / "docs/spec82-rsshub-gov-csrc-handler-policy-followup-20261229.md"
MIIT_FOLLOWUP_PATH = ROOT / "docs/spec82-rsshub-gov-miit-handler-policy-followup-20261229.json"
MIIT_FOLLOWUP_MD_PATH = ROOT / "docs/spec82-rsshub-gov-miit-handler-policy-followup-20261229.md"
CHINATAX_FOLLOWUP_PATH = ROOT / "docs/spec82-rsshub-gov-chinatax-handler-policy-followup-20261229.json"
NDRC_FOLLOWUP_PATH = ROOT / "docs/spec82-rsshub-gov-ndrc-handler-policy-followup-20261229.json"
WENJIAN_FOLLOWUP_PATH = ROOT / "docs/spec82-rsshub-gov-wenjian-handler-policy-followup-20261229.json"
CN_NEWS_FOLLOWUP_PATH = ROOT / "docs/spec82-rsshub-gov-cn-news-branch-policy-followup-20261229.json"
ZHENGCEKU_FOLLOWUP_PATH = ROOT / "docs/spec82-rsshub-gov-zhengceku-bmwj-policy-followup-20261229.json"


def canonical_digest(path):
    """Hash UTF-8/LF bytes so Git's Windows checkout conversion is irrelevant."""
    payload = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(payload).hexdigest()


class RSSHubEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source_map = json.loads(MAP_PATH.read_text(encoding="utf-8"))
        cls.robots = json.loads(ROBOTS_PATH.read_text(encoding="utf-8"))
        cls.terms_links = json.loads(TERMS_LINKS_PATH.read_text(encoding="utf-8"))
        cls.terms = json.loads(TERMS_PATH.read_text(encoding="utf-8"))
        cls.route_policy = json.loads(ROUTE_POLICY_PATH.read_text(encoding="utf-8"))
        cls.remaining_links = json.loads(REMAINING_LINKS_PATH.read_text(encoding="utf-8"))
        cls.handler_hosts = json.loads(HANDLER_HOSTS_PATH.read_text(encoding="utf-8"))
        cls.handler_robots = json.loads(HANDLER_ROBOTS_PATH.read_text(encoding="utf-8"))
        cls.unobserved_hosts = json.loads(UNOBSERVED_HOSTS_PATH.read_text(encoding="utf-8"))
        cls.thepaper_followup = json.loads(THEPAPER_FOLLOWUP_PATH.read_text(encoding="utf-8"))
        cls.nbs_followup = json.loads(NBS_FOLLOWUP_PATH.read_text(encoding="utf-8"))
        cls.npc_followup = json.loads(NPC_FOLLOWUP_PATH.read_text(encoding="utf-8"))
        cls.csrc_followup = json.loads(CSRC_FOLLOWUP_PATH.read_text(encoding="utf-8"))
        cls.miit_followup = json.loads(MIIT_FOLLOWUP_PATH.read_text(encoding="utf-8"))
        cls.chinatax_followup = json.loads(CHINATAX_FOLLOWUP_PATH.read_text(encoding="utf-8"))
        cls.ndrc_followup = json.loads(NDRC_FOLLOWUP_PATH.read_text(encoding="utf-8"))
        cls.wenjian_followup = json.loads(WENJIAN_FOLLOWUP_PATH.read_text(encoding="utf-8"))
        cls.cn_news_followup = json.loads(CN_NEWS_FOLLOWUP_PATH.read_text(encoding="utf-8"))
        cls.zhengceku_followup = json.loads(ZHENGCEKU_FOLLOWUP_PATH.read_text(encoding="utf-8"))

    def test_source_map_matches_catalog_and_pinned_revision(self):
        catalog_path = ROOT / self.source_map["catalog_path"]
        self.assertEqual(
            canonical_digest(catalog_path),
            self.source_map["catalog_sha256"],
        )
        self.assertEqual(self.source_map["rsshub_repository"], "DIYgod/RSSHub")
        self.assertEqual(len(self.source_map["rsshub_commit"]), 40)
        self.assertEqual(len(self.source_map["routes"]), 91)
        self.assertEqual(len({row["source_line"] for row in self.source_map["routes"]}), 91)
        self.assertTrue(all(row["namespace_source"] and row["route_handler_source"] for row in self.source_map["routes"]))

    def test_publisher_review_tracks_exact_hosts_without_promoting_a_route(self):
        review = json.loads((ROOT / "docs/spec141-publisher-review-20261229.json").read_bytes())
        self.assertEqual(review["source_map_sha256"], canonical_digest(MAP_PATH))
        self.assertEqual(review["rsshub_commit"], self.source_map["rsshub_commit"])
        self.assertEqual((review["feed_requests"], review["article_requests"], review["routes_admitted"]),
                         (0, 0, []))
        observations = {r["publisher_host"]: r for r in self.handler_robots["hosts"]}
        observations.update(json.loads((ROOT / "docs/spec82-rsshub-additional-robots-20261229.json").read_bytes()))
        homes = {urlsplit(row["url"]).hostname: row for row in review["homepages"]}
        self.assertEqual(len(homes), len(review["homepages"]))
        self.assertEqual(len(homes), 7)
        self.assertEqual({h for h, rec in homes.items() if rec["status"] != 200}, {"www.geekpark.net"})
        self.assertEqual(homes["www.geekpark.net"]["status"], 403)
        routes = [key for home in homes.values() for key in home["routes"]]
        self.assertEqual(len(routes), 10)
        self.assertEqual(len(set(routes)), 10)
        self.assertTrue(set(routes) <= {row["route"] for row in self.source_map["routes"]})
        entries = json.loads((ROOT / "docs/spec82-rsshub-handler-entry-review-20261229.json").read_bytes())
        for host, home in homes.items():
            self.assertEqual(urlsplit(home["url"]).path, "/")
            matching = observations[host].get("routes")
            if matching is None:
                matching = [r["route"] for r in entries["routes"] if r["entry"]
                            and urlsplit(r["entry"]).hostname == host]
            self.assertEqual(set(home["routes"]), set(matching))
        self.assertEqual({row["url"] for row in review["policy_or_about_pages"]}, {
            "https://www.jiemian.com/about/copyright.html", "https://www.guancha.cn/about/Copyright.shtml",
            "https://www.pingwest.com/about"})
        for row in review["homepages"] + review["policy_or_about_pages"]:
            url = urlsplit(row["url"])
            self.assertEqual((url.scheme, url.query, url.fragment, url.username), ("https", "", "", None))
            self.assertIn(url.hostname, homes)
            self.assertEqual(observations[url.hostname]["status"], 200)
            self.assertEqual(row["robots_sha256"], observations[url.hostname]["robots_sha256"])
            self.assertRegex(row["sha256"], r"^[0-9a-f]{64}$")
            self.assertTrue(0 < row["bytes"] <= 1048576)
            self.assertTrue(row["observed_at"].startswith(review["reviewed_on_utc"] + "T"))

    def test_candidate_yaml_matches_map_and_remains_disabled(self):
        text = (ROOT / "sources/feeds.yaml").read_text(encoding="utf-8")
        blocks = re.split(r"(?m)^- name: ", text)[1:]
        candidates = []
        for block in blocks:
            name = block.splitlines()[0].strip()
            route = re.search(r"(?m)^  route: (.+)$", block)
            source_line = re.search(r"(?m)^  source_line: (\d+)$", block)
            enabled = re.search(r"(?m)^  enabled: (true|false)$", block)
            self.assertIsNotNone(route)
            self.assertIsNotNone(source_line)
            self.assertIsNotNone(enabled)
            self.assertEqual(enabled.group(1), "false")
            candidates.append((name, route.group(1), int(source_line.group(1))))
        mapped = [
            (row["name"], row["route"], row["source_line"])
            for row in self.source_map["routes"]
        ]
        self.assertEqual(len(candidates), 91)
        self.assertCountEqual(candidates, mapped)

    def test_radar_pattern_summary_matches_route_rows(self):
        routes = self.source_map["routes"]
        with_patterns = [row for row in routes if row.get("radar_source_urls")]
        pattern_count = sum(len(row["radar_source_urls"]) for row in routes)
        handler_count = len({row["route_handler_source"] for row in with_patterns})
        self.assertEqual(len(with_patterns), self.source_map["matched_radar_source_route_count"])
        self.assertEqual(pattern_count, self.source_map["radar_source_reference_count"])
        self.assertEqual((len(with_patterns), handler_count, pattern_count), (64, 62, 357))

    def test_documented_map_digest_matches_bytes(self):
        digest = canonical_digest(MAP_PATH)
        markdown = MAP_MD_PATH.read_text(encoding="utf-8")
        self.assertIn(f"map JSON SHA-256 over UTF-8 with LF line endings is `{digest}`", markdown)
        self.assertIn(digest, self.robots["source_map_sha256"])

    def test_robots_report_covers_candidate_routes_and_is_bound_to_map(self):
        hosts = self.robots["hosts"]
        mapped = {row["route"] for row in self.source_map["routes"]}
        reviewed = [route for host in hosts for route in host["rsshub_routes"]]
        self.assertEqual(self.robots["rsshub_route_reference_count"], len(mapped))
        self.assertEqual(set(reviewed), mapped)
        self.assertEqual(self.robots["publisher_namespace_host_count"], len(hosts))
        self.assertEqual(
            canonical_digest(MAP_PATH),
            self.robots["source_map_sha256"],
        )
        self.assertEqual(
            self.robots["source_map_digest_format"],
            "SHA-256 of UTF-8 JSON bytes with LF line endings",
        )
        self.assertFalse(self.robots["route_level_policy_assessed"])
        self.assertEqual(
            self.robots["route_level_policy_status"],
            "not_assessed_actual_handler_source_urls_required",
        )
        self.assertTrue(self.robots["all_routes_remain_disabled"])
        self.assertTrue(all(host["admission_status"] == "disabled" for host in hosts))
        outcomes = {}
        for host in hosts:
            outcomes[host["outcome"]] = outcomes.get(host["outcome"], 0) + 1
        self.assertEqual(outcomes, self.robots["status_counts"])

    def test_explicit_wildcard_denials_remain_disabled(self):
        denied = {
            host["publisher_namespace_host"]
            for host in self.robots["hosts"]
            if host["outcome"] == "namespace_host_root_disallowed"
        }
        self.assertEqual(
            denied,
            {
                "weibo.com",
                "www.baidu.com",
                "www.zhihu.com",
            },
        )
        for host in self.robots["hosts"]:
            if host["outcome"] == "namespace_host_root_disallowed":
                self.assertEqual(host["admission_status"], "disabled")
                self.assertEqual(
                    host["route_path_decision"],
                    "not_assessed_actual_handler_source_urls_required",
                )

    def test_summary_does_not_claim_terms_or_route_permission(self):
        summary = ROBOTS_MD_PATH.read_text(encoding="utf-8").lower()
        self.assertIn("terms and content-license review now covers ten hosts", summary)
        self.assertIn("the other 52 hosts remain unreviewed", summary)
        self.assertIn("all 91 routes remain disabled", summary)
        self.assertIn("has not been evaluated against actual publisher request paths", summary)
        self.assertRegex(summary, re.compile(r"robots observations alone do not establish permission"))

    def test_terms_review_is_bound_and_has_no_positive_admission(self):
        digest = canonical_digest(MAP_PATH)
        self.assertEqual(self.terms["source_map_sha256"], digest)
        self.assertEqual(self.terms_links["source_map_sha256"], digest)
        self.assertEqual(
            self.terms["source_map_digest_format"],
            "SHA-256 of UTF-8 JSON bytes with LF line endings",
        )
        self.assertEqual(
            self.terms_links["source_map_digest_format"],
            "SHA-256 of UTF-8 JSON bytes with LF line endings",
        )
        self.assertTrue(self.terms["all_91_routes_remain_disabled"])
        self.assertEqual(len(self.terms["pages"]), 17)
        self.assertTrue(all(page["status"] == 200 and page["sha256"] for page in self.terms["pages"]))
        # Multiple policy pages can belong to the same host. Check each one.
        self.assertEqual(len({page["url"] for page in self.terms["pages"]}), len(self.terms["pages"]))
        for page in self.terms["pages"]:
            host = page["publisher_host"]
            routes = set(page["candidate_routes"])
            self.assertEqual(urlsplit(page["url"]).hostname, page.get("policy_host", host))
            self.assertRegex(page["sha256"], r"^[0-9a-f]{64}$")
            mapped_routes = {
                row["route"]
                for row in self.source_map["routes"]
                if urlsplit("https://" + row["publisher_url"].lstrip("/")).hostname == host
            }
            self.assertEqual(routes, mapped_routes)
        assessments = {page["assessment"] for page in self.terms["pages"]}
        self.assertEqual(
            assessments,
            {
                "explicit_automated_access_restriction_no_route_sampling_without_written_permission",
                "reuse_permission_not_established_keep_route_disabled",
                "explicit_crawl_and_reuse_restriction_no_route_sampling_without_written_permission",
                "reuse_permission_not_established_keep_route_disabled",
                "explicit_written_authorization_required_no_route_sampling_without_written_permission",
                "explicit_written_authorization_required_no_content_reuse_without_permission",
                "candidate_terms_url_not_terms_page_permission_unestablished_keep_route_disabled",
                "explicit_authorized_use_only_keep_route_disabled",
                "explicit_written_authorization_required_keep_route_disabled",
                "reasonable_public_information_reuse_with_conditions_permission_not_confirmed",
                "site_guide_no_content_license_keep_route_disabled",
                "conditional_cc_by_nc_attribution_and_api_policy_unverified_keep_route_disabled",
                "privacy_policy_no_content_license_keep_route_disabled",
                "written_permission_required_for_sina_owned_content_keep_route_disabled",
                "explicit_content_republication_restriction_keep_route_disabled",
            },
        )
        candidates = self.terms_links["hosts"]
        reviewed_hosts = {row["publisher_namespace_host"] for row in self.robots["hosts"]}
        self.assertEqual(self.terms_links["host_count"], len(candidates))
        self.assertTrue(all(row["host"] in reviewed_hosts for row in candidates))
        self.assertTrue(all(row["status"] == 200 for row in candidates))
        terms_status = {
            row["publisher_namespace_host"]: row["terms_status"]
            for row in self.robots["hosts"]
        }
        self.assertEqual(
            {host: terms_status[host] for host in (
                "sspai.com", "stcn.com", "www.bjnews.com.cn", "www.gov.cn",
                "www.chinanews.com.cn", "www.eeo.com.cn", "www.infzm.com",
                "huanqiu.com", "www.stats.gov.cn", "www.nmpa.gov.cn",
            )},
            {
                "sspai.com": "explicit_automated_access_and_content_use_restrictions",
                "stcn.com": "explicit_crawl_cache_and_reuse_restrictions",
                "www.bjnews.com.cn": "written_authorization_required_permission_not_established",
                "www.gov.cn": "reuse_permission_not_established_keep_route_disabled",
                "www.chinanews.com.cn": "explicit_written_authorization_required_no_route_sampling_without_written_permission",
                "www.eeo.com.cn": "explicit_written_authorization_required_no_content_reuse_without_permission",
                "www.infzm.com": "candidate_terms_url_not_terms_page_permission_unestablished_keep_route_disabled",
                "huanqiu.com": "explicit_authorized_use_only_keep_route_disabled",
                "www.stats.gov.cn": "reasonable_public_information_reuse_with_conditions_permission_not_confirmed",
                "www.nmpa.gov.cn": "site_guide_no_content_license_keep_route_disabled",
            },
        )
        markdown = TERMS_MD_PATH.read_text(encoding="utf-8").lower()
        self.assertIn("all 91 candidate routes remain disabled", markdown)
        self.assertIn("seventeen publisher terms", markdown)
        self.assertIn("does not authorize sampling", markdown)

    def test_thepaper_statement_followup_is_bound_and_keeps_routes_disabled(self):
        followup = self.thepaper_followup
        self.assertEqual(followup["publisher_host"], "thepaper.cn")
        self.assertEqual(followup["source_map_sha256"], canonical_digest(MAP_PATH))
        self.assertEqual(followup["rsshub_commit"], self.source_map["rsshub_commit"])
        mapped_routes = sorted(
            row["route"] for row in self.source_map["routes"]
            if row["publisher_url"] == "thepaper.cn"
        )
        self.assertEqual(sorted(followup["source_map_routes"]), mapped_routes)
        self.assertEqual(followup["homepage_observation"]["status"], 200)
        self.assertFalse(followup["homepage_observation"]["footer_anchor_has_href"])
        statement = followup["statement_page_observation"]
        self.assertEqual(statement["status"], 200)
        self.assertRegex(statement["sha256"], r"^[0-9a-f]{64}$")
        statement_data = followup["statement_data_observation"]
        self.assertEqual(statement_data["url"], "https://api.thepaper.cn/html/staticres/get?url=statement")
        self.assertEqual(statement_data["status"], 200)
        self.assertEqual(statement_data["response_bytes"], 12130)
        self.assertEqual(statement_data["statement_content_bytes"], 11828)
        self.assertEqual(
            statement_data["statement_content_sha256"],
            "b470df21994d335756fb37e5c616d95bc0c3f752d199bfeabd8f55021a997568",
        )
        self.assertTrue(statement_data["content_matched_on_immediate_repeat"])
        self.assertIn("volatile", statement_data["response_hash_scope"])
        self.assertFalse(statement_data["authorization_evidence_for_wag"])
        handler_scope = followup["handler_scope"]
        self.assertCountEqual(handler_scope["thepaper_host_routes"], [
            "/thepaper/featured", "/thepaper/channel/25950", "/thepaper/channel/25951",
            "/thepaper/channel/119908", "/thepaper/sidebar",
        ])
        self.assertCountEqual(handler_scope["thepaper_hosts_observed_in_handlers"], [
            "m.thepaper.cn", "api.thepaper.cn", "cache.thepaper.cn",
        ])
        self.assertTrue(handler_scope["factpaper_requires_separate_rights_review"])
        factpaper_home = handler_scope["factpaper_homepage_observations"]["www.factpaper.cn"]
        self.assertEqual(factpaper_home["status"], 200)
        self.assertFalse(factpaper_home["legal_links_found"])
        self.assertEqual(handler_scope["factpaper_terms_status"], "not_established_keep_route_disabled")
        self.assertEqual(
            followup["decision"],
            "terms_obtained_written_authorization_missing_keep_thepaper_routes_disabled_factpaper_separate_review_required",
        )
        markdown = THEPAPER_FOLLOWUP_MD_PATH.read_text(encoding="utf-8").lower()
        self.assertIn("声明正文已取得", markdown)
        self.assertIn("书面授权", markdown)
        self.assertIn("factpaper.cn", markdown)
        self.assertIn("没有 title 或法律链接", markdown)
        self.assertIn("继续禁用", markdown)

    def test_actual_handler_paths_replace_namespace_route_inference(self):
        digest = canonical_digest(MAP_PATH)
        self.assertEqual(self.route_policy["source_map_sha256"], digest)
        self.assertTrue(self.route_policy["all_routes_remain_disabled"])
        refs = self.route_policy["route_references"]
        mapped = {row["route"]: row for row in self.source_map["routes"]}
        self.assertEqual(set(refs), {
            "/weibo/search/hot", "/baidu/top", "/zhihu/hot", "/zhihu/daily",
            "/eeo/kuaixun", "/chinanews", "/sspai/index", "/infzm/hot",
            "/gov/zhengce/zuixin", "/bilibili/hot-search", "/bilibili/popular/all",
            "/xueqiu/hots", "/gov/pbc/goutongjiaoliu",
        })
        for route, evidence in refs.items():
            self.assertEqual(evidence["handler_source"], mapped[route]["route_handler_source"])
            self.assertEqual(len(evidence["handler_sha256"]), 64)
            self.assertTrue(evidence["actual_source_paths"])
        pinned_inventory = {row["route"]: row for row in self.handler_hosts["routes"]}
        for route, evidence in refs.items():
            self.assertEqual(evidence["handler_sha256"], pinned_inventory[route]["handler_sha256"])
        host_rows = {row["host"]: row for row in self.route_policy["host_observations"]}
        self.assertEqual(host_rows["s.weibo.com"]["status"], 302)
        self.assertEqual(host_rows["top.baidu.com"]["status"], 404)
        self.assertEqual(
            host_rows["m.weibo.cn"]["path_decisions"],
            [
                {"path": "/api/container/getIndex", "can_fetch": False},
                {"path": "/search", "can_fetch": False},
            ],
        )
        self.assertFalse(host_rows["api.zhihu.com"]["path_decisions"][0]["can_fetch"])
        self.assertTrue(all(not row["can_fetch"] for row in host_rows["daily.zhihu.com"]["path_decisions"]))
        self.assertFalse(host_rows["app.eeo.com.cn"]["path_decisions"][0]["can_fetch"])
        self.assertTrue(host_rows["www.chinanews.com.cn"]["path_decisions"][0]["can_fetch"])
        self.assertTrue(host_rows["sspai.com"]["path_decisions"][0]["can_fetch"])
        self.assertTrue(host_rows["www.infzm.com"]["path_decisions"][0]["can_fetch"])
        self.assertTrue(host_rows["www.gov.cn"]["path_decisions"][0]["can_fetch"])
        self.assertEqual(host_rows["api.bilibili.com"]["path_decisions"], [
            {"path": "/x/web-interface/wbi/search/square", "can_fetch": False},
            {"path": "/x/web-interface/popular", "can_fetch": False},
        ])
        self.assertEqual(host_rows["api.xueqiu.com"]["path_decisions"], [
            {"path": "/statuses/hots.json", "can_fetch": False},
        ])
        self.assertEqual(host_rows["www.pbc.gov.cn"]["path_decisions"], [
            {"path": "/goutongjiaoliu/113456/113469/index.html", "can_fetch": False},
        ])
        self.assertEqual(
            host_rows["api.bilibili.com"]["sha256"],
            "c3ed3b5665fe59826dc5859796097af6f1340df9056c521de4928639aa9bffef",
        )
        self.assertEqual(
            host_rows["api.xueqiu.com"]["sha256"],
            "331ea9090db0c9f6f597bd9840fd5b171830f6e0b3ba1cb24dfa91f0c95aedc1",
        )
        self.assertEqual(
            host_rows["www.pbc.gov.cn"]["sha256"],
            "87d70c024099460438ffbeafe4e620241544c934cf19e026c33bed8e00d5facf",
        )
        root_observations = {row["publisher_host"]: row for row in self.handler_robots["hosts"]}
        for host in ("api.bilibili.com", "api.xueqiu.com"):
            observed = root_observations[host]
            self.assertEqual(observed["robots_sha256"], host_rows[host]["sha256"])
            self.assertTrue(any(
                group["agents"] == ["*"] and
                {rule["directive"]: rule["value"] for rule in group["rules"]}.get("disallow") == "/"
                for group in observed["groups"]
            ))
        pbc = root_observations["www.pbc.gov.cn"]
        self.assertEqual(pbc["robots_sha256"], host_rows["www.pbc.gov.cn"]["sha256"])
        self.assertTrue(any(
            "*" in group["agents"] and
            any(rule["directive"] == "disallow" and rule["value"] == "/" for rule in group["rules"])
            for group in pbc["groups"]
        ))
        summary = ROUTE_POLICY_MD_PATH.read_text(encoding="utf-8").lower()
        self.assertIn("corrects the earlier namespace-host attribution", summary)
        self.assertIn("all thirteen candidate routes remain disabled", summary)

    def test_remaining_terms_link_inventory_is_bounded_and_non_admitting(self):
        digest = canonical_digest(MAP_PATH)
        self.assertEqual(self.remaining_links["source_map_sha256"], digest)
        self.assertEqual(self.remaining_links["host_count"], 55)
        self.assertEqual(len(self.remaining_links["hosts"]), 55)
        self.assertEqual(
            self.remaining_links["permission_status"],
            "candidate_links_only_no_terms_decision_no_source_admitted",
        )
        self.assertTrue(all(row["homepage_url"].startswith("https://") for row in self.remaining_links["hosts"]))
        self.assertTrue(all(row.get("status") in (None, 200, 301, 302, 403, 404, 500) for row in self.remaining_links["hosts"]))
        self.assertTrue(all(link["classification"] == "candidate_link_requires_page_review"
                            for row in self.remaining_links["hosts"]
                            for link in row["legal_link_candidates"]))
        summary = REMAINING_LINKS_MD_PATH.read_text(encoding="utf-8").lower()
        self.assertIn("leads only", summary)
        self.assertIn("all 91 routes remain disabled", summary)

    def test_entry_review_covers_remaining_handlers_and_binds_robots_by_origin(self):
        docs = ROOT / "docs"
        report = json.loads((docs / "spec82-rsshub-handler-entry-review-20261229.json").read_bytes())
        extra = json.loads((docs / "spec82-rsshub-additional-robots-20261229.json").read_bytes())
        pinned = {row["route"]: row for row in self.handler_hosts["routes"]}
        self.assertEqual(report["commit"], self.handler_hosts["rsshub_commit"])
        previous = set(self.route_policy["route_references"]) | {"/infoq/recommend"}
        previous.update(route for route in pinned if route.startswith(("/gov/", "/cctv/")))
        self.assertCountEqual([row["route"] for row in report["routes"]], set(pinned) - previous)
        observations = {}
        for source, data, key in (("robots-review", self.robots, "publisher_namespace_host"),
                                  ("handler-robots-review", self.handler_robots, "publisher_host")):
            for item in data["hosts"]:
                observations[item[key]] = dict(source=source, status=item["status"], outcome=item["outcome"])
        missing = set()
        for row in report["routes"]:
            route = row["route"]
            for key in ("handler_source", "handler_sha256"):
                self.assertEqual(row[key], pinned[route][key])
            self.assertIs(row["enabled"], False)
            self.assertEqual(row["entry"] is None, route in {"/nbd/daily", "/163/news/rank/whole/click/day"})
            url = urlsplit(row["entry"] or "")
            saved = observations.get(url.hostname) if url.scheme == "https" else None
            self.assertEqual(row["https_robots_observation"], saved)
            if url.scheme == "https" and saved is None:
                missing.add(url.hostname)
        self.assertEqual(set(extra), missing)
        self.assertEqual(len(missing), 9)
        self.assertEqual(extra["api-web-article.huxiu.com"]["groups"],
                         [{"agents": ["*"], "rules": [{"directive": "disallow", "value": "/"}]}])

    def test_cctv_categories_bind_news_helper_and_detail_hosts(self):
        path = ROOT / "docs/spec82-rsshub-cctv-handler-review-20261229.json"
        review = json.loads(path.read_text(encoding="utf-8"))
        inventory = {r["route"]: r for r in self.handler_hosts["routes"] if r["route"].startswith("/cctv/")}
        self.assertEqual(review["commit"], self.handler_hosts["rsshub_commit"])
        self.assertCountEqual([r["route"] for r in review["routes"]], list(inventory))
        self.assertEqual(review["helper_sha256"], "17ae4de8155b3cdf421d2c7e8544c1988d020a8758c949607434c12fab486933")
        self.assertEqual(set(review["detail_paths"]), {"ART", "PHO", "VIDE"})
        origins = {p.split("/")[0] for p in review["detail_paths"].values()}
        for row in review["routes"]:
            self.assertIs(row["enabled"], False)
            self.assertEqual(row["handler_sha256"], inventory[row["route"]]["handler_sha256"])
            origins.add(row["entry"].split("/")[2])
        self.assertEqual(origins, {"api.cntv.cn", "vdn.apps.cntv.cn", "news.cctv.com", "tv.cctv.com"})
        self.assertEqual({h: r["status"] for h, r in review["robots"].items()}, dict.fromkeys(origins, 404))

    def test_remaining_gov_handlers_bind_actual_origins_without_admission(self):
        path = ROOT / "docs/spec82-rsshub-gov-handler-review-20261229.json"
        review = json.loads(path.read_text(encoding="utf-8"))
        inventory = {r["route"]: r for r in self.handler_hosts["routes"]}
        self.assertEqual(review["commit"], self.handler_hosts["rsshub_commit"])
        hosts = json.loads(ROBOTS_PATH.read_text(encoding="utf-8"))["hosts"]
        statuses = {h["publisher_namespace_host"]: h["status"] for h in hosts}
        statuses["gss.mof.gov.cn"] = 302
        self.assertEqual(len({r["route"] for r in review["routes"]}), 9)
        for row in review["routes"]:
            original = inventory[row["route"]]
            self.assertEqual(row["handler_source"], original["handler_source"])
            self.assertEqual(row["handler_sha256"], original["handler_sha256"])
            host = row["entry"].split("/")[2]
            if row["route"] == "/gov/mof/gss":
                self.assertEqual(host, "gss.mof.gov.cn")
            self.assertEqual(row["robots_status"], statuses[host])
            self.assertIs(row["enabled"], False)

    def test_infoq_review_binds_helper_and_leaves_dynamic_content_unapproved(self):
        path = ROOT / "docs/spec82-rsshub-infoq-handler-policy-followup-20261228.json"
        review = json.loads(path.read_text(encoding="utf-8"))
        source = review["source"]
        pinned = next(r for r in self.handler_hosts["routes"] if r["route"] == "/infoq/recommend")
        self.assertEqual(source["route"], pinned["route"])
        self.assertEqual(source["commit"], self.handler_hosts["rsshub_commit"])
        self.assertEqual(source["handler_sha256"], pinned["handler_sha256"])
        self.assertEqual(source["helper_sha256"], "05a15d7a9567fb98b7889d1cd5ee50871e3e8dad295f6bfa56acce1faba69e20")
        self.assertFalse(review["handler"]["local_item_cap"])
        self.assertFalse(review["robots"]["dynamic_content_path_assessable_without_api_request"])
        self.assertFalse(review["terms"]["aggregation_permission_established"])
        self.assertEqual(review["decision"], "disabled_permission_and_dynamic_path_unresolved")
        for key in ("rsshub_route_requests", "publisher_api_requests", "article_requests", "dynamic_content_requests"):
            self.assertEqual(review["network_actions"][key], 0)

    def test_handler_host_inventory_is_bound_to_all_pinned_routes(self):
        digest = canonical_digest(MAP_PATH)
        self.assertEqual(self.handler_hosts["source_map_sha256"], digest)
        self.assertEqual(self.handler_hosts["rsshub_commit"], self.source_map["rsshub_commit"])
        self.assertEqual(self.handler_hosts["route_count"], 91)
        self.assertEqual(len(self.handler_hosts["routes"]), 91)
        mapped = {row["route"]: row for row in self.source_map["routes"]}
        for row in self.handler_hosts["routes"]:
            self.assertIn(row["route"], mapped)
            self.assertEqual(row["handler_source"], mapped[row["route"]]["route_handler_source"])
            self.assertEqual(len(row["handler_sha256"]), 64)
            self.assertTrue(all(host and " " not in host for host in row["literal_request_hosts"]))
        summary = HANDLER_HOSTS_MD_PATH.read_text(encoding="utf-8").lower()
        self.assertIn("does not complete that issue", summary)

    def test_unobserved_handler_host_queue_is_static_and_bound(self):
        self.assertEqual(self.unobserved_hosts["source_map_sha256"], canonical_digest(MAP_PATH))
        self.assertEqual(self.unobserved_hosts["unobserved_host_count"], len(self.unobserved_hosts["hosts"]))
        self.assertEqual(self.unobserved_hosts["unobserved_host_count"], 71)
        mapped = {row["route"] for row in self.source_map["routes"]}
        for host in self.unobserved_hosts["hosts"]:
            self.assertTrue(host["host"] and host["routes"] and host["handler_sources"])
            self.assertTrue(set(host["routes"]).issubset(mapped))
        summary = UNOBSERVED_HOSTS_MD_PATH.read_text(encoding="utf-8").lower()
        self.assertIn("review queue, not a permission decision", summary)

    def test_unobserved_handler_host_review_classes_are_bound(self):
        allowed = {
            "dynamic_or_placeholder",
            "documentation_or_rsshub_service",
            "publisher_or_upstream_host",
        }
        rows = self.unobserved_hosts["hosts"]
        self.assertTrue(all(row.get("review_class") in allowed for row in rows))
        counts = {key: sum(row["review_class"] == key for row in rows) for key in allowed}
        self.assertEqual(counts, self.unobserved_hosts["review_class_counts"])
        self.assertEqual(counts, {
            "dynamic_or_placeholder": 9,
            "documentation_or_rsshub_service": 2,
            "publisher_or_upstream_host": 60,
        })
        for row in rows:
            self.assertTrue(row.get("review_basis"))

    def test_nbs_handler_policy_followup_preserves_protocol_and_permission_limits(self):
        evidence = self.nbs_followup
        self.assertEqual(evidence["pinned_rsshub_commit"], self.source_map["rsshub_commit"])
        self.assertEqual(evidence["source_map_sha256"], canonical_digest(MAP_PATH))
        self.assertEqual(evidence["candidate_route"], "/gov/stats/sj/zxfb")
        self.assertFalse(evidence["candidate_enabled"])
        handler = evidence["handler"]
        self.assertEqual(handler["source_path"], "lib/routes/gov/stats/index.tsx")
        self.assertEqual(handler["bytes"], 6364)
        self.assertEqual(handler["sha256"], "8a6e08612e306a1531bc7181f4aadb31a11390fd0103d60f483b12770822d6cf")
        self.assertIn("requests those detail pages", " ".join(handler["observed_behavior"]))
        robots = evidence["robots_observation"]
        self.assertEqual(robots["requested_url"], "https://www.stats.gov.cn/robots.txt")
        self.assertEqual(robots["status"], 404)
        self.assertIn("HTTPS only", robots["scope_limit"])
        self.assertTrue(any("No HTTP robots request" in item for item in evidence["not_performed"]))
        self.assertEqual(evidence["terms_observation"]["status"], 200)
        self.assertEqual(evidence["decision"], "keep_disabled")
        markdown = NBS_FOLLOWUP_MD_PATH.read_text(encoding="utf-8").lower()
        self.assertIn("the handler uses http", markdown)
        self.assertIn("no sampling or source access was performed", markdown)

    def test_npc_handler_policy_followup_binds_http_robots_and_non_admission(self):
        evidence = self.npc_followup
        self.assertEqual(evidence["pinned_rsshub_commit"], self.source_map["rsshub_commit"])
        self.assertEqual(evidence["source_map_sha256"], canonical_digest(MAP_PATH))
        self.assertEqual(evidence["candidate_route"], "/gov/npc/c12435")
        self.assertFalse(evidence["candidate_enabled"])
        handler = evidence["handler"]
        self.assertEqual(handler["source_path"], "lib/routes/gov/npc/index.ts")
        self.assertEqual(handler["bytes"], 2908)
        self.assertEqual(handler["sha256"], "77f6ac726684cef52dfecd61a54e66d72e0bb8ac81e1d9b5998d1a7d0a243520")
        self.assertTrue(any("full #Zoom HTML" in item for item in handler["observed_behavior"]))
        self.assertTrue(any("No explicit maximum" in item for item in handler["observed_behavior"]))
        robots = evidence["robots_observations"]
        http_robots = next(row for row in robots if row["url"].startswith("http://"))
        self.assertEqual(http_robots["status"], 200)
        self.assertTrue(http_robots["can_fetch_category_path"])
        https_robots = next(row for row in robots if row["url"].startswith("https://"))
        self.assertIsNone(https_robots["status"])
        self.assertFalse(evidence["terms_reviewed"])
        self.assertEqual(evidence["decision"], "keep_disabled")
        self.assertTrue(any("No category listing" in item for item in evidence["not_performed"]))
        summary = NPC_FOLLOWUP_MD_PATH.read_text(encoding="utf-8").lower()
        self.assertIn("no terms or copyright page was reviewed", summary)
        self.assertIn("keep the route disabled", summary)

    def test_csrc_handler_policy_followup_rejects_html_robots_as_policy(self):
        evidence = self.csrc_followup
        self.assertEqual(evidence["pinned_rsshub_commit"], self.source_map["rsshub_commit"])
        self.assertEqual(evidence["source_map_sha256"], canonical_digest(MAP_PATH))
        self.assertEqual(evidence["candidate_route"], "/gov/csrc/news")
        self.assertFalse(evidence["candidate_enabled"])
        handler = evidence["handler"]
        self.assertEqual(handler["source_path"], "lib/routes/gov/csrc/news.tsx")
        self.assertEqual(handler["sha256"], "87186adc870416146905a89fe51df893daa60cedfe749e782c855c2584535229")
        self.assertTrue(any("arbitrary suffix" in item for item in handler["observed_behavior"]))
        robots = evidence["robots_observation"]
        self.assertEqual(robots["status"], 200)
        self.assertEqual(robots["content_type"], "text/html")
        self.assertIn("No robots path decision", robots["interpretation"])
        self.assertEqual(evidence["terms_observation"]["status"], 200)
        self.assertEqual(evidence["decision"], "keep_disabled")
        self.assertTrue(any("No CSRC list" in item for item in evidence["not_performed"]))
        summary = CSRC_FOLLOWUP_MD_PATH.read_text(encoding="utf-8").lower()
        self.assertIn("it was an html homepage response", summary)
        self.assertIn("keep the route disabled", summary)

    def test_miit_handler_policy_followup_does_not_admit_missing_robots_or_false_terms_link(self):
        evidence = self.miit_followup
        self.assertEqual(evidence["pinned_rsshub_commit"], self.source_map["rsshub_commit"])
        self.assertEqual(evidence["source_map_sha256"], canonical_digest(MAP_PATH))
        self.assertEqual(evidence["candidate_route"], "/gov/miit/zcwj")
        self.assertFalse(evidence["candidate_enabled"])
        handler = evidence["handler"]
        self.assertEqual(handler["source_path"], "lib/routes/gov/miit/zcwj.ts")
        self.assertEqual(handler["sha256"], "7fc96b2c3c3ed97fb9896d823905ff958997025551d2e01f762edf02c764a47d")
        self.assertIn("cateid 196", " ".join(handler["observed_behavior"]))
        robots = evidence["robots_observation"]
        self.assertEqual(robots["status"], 404)
        self.assertEqual(robots["path_decision"], "unknown_missing_robots_does_not_grant_permission")
        candidate = evidence["homepage_terms_link_candidate"]
        self.assertEqual(candidate["classification"], "candidate_link_requires_page_review")
        self.assertIn("not site terms", candidate["assessment"])
        self.assertFalse(evidence["terms_reviewed"])
        self.assertEqual(evidence["decision"], "keep_disabled")
        summary = MIIT_FOLLOWUP_MD_PATH.read_text(encoding="utf-8").lower()
        self.assertIn("does not grant permission", summary)
        self.assertIn("keep the route disabled", summary)

    def test_zhengceku_followup_binds_http_redirect_robots_and_reuse_limits(self):
        evidence = self.zhengceku_followup
        self.assertEqual(evidence["pinned_rsshub_commit"], self.source_map["rsshub_commit"])
        self.assertEqual(evidence["source_map_sha256"], canonical_digest(MAP_PATH))
        self.assertEqual(evidence["candidate_route"], "/gov/zhengce/zhengceku/bmwj")
        self.assertFalse(evidence["candidate_enabled"])
        mapped, = [row for row in self.source_map["routes"] if row["route"] == evidence["candidate_route"]]
        recorded, = [row for row in self.handler_hosts["routes"] if row["route"] == evidence["candidate_route"]]
        handler = evidence["handler"]
        self.assertEqual(handler["sha256"], "ed44ff77385112ad3697db16bcaddec7bdf43b0207d8894ce33bc41ca349a763")
        self.assertEqual(handler["sha256"], recorded["handler_sha256"])
        self.assertEqual(handler["source_path"], "lib/" + mapped["route_handler_source"])
        self.assertEqual(handler["actual_request_url"], "http://www.gov.cn/zhengce/zhengceku/bmwj/")
        self.assertIn("does not fetch article details", handler["behavior"])
        robots = evidence["robots_observations"]
        self.assertEqual(robots["source_report_sha256"], canonical_digest(ROBOTS_PATH))
        self.assertEqual(robots["http_no_follow"]["status"], 301)
        self.assertEqual(robots["http_no_follow"]["location"], "https://www.gov.cn/robots.txt")
        self.assertEqual(robots["redirect_target_followed_once"]["sha256"], "5291b88da747d0481465f4c92e13eb5dbc8dccb981bcb47ab7f2db66275bd375")
        terms = evidence["terms_observation"]
        self.assertEqual(terms["source_report_sha256"], canonical_digest(TERMS_PATH))
        page, = [row for row in self.terms["pages"] if row["url"] == terms["url"]]
        self.assertEqual(page["sha256"], terms["sha256"])
        self.assertEqual(evidence["decision"], "keep_disabled")

    def test_cn_news_branch_followup_binds_actual_hosts_and_no_permission(self):
        evidence = self.cn_news_followup
        self.assertEqual(evidence["pinned_rsshub_commit"], self.source_map["rsshub_commit"])
        self.assertEqual(evidence["source_map_sha256"], canonical_digest(MAP_PATH))
        self.assertFalse(evidence["candidates_enabled"])
        expected = {
            "/gov/cn/news/bm": "https://www.gov.cn/lianbo/YAOWENLIEBIAO.json",
            "/gov/cn/news/yw": "https://www.gov.cn/yaowen/liebiao/YAOWENLIEBIAO.json",
        }
        self.assertEqual({row["route"]: row["actual_list_url"] for row in evidence["candidate_routes"]}, expected)
        handler = evidence["handler"]
        self.assertEqual(handler["sha256"], "ede8f479c43800c50261c1f23ac69275ef906aab77477301ff8a822d9e8f6c45")
        for route in expected:
            mapped, = [row for row in self.source_map["routes"] if row["route"] == route]
            recorded, = [row for row in self.handler_hosts["routes"] if row["route"] == route]
            self.assertEqual(mapped["route_handler_source"], recorded["handler_source"])
            self.assertEqual(handler["sha256"], recorded["handler_sha256"])
            self.assertEqual(mapped["route_handler_source"], "routes/gov/cn/news/index.ts")
        robots = evidence["robots_observation"]
        self.assertEqual(robots["source_report_sha256"], canonical_digest(ROBOTS_PATH))
        self.assertEqual(robots["sha256"], "5291b88da747d0481465f4c92e13eb5dbc8dccb981bcb47ab7f2db66275bd375")
        gov_robots, = [row for row in self.robots["hosts"] if row["publisher_namespace_host"] == "www.gov.cn"]
        self.assertNotIn("/lianbo/", " ".join(rule["value"] for group in gov_robots["groups"] for rule in group["rules"]))
        self.assertNotIn("/yaowen/liebiao/", " ".join(rule["value"] for group in gov_robots["groups"] for rule in group["rules"]))
        terms = evidence["terms_observation"]
        self.assertEqual(terms["source_report_sha256"], canonical_digest(TERMS_PATH))
        page, = [row for row in self.terms["pages"] if row["url"] == terms["url"]]
        self.assertEqual(page["sha256"], terms["sha256"])
        self.assertEqual(page["assessment"], "reuse_permission_not_established_keep_route_disabled")
        self.assertEqual(evidence["decision"], "keep_disabled")

    def test_wenjian_handler_policy_followup_binds_upstream_and_unresolved_permission(self):
        evidence = self.wenjian_followup
        self.assertEqual(evidence["pinned_rsshub_commit"], self.source_map["rsshub_commit"])
        self.assertEqual(evidence["source_map_sha256"], canonical_digest(MAP_PATH))
        self.assertEqual(evidence["candidate_route"], "/gov/zhengce/wenjian")
        self.assertFalse(evidence["candidate_enabled"])
        handler = evidence["handler"]
        mapped, = [row for row in self.source_map["routes"] if row["route"] == evidence["candidate_route"]]
        recorded, = [row for row in self.handler_hosts["routes"] if row["route"] == evidence["candidate_route"]]
        self.assertEqual(handler["sha256"], "726bad18ce0b57f72541607b24113c909da4d8ac4d1589eaab00c48cd382aa20")
        self.assertEqual(handler["sha256"], recorded["handler_sha256"])
        self.assertEqual(handler["source_path"], "lib/" + mapped["route_handler_source"])
        self.assertEqual(handler["actual_request_host"], recorded["literal_request_hosts"][0])
        self.assertEqual(handler["default_limit"], 20)
        self.assertIn("#UCAP-CONTENT", handler["content_behavior"])
        robots = evidence["robots_observation"]
        self.assertEqual(robots["source_report_sha256"], canonical_digest(HANDLER_ROBOTS_PATH))
        self.assertIsNone(robots["previous_status"])
        self.assertEqual(robots["current_result"], "RemoteDisconnected")
        self.assertFalse(robots["follow_redirects"])
        terms = evidence["terms_observation"]
        self.assertEqual(terms["source_report_sha256"], canonical_digest(TERMS_PATH))
        self.assertIn("does not evidence permission", terms["assessment"])
        self.assertEqual(evidence["decision"], "keep_disabled")

    def test_ndrc_handler_policy_followup_binds_source_and_unresolved_robots(self):
        evidence = self.ndrc_followup
        self.assertEqual(evidence["pinned_rsshub_commit"], self.source_map["rsshub_commit"])
        self.assertEqual(evidence["source_map_sha256"], canonical_digest(MAP_PATH))
        self.assertEqual(evidence["candidate_route"], "/gov/ndrc/xwdt")
        self.assertFalse(evidence["candidate_enabled"])
        handler = evidence["handler"]
        mapped, = [row for row in self.source_map["routes"] if row["route"] == evidence["candidate_route"]]
        recorded, = [row for row in self.handler_hosts["routes"] if row["route"] == evidence["candidate_route"]]
        self.assertEqual(handler["sha256"], "423024fd2d2cf9b022409000bcd19b22fa8dfe94281e0e42b1adb8caefb0a73b")
        self.assertEqual(handler["sha256"], recorded["handler_sha256"])
        self.assertEqual(handler["source_path"], "lib/" + mapped["route_handler_source"])
        self.assertEqual(handler["actual_request_host"], recorded["literal_request_hosts"][0])
        self.assertEqual(handler["detail_concurrency"], 3)
        self.assertIn("Math.max(25", handler["max_candidate_limit"])
        robots = evidence["robots_observation"]
        self.assertEqual(robots["source_report_sha256"], canonical_digest(HANDLER_ROBOTS_PATH))
        self.assertEqual(robots["status"], 403)
        self.assertEqual(robots["sha256"], "362e76c407e00e5693d63102b5bcd20e4c6c61876dd15fe60e1378099d8e12c0")
        terms = evidence["terms_observation"]
        self.assertEqual(terms["source_report_sha256"], canonical_digest(REMAINING_LINKS_PATH))
        publisher, = [row for row in self.remaining_links["hosts"] if row["host"] == terms["publisher_host"]]
        self.assertEqual(publisher["error"], terms["homepage_error"])
        self.assertFalse(terms["legal_link_candidates"])
        self.assertFalse(terms["terms_reviewed"])
        self.assertEqual(evidence["decision"], "keep_disabled")

    def test_chinatax_handler_policy_followup_binds_actual_host_and_missing_rights(self):
        evidence = self.chinatax_followup
        self.assertEqual(evidence["pinned_rsshub_commit"], self.source_map["rsshub_commit"])
        self.assertEqual(evidence["source_map_sha256"], canonical_digest(MAP_PATH))
        self.assertEqual(evidence["candidate_route"], "/gov/chinatax/latest")
        self.assertFalse(evidence["candidate_enabled"])
        handler = evidence["handler"]
        self.assertEqual(handler["actual_request_host"], "fgk.chinatax.gov.cn")
        self.assertEqual(handler["max_items"], 10)
        route = evidence["candidate_route"]
        mapped, = [row for row in self.source_map["routes"] if row["route"] == route]
        recorded, = [row for row in self.handler_hosts["routes"] if row["route"] == route]
        self.assertEqual(handler["sha256"], recorded["handler_sha256"])
        self.assertEqual(handler["source_path"], "lib/" + mapped["route_handler_source"])
        self.assertEqual(mapped["route_handler_source"], recorded["handler_source"])
        self.assertEqual(mapped["route_handler_url"], handler["actual_request_host"] + handler["list_path"])
        robots = evidence["robots_observation"]
        self.assertEqual(robots["status"], 404)
        self.assertIn("does_not_grant_permission", robots["path_decision"])
        candidate = evidence["homepage_terms_link_candidate"]
        self.assertNotEqual(candidate["publisher_homepage_host"], candidate["handler_host"])
        self.assertEqual(candidate["handler_host"], handler["actual_request_host"])
        self.assertEqual(candidate["publisher_homepage_host"], mapped["publisher_url"])
        self.assertEqual(candidate["source_report_sha256"], canonical_digest(REMAINING_LINKS_PATH))
        publisher, = [row for row in self.remaining_links["hosts"] if row["host"] == mapped["publisher_url"]]
        self.assertIn(
            {key: candidate[key] for key in ("label", "url", "classification")},
            publisher["legal_link_candidates"],
        )
        self.assertFalse(evidence["terms_reviewed"])
        self.assertEqual(evidence["decision"], "keep_disabled")


if __name__ == "__main__":
    unittest.main(verbosity=2)
