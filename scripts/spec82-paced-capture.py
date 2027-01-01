"""Pace a fresh serial golden slice. Native admission remains authoritative."""
import argparse
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import time


PIN = "745d0edf2659980caca68dd92a045d35574dc56cf7440c29485d3f2e1b28c9ed"
result_diagnostics = runpy.run_path(str(Path(__file__).with_name("spec82-date-benchmark.py")))["result_diagnostics"]


def ordered(raw):
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError("unexpected plan")
    live = [q["id"] for q in json.loads(raw)["queries"] if "reference_clock" not in q]
    return sorted(live, key=lambda key: (key[-2:], key.split("-")[1], key))


def paced(ids, capture, clock=time.monotonic, sleep=time.sleep):
    # Allow for CONNECT + GET even when the previous route was direct.
    # Share one window across languages and categories. Start with a full
    # quiet interval so an earlier job cannot consume this job's first slots.
    completed = deque([clock()] * 3, maxlen=3)
    for key in ids:
        while (remaining := completed[0] + 61 - clock()) > 0:
            sleep(remaining)
        capture(key)
        completed.append(clock())


def run(root, release, plan, output, first):
    if not re.fullmatch(r"runtime-[a-zA-Z0-9_-]+", release):
        raise ValueError("invalid release")
    ids = ordered(plan.read_bytes())
    if first is not None:
        ids = ids[ids.index(first):]
    output.mkdir(mode=0o700)  # Never reopen an earlier or stopped batch.
    identity = None

    def preflight():
        if (os.path.lexists(root / ".release-pending")
                or (root / ".release-current").read_text().strip() != str(root / "releases" / release)):
            raise RuntimeError("release changed")
        # This operator tool targets the systemd installation using gateway.env.
        # Require absent or explicitly disabled official provider switches.
        for line in (root / "secrets/gateway.env").read_text().splitlines():
            if (re.match(r"\s*(?:export\s+)?WAG_SEARCH_(BAIDU|ALIYUN|TENCENT)_ENABLED\b", line)
                    and line.partition("=")[2].strip() not in ("0", "'0'", '"0"')):
                raise RuntimeError("official provider switch must be off")

    def capture(key):
        nonlocal identity
        preflight()
        print(key, flush=True)
        subprocess.run([root / "runtime/node/bin/node", "--env-file=" + str(root / "secrets/gateway.env"),
                        root / "runtime/gateway/spec82-gateway-capture.mjs", "--live-once", plan, key, output],
                       check=True)
        try:
            record = json.loads((output / (key + ".json")).read_bytes())
            attempt, = record["attempts"]
            payload = attempt["response"]["structuredContent"]
            native = payload["outbound_protection"]
            binding = tuple(native[k] for k in ("artifact_digest", "config_digest", "registry_digest"))
            if (attempt["id"] != key or record["mode"] != "live" or record["plan_sha256"] != PIN
                    or payload.get("provider_attempts") or native["status"] != "complete"
                    or not native["engines"] or (identity is not None and binding != identity)
                    or any(e["outcome"] not in ("ok", "empty") or e["reservations"] not in (1, 2)
                           for e in native["engines"])):
                raise RuntimeError("unexpected capture")
            if result_diagnostics(payload["results"])["invalid_by_rank"]:
                raise RuntimeError("incomplete result diagnostics")
        except Exception:
            # The one-shot collector has released its lock. Preserve the original
            # intent on a later scoring refusal, without modifying the response.
            with (output / "pending-or-stopped.json").open("xb") as marker:
                marker.write((output / (key + ".intent")).read_bytes())
                marker.flush()
                os.fsync(marker.fileno())
            raise
        identity = binding
        print(key, len(payload["results"]), flush=True)

    preflight()
    paced(ids, capture)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--release", required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--first", help="First ID of a separately approved new slice, inclusive")
    args = parser.parse_args()
    run(args.root.resolve(), args.release, args.plan.resolve(), args.output.absolute(), args.first)
