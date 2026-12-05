"""Score SPEC82 page-date extraction against manually annotated HTML snapshots."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys


BRIDGE = Path(__file__).resolve().parents[1] / "gateway/spec82-subscription-evidence.mjs"
MAX_HTML_BYTES = 1048576
DATE_FIELDS = ("published_on", "published_at", "precision")
STATUSES = {"verified", "claimed", "unknown", "out_of_window"}
WINDOWS = {"calendar_today", "rolling_24h"}
PRECISIONS = {"day", "instant", "month", "unknown-timezone"}


def read_snapshot(directory, sample):
    path = (directory / sample["snapshot"]).resolve()
    if not path.is_relative_to(directory):
        raise ValueError("snapshot path outside manifest directory")
    with path.open("rb") as stream:
        body = stream.read(MAX_HTML_BYTES + 1)
    if len(body) > MAX_HTML_BYTES or hashlib.sha256(body).hexdigest() != sample["sha256"]:
        raise ValueError("snapshot size or digest mismatch")
    return body.decode("utf-8-sig")


def evaluate(node, sample, html):
    request = {
        "operation": "evaluate",
        "html": html,
        "page_url": sample["url"],
        "validated_url": sample["url"],
        "retrieved_at": sample["retrieved_at"],
        "now": sample["now"],
        "window": sample["window"],
    }
    result = subprocess.run(
        [node, str(BRIDGE)], input=json.dumps(request, ensure_ascii=False).encode(),
        capture_output=True, timeout=20, check=True,
    )
    return json.loads(result.stdout)["evidence"]


def validate_label(sample):
    expected = sample["expected"]
    if expected["status"] not in STATUSES or sample["window"] not in WINDOWS:
        raise ValueError("invalid window or expected status")
    publication = expected["publication"]
    if publication is not None and (
        set(publication) != set(DATE_FIELDS)
        or publication["precision"] not in PRECISIONS
        or not isinstance(publication["published_on"], str)
        or (publication["precision"] == "instant") != isinstance(publication["published_at"], str)
        or (publication["precision"] != "instant" and publication["published_at"] is not None)
    ):
        raise ValueError("invalid expected publication date")
    if expected["status"] == "verified" and publication is None:
        raise ValueError("verified label requires a publication date")
    return expected


def score(manifest, node):
    manifest_bytes = manifest.read_bytes()
    samples = json.loads(manifest_bytes)["samples"]
    ids = [row["id"] for row in samples]
    urls = [row["url"] for row in samples]
    if not samples or len(ids) != len(set(ids)) or len(urls) != len(set(urls)):
        raise ValueError("manifest needs unique sample IDs and page URLs")

    outcomes = []
    evidence_urls = set()
    for sample in samples:
        expected = validate_label(sample)
        result = evaluate(node, sample, read_snapshot(manifest.parent, sample))
        if result["evidence_url"] in evidence_urls:
            raise ValueError("duplicate normalized page URL")
        evidence_urls.add(result["evidence_url"])
        actual = {key: result[key] for key in DATE_FIELDS}
        publication = expected["publication"]
        date_match = (
            actual == publication and result.get("reason") not in {
                "conflicting_evidence", "mismatched_evidence_url",
            }
            if publication is not None else None
        )
        outcomes.append({
            "id": sample["id"], "date_match": date_match,
            "expected_status": expected["status"], "status": result["status"],
            "reason": result.get("reason"), "publication": actual,
        })

    date_samples = [row for row in outcomes if row["date_match"] is not None]
    dates_correct = sum(row["date_match"] for row in date_samples)
    return {
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "page_count": len(outcomes),
        "date_denominator": len(date_samples),
        "dates_correct": dates_correct,
        "date_accuracy": dates_correct / len(date_samples) if date_samples else None,
        "status_correct": sum(row["status"] == row["expected_status"] for row in outcomes),
        "false_verified": sum(row["status"] == "verified" and row["expected_status"] != "verified" for row in outcomes),
        "outcomes": outcomes,
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=(
            "Each sample supplies id, url, snapshot, sha256, retrieved_at, now, window, "
            "and expected (status plus a nullable publication object). Publication uses "
            "published_on (ISO calendar date or month), published_at (UTC ISO timestamp "
            "with milliseconds for instant precision only), and precision."
        ),
    )
    parser.add_argument("manifest", type=Path, help="JSON with a samples array and relative HTML snapshot paths.")
    args = parser.parse_args()
    node = shutil.which("node")
    if not node:
        parser.exit(1, "Node is required to run the existing SPEC82 evidence bridge.\n")
    try:
        result = score(args.manifest.resolve(), node)
    except (KeyError, OSError, ValueError, TypeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Date benchmark could not be evaluated ({type(error).__name__}).\n")
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
