import importlib.util
import json
from pathlib import Path
import unittest

SCRIPT = Path(__file__).with_name("spec82-rsshub-robots-audit.py")
SPEC = importlib.util.spec_from_file_location("spec82_rsshub_robots_audit", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class Response:
    def __init__(self, body, status=200, headers=None):
        self.body = body
        self.status = status
        self.headers = headers or {}

    def read(self, limit=-1):
        return self.body[:limit]

    def getcode(self):
        return self.status

    def close(self):
        self.closed = True


class Opener:
    def __init__(self, response):
        self.response = response
        self.request = None
        self.timeout = None

    def open(self, request, timeout):
        self.request = request
        self.timeout = timeout
        return self.response


class RSSHubRobotsAuditTests(unittest.TestCase):
    def test_parse_groups_preserves_agent_scoped_rules_and_comments(self):
        parsed = MODULE.parse_groups("""User-agent: *
Disallow: /private/
Allow: /private/public/
Crawl-delay: 4

User-agent: ExampleBot
Disallow: /all # note
""")
        self.assertEqual(parsed, [
            {"agents": ["*"], "rules": [
                {"directive": "disallow", "value": "/private/"},
                {"directive": "allow", "value": "/private/public/"},
            ]},
            {"agents": ["ExampleBot"], "rules": [
                {"directive": "disallow", "value": "/all"},
            ]},
        ])

    def test_fetch_is_https_single_host_request_with_user_agent(self):
        opener = Opener(Response(b"User-agent: *\nDisallow: /api/\n"))
        result = MODULE.fetch_robots("news.example.cn", opener=opener, timeout=3)
        self.assertEqual(opener.request.full_url, "https://news.example.cn/robots.txt")
        self.assertEqual(opener.request.get_header("User-agent"), MODULE.USER_AGENT)
        self.assertEqual(opener.timeout, 3)
        self.assertTrue(opener.response.closed)
        self.assertEqual(result["status"], 200)
        self.assertEqual(result["groups"][0]["rules"], [
            {"directive": "disallow", "value": "/api/"},
        ])

    def test_redirect_is_recorded_without_becoming_permission(self):
        from urllib.error import HTTPError
        import io
        error = HTTPError("https://a.example/robots.txt", 302, "Found",
                          {"Location": "https://www.example/robots.txt"}, io.BytesIO(b""))
        class RedirectOpener:
            def open(self, request, timeout):
                raise error
        result = MODULE.fetch_robots("a.example", opener=RedirectOpener())
        self.assertEqual(result["outcome"], "redirect_not_followed")
        self.assertEqual(result["redirect_location"], "https://www.example/robots.txt")
        self.assertEqual(result["groups"], [])

    def test_invalid_or_dynamic_host_is_not_requested(self):
        opener = Opener(Response(b""))
        result = MODULE.fetch_robots("host}.example", opener=opener)
        self.assertEqual(result["outcome"], "invalid_host")
        self.assertIsNone(opener.request)

    def test_report_selects_only_literal_hosts_and_keeps_admission_closed(self):
        queue = json.loads(MODULE.QUEUE_PATH.read_text(encoding="utf-8"))
        source_map = json.loads(MODULE.MAP_PATH.read_text(encoding="utf-8"))
        calls = []
        sleeps = []
        def fetch(host):
            calls.append(host)
            return {"status": 404, "outcome": "robots_not_found_no_permission_inferred",
                    "redirect_location": None, "bytes": 0, "robots_sha256": None, "groups": []}
        report = MODULE.build_report(queue, source_map, start_index=1, limit=2,
                                     delay_seconds=1.25, fetch=fetch, sleep=sleeps.append)
        self.assertEqual(report["selected_host_count"], 2)
        self.assertEqual(calls, [row["host"] for row in queue["hosts"]
                                if row["review_class"] == "publisher_or_upstream_host"][1:3])
        self.assertEqual(sleeps, [1.25])
        self.assertTrue(report["all_routes_remain_disabled"])
        self.assertEqual(report["permission_status"],
                         "robots_observations_only_no_terms_decision_no_source_admitted")
        self.assertTrue(all(row["admission_status"] == "disabled" for row in report["hosts"]))
        self.assertTrue(all(row["terms_status"] == "not_reviewed" for row in report["hosts"]))

    def test_saved_review_covers_each_literal_queue_host_and_stays_non_admitting(self):
        path = MODULE.ROOT / "docs/spec82-rsshub-handler-robots-review-20261228.json"
        report = json.loads(path.read_text(encoding="utf-8"))
        queue = json.loads(MODULE.QUEUE_PATH.read_text(encoding="utf-8"))
        expected = {
            row["host"] for row in queue["hosts"]
            if row.get("review_class") == "publisher_or_upstream_host"
        }
        observed = [row["publisher_host"] for row in report["hosts"]]
        self.assertEqual(len(observed), 60)
        self.assertEqual(set(observed), expected)
        self.assertEqual(len(observed), len(set(observed)))
        self.assertEqual(report["source_map_sha256"], MODULE.canonical_digest(MODULE.MAP_PATH))
        self.assertTrue(report["all_routes_remain_disabled"])
        self.assertFalse(report["route_level_policy_assessed"])
        self.assertTrue(all(row["admission_status"] == "disabled" for row in report["hosts"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
