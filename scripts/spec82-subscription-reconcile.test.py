"""No network. Synthetic archives and receipts exercise the historical reader."""
import argparse
import importlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
review = importlib.import_module("spec82-subscription-reconcile")
probe, gov = review.probe, review.government
NOW = "2026-10-13T06:00:00.000Z"


@unittest.skipUnless(os.name == "posix", "private receipt directory requires POSIX")
class ReconcileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.args = argparse.Namespace(archive=[], batch=[], window="rolling_24h")
        self.binding = probe.make_binding(review.CATALOG, gov.ORIGIN, NOW, self.args.window)
        self.rows = self.binding["catalog"]
        self.files = {key: (probe.ROOT / key).read_bytes() for key in self.binding["implementation"]}
        self.files[review.ARCHIVE_CATALOG] = review.CATALOG.read_bytes()
        for name in review.BRIDGES.values():
            self.files[name] = (probe.ROOT / name).read_bytes()

    def archive(self, label, files, *, link=False):
        path = self.root / (label + ".tar")
        with tarfile.open(path, "w:", pax_headers={"comment": probe.digest(label.encode())[:40]}) as archive:
            for key, payload in files.items():
                member = tarfile.TarInfo(key)
                member.size = len(payload)
                archive.addfile(member, io.BytesIO(payload))
            if link:
                member = tarfile.TarInfo("link")
                member.type, member.linkname = tarfile.SYMTYPE, "scripts/spec82-subscription-probe.py"
                archive.addfile(member)
        return [path, probe.digest(path.read_bytes())]

    def historical(self, label, routes):
        # Deliberately invalid historical Python proves no archived module is executed.
        files = dict(self.files)
        for key in ["scripts/spec82-subscription-probe.py", "gateway/evidence-metadata.mjs", *review.BRIDGES.values()]:
            files[key] = ("DO NOT EXECUTE " + label + key).encode()
        archive = self.archive(label, files)
        parts = []
        for route in routes:
            name = label + route.split("/")[-1]
            source = dict(source_id=name, publisher="gov-cn", host="www.gov.cn", tier="T1",
                          rsshub_transport=gov.NEWS_MODE, robots_terms_approved=True)
            policy, log = self.root / (name + ".json"), self.root / (name + ".jsonl")
            policy.write_bytes(probe.canonical(dict(version=1, routes={route: source})))
            selection = probe.preview(review.CATALOG, gov.ORIGIN, policy, False)
            selection.pop("selection_sha256")
            options = selection["rsshub_transport"]
            for field, filename in review.BRIDGES.items():
                options[field] = probe.digest(files[filename])
            approved = probe.digest(probe.canonical(selection))
            rows = [r for r in self.rows if r["route"] == route]
            binding = dict(self.binding, catalog=rows, coverage_policy_sha256=selection["policy_sha256"],
                           selection_sha256=approved, policy=selection["probe_limits"],
                           rsshub_transport=options, rsshub_queries=selection["rsshub_queries"],
                           implementation={key: probe.digest(files[key]) for key in self.binding["implementation"]})
            url = gov.ORIGIN + route + "?sorted=false"
            with probe.Journal(log, binding) as journal:
                journal.append(dict(type="attempt", id="feed:" + probe.digest(route.encode()), kind="feed", url=url))
                journal.append(dict(type="feed", source=rows[0], source_url=url, status="failed",
                                    cause="publisher_not_admitted", items=[]))
                parts.append(probe.first_pass_part(journal, binding, {route: source}, approved, False))
            self.args.batch.append([log, probe.digest(log.read_bytes()), policy])
        report = probe.summarize_first_pass(self.rows, self.binding["catalog_sha256"], parts)
        receipt = self.root / (label + "-first-pass.json")
        receipt.write_bytes(probe.canonical(report) + b"\n")
        self.args.archive.append([*archive, receipt, probe.digest(receipt.read_bytes())])

    def test_distinct_revisions_reproduce_and_combine_in_either_order_without_writes(self):
        a, b = gov.NEWS_INDEX
        self.historical("first", [a])
        self.historical("second", [b])
        files = lambda: {p.name: p.read_bytes() for p in self.root.iterdir()}
        before = files()
        with patch.object(probe, "SafeHTTP", side_effect=AssertionError("network")), \
                patch.object(probe, "SubscriptionHealth", side_effect=AssertionError("health")):
            report = review.reconcile(self.args)
        self.assertEqual((report["sample_denominator"], report["selected_routes"], len(report["unchecked_routes"])),
                         (273, 2, 89))
        self.assertEqual(report["short_sample_causes"], {"feed_not_checked": 267, "feed_publisher_not_admitted": 6})
        self.assertEqual(report["verified_pages"], 0)
        self.assertIsNone(report["accuracy"])
        self.assertEqual(len(report["provenance"]), 2)
        self.args.archive.reverse()
        self.args.batch.reverse()
        command = [sys.executable, "-B", review.__file__]
        for group in self.args.archive:
            command.extend(["--archive", *group])
        for batch in self.args.batch:
            command.extend(["--batch", *batch])
        self.assertEqual(subprocess.check_output(command, timeout=20), probe.canonical(report) + b"\n")
        self.assertNotIn(str(self.root).encode(), probe.canonical(report))
        self.assertEqual(files(), before)

    def test_rejects_mismatched_inputs_and_exclusive_writer_without_repair(self):
        self.historical("group", list(gov.NEWS_INDEX))
        self.assertEqual(review.reconcile(self.args)["selected_routes"], 2)
        archive, receipt = self.args.archive[0][::2]
        path, _, policy = self.args.batch[0]
        for file in (archive, receipt, path, policy):
            with self.subTest(name=file.name):
                saved = file.read_bytes()
                file.write_bytes(saved + b" ")
                with self.assertRaises(ValueError):
                    review.reconcile(self.args)
                file.write_bytes(saved)
        with path.with_suffix(".lock").open("rb") as lock:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(ValueError):
                review.reconcile(self.args)
        missing = self.args.batch.pop()
        with self.assertRaises(ValueError):
            review.reconcile(self.args)
        self.args.batch.append(self.args.batch[0])
        with self.assertRaises(ValueError):
            review.reconcile(self.args)
        self.args.batch[-1] = missing
        self.args.window = "calendar_today"
        with self.assertRaises(ValueError):
            review.reconcile(self.args)

    def test_pinned_wrong_revision_changed_summary_and_overlapping_route_are_rejected(self):
        route = next(iter(gov.NEWS_INDEX))
        self.historical("a", [route])
        old = self.args.archive[0]
        for link in (True, False):
            self.args.archive[0] = self.archive("different", self.files, link=link) + old[2:]
            with self.assertRaises(ValueError):
                review.reconcile(self.args)
        receipt = json.loads(old[2].read_bytes())
        receipt["verified_pages"] += 1
        forged = self.root / "incorrect.json"
        forged.write_bytes(probe.canonical(receipt) + b"\n")
        self.args.archive[0] = old[:2] + [forged, probe.digest(forged.read_bytes())]
        with self.assertRaisesRegex(ValueError, "first pass mismatch"):
            review.reconcile(self.args)
        self.args.archive[0] = old
        self.historical("b", [route])
        with self.assertRaisesRegex(ValueError, "repeated first-pass route"):
            review.reconcile(self.args)


if __name__ == "__main__":
    unittest.main()
