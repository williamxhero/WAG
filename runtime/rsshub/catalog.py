"""Inspect catalog patterns inside the local networkless RSSHub image."""
import json
from pathlib import Path
import subprocess


HERE = Path(__file__).resolve().parent
CATALOG = HERE.parents[1] / "docs/subscription-validation-20261013.json"
IMAGE = "ghcr.io/diygod/rsshub@sha256:f22e220382555e9963dea224b7e70c80e0ca73dce26dc5c6ea1705a976113efa"


def inspect():
    images = [line.strip() for line in (HERE / "compose.yaml").read_text().splitlines()
              if line.strip().startswith("image:")]
    if images != ["image: " + IMAGE]:
        raise ValueError("Review the registry module for the new image")
    paths = [row["route"] for row in json.loads(CATALOG.read_bytes())["rows"]]
    data = subprocess.check_output([
        "docker", "run", "--rm", "-i", "--pull", "never", "--network", "none",
        "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--entrypoint", "node", IMAGE, "--input-type=module", "-", json.dumps(paths),
    ], input=(HERE / "catalog.mjs").read_bytes(), timeout=30)
    result = json.loads(data)
    rows = result["rows"]
    if [row["path"] for row in rows] != paths or result["basis"] != "offline_route_patterns":
        raise ValueError("Incomplete catalog report")
    result["image"] = IMAGE
    result["missing"] = [row["path"] for row in rows if not row["matches"]]
    result["multiple"] = [row["path"] for row in rows if len(row["matches"]) > 1]
    return result


if __name__ == "__main__":
    report = inspect()
    print(json.dumps(report, sort_keys=True))
    if report["missing"]:
        raise SystemExit("Review unmatched candidate patterns")
