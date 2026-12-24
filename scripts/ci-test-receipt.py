"""Run a Linux suite, check its summary and retain counts only."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys


LIVE = "live read-only GDELT sample (opt-in via WAG_GDELT_LIVE=1)"
DEFERRED = {
    "node": [LIVE],
    "searxng-ledger-maintenance.test.py": [
        "FileAccessTests.test_bad_anchor_and_locked_store_leave_modes_unchanged",
        "FileAccessTests.test_native_refusal_leaves_store_private",
        "FileAccessTests.test_success_stages_private_access_then_publishes_approved_modes",
    ],
    "searxng-route-probe.test.py": ["NativeParserTests.test_approved_native_parsers_and_denial_classification"],
}


def counts(suite, output):
    expected = DEFERRED.get(suite, [])
    if suite == "provider":
        gate = json.loads(output)
        if (gate["schema"] != "wag.provider-release-gate.v1" or gate["status"] != "passed"
                or gate["network"] != "disabled" or type(gate["tests"]) is not int or gate["tests"] != 3
                or type(gate["skipped"]) is not int or gate["skipped"] != 0):
            raise ValueError("incomplete provider contract gate")
        ran = passed = gate["tests"]
        skipped, names = 0, []
    elif suite == "node":
        pairs = re.findall(r"^# (tests|pass|fail|cancelled|skipped|todo) (\d+)$", output, re.M)
        totals = {k: int(v) for k, v in pairs}
        if len(pairs) != 6 or len(totals) != 6 or any(totals[k] for k in ("fail", "cancelled", "todo")):
            raise ValueError("missing, duplicate or unsuccessful TAP summary")
        ran, passed, skipped = (totals[k] for k in ("tests", "pass", "skipped"))
        names = re.findall(r"^\s*ok \d+ - (.+?) # SKIP(?: .*)?$", output, re.M)
    else:
        (total,) = re.findall(r"^Ran (\d+) tests? in [\d.]+s$", output, re.M)
        (omitted,) = re.findall(r"^OK(?: \(skipped=(\d+)\))?$", output, re.M)
        ran, skipped = int(total), int(omitted or 0)
        passed = ran - skipped
        names = re.findall(r"^\w+ \(__main__\.(\w+\.\w+)\) \.\.\. skipped ", output, re.M)
    if passed <= 0 or ran != passed + skipped or skipped != len(expected) or sorted(names) != sorted(expected):
        raise ValueError("empty suite, inconsistent counts or unexpected skip")
    return {"suite": suite, "tests": ran, "passed": passed, "skipped": names}


def main(suite, *command):
    # Node 22 writes SQLite warnings to stderr. Keep the provider JSON and
    # TAP streams separate from diagnostics. unittest reports on stderr.
    diagnostics = None if suite in ("provider", "node") else subprocess.STDOUT
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=diagnostics, text=True,
                          errors="replace") as process:
        lines = []
        for line in process.stdout:
            sys.stdout.write(line)
            lines.append(line)
        if process.wait():
            raise SystemExit(f"{suite} failed")
    receipt = counts(suite, "".join(lines))
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if revision != os.environ["GITHUB_SHA"]:
        raise ValueError("unexpected test revision")
    receipt.update(schema="wag.offline-suite.v1", tested_commit=revision,
                   candidate_commit=os.environ["WAG_CANDIDATE_SHA"],
                   run_id=os.environ["GITHUB_RUN_ID"], run_attempt=os.environ["GITHUB_RUN_ATTEMPT"])
    if suite == "descendant_preflight.test.py":
        receipt["excluded_windows_only"] = ["NativeTests"]
    folder = Path("reports/offline-release/suites")
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / (suite + ".json")).open("x") as stream:
        json.dump(receipt, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main(*sys.argv[1:])
