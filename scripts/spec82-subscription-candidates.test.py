"""Exercise the JS audit projection and offline monthly ranking together."""
import io
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
rank = runpy.run_path(str(HERE / "spec82-subscription-candidates.py"))["candidates"]
MONTH = "2024-02"


def event(number, hosts, month=MONTH):
    return (json.dumps({"tool": "web_search", "outcome": "ok", "trace_id": f"12345678-1234-1234-1234-{number:012}",
                        "verified_sources": {"month": month, "hosts": hosts}}) + "\n").encode()


class CandidateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.policy = Path(tmp.name) / "subscriptions.json"
        self.registry(1)

    def registry(self, count):
        routes = {f"/feed/{i}": {"host": f"www.sub{i}.com", "tier": "T1", "source_id": str(i),
                                "publisher": str(i)} for i in range(count)}
        self.policy.write_text(json.dumps({"version": 1, "routes": routes}))

    def report(self, raw):
        return rank(io.BytesIO(raw), MONTH, self.policy, 2)

    def test_projection_uses_actual_page_evidence_and_never_copies_raw_queries(self):
        code = """
import { extractPageEvidence } from './evidence-metadata.mjs';
import { evaluateSpec82Evidence, verifiedHostAudit } from './spec82-evidence.mjs';
import { resolveNewsWindow } from './news-verified.mjs';
const now = '2024-02-29T14:00:00Z';
const url = 'https://www.news.example.com/private?secret=data';
const page = extractPageEvidence('<meta name="pubdate" content="2024-02-29">', url, {}, now);
const proof = evaluateSpec82Evidence(page, resolveNewsWindow({ now, window: 'calendar_today' }));
const row = { url, state: proof.status, date_level: proof.evidence_level, spec82_evidence: proof,
  published_at: proof.published_at, published_on: proof.published_on, precision: proof.precision, policy: 'spec82_page_only' };
const search = { query: 'hidden', evidence_policy: row.policy, results: [row, row] };
const audit = s => verifiedHostAudit(s, Date.parse(now));
console.log(JSON.stringify([audit(search), audit({ ...search, release_id: 'release' }),
  audit({ ...search, evidence_policy: 'spec78_legacy' }),
  audit({ ...search, results: [{ ...row, state: 'claimed' }, { ...row, url: 'https://other.com' },
    { ...row, spec82_evidence: { ...proof, conflict_count: 1 } }, { ...row, date_level: 'E4' }] })]));
"""
        raw = subprocess.check_output(["node", "--input-type=module", "-e", code], cwd=HERE.parent / "gateway")
        projected = json.loads(raw)
        self.assertEqual(projected, [{"verified_sources": {"month": MONTH, "hosts": ["www.news.example.com"]}},
                                     {}, {}, {"verified_sources": {"month": MONTH, "hosts": []}}])
        hosts = projected[0]["verified_sources"]["hosts"]
        self.assertEqual(self.report(event(1, hosts) + event(2, hosts))["candidates"],
                         [{"host": "news.example.com", "searches": 2}])

    def test_distinct_traces_exclusions_frequency_and_capacity(self):
        before = self.policy.read_bytes()
        first = event(1, ["a.com", "www.a.com", "b.com", "sub0.com", "one.com"])
        raw = first * 2 + event(2, ["a.com", "b.com", "sub0.com"]) + event(3, ["b.com"]) + event(4, ["one.com"], "2024-01")
        result = self.report(raw)
        self.assertEqual(result["observed_searches"], 3)
        self.assertEqual(result["candidates"], [{"host": "b.com", "searches": 3}, {"host": "a.com", "searches": 2}])
        self.assertEqual(self.policy.read_bytes(), before)
        self.registry(299)
        self.assertEqual(self.report(raw)["omitted_for_capacity"], 1)
        self.registry(300)
        self.assertEqual(self.report(raw)["candidates"], [])
        self.registry(301)
        with self.assertRaises(ValueError):
            self.report(raw)

    def test_empty_legacy_and_conflicting_evidence_do_not_count(self):
        for data in (b"", b'{"tool":"web_search","outcome":"ok"}', event(1, ["127.0.0.1"]),
                     event(1, ["a.com"]) + event(1, ["b.com"]), event(1, ["a.com/path"])):
            with self.assertRaises(ValueError):
                self.report(data)
        self.assertEqual(self.report(event(1, []))["candidates"], [])


if __name__ == "__main__":
    unittest.main()
