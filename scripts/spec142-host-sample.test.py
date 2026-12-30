"""Offline verification of publisher selection and compatibility with the date scorer."""
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
MODULE = runpy.run_path(str(HERE / "spec142-host-sample.py"))
select = MODULE["select"]
build = MODULE["build"]
read_targets = runpy.run_path(str(HERE / "spec82-date-benchmark.py"))["read_target_hosts"]
INVENTORY = HERE.parent / "docs/spec82-rsshub-handler-host-inventory-20261228.json"
NAMES = [f"host{i}.example" for i in range(51)]


def inventory(names):
    routes = [{"route": f"/{i}", "publisher_url": host} for i, host in enumerate(names)]
    return json.dumps(dict(schema=MODULE["INVENTORY_SCHEMA"], routes=routes, route_count=len(routes))).encode()


def ranked(names):
    return "".join(f"{i},{name}\n" for i, name in enumerate(names, 1)).encode()


class HostSampleTest(unittest.TestCase):
    def test_private_array_and_exclusions(self):
        extras = ["mp.weixin.qq.com", "_wildcard_.ws", "_wildcard_.xn--fiqs8s", "xn--b1aew.xn--p1ai"]
        raw, receipt = select(inventory(NAMES + ["www.host1.example/news", extras[0]]),
                              ranked(extras + NAMES[::-1]))
        self.assertEqual(json.loads(raw), sorted(NAMES[1:]))
        self.assertEqual(receipt["excluded_placeholders"], 2)
        self.assertEqual(receipt["eligible_ranked_candidates"], 51)
        self.assertEqual(receipt["candidate_host_count"], 52)
        self.assertNotIn("example", json.dumps(receipt))
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "sample.json"
            file.write_bytes(raw)
            hosts, proof = read_targets(file)
            self.assertEqual(hosts, set(NAMES[1:]))
            self.assertEqual(proof["target_hosts_sha256"], receipt["target_hosts_sha256"])

    def test_invalid_or_incomplete_rankings(self):
        for data in (ranked(NAMES[:49]), ranked(NAMES + NAMES[:1]), ranked(NAMES + ["_bad_.ws"]),
                     ranked(NAMES).replace(b"1,", b"2,", 1)):
            with self.assertRaises(ValueError):
                select(inventory(NAMES), data)

    def test_pinned_inventory_and_protected_output(self):
        raw = INVENTORY.read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(MODULE["digest"](raw), MODULE["INVENTORY_SHA"])
        routes, hosts = MODULE["candidate_hosts"](MODULE["decode"](raw))
        self.assertEqual((len(routes), len(hosts)), (91, 62))
        with tempfile.TemporaryDirectory() as tmp:
            source, dest = Path(tmp) / "list", Path(tmp) / "out"
            source.write_bytes(ranked(sorted(hosts)))
            with self.assertRaises(ValueError):
                build(INVENTORY, source, dest)
            self.assertFalse(dest.exists())
            with patch.dict(build.__globals__, RANKING_SHA=MODULE["digest"](source.read_bytes())):
                receipt = build(INVENTORY, source, dest)
                with self.assertRaises(FileExistsError):
                    build(INVENTORY, source, dest)
                self.assertEqual(receipt["target_hosts_sha256"], MODULE["digest"](dest.read_bytes()))


if __name__ == "__main__":
    unittest.main()
