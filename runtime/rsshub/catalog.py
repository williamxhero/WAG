"""Inspect catalog patterns inside the local networkless RSSHub image."""
import json
from pathlib import Path
import subprocess
import sys


HERE = Path(__file__).resolve().parent
CATALOG = HERE.parents[1] / "docs/subscription-validation-20261013.json"
IMAGE = "ghcr.io/diygod/rsshub@sha256:f22e220382555e9963dea224b7e70c80e0ca73dce26dc5c6ea1705a976113efa"


def inspect(*, handlers=False):
    images = [line.strip() for line in (HERE / "compose.yaml").read_text().splitlines()
              if line.strip().startswith("image:")]
    if images != ["image: " + IMAGE]:
        raise ValueError("Review the registry module for the new image")
    paths = [row["route"] for row in json.loads(CATALOG.read_bytes())["rows"]]
    data = subprocess.check_output([
        "docker", "run", "--rm", "-i", "--pull", "never", "--network", "none",
        "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--user", "65534:65534", "--memory", "768m", "--pids-limit", "128", "--log-driver", "none",
        "--entrypoint", "node", IMAGE, "--input-type=module", "-", json.dumps(paths),
    ], input=(HERE / ("handler-preview.mjs" if handlers else "catalog.mjs")).read_bytes(), timeout=60)
    result = json.loads(data)
    rows = result["rows"]
    if handlers:
        registry = json.loads((HERE.parents[1] / "scripts/spec82-rsshub-registry.json").read_bytes())
        if (registry["image"] != IMAGE or result["basis"] != "offline_handler_preview"
                or [row["route"] for row in rows] != paths
                or any(row.get("pattern") != registry["routes"][row["route"]]["pattern"]
                       or row.get("incomplete") for row in rows)):
            raise ValueError("Incomplete handler preview")
        missing = {row["route"]: row.get("reason") for row in rows if not row.get("host")}
        if missing != {"/nbd/daily": "internal_redirect", "/163/news/rank/whole/click/day": "invalid_parameter"}:
            raise ValueError("Review changed handler entry points")
        alternatives = result.get("alternatives", [])
        if ([(row.get("route"), row.get("host")) for row in alternatives] != [
                ("/nbd/332", "www.nbd.com.cn"), ("/163/news/rank/news/click/day", "news.163.com")]
                or any(row.get("incomplete") or row.get("reason") or row.get("scheme") != "https"
                       or row.get("method") != "GET" for row in alternatives)):
            raise ValueError("Review changed alternative handlers")
        result["image"] = IMAGE
        return result
    if [row["path"] for row in rows] != paths or result["basis"] != "offline_route_patterns":
        raise ValueError("Incomplete catalog report")
    result["image"] = IMAGE
    result["missing"] = [row["path"] for row in rows if not row["matches"]]
    result["multiple"] = [row["path"] for row in rows if len(row["matches"]) > 1]
    return result


def preview_registry(report):
    routes = {}
    for row in report["rows"]:
        first = row["matches"][0]
        routes[row["path"]] = {"pattern": first["pattern"],
                               "warnings": [key for key in ("browser", "config", "antiCrawler") if first[key]],
                               "other_patterns": [m["pattern"] for m in row["matches"][1:]]}
    return {"image": report["image"], "routes": routes}


if __name__ == "__main__":
    if sys.argv[1:] == ["--handlers"]:
        print(json.dumps(inspect(handlers=True), sort_keys=True))
        sys.exit(0)
    report = inspect()
    if report["missing"]:
        raise SystemExit("Review unmatched candidate patterns")
    projection = preview_registry(report)
    if sys.argv[1:] == ["--preview-registry"]:
        print(json.dumps(projection, sort_keys=True, ensure_ascii=True, indent=2))
    else:
        if sys.argv[1:]:
            raise SystemExit("Unknown option")
        if projection != json.loads((HERE.parents[1] / "scripts/spec82-rsshub-registry.json").read_bytes()):
            raise SystemExit("Review stale subscription preview registry")
        print(json.dumps(report, sort_keys=True))
