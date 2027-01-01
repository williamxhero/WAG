"""Render captured inputs through the pinned networkless RSSHub container."""
import importlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
probe = importlib.import_module("spec82-subscription-probe")
pipe = importlib.import_module("spec82_rsshub_government")


def _run(request, script):
    source = (HERE / script).read_text(encoding="utf-8")
    command = ["docker", "run", "--rm", "-i", "--pull", "never", "--network", "none",
               "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
               "--log-driver", "none", "--user", "65534:65534", "--pids-limit", "128", "--memory", "768m",
               "--env", "PORT=18081", "--env", "LISTEN_INADDR_ANY=false", "--env", "CACHE_TYPE=memory",
               "--entrypoint", "node", pipe.IMAGE, "--input-type=module", "-e", source]
    try:
        result = subprocess.run(command, input=probe.canonical(request), capture_output=True, timeout=30, check=True)
    except (OSError, subprocess.SubprocessError):
        raise ValueError("bridge_unavailable") from None
    return result.stdout


def render_fixture(request):
    return probe.parse_feed(_run(request, "feed-fixture.mjs"))


def inspect_articles(request):
    return json.loads(_run(request, "article-list.mjs"))
