"""Read-only reconciliation of pinned RSSHub first-pass receipts from different revisions."""
import argparse
import importlib
import io
import json
import os
from pathlib import Path
import re
import sys
import tarfile

import spec82_rsshub_government as government

probe = importlib.import_module("spec82-subscription-probe")
CATALOG = probe.ROOT / "docs/subscription-validation-20261013.json"
ARCHIVE_CATALOG = "docs/subscription-validation-20261013.json"
BRIDGES = {"bridge_sha256": "runtime/rsshub/government-bridge.mjs",
           "reader_sha256": "scripts/spec82_rsshub_government.py"}


def input_file(path, limit=16 * 1024 * 1024, *, private=True):
    path = Path(path).absolute()
    if (os.name != "posix" or path.is_symlink() or not path.is_file()
            or path.resolve().is_relative_to(probe.ROOT) or not 0 < path.stat().st_size <= limit):
        raise ValueError("invalid private input")
    if private:
        probe.private_directory(path.parent)
    return path


def pinned_bytes(path, expected, *, private=True):
    with input_file(path, private=private).open("rb") as stream:
        content = stream.read(16 * 1024 * 1024 + 1)
    if len(content) > 16 * 1024 * 1024 or probe.digest(content) != expected:
        raise ValueError("changed receipt")
    return content


def archive_hashes(path, expected):
    # A Git archive is data. Never import it, unpack it, or follow member links.
    content = pinned_bytes(path, expected, private=False)
    files = {}
    with tarfile.open(fileobj=io.BytesIO(content), mode="r:") as archive:
        revision = archive.pax_headers.get("comment", "")
        if not re.fullmatch("[0-9a-f]{40}", revision):
            raise ValueError("missing Git revision")
        for index, member in enumerate(archive):
            if (index >= 256 or member.name.startswith("/") or "\\" in member.name
                    or any(bit in {"", ".", ".."} for bit in member.name.split("/"))):
                raise ValueError("invalid archive path")
            if member.isdir():
                continue
            if (member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or member.sparse is not None
                    or member.name in files or not 0 <= member.size <= len(content)):
                raise ValueError("invalid archive member")
            with archive.extractfile(member) as stream:
                files[member.name] = probe.digest(stream.read())
    return revision, files


def historical_part(args, reference, files, journal, journal_sha, policy, checksum):
    if (reference["retain_html"] is not False or len(reference["routes"]) != 1
            or journal.suffix != ".jsonl" or policy.parent != journal.parent):
        raise ValueError("expected a single isolated coverage selection")
    # Derive the binding from the frozen catalog and the current policy rules.
    # Only code digests can vary. They come from the independently pinned tar.
    binding = probe.make_binding(CATALOG, government.ORIGIN, reference["now"], args.window)
    if binding["catalog_sha256"] != checksum or files[ARCHIVE_CATALOG] != checksum:
        raise ValueError("catalog changed")
    if files["scripts/spec82-rsshub-registry.json"] != binding["implementation"]["scripts/spec82-rsshub-registry.json"]:
        raise ValueError("registry changed")
    binding["implementation"] = {name: files[name] for name in binding["implementation"]}
    rows = binding["catalog"]
    routes, _, approval = probe.read_policy(policy, rows, origin=government.ORIGIN, catalog_sha256=checksum)
    probe.check_direct_selection(rows, routes)
    if sorted(routes) != reference["routes"]:
        raise ValueError("selection changed")
    preview = probe.selection_report(rows, government.ORIGIN, checksum, routes, approval, False)
    preview.pop("selection_sha256")
    transport = preview["rsshub_transport"]
    for field, name in BRIDGES.items():
        transport[field] = files[name]
    if "adapter_sha256" in transport:
        transport["adapter_sha256"] = files["scripts/spec82_rsshub_qbitai.py"]
    selection = probe.digest(probe.canonical(preview))
    if selection != reference["selection_sha256"]:
        raise ValueError("selection changed")
    binding.update(coverage_policy_sha256=approval, selection_sha256=selection,
                   policy=preview["probe_limits"], rsshub_transport=transport,
                   rsshub_queries=preview["rsshub_queries"], catalog=[r for r in rows if r["route"] in routes])
    with probe.Journal(journal, binding, readonly=True) as log:
        if (log.previous != reference["journal_head"]
                or probe.canonical(log.events[0]["binding"]) != probe.canonical(binding)):
            raise ValueError("unexpected journal")
        pinned_bytes(journal, journal_sha)
        return probe.first_pass_part(log, binding, routes, selection, False)


def reconcile(args):
    catalog = CATALOG.read_bytes()
    rows, checksum = probe.parse_catalog(catalog), probe.digest(catalog)
    if not 1 <= len(args.archive) <= len(args.batch) <= len(rows):
        raise ValueError("inconsistent input counts")
    remaining = {}
    for journal, journal_sha, policy in args.batch:
        path = input_file(journal)
        raw = pinned_bytes(path, journal_sha)
        head = json.loads(raw.splitlines()[-1], object_pairs_hook=probe.unique_fields)["hash"]
        if head in remaining:
            raise ValueError("duplicate journal")
        remaining[head] = (path, journal_sha, input_file(policy, 1048576))

    combined, evidence = [], []
    for archive, archive_sha, receipt, receipt_sha in args.archive:
        revision, files = archive_hashes(archive, archive_sha)
        original = pinned_bytes(receipt, receipt_sha)
        references = json.loads(original, object_pairs_hook=probe.unique_fields)["batches"]
        if not 1 <= len(references) <= len(remaining):
            raise ValueError("missing journal")
        parts, journal_digests = [], []
        for reference in references:
            inputs = remaining.pop(reference["journal_head"])
            parts.append(historical_part(args, reference, files, *inputs, checksum))
            journal_digests.append(inputs[1])
        reproduced = probe.summarize_first_pass(rows, checksum, parts)
        if probe.canonical(reproduced) + b"\n" != original:
            raise ValueError("first pass mismatch")
        combined.extend(parts)
        evidence.append({"revision": revision, "archive_sha256": archive_sha,
                         "first_pass_sha256": receipt_sha, "journal_sha256": journal_digests})
    if remaining:
        raise ValueError("unmatched journal")
    combined.sort(key=lambda part: part[1]["routes"])
    result = probe.summarize_first_pass(rows, checksum, combined)
    result.update(schema="wag.spec82.subscription-reconciled.v1", window=args.window,
                  provenance=sorted(evidence, key=lambda e: e["first_pass_sha256"]))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--archive", action="append", required=True, nargs=4,
                        metavar=("GIT_TAR", "TAR_SHA256", "FIRST_PASS", "FIRST_PASS_SHA256"))
    parser.add_argument("--batch", action="append", required=True, nargs=3,
                        metavar=("JOURNAL", "JOURNAL_SHA256", "POLICY"))
    parser.add_argument("--window", choices=["rolling_24h", "calendar_today"], default="rolling_24h")
    args = parser.parse_args()
    try:
        sys.stdout.buffer.write(probe.canonical(reconcile(args)) + b"\n")
        return 0
    except Exception:
        sys.stderr.write("subscription_reconciliation_failed_closed\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
