#!/usr/bin/env python3
"""WAG runtime release transaction (Linux, stdlib only).

prepare SOURCE --target ROOT --units UNIT_DIR returns {transaction: PATH}.
activate PATH leaves an uncommitted candidate; commit PATH seals it. abort PATH
restores any uncommitted transaction; restore PATH also restores a committed one.
Add --searxng-settings FILE to prepare for a coordinated reviewed-overlay release.
Prepare snapshots both sides; activation applies/verifies the overlay before the
runtime, and commit rechecks effective engines/proxies. Abort/restore and ALL
activation/commit errors restore both sides, with retryable sanitized diagnostics.
Without that option the #24 runtime-only CLI/contract remains unchanged.
Snapshots and candidate venvs must be retained: venv scripts are not relocatable.
For terminated-sender recovery, activate-held installs a coordinated release while
protected senders stay held. Recover-held journals the installed maintenance
command's receipt under the coordinator lock. Resume requires that transaction's
ID and a clean native admission check. Historical IDs cannot unlock new releases.
This offline contract does not authorize deployment or assert #9 acceptance.
"""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from urllib.parse import urlsplit

RUNTIME = ("web-access-egress-proxy.service", "web-access-crawl4ai.service",
           "web-access-gateway.service")
TIMERS = ("web-access-healthcheck.timer", "web-access-artifact-cleanup.timer")
UNITS = RUNTIME + TIMERS + ("web-access-healthcheck.service", "web-access-artifact-cleanup.service")
PROTECTED_SENDERS = ("web-access-healthcheck.timer", "web-access-healthcheck.service",
                     "web-access-gateway.service", "searxng.service")
ROLLBACK_HOLD = "[Unit]\nConditionPathExists=!/"
ROLLBACK_CALLERS = ("runtime/gateway/server.mjs", "runtime/gateway/search.mjs",
                    "runtime/gateway/readiness.mjs", "runtime/gateway/outbound-protection.mjs",
                    "scripts/searxng-protection-state.py", "scripts/healthcheck.sh")
CLI_PIN_COMMANDS = ("snapshot", "consume-release-ingress")
ARTIFACTS = Path("/opt/wag-searxng/artifacts")
MAPPING = {"gateway": "runtime/gateway", "crawl4ai": "runtime/crawl4ai-service",
           "proxy": "runtime/proxy", "scripts": "scripts", "systemd": "systemd",
           "eval": "eval", "tools": "tools"}
CODE_SUFFIXES = {".mjs", ".js", ".py", ".sh", ".json", ".css", ".html", ".yml", ".yaml", ".service", ".timer"}
PROTECTED = {"secrets", "artifacts", "reports", "logs", "data", "node_modules", "__pycache__"}
MANIFESTS = ("runtime/gateway/package.json", "runtime/gateway/package-lock.json",
             "config/crawl4ai-requirements.lock")
LOCAL_INDEX_RUNTIME = ("runtime/gateway/local-index.mjs", "runtime/gateway/spec82-index-search.mjs",
                       "runtime/gateway/spec82-index-evidence.mjs", "runtime/gateway/spec82-page-identity.mjs",
                       "runtime/gateway/spec82-reprint-fusion.mjs", "runtime/gateway/spec82-rrf.mjs",
                       "runtime/gateway/news-verified.mjs", "scripts/spec82-index-search.py",
                       "scripts/spec82_index.py", "scripts/spec82_query_expansion.py",
                       "scripts/spec82-index-maintenance.sh", "scripts/spec82-index-ingest.py",
                       "scripts/spec82-subscription-poll.py", "scripts/spec82-subscription-probe.py",
                       "scripts/spec82_snapshot_batch.py", "scripts/spec82_subscription_health.py",
                       "scripts/spec82-rsshub-registry.json",
                       "runtime/gateway/spec82-subscription-evidence.mjs")
REQUIRED = ("runtime/gateway/server.mjs", "runtime/gateway/search.mjs",
            "runtime/gateway/provider-routing.mjs", "runtime/gateway/provider-budget.mjs",
            "runtime/gateway/provider-month.mjs",
            "runtime/gateway/provider-adapters.mjs", "runtime/gateway/provider-http-transport.mjs",
            "runtime/gateway/provider-contract.mjs", "runtime/gateway/spec82-evidence.mjs", "scripts/provider-canary.mjs",
            "runtime/gateway/eval-runner.mjs", "runtime/gateway/eval-case.mjs", "runtime/gateway/eval-core.mjs",
            "runtime/gateway/release-search-evidence.mjs", "runtime/gateway/outbound-protection.mjs",
            "runtime/gateway/release-search-once.mjs", "scripts/provider-release-gate.mjs", "scripts/provider-release-gate.sh", "scripts/searxng-release-check.py",
            "scripts/searxng-protection-state.py", "scripts/searxng-ledger-maintenance.py",
            "eval/spec82-p0-baseline-20261028/test-queries.json",
            "scripts/eval-release.sh",
            "runtime/gateway/artifact-store.mjs", "runtime/gateway/readiness.mjs",
            "runtime/gateway/evidence-metadata.mjs", "scripts/searxng-overlay.py",
            "runtime/gateway/public/evals.html", "runtime/gateway/public/evals.js", "runtime/gateway/public/evals.css",
            "runtime/proxy/server.mjs", "runtime/proxy/public-address.mjs", "runtime/crawl4ai-service/app.py", "eval/samples.json",
            "scripts/bootstrap-bind.py", "scripts/healthcheck.sh", "scripts/healthcheck-diagnostics.py",
            "scripts/searxng-apply-overlay.sh", "scripts/cleanup-artifacts.sh", "scripts/install-artifact-cleanup.sh",
            "config/searxng/cn-routing-candidate.yml",
            "config/searxng/settings-overlay.yml") + MANIFESTS + LOCAL_INDEX_RUNTIME + tuple("systemd/" + x for x in UNITS)

# Each sync driver owns an event loop, so their contexts must not overlap.
BROWSER_PROBE = """import json, crawl4ai, fastapi, uvicorn
from playwright.sync_api import sync_playwright
from patchright.sync_api import sync_playwright as patch
with sync_playwright() as p:
    a = p.chromium.executable_path
with patch() as q:
    b = q.chromium.executable_path
print(json.dumps([a, b]))
"""


class ReleaseError(Exception):
    pass


class Interrupted(Exception):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def digest(value):
    return hashlib.sha256(value).hexdigest()


def save(file, value):
    tmp = file.with_suffix(file.suffix + ".tmp")
    with tmp.open("wb") as handle:
        handle.write(canonical(value) + b"\n")
        handle.flush()
        os.fsync(handle.fileno())
    tmp.replace(file)
    # Flush the rename as well as the data for recoverable journal states.
    fd = os.open(file.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def load(file):
    return json.loads(file.read_text())


def valid_release_id(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value) is not None


def protection_binding(value, mode=None):
    file = Path(value)
    if not file.is_absolute() or file.resolve() != file or not file.is_file():
        raise ReleaseError("protection manifest requires a canonical regular file")
    with file.open("rb") as stream:
        raw = stream.read(128 * 1024 + 1)
    if len(raw) > 128 * 1024:
        raise ReleaseError("protection manifest exceeds the size limit")
    manifest = json.loads(raw)
    if (not isinstance(manifest, dict) or manifest.get("schema") != "wag.protection-artifact.v2"
            or manifest.get("contract") != "wag.outbound.v2" or mode is not None and manifest.get("mode") != mode):
        raise ReleaseError("invalid protection manifest contract")
    fields = ("artifact_digest", "registry_digest", "config_digest")
    if not all(isinstance(manifest.get(key), str) and re.fullmatch(r"[0-9a-f]{64}", manifest[key])
               for key in fields):
        raise ReleaseError("invalid protection manifest fingerprints")
    if manifest.get("mode") == "production":
        value = manifest.get("module_root")
        base = ARTIFACTS / manifest["artifact_digest"]
        module = Path(value) if isinstance(value, str) else None
        if (module is None or base not in module.parents or str(module) != value
                or module.resolve() != module):
            raise ReleaseError("invalid production artifact module root")
    return {"manifest": str(file), "manifest_sha256": digest(raw), **{key: manifest[key] for key in fields}}


def release_capacity(config):
    """Return a routing bound, never proof of actual responses or connectivity."""
    if not isinstance(config, dict):
        return {}
    defaults = config.get("general_default_count")
    minimum = config.get("release_minimum_engines")
    if (type(defaults) is not int or not 0 <= defaults <= 65535
            or type(minimum) is not int or not 1 <= minimum <= 65535):
        return {}
    return {"general_default_count": defaults, "release_minimum_engines": minimum,
            "shortfall": max(0, minimum - defaults)}


def record_diagnostics(out, error, records):
    layers = {"healthcheck", "process", "gateway", "crawl4ai", "gateway-ready",
              "egress-connect", "public-search", "proxy-restarts"}
    kinds = {"curl_dns", "curl_connect", "curl_timeout", "curl_tls", "curl_error", "command_error",
             "command_timeout", "invalid_http_status", "dependency_http_status", "dependency_invalid_data",
             "core_failure", "public_connectivity", "search_empty", "healthcheck_timeout", "invalid_deadline"}
    for line in (out + b"\n" + error)[:65536].decode("utf-8", errors="replace").splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if not isinstance(value, dict) or not isinstance(value.get("layer"), str) or value["layer"] not in layers:
            continue
        # Keep classifications/statuses, never arbitrary message/detail/header text.
        item = {"layer": value["layer"]}
        for key in ("ok", "core_ok", "public_connectivity_ok", "exit_code", "http_status"):
            if type(value.get(key)) in (bool, int):
                item[key] = value[key]
        deps = value.get("dependencies")
        if value["layer"] == "gateway-ready" and isinstance(deps, list):
            configs = [d for d in deps if isinstance(d, dict) and d.get("name") == "searxng_config"]
            if (value.get("core_ok") is True and len(configs) == 1 and configs[0].get("ok") is True
                    and (capacity := release_capacity(configs[0]))):
                item["capacity"] = capacity
            for dep in deps:
                if isinstance(dep, dict) and dep.get("name") == "searxng_search" and dep.get("diagnostic") in (
                        "passed", "refused", "operation_failed", "no_responsive_engines", "empty_with_responses",
                        "insufficient_responsive_engines", "quality_failed", "degraded", "evidence_unknown",
                        "evidence_expired", "lookup_blocked"):
                    item["search_diagnostic"] = dep["diagnostic"]
                    break
        failure = value.get("error")
        if isinstance(failure, dict) and isinstance(failure.get("kind"), str) and failure["kind"] in kinds:
            item["error"] = {"kind": failure["kind"]}
        records.append(item)
    records[:] = records[-20:]


def record_readiness_failure(records, error):
    """Retain a bounded, classification-only record when the checker emitted nothing."""
    kind = "healthcheck_timeout" if isinstance(error, subprocess.TimeoutExpired) else "command_error"
    records.append({"layer": "healthcheck", "ok": False, "error": {"kind": kind}})


def check_activation_core(health, env, timeout, state):
    # Only this successful check may describe the activated pool. Earlier
    # attempts can describe the previous process or an incomplete startup.
    current = []
    state.pop("activation_capacity", None)
    try:
        run(["bash", health, "--core-only"], "core readiness", env=env, timeout=timeout, diagnostics=current)
    finally:
        records = state.setdefault("readiness_diagnostics", [])
        records.extend(current)
        records[:] = records[-20:]
    ready = [item for item in current if item["layer"] == "gateway-ready"]
    if len(ready) == 1 and "capacity" in ready[0]:
        state["activation_capacity"] = ready[0]["capacity"]


def run(args, label, env=None, timeout=120, allowed=(0,), diagnostics=None):
    # Never forward dependency-manager output or secret-bearing command errors.
    process = subprocess.Popen(list(map(str, args)), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               env=env, start_new_session=True)
    try:
        out, error = process.communicate(timeout=timeout)
    except BaseException:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()
        raise
    if diagnostics is not None:
        record_diagnostics(out, error, diagnostics)
    if process.returncode not in allowed:
        raise ReleaseError(label + " failed (exit " + str(process.returncode) + ")")
    return out.decode("utf-8", errors="strict").strip(), process.returncode


def exists(file):
    return file.exists() or file.is_symlink()


def remove(file):
    if file.is_symlink() or file.is_file():
        file.unlink()
    elif file.is_dir():
        shutil.rmtree(file)


def copy(src, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.is_symlink():
        dest.symlink_to(os.readlink(src))
    elif src.is_dir():
        shutil.copytree(src, dest, symlinks=True)
        for file in src.rglob("*"):
            info = file.lstat()
            os.chown(dest / file.relative_to(src), info.st_uid, info.st_gid, follow_symlinks=False)
    else:
        shutil.copy2(src, dest)
    info = src.lstat()
    os.chown(dest, info.st_uid, info.st_gid, follow_symlinks=False)


def text(file, value):
    tmp = file.with_suffix(".tmp")
    with tmp.open("w") as handle:
        handle.write(value + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    tmp.replace(file)
    fd = os.open(file.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def safe_root(value):
    path = Path(value)
    if not path.is_absolute() or path == Path("/") or path.resolve() != path:
        raise ReleaseError("roots must be absolute canonical non-symlink directories")
    if not path.is_dir():
        raise ReleaseError("installation and unit roots must already exist")
    return path


def check_parents(file, root):
    if not file.is_relative_to(root) or ".." in file.relative_to(root).parts:
        raise ReleaseError("path outside release roots")
    for parent in file.parents:
        if parent == root:
            break
        if parent.is_symlink() or (exists(parent) and not parent.is_dir()):
            raise ReleaseError("unsafe installation parent")


def production(name):
    path = Path(name)
    if any(part in PROTECTED or part in {"fixtures", "test-fixtures", "tests"} for part in path.parts):
        return False
    base = path.name
    if base.startswith((".", "test_")) or ".test." in base or base.endswith(("_test.py", "-test.py")):
        return False
    return path.suffix in CODE_SUFFIXES and ".env" not in base


def inventory(source):
    revision, _ = run(["git", "-C", source, "rev-parse", "HEAD"], "reviewed revision")
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ReleaseError("invalid reviewed revision")
    names, _ = run(["git", "-C", source, "ls-files", "-z"], "tracked inventory")
    result = {}
    for name in names.split("\0"):
        if not name:
            continue
        path = Path(name)
        if path.is_absolute() or ".." in path.parts:
            raise ReleaseError("invalid tracked path")
        destination = None
        for prefix, target in MAPPING.items():
            if prefix == "scripts" and path.suffix in {".service", ".timer"}:
                continue  # systemd/, not a legacy script-side copy, is authoritative.
            if name.startswith(prefix + "/") and production(name):
                destination = target + name[len(prefix):]
                break
        if name.startswith("config/") and (name.endswith(".env.template") or name in
                {"config/crawl4ai-requirements.lock", "config/searxng/settings-overlay.yml",
                 "config/searxng/cn-routing-candidate.yml"}):
            destination = name
        if destination:
            file = source / name
            if not file.is_file() or file.is_symlink():
                raise ReleaseError("candidate inventory contains absent or symbolic source")
            result[destination] = {"source": name, "sha256": digest(file.read_bytes()),
                                   "executable": file.suffix == ".sh"}
    if any(name not in result for name in REQUIRED):
        raise ReleaseError("required release inventory missing")
    # A revision label cannot hide locally modified or staged production files.
    run(["git", "-C", source, "diff", "--exit-code", "HEAD", "--"] +
        [item["source"] for item in result.values()], "reviewed inventory")
    return revision, dict(sorted(result.items()))


def locked_python(file):
    pins = {}
    for line in file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+!-]+)", line)
        if not match:
            raise ReleaseError("Python requirements must retain exact version pins")
        name = re.sub(r"[-_.]+", "-", match[1]).lower()
        if name in pins:
            raise ReleaseError("duplicate Python requirement")
        pins[name] = match[2]
    if not {"crawl4ai", "fastapi", "uvicorn", "playwright"}.issubset(pins):
        raise ReleaseError("required pinned Python packages missing")
    return pins


def node_packages(folder):
    lock = load(folder / "package-lock.json")
    manifest = load(folder / "package.json")
    if lock.get("lockfileVersion") not in (2, 3) or not isinstance(lock.get("packages"), dict):
        raise ReleaseError("unsupported Node lockfile")
    if lock["packages"].get("", {}).get("dependencies") != manifest.get("dependencies"):
        raise ReleaseError("Node manifest and approved lock disagree")
    versions = {}
    for name, info in sorted(lock["packages"].items()):
        if not name or info.get("dev"):
            continue
        if not name.startswith("node_modules/") or ".." in Path(name).parts:
            raise ReleaseError("unsupported locked package path")
        file = folder / name / "package.json"
        if not file.is_file():
            if info.get("optional"):
                continue
            raise ReleaseError("locked Node dependency missing")
        installed = load(file).get("version")
        if installed != info.get("version"):
            raise ReleaseError("installed Node dependency differs from approved lock")
        versions[name] = installed
    return versions


def python_packages(candidate, env):
    pins = locked_python(candidate / "config/crawl4ai-requirements.lock")
    pip = candidate / "runtime/crawl4ai-venv/bin/pip"
    run([pip, "check"], "Python dependency check", env=env)
    packages, _ = run([pip, "list", "--format=json"], "Python versions", env=env)
    installed = {re.sub(r"[-_.]+", "-", item["name"]).lower(): item["version"] for item in json.loads(packages)}
    if any(installed.get(name) != version for name, version in pins.items()):
        raise ReleaseError("installed Python dependency differs from approved lock")
    return dict(sorted(installed.items()))


def local_index_directory(value):
    try:
        directory = safe_root(value)
    except (ReleaseError, OSError, RuntimeError, ValueError):
        raise ReleaseError("invalid local search index directory") from None
    if str(directory) != value:
        raise ReleaseError("invalid local search index directory")
    inputs = (directory / "index.sqlite", directory / "publishers.json")
    if any(file.is_symlink() or not file.is_file() for file in inputs):
        raise ReleaseError("invalid local search index inputs")
    return str(directory)


def safe_configuration(root, candidate, env):
    bind, _ = run(["python3", candidate / "scripts/bootstrap-bind.py", root / "secrets/gateway.env",
                   candidate / "config/gateway.env.template"], "approved bind preflight", env=env, timeout=15)
    result = {"gateway_bind": bind}
    # Match gateway defaults; EnvironmentFile overrides the unit's Environment.
    # Parse only these effective endpoints, without executing the secret file.
    endpoints = {"SEARXNG_URL": "http://yosef-server:8801",
                 "CRAWL4AI_URL": "http://127.0.0.1:11235",
                 "EGRESS_PROXY": "http://127.0.0.1:7895"}
    provider_controls = {"WAG_SEARCH_EVIDENCE_POLICY": "spec78_legacy", "WAG_SEARCH_BAIDU_ENABLED": "0",
                         "WAG_SEARCH_ALIYUN_ENABLED": "0", "WAG_SEARCH_TENCENT_ENABLED": "0",
                         "WAG_SEARCH_PROVIDER_TARIFF_CONFIRMED": "0", "WAG_SEARCH_PAGE_MAX_CANDIDATES": "20",
                         "WAG_SEARCH_PAGE_TIMEOUT_MS": "10000"}
    local_index_setting = "WAG_SEARCH_LOCAL_INDEX_DIR"
    local_index = None
    expansion_keys = {"WAG_SEARCH_LOCAL_EXPANSION_SHA256", "WAG_SEARCH_LOCAL_OPENCC"}
    expansion = {}
    tiers_setting = "WAG_SEARCH_SOURCE_TIERS"
    source_tiers = None
    config_keys = endpoints.keys() | provider_controls.keys() | {local_index_setting, tiers_setting} | expansion_keys
    for line in (root / "secrets/gateway.env").read_text().splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, separator, raw = line.partition("=")
        key = key.strip()
        if not separator or key not in config_keys:
            continue
        try:
            values = shlex.split(raw, comments=True, posix=True)
        except ValueError:
            raise ReleaseError("invalid gateway configuration") from None
        if len(values) != 1:
            raise ReleaseError("invalid gateway configuration")
        if key == tiers_setting:
            source_tiers = values[0]
        elif key == local_index_setting:
            local_index = values[0]
        elif key in expansion_keys:
            expansion[key] = values[0]
        elif key in provider_controls:
            provider_controls[key] = values[0]
        else:
            endpoints[key] = values[0]
    for key, value in provider_controls.items():
        if key == "WAG_SEARCH_EVIDENCE_POLICY":
            valid = value in {"spec78_legacy", "spec82_page_only"}
        elif key in {"WAG_SEARCH_PAGE_MAX_CANDIDATES", "WAG_SEARCH_PAGE_TIMEOUT_MS"}:
            low, high = (10, 20) if key == "WAG_SEARCH_PAGE_MAX_CANDIDATES" else (1, 10000)
            valid = bool(re.fullmatch(r"[1-9][0-9]{0,5}", value)) and low <= int(value) <= high
        else:
            valid = value in {"0", "1"}
        if not valid:
            raise ReleaseError("invalid provider configuration")
    result["search_provider_controls"] = provider_controls
    if source_tiers is not None:
        if provider_controls["WAG_SEARCH_EVIDENCE_POLICY"] != "spec82_page_only" or len(source_tiers) > 16384:
            raise ReleaseError("invalid search source tiers")
        hosts = {}
        for entry in source_tiers.split(","):
            host, _, tier = entry.partition(":")
            labels = host.split(".")
            if (host in hosts or len(host) > 253 or len(labels) < 2 or not re.fullmatch(r"T[1-5]", tier)
                    or not re.fullmatch(r"[a-z]{2,63}", labels[-1])
                    or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels)):
                raise ReleaseError("invalid search source tiers")
            hosts[host] = tier
        result["search_source_tiers_sha256"] = digest(canonical(hosts))
    result["search_provider_paths"] = {"ledger": "/data/web-access-gateway/data/provider-budget/budget.sqlite",
                                       "credentials": "/data/web-access-gateway/secrets/search-providers.env"}
    if local_index is not None:
        if provider_controls["WAG_SEARCH_EVIDENCE_POLICY"] != "spec82_page_only":
            raise ReleaseError("local search index requires spec82_page_only")
        result["search_local_index_dir"] = local_index_directory(local_index)
    convert = expansion.get("WAG_SEARCH_LOCAL_OPENCC", "0")
    expected = expansion.get("WAG_SEARCH_LOCAL_EXPANSION_SHA256")
    if convert not in ("0", "1") or (local_index is None and (convert == "1" or expected is not None)):
        raise ReleaseError("invalid local query expansion configuration")
    if expected is not None:
        vocabulary = Path(local_index) / "expansion.json"
        if vocabulary.is_symlink() or not vocabulary.is_file():
            raise ReleaseError("invalid local query expansion input")
        with vocabulary.open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536 or digest(raw) != expected:
            raise ReleaseError("invalid local query expansion digest")
    if convert == "1" or expected is not None:
        result["search_local_expansion"] = expansion
    projection = {}
    for key, raw in endpoints.items():
        try:
            value = urlsplit(raw)
            if value.scheme not in {"http", "https"} or not value.hostname or any(c in raw for c in "\r\n\t"):
                raise ValueError()
            projection[key] = {"scheme": value.scheme, "hostname": value.hostname,
                               "port": value.port or (443 if value.scheme == "https" else 80),
                               "path": value.path or "/"}
        except ValueError:
            raise ReleaseError("invalid gateway endpoint configuration") from None
    # Userinfo, query and fragment (often credential-bearing) never enter hashes.
    result["gateway_endpoints"] = projection
    return result


def validate_provider_receipt(output):
    def unique(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ReleaseError("duplicate provider contract gate field")
        return fields

    expected = {"schema": "wag.provider-release-gate.v1", "status": "passed", "network": "disabled",
                "tests": 3, "skipped": 0, "monthly_cents": 4,
                "settlement": {"settled_cents": 1000, "offset_rejected": True,
                               "missing_free_statement_rejected": True, "ledger_unchanged": True},
                "budget_checks": {"exhausted_cents": 1000, "reopened_exhausted": True,
                                  "rollover_month": "2027-01", "aggregate_limit_cents": 3}}
    if canonical(json.loads(output, object_pairs_hook=unique)) != canonical(expected):
        raise ReleaseError("provider contract gate evidence mismatch")
    return expected


def provider_gate(node, candidate):
    output, _ = run([node, candidate / "scripts/provider-release-gate.mjs"], "provider contract gate",
                    env={"WAG_ROOT": str(candidate)}, timeout=20)
    return validate_provider_receipt(output)


def prerequisites(root, candidate, entries):
    node = root / "runtime/node/bin/node"
    npm = os.environ.get("WAG_RELEASE_NPM", str(root / "runtime/node/bin/npm"))
    python = os.environ.get("WAG_RELEASE_PYTHON", "python3")
    env = dict(os.environ, PATH=str(node.parent) + os.pathsep + os.environ.get("PATH", ""),
               PLAYWRIGHT_SKIP_BROWSER_GC="1", PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD="1",
               PLAYWRIGHT_BROWSERS_PATH=str(root / "runtime/crawl4ai-browsers"))
    version, _ = run([node, "--version"], "Node runtime", env=env)
    if not re.fullmatch(r"v(?:2[2-9]|[3-9][0-9])\.[0-9]+\.[0-9]+", version):
        raise ReleaseError("Node 22 or newer is required")
    py_version, _ = run([python, "--version"], "Python runtime", env=env)
    if not re.fullmatch(r"Python 3\.(?:1[0-9]|[2-9][0-9])\.[0-9]+", py_version):
        raise ReleaseError("Python 3.10 or newer is required")
    npm_version, _ = run([npm, "--version"], "npm version", env=env)
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", npm_version):
        raise ReleaseError("invalid npm version")
    for name in entries:
        file = candidate / name
        if file.suffix == ".mjs":
            run([node, "--check", file], "Node syntax", env=env)
        elif file.suffix == ".sh":
            run(["bash", "-n", file], "shell syntax", env=env)
        elif file.suffix == ".py":
            compile(file.read_bytes(), str(file), "exec")
    node_versions = {}
    for name in ("runtime/gateway",):
        folder = candidate / name
        run([npm, "ci", "--omit=dev", "--ignore-scripts", "--no-audit", "--no-fund", "--prefix", folder],
            "locked Node install", env=env, timeout=600)
        node_versions[name] = node_packages(folder)
    provider_receipt = provider_gate(node, candidate)
    locked_python(candidate / "config/crawl4ai-requirements.lock")
    venv = candidate / "runtime/crawl4ai-venv"
    run([python, "-m", "venv", venv], "staged Python environment", env=env)
    run([venv / "bin/pip", "install", "--no-deps", "--requirement",
         candidate / "config/crawl4ai-requirements.lock"], "locked Python install", env=env, timeout=600)
    installed = python_packages(candidate, env)
    py_version, _ = run([venv / "bin/python", "--version"], "installed Python version", env=env)
    browsers, _ = run([venv / "bin/python", "-c", BROWSER_PROBE],
        "crawler/browser imports", env=env)
    paths = json.loads(browsers)
    # Existing browser caches are read-only prerequisites, never installed or GC'd.
    browser_versions = {}
    for path in paths:
        file = Path(path)
        if not file.is_relative_to(root / "runtime") or not file.is_file() or not os.access(file, os.X_OK):
            raise ReleaseError("required browser executable missing")
        browser_version, _ = run([file, "--version"], "browser prerequisite", env=env, timeout=15)
        if not re.fullmatch(r"[A-Za-z ]+ [0-9.]+", browser_version):
            raise ReleaseError("unexpected browser version")
        browser_versions[str(file.relative_to(root))] = browser_version
    return {"node": version, "npm": npm_version, "python": py_version, "provider_gate": provider_receipt,
            "node_packages": node_versions, "python_packages": dict(sorted(installed.items())),
            "browsers": dict(sorted(browser_versions.items()))}, safe_configuration(root, candidate, env)


def verify(candidate, entries):
    for name, item in entries.items():
        file = candidate / name
        if not file.is_file() or file.is_symlink() or digest(file.read_bytes()) != item["sha256"]:
            raise ReleaseError("candidate inventory integrity failure")


def verify_cli_pin(candidate):
    """Exercise the staged CLI with an empty module root and no ledger."""
    cli = candidate / "scripts/searxng-protection-state.py"
    with tempfile.TemporaryDirectory() as folder:
        directory = Path(folder).resolve()
        interpreter = Path(sys.executable).resolve()
        file = directory / "manifest.json"
        raw = canonical({"schema": "wag.protection-artifact.v2", "contract": "wag.outbound.v2",
                         "mode": "production", "root": "/var/lib/wag-route-probe", "artifact_digest": "a" * 64,
                         "python_executable": str(interpreter), "python_digest": digest(interpreter.read_bytes()),
                         "module_root": "/opt/wag-searxng/artifacts/" + "a" * 64 + "/pin-check", "files": {}})
        file.write_bytes(raw)
        for command in CLI_PIN_COMMANDS:
            args = [interpreter, "-I", "-S", "-B", cli, command, "--root", "/var/lib/wag-route-probe",
                    "--manifest", file]
            if command == "consume-release-ingress":
                args.extend(["--release-id", "0" * 32])
            for options, expected in (([], "provenance_error"), (["--manifest-digest", "0" * 64], "provenance_error"),
                                      (["--manifest-digest", digest(raw)], "import_error")):
                output, _ = run([*args, *options], "gateway CLI pin check", env={}, timeout=5, allowed=(1,))
                observed = json.loads(output)
                if expected == "import_error" and observed == {"error": True, "reason": "provenance_error"}:
                    raise ReleaseError("gateway CLI rejected the valid pin fixture before import. Check artifact directory access")
                if observed != {"error": True, "reason": expected}:
                    raise ReleaseError("gateway CLI does not enforce the manifest binding")


def retained_pin(tx, inventory):
    proof = load(tx / "provenance.json")
    if not isinstance(proof, dict) or proof.get("inventory") != inventory:
        raise ReleaseError("invalid release provenance")
    if proof.get("protection") is not None and proof.get("verified_cli_pin") != list(CLI_PIN_COMMANDS):
        raise ReleaseError("missing gateway CLI pin proof")
    return proof.get("protection")


def prepare(args):
    root, unit_dir, source = safe_root(args.target), safe_root(args.units), safe_root(args.source)
    if args.searxng_settings:
        settings = Path(args.searxng_settings).resolve()
        if any(settings.is_relative_to(directory) for directory in (source, root, unit_dir)):
            raise ReleaseError("live SearXNG settings must be external to the release trees")
    if (root == unit_dir or root.is_relative_to(unit_dir) or unit_dir.is_relative_to(root)
            or root.is_relative_to(source) or source.is_relative_to(root)
            or source.is_relative_to(unit_dir) or unit_dir.is_relative_to(source)):
        raise ReleaseError("release roots must not overlap")
    protection = protection_binding(args.protection_manifest, mode="production") if args.protection_manifest else None
    if protection is not None and any(Path(protection["manifest"]).is_relative_to(directory)
                                      for directory in (root, source, unit_dir)):
        raise ReleaseError("protection manifest must be external to the release trees")
    switch = getattr(args, "switch_manifest_sha256", None)
    if switch is not None:
        if (not protection or not args.searxng_settings or protection["manifest_sha256"] != switch
                or Path(protection["manifest"]) != ARTIFACTS / protection["artifact_digest"] / manifest_filename(protection)):
            raise ReleaseError("artifact switch requires a pinned coordinated production manifest")
    elif protection is not None:
        verify_gateway_binding(root, protection)
    revision, entries = inventory(source)
    releases = root / "releases"
    check_parents(releases / "transaction", root)
    releases.mkdir(exist_ok=True, mode=0o750)
    tx = Path(tempfile.mkdtemp(prefix="runtime-", dir=releases))
    candidate = tx / "candidate"
    try:
        for name, item in entries.items():
            copy(source / item["source"], candidate / name)
            (candidate / name).chmod(0o750 if item["executable"] else 0o640)
        # A default is installed only if absent; an operator's env is never replaced.
        versions, safe_config = prerequisites(root, candidate, entries)
        verify(candidate, entries)
        owner = root.stat()
        for file in [tx, releases, *candidate.rglob("*")]:
            os.chown(file, owner.st_uid, owner.st_gid, follow_symlinks=False)
        tx.chmod(0o750)
        provenance = {"schema": 1, "reviewed_revision": revision, "inventory": entries,
                      "inventory_digest": digest(canonical(sorted(entries))),
                      "code_digest": digest(canonical(entries)),
                      "dependency_manifest_digest": digest(canonical({n: entries[n]["sha256"] for n in MANIFESTS})),
                      "safe_configuration_digest": digest(canonical(safe_config)), "versions": versions,
                      "scope": "runtime-only; overlay and complete release acceptance pending"}
        if protection is not None:
            verify_cli_pin(candidate)
            provenance["protection"] = protection
            provenance["verified_cli_pin"] = list(CLI_PIN_COMMANDS)
        save(tx / "provenance.json", provenance)
        save(tx / "state.json", {"schema": 1, "status": "prepared", "root": str(root),
                                  "release_id": uuid.uuid4().hex,
                                  **({"protection": protection} if protection else {}),
                                  "unit_dir": str(unit_dir), "inventory": entries})
        return tx
    except BaseException:
        shutil.rmtree(tx)
        raise


CHINASO_ROUTE = (
    ("05943269d830f6e3e23376dc79ecec58c884886aedbf75a2a69f2dba06935637",
     "a3c74f673a20630d1ab7ea1f62ff82d22fc20eef8f9259620fdb3d2ddf1f0cc1"),
    ("f3417f53ba154b0061afe75566f3204e1110509a19f6e33cc7efd3b6c77f5a5c",
     "590ff80598f65ed58165e8388e4b3f155d52f87031dc5fd65a5d77e2314aa8bb"),
)


# Directional (registry, config) pairs pinned independently of the candidate
# wheel. Values are sorted tuples of image engines added by that transition.
IMAGE_TARGET = (
    "053e89e6153a8615ed969d1a119194e13581ba497caec0147ef3dd5bd951485c",
    "12d71748c8ec61c62871375e484db1dd53631185c80800ea7fbafc9ca5632585",
)
REVIEWED_IMAGE_ADDITIONS = {
    (CHINASO_ROUTE[1], IMAGE_TARGET): (
        "artic", "devicons", "findthatmeme", "flickr", "frinkiac", "iconify", "imgur",
        "naver images", "openclipart", "pinterest", "selfhst icons", "uxwing", "wikicommons.images",
    )
}


IMAGE_ROLLBACK = (IMAGE_TARGET[0], CHINASO_ROUTE[1][1])
IMAGE_INSTALLATIONS = {
    "748c9f4b70c75322cc904e16600ef7f682c7b657bc672c05993e47471dbb9851": {
        IMAGE_TARGET: "4b2b61b82f9754a0418f8e41b2618b5ba0cd05b6cf1b7ea344995d4e21a2973e",
        IMAGE_ROLLBACK: "8403cf2dea82a5ea8112935d6b80c1cc0118977b463647ae1cfc3361f7d7b04a",
    },
    "65f7c38c29bdc3c735d5b5a430feec9c5041081dbf5615a975898d650e18a3f3": {
        IMAGE_TARGET: "7b643981f84ba0b805dda0fb22ef78d2bbfc82b5a508b0ed866f08fad792c3e5",
        IMAGE_ROLLBACK: "e28f3fa2c3c766c4050fde98ad05340396567463c4fc004834a90e55921b59a1",
    },
}


WEB_TARGET = (
    "1c151ff4b03a5dd310932eb9a0dd4994143ba259ed4663f1b01e9ee554f37af6",
    "0489592dd964980269d6cec3c0b6a49a53fdd41ec120ebe02996cfc76d0f702d",
)
WEB_ROLLBACK = (WEB_TARGET[0], IMAGE_TARGET[1])
WEB_ARTIFACT = "cae751263566cfdf2a45818e6369423b2451ea9f60cf1d2aa0e475f004a08777"
WEB_PINS = {
    WEB_TARGET: "b3d7cb874ff2a8a4dc409a7b59d75efda45c34e26fdedf9f6634ef98d43b5352",
    WEB_ROLLBACK: "e83ec9c87cb86585ace497721e8554cb3b7b702e85f80357b5fd7861e3ba8ffe",
}
WEB_CATEGORIES = {
    "google news": "news", "keenable": "general", "mwmbl": "general", "naver news": "news",
    "s1search": "general", "seznam": "general", "yahoo news": "news",
}


SO_TARGET = (
    "7b5a94baaa6fc6c9f80b649b218991761e6a006c618a5b832187fdc40925468d",
    "d6de78e53670114f505bbaccb5d03d491a32802b97c8b2f79481777b7cc02081",
)
SO_ROLLBACK = (SO_TARGET[0], WEB_TARGET[1])
SO_ARTIFACT = "673d212565b0ec78d9c2750c07ccd6dd674cf1e53e4c0454dda868763b22237a"
SO_PINS = {
    SO_TARGET: "05a05e9780e4d3a5dc8cc99e7bd299746c59c8a1ecd0f998330182afe5fed72e",
    SO_ROLLBACK: "af81f0093c87a5ffd45a6b622a8513d0773be1c6cf6955340342c2958f7863ad",
}


GENERAL_TARGET = (
    "f4f113fb4bad95c58da58794e9ef3b8cca7eb832519b269c9f3df4d3ca05b5e4",
    "bc6461df76223df04232b4e7ee8d8d24818e95f20104bd44544dbacf4fd33d73",
)
GENERAL_ENGINES = ("grokipedia", "yahoo")
GENERAL_ROLLBACK = (GENERAL_TARGET[0], SO_TARGET[1])
GENERAL_ARTIFACT = "2471f6863f87f5c7089a17143371eb6602fe661686b315ed9ec22152725daca4"
GENERAL_PINS = {
    GENERAL_TARGET: "838f01158e08504978eee07d7c85f57f48bc53ef4c006753ad86be66f43c4775",
    GENERAL_ROLLBACK: "55f27675f13b7b1df0d5beb6b30eb8aca14a536c22177a683402449618ba3c67",
}


FYND_BASE = ("b1044adafe0fa9e848bb717e29911c19e390917506b29ecd85926deb04ff1fbc", GENERAL_TARGET[1])
FYND_TARGET = (
    "e15aa7095b8bc81e616d0f42a8684bf298378cfe323356384d9a6144eac35e52",
    "78e46780655777168bd362a4a79cfd3216426bba67413796a58c04a7ee038181",
)
FYND_ENGINES = ("fynd",)
FYND_ROLLBACK = (FYND_TARGET[0], FYND_BASE[1])
FYND_ARTIFACT = "721f50987ba50e39016195a67b842c6ebd6014a6b1bd60c91c46ded194fead08"
FYND_PINS = {
    FYND_TARGET: "cac10941738d559de1e9cdfe1966b650d7db530e10bbad885132251fd4139290",
    FYND_ROLLBACK: "490301b863b702d30853fa10a5e7b1e489815c81caf57a2cd53661fd001a196c",
}


SINA_TARGET = (
    "54eec8142f377d404d69e184a1a35d44234a3726a8077dcbb52f7c420a7f9f7b",
    "47d39e224c92784876cfe34d957c462246a1647c708b55703a9b3116774a3930",
)
SINA_ROLLBACK = (SINA_TARGET[0], FYND_TARGET[1])
SINA_ARTIFACT = "3ecaeb51d3d7ae966c6a9f7efd3acdf5e86fcc05b874203b40fd3c07fe62cbcc"
SINA_PINS = {
    SINA_TARGET: "d5b59f819bce582e49e2cea0be60e9c1e5f9e3bdc031dd67e7a394474e05164a",
    SINA_ROLLBACK: "e423bbbef9cbe6630514f551a55f95062f7b29bb18429244f0834bc51db302c1",
}


KOZMONAVT_TARGET = (
    "9359e82369a256db92ca7d573644d16d4750dbd4107d3221362a9a457ab16d43",
    "347952fc2b165ed40718954c776a4c5fdfb158ff8d7180efba316a9c8351d8a3",
)
KOZMONAVT_ROLLBACK = (KOZMONAVT_TARGET[0], SINA_TARGET[1])
KOZMONAVT_ARTIFACT = "30237b7462081d7248f69aad4f56a9fc0b82920140c58e94e591c38f8a044e62"
KOZMONAVT_PINS = {
    KOZMONAVT_TARGET: "2e801d48ebf307d0326f4f2ffe448f831688532da776677ab2b3610c38a7daf4",
    KOZMONAVT_ROLLBACK: "c302773a1ecea75766feb5e945219330facce26a4aa322f5a1ea0e70248a8c58",
}


PHOTO_TARGET = (
    "93b7a41e24f83aafdabee08aa959cf0533c462eeddffb08dac294062a45a1436",
    "21cbed0c08e6944d8ea0b63f080112e47f55357e5259fa7b371dc0c4c545233a",
)
PHOTO_ROLLBACK = (PHOTO_TARGET[0], KOZMONAVT_TARGET[1])
PHOTO_ARTIFACT = "9f2960033eeb87a26a42091831b762c69bdbc4dc0b837b8faa2494385161529a"
PHOTO_PINS = {
    PHOTO_TARGET: "cfa52aef0847d8fe082ab8eb5f45b4715ac671a70ff322ea842034a40f54264d",
    PHOTO_ROLLBACK: "8271af668a96a17a5f93e0e0853f263dbefa9e1abb15bd894329fd85933b02c8",
}


PARSER_TARGET = ("e7801f06002f791f6992b617fd51761753277474ff1cbff3b82668120aa2b79b", PHOTO_TARGET[1])
PARSER_ARTIFACT = "98887c24d0383e3e2c592452efd4454dc6229dd3d8a218c988aabe049362f9e7"
PARSER_MANIFEST = "335975d4a0c185106eaf270099bbc6ce36c61bf88943aa7ac835c380bd4dd8df"
YACY_TARGET = (
    "ec99d34feb94875e6c40da1864ce662df1f9cdda072e6486f88743e6ac8dcd9e",
    "b70fa1fa70422a12e8631df3b8b0d9ccbac6b28da3c428e3f028db9d0d01f21c",
)
YACY_ROLLBACK = (YACY_TARGET[0], PARSER_TARGET[1])
YACY_ARTIFACT = "2449b4f3ff091ae416716ee97c6267cd1add2005cc0e783b9cad959b19ed98b2"
YACY_PINS = {
    YACY_TARGET: "00f70dfe297621356760c51dfc00ea6f689d0c34270f85c4449a7020ce7f12f8",
    YACY_ROLLBACK: "0869702041d35b7214a1d7702c608876e419a31430bf58134e0a3331807ffcd2",
}


SOGOU_TARGET = (
    "b488b89620293d993ec52cba288e845b074e2d8526629fa8ae7e39f191b10ce1",
    "2535a90e6be94a0a4f617731e6accba140c9d41cd74ef75583fcc5f4d9064095",
)
SOGOU_ROLLBACK = (SOGOU_TARGET[0], YACY_ROLLBACK[1])
SOGOU_ARTIFACT = "ed900ebcc1867d4d9949da4ede64d1817ecff0bd0d3ad0b95f48812d20371b57"
SOGOU_PINS = {
    SOGOU_TARGET: "b2c122625f8d495f68770ae27142c76a655c95ac99768726df394e1c15d8f3c6",
    SOGOU_ROLLBACK: "30fc0a0bf1c89cbc5431a0e5be84bf19d85eefa467d94c5e57bada1bdcbea293",
}


def manifest_filename(binding):
    key = (binding.get("registry_digest"), binding.get("config_digest"))
    if (key == SOGOU_ROLLBACK and binding.get("artifact_digest") == SOGOU_ARTIFACT
            and binding.get("manifest_sha256") == SOGOU_PINS[key]):
        return "prior-supply.json"
    if (key == YACY_ROLLBACK and binding.get("artifact_digest") == YACY_ARTIFACT
            and binding.get("manifest_sha256") == YACY_PINS[key]):
        return "prior-supply.json"
    if (key == PHOTO_ROLLBACK and binding.get("artifact_digest") == PHOTO_ARTIFACT
            and binding.get("manifest_sha256") == PHOTO_PINS[key]):
        return "prior-supply.json"
    if (key == KOZMONAVT_ROLLBACK and binding.get("artifact_digest") == KOZMONAVT_ARTIFACT
            and binding.get("manifest_sha256") == KOZMONAVT_PINS[key]):
        return "prior-supply.json"
    if (key == SINA_ROLLBACK and binding.get("artifact_digest") == SINA_ARTIFACT
            and binding.get("manifest_sha256") == SINA_PINS[key]):
        return "prior-supply.json"
    if (key == FYND_ROLLBACK and binding.get("artifact_digest") == FYND_ARTIFACT
            and binding.get("manifest_sha256") == FYND_PINS[key]):
        return "prior-supply.json"
    if (key == GENERAL_ROLLBACK and binding.get("artifact_digest") == GENERAL_ARTIFACT
            and binding.get("manifest_sha256") == GENERAL_PINS[key]):
        return "prior-supply.json"
    if (key == SO_ROLLBACK and binding.get("artifact_digest") == SO_ARTIFACT
            and binding.get("manifest_sha256") == SO_PINS[key]):
        return "prior-supply.json"
    if (key == WEB_ROLLBACK and binding.get("artifact_digest") == WEB_ARTIFACT
            and binding.get("manifest_sha256") == WEB_PINS[key]):
        return "prior-supply.json"
    pins = IMAGE_INSTALLATIONS.get(binding.get("artifact_digest"))
    if pins and key == IMAGE_ROLLBACK and binding.get("manifest_sha256") == pins[key]:
        return "text-only.json"
    return "review.json"


def reviewed_config_switch(previous, replacement):
    """Two pinned manifests share one installation and one immutable registry."""
    pair = tuple((item.get("registry_digest"), item.get("config_digest")) for item in (previous, replacement))
    if set(pair) == {SOGOU_TARGET, SOGOU_ROLLBACK}:
        if any(item.get("artifact_digest") != SOGOU_ARTIFACT or item.get("manifest_sha256") != SOGOU_PINS[key]
               for item, key in zip((previous, replacement), pair)):
            raise ReleaseError("unreviewed Sogou Images configuration switch")
        return True
    if set(pair) == {YACY_TARGET, YACY_ROLLBACK}:
        if any(item.get("artifact_digest") != YACY_ARTIFACT or item.get("manifest_sha256") != YACY_PINS[key]
               for item, key in zip((previous, replacement), pair)):
            raise ReleaseError("unreviewed yacy configuration switch")
        return True
    if set(pair) == {PHOTO_TARGET, PHOTO_ROLLBACK}:
        if any(item.get("artifact_digest") != PHOTO_ARTIFACT or item.get("manifest_sha256") != PHOTO_PINS[key]
               for item, key in zip((previous, replacement), pair)):
            raise ReleaseError("unreviewed 500px configuration switch")
        return True
    if set(pair) == {KOZMONAVT_TARGET, KOZMONAVT_ROLLBACK}:
        if any(item.get("artifact_digest") != KOZMONAVT_ARTIFACT or item.get("manifest_sha256") != KOZMONAVT_PINS[key]
               for item, key in zip((previous, replacement), pair)):
            raise ReleaseError("unreviewed Kozmonavt configuration switch")
        return True
    if set(pair) == {SINA_TARGET, SINA_ROLLBACK}:
        if any(item.get("artifact_digest") != SINA_ARTIFACT or item.get("manifest_sha256") != SINA_PINS[key]
               for item, key in zip((previous, replacement), pair)):
            raise ReleaseError("unreviewed Sina configuration switch")
        return True
    if set(pair) == {FYND_TARGET, FYND_ROLLBACK}:
        if any(item.get("artifact_digest") != FYND_ARTIFACT or item.get("manifest_sha256") != FYND_PINS[key]
               for item, key in zip((previous, replacement), pair)):
            raise ReleaseError("unreviewed Fynd configuration switch")
        return True
    if set(pair) == {GENERAL_TARGET, GENERAL_ROLLBACK}:
        if any(item.get("artifact_digest") != GENERAL_ARTIFACT or item.get("manifest_sha256") != GENERAL_PINS[key]
               for item, key in zip((previous, replacement), pair)):
            raise ReleaseError("unreviewed general search configuration switch")
        return True
    if set(pair) == {SO_TARGET, SO_ROLLBACK}:
        if any(item.get("artifact_digest") != SO_ARTIFACT or item.get("manifest_sha256") != SO_PINS[key]
               for item, key in zip((previous, replacement), pair)):
            raise ReleaseError("unreviewed 360 search configuration switch")
        return True
    if set(pair) == {WEB_TARGET, WEB_ROLLBACK}:
        if any(item.get("artifact_digest") != WEB_ARTIFACT or item.get("manifest_sha256") != WEB_PINS[key]
               for item, key in zip((previous, replacement), pair)):
            raise ReleaseError("unreviewed web configuration switch")
        return True
    if set(pair) != {IMAGE_TARGET, IMAGE_ROLLBACK}:
        return False
    pins = IMAGE_INSTALLATIONS.get(previous.get("artifact_digest"))
    if (not pins or previous["artifact_digest"] != replacement.get("artifact_digest")
            or any(item.get("manifest_sha256") != pins[key]
                   for item, key in zip((previous, replacement), pair))):
        raise ReleaseError("unreviewed image configuration switch")
    return True


def reviewed_additions(previous, replacement):
    pair = tuple((item.get("registry_digest"), item["config_digest"]) for item in (previous, replacement))
    if pair == (YACY_ROLLBACK, SOGOU_TARGET):
        if (previous.get("artifact_digest") != YACY_ARTIFACT
                or previous.get("manifest_sha256") != YACY_PINS[YACY_ROLLBACK]
                or replacement.get("artifact_digest") != SOGOU_ARTIFACT
                or replacement.get("manifest_sha256") != SOGOU_PINS[SOGOU_TARGET]):
            raise ReleaseError("unreviewed Sogou Images installation")
        return ("sogou images",)
    if pair == (PARSER_TARGET, YACY_TARGET):
        if (previous.get("artifact_digest") != PARSER_ARTIFACT or previous.get("manifest_sha256") != PARSER_MANIFEST
                or replacement.get("artifact_digest") != YACY_ARTIFACT
                or replacement.get("manifest_sha256") != YACY_PINS[YACY_TARGET]):
            raise ReleaseError("unreviewed yacy installation")
        return ("yacy",)
    if pair == (KOZMONAVT_TARGET, PHOTO_TARGET):
        if (previous.get("artifact_digest") != KOZMONAVT_ARTIFACT or previous.get("manifest_sha256") != KOZMONAVT_PINS[KOZMONAVT_TARGET]
                or replacement.get("artifact_digest") != PHOTO_ARTIFACT
                or replacement.get("manifest_sha256") != PHOTO_PINS[PHOTO_TARGET]):
            raise ReleaseError("unreviewed 500px installation")
        return ("500px",)
    if pair == (SINA_TARGET, KOZMONAVT_TARGET):
        if (previous.get("artifact_digest") != SINA_ARTIFACT or previous.get("manifest_sha256") != SINA_PINS[SINA_TARGET]
                or replacement.get("artifact_digest") != KOZMONAVT_ARTIFACT
                or replacement.get("manifest_sha256") != KOZMONAVT_PINS[KOZMONAVT_TARGET]):
            raise ReleaseError("unreviewed Kozmonavt installation")
        return ("kozmonavt",)
    if pair == (FYND_TARGET, SINA_TARGET):
        if (replacement.get("artifact_digest") != SINA_ARTIFACT
                or replacement.get("manifest_sha256") != SINA_PINS[SINA_TARGET]):
            raise ReleaseError("unreviewed Sina installation")
        return ("sina",)
    if pair == (FYND_BASE, FYND_TARGET):
        if (replacement.get("artifact_digest") != FYND_ARTIFACT
                or replacement.get("manifest_sha256") != FYND_PINS[FYND_TARGET]):
            raise ReleaseError("unreviewed Fynd installation")
        return FYND_ENGINES
    if pair == (SO_TARGET, GENERAL_TARGET):
        if (replacement.get("artifact_digest") != GENERAL_ARTIFACT
                or replacement.get("manifest_sha256") != GENERAL_PINS[GENERAL_TARGET]):
            raise ReleaseError("unreviewed general search installation")
        return GENERAL_ENGINES
    if pair == (WEB_TARGET, SO_TARGET):
        if (replacement.get("artifact_digest") != SO_ARTIFACT
                or replacement.get("manifest_sha256") != SO_PINS[SO_TARGET]):
            raise ReleaseError("unreviewed 360 search installation")
        return ("360search",)
    if pair == (IMAGE_TARGET, WEB_TARGET):
        if (replacement.get("artifact_digest") != WEB_ARTIFACT
                or replacement.get("manifest_sha256") != WEB_PINS[WEB_TARGET]):
            raise ReleaseError("unreviewed web installation")
        return tuple(sorted(WEB_CATEGORIES))
    return REVIEWED_IMAGE_ADDITIONS.get(pair, ())


def chinaso_route_transition(previous, replacement):
    if previous["config_digest"] == replacement["config_digest"]:
        return False
    pair = tuple((item.get("registry_digest"), item["config_digest"]) for item in (previous, replacement))
    if pair not in (CHINASO_ROUTE, CHINASO_ROUTE[::-1]):
        raise ReleaseError("artifact switch cannot change configuration")
    return True


def verify_artifact_registry_transition(previous, replacement, source):
    """Allow a registry change only when the replacement A artifact validates it."""
    if reviewed_config_switch(previous, replacement):
        return
    additions = reviewed_additions(previous, replacement)
    # The native receipt lists changed modules before newly added identities.
    # Only the new identity belongs in the settings overlay.
    expected_changes = (("chinaso news", "sina", "kozmonavt") if additions == ("kozmonavt",)
                        else additions)
    direct = not additions and chinaso_route_transition(previous, replacement)
    if previous["registry_digest"] == replacement["registry_digest"]:
        if additions:
            raise ReleaseError("image additions require a new registry")
        return
    manifest = load(Path(replacement["manifest"]))
    interpreter = manifest.get("python_executable")
    if not isinstance(interpreter, str) or not Path(interpreter).is_absolute():
        raise ReleaseError("source revision manifest has no approved interpreter")
    helper = Path(source) / "scripts/searxng-protection-state.py"
    output, _ = run([
        interpreter, "-I", "-S", "-B", helper, "check-source-revision",
        "--root", "/var/lib/wag-route-probe",
        "--manifest", replacement["manifest"],
        "--manifest-digest", replacement["manifest_sha256"],
        "--prior-manifest", previous["manifest"],
        "--prior-manifest-digest", previous["manifest_sha256"],
    ], "reviewed native source revision", timeout=30)
    try:
        receipt = recovery_json(output)
        engines = receipt.get("engines")
        if (receipt.get("verified") is not True
                or receipt.get("old_registry_digest") != previous["registry_digest"]
                or receipt.get("new_registry_digest") != replacement["registry_digest"]
                or not isinstance(engines, list) or not engines
                or any(type(engine) is not str for engine in engines)
                or len(set(engines)) != len(engines)
                or (expected_changes and tuple(engines) != expected_changes)
                or (direct and engines != ["chinaso news"])):
            raise ValueError("invalid native source revision receipt")
    except (ValueError, TypeError, KeyError):
        raise ReleaseError("native source revision validation is invalid") from None


def obsolete(root, entries):
    names = set()
    for prefix in MAPPING.values():
        folder = root / prefix
        if folder.is_symlink():
            raise ReleaseError("owned code directory is a symlink")
        if not folder.exists():
            continue
        for file in folder.rglob("*"):
            name = str(file.relative_to(root))
            if (any(part in PROTECTED for part in Path(name).parts)
                    or ".env" in file.name or file.name.startswith(".")):
                continue
            # Legacy executable code is owned. Unknown operator JSON/YAML/HTML
            # isn't: only a previous committed inventory authorizes its removal.
            owned = file.suffix in {".mjs", ".js", ".py", ".sh"}
            owned |= prefix == "systemd" and file.name.startswith("web-access-")
            if owned and name not in entries:
                names.add(name)
    previous = root / ".release-current"
    if previous.exists():
        old = load(Path(previous.read_text().strip()) / "provenance.json")["inventory"]
        names.update(name for name in old if name not in entries)
    return sorted(names)


DEPENDENCY_DIRS = ("runtime/gateway/node_modules", "runtime/crawl4ai-venv")


def snapshot_paths(state):
    root, unit_dir = Path(state["root"]), Path(state["unit_dir"])
    paths = [(root / name, "root") for name in sorted(set(state["inventory"]) | set(state["obsolete"]))]
    paths += [(root / name, "root") for name in (*DEPENDENCY_DIRS, ".release-current")]
    paths += [(unit_dir / name, "units") for name in UNITS]
    return paths


def snapshot(tx, state):
    root, unit_dir = Path(state["root"]), Path(state["unit_dir"])
    paths = snapshot_paths(state)
    entries, absent_parents = [], set()
    for index, (file, scope) in enumerate(paths):
        base = root if scope == "root" else unit_dir
        check_parents(file, base)
        backup = tx / "snapshot" / str(index)
        present = exists(file)
        if present:
            copy(file, backup)
        entries.append({"path": str(file.relative_to(base)), "scope": scope,
                        "present": present, "backup": str(index)})
        for parent in file.parents:
            if parent == base:
                break
            if not exists(parent):
                absent_parents.add((scope, str(parent.relative_to(base))))
    state["snapshot"] = entries
    state["absent_parents"] = sorted(absent_parents, key=lambda pair: len(Path(pair[1]).parts), reverse=True)
    services = {}
    for unit in RUNTIME + TIMERS:
        active, _ = run(["systemctl", "is-active", unit], "service snapshot", allowed=(0, 3, 4))
        enabled, _ = run(["systemctl", "is-enabled", unit], "unit snapshot", allowed=(0, 1, 4))
        if active not in {"active", "inactive", "failed", "unknown"} or enabled not in {
                "enabled", "disabled", "static", "not-found", "masked", "masked-runtime",
                "enabled-runtime"}:
            raise ReleaseError("unsupported prior service state")
        services[unit] = {"active": active == "active", "enabled": enabled}
    state["services"] = services


def prove_native(binding, command="prove-protection", tx=None, allow_operator_hold=False):
    helper = Path(__file__).with_name("searxng-overlay.py")
    positional = [tx / "searxng"] if tx is not None else []
    args = ["python3", helper, command, *positional, "--manifest", binding["manifest"],
            "--manifest-digest", binding["manifest_sha256"]]
    if allow_operator_hold:
        args.append("--allow-operator-hold")
    # A cold load validates every installed engine before /config can respond.
    run(args, "rollback protection proof", timeout=150 if command == "prove-protection" else 60)


def prior_protection(root, state):
    marker = root / ".release-current"
    if not marker.is_file():
        return
    previous, old, _, _ = transaction(marker.read_text().strip())
    binding = old.get("protection")
    if binding is None:
        return
    if not state.get("protection"):
        raise ReleaseError("the active protected release requires a protection manifest")
    if old.get("status") != "committed" or not set(ROLLBACK_CALLERS).issubset(old["inventory"]):
        return
    try:
        if retained_pin(previous, old["inventory"]) != binding:
            return
        verify(root, old["inventory"])
        prove_native(binding)
    except (ReleaseError, OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        return
    state["rollback_target"] = {"transaction": str(previous), "protection": binding}


@contextlib.contextmanager
def root_lock(root):
    import fcntl
    file = root / ".release-lock"
    if file.is_symlink():
        raise ReleaseError("unsafe release lock")
    with file.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ReleaseError("another release command is running") from None
        yield


def transaction(value):
    tx = safe_root(value)
    state = load(tx / "state.json")
    root, unit_dir = safe_root(state["root"]), safe_root(state["unit_dir"])
    if tx.parent != root / "releases" or state.get("schema") != 1:
        raise ReleaseError("invalid transaction directory")
    return tx, state, root, unit_dir


def write_state(tx, state, status):
    state["status"] = status
    save(tx / "state.json", state)


def pending(root, tx):
    file = root / ".release-pending"
    if not file.is_file() or file.read_text().strip() != str(tx):
        raise ReleaseError("transaction is not the pending release")


def reject_sender_holds(unit_dir):
    """A protected activation cannot apply settings while rollback holds remain."""
    for unit in PROTECTED_SENDERS:
        file = unit_dir / (unit + ".d") / "90-wag-protection-rollback.conf"
        if exists(file):
            raise ReleaseError("protected activation blocked by rollback hold")


def restore_runtime(tx, state, root, unit_dir, finalize=True, held_units=()):
    if state["status"] == "restored":
        file = root / ".release-pending"
        if finalize and file.exists() and file.read_text().strip() == str(tx):
            file.unlink()
        return
    if state["status"] == "prepared":
        pending(root, tx)
        if finalize:
            write_state(tx, state, "restored")
            (root / ".release-pending").unlink()
        return
    if state["status"] == "committed":
        file = root / ".release-pending"
        if ((file.exists() and file.read_text().strip() != str(tx))
                or (root / ".release-current").read_text().strip() != str(tx)):
            raise ReleaseError("cannot restore a superseded committed release")
        text(file, str(tx))
    else:
        pending(root, tx)
    # Persist before restoration: failed or interrupted restores are retryable.
    write_state(tx, state, "restoring")
    errors = []
    for unit in RUNTIME + TIMERS:
        try:
            # Exit 5 means the unit is not loaded; other failures still block restoration.
            run(["systemctl", "stop", unit], "rollback stop", allowed=(0, 5))
        except (ReleaseError, OSError):
            errors.append("service_stop")
    if errors:
        state["restore_errors"] = sorted(set(errors))
        write_state(tx, state, "restore_failed")
        raise ReleaseError("snapshot restoration failed: service_stop")
    for entry in state["snapshot"]:
        try:
            base = root if entry["scope"] == "root" else unit_dir
            file = base / entry["path"]
            check_parents(file, base)
            backup = tx / "snapshot" / entry["backup"]
            if entry["present"] and not exists(backup):
                raise ReleaseError("snapshot missing")
            remove(file)
            if entry["present"]:
                copy(backup, file)
        except (ReleaseError, OSError):
            errors.append("snapshot_copy")
    for scope, name in state["absent_parents"]:
        file = (root if scope == "root" else unit_dir) / name
        if file.is_dir():
            try:
                file.rmdir()
            except OSError:
                errors.append("absent_parent")
    if errors:
        state["restore_errors"] = sorted(set(errors))
        write_state(tx, state, "restore_failed")
        raise ReleaseError("snapshot restoration failed: " + ",".join(state["restore_errors"]))
    try:
        run(["systemctl", "daemon-reload"], "rollback reload")
        for unit, previous in state["services"].items():
            enabled = previous["enabled"]
            if enabled in {"enabled", "enabled-runtime"}:
                run(["systemctl", "enable", *(["--runtime"] if enabled == "enabled-runtime" else []), unit], "rollback enable")
            elif enabled in {"masked", "masked-runtime"}:
                mask_args = ["systemctl", "mask"]
                if enabled == "masked-runtime":
                    mask_args.append("--runtime")
                mask_args.append(unit)
                run(mask_args, "rollback mask")
            elif enabled == "disabled":
                run(["systemctl", "disable", unit], "rollback disable")
            # not-found needs no enablement command: snapshot copying already
            # restored the unit's absence. Missing-unit enable/disable exit 1
            # is indistinguishable from a genuine failure, so keep both strict.
        # enable/disable may rewrite the top-level unit link. Reapply the exact
        # entry snapshot afterwards, before reloading/starting the old runtime.
        for entry in state["snapshot"]:
            if entry["scope"] == "units":
                file = unit_dir / entry["path"]
                remove(file)
                if entry["present"]:
                    copy(tx / "snapshot" / entry["backup"], file)
        run(["systemctl", "daemon-reload"], "rollback unit reload")
        for unit, previous in state["services"].items():
            if previous["active"] and unit not in held_units:
                run(["systemctl", "start", unit], "rollback start")
    except (ReleaseError, OSError):
        errors.append("service_restore")
    if errors:
        state["restore_errors"] = sorted(set(errors))
        write_state(tx, state, "restore_failed")
        raise ReleaseError("snapshot restoration failed: " + ",".join(state["restore_errors"]))
    state.pop("restore_errors", None)
    if finalize:
        write_state(tx, state, "restored")
        file = root / ".release-pending"
        if file.exists() and file.read_text().strip() == str(tx):
            file.unlink()


def overlay_command(tx, command, *flags):
    helper = Path(__file__).with_name("searxng-overlay.py")
    backup = safe_root(str(tx / "searxng"))
    release_id = load(tx / "state.json").get("release_id")
    overlay_release_id = load(backup / "state.json").get("release_id")
    if ((release_id is not None or overlay_release_id is not None)
            and (not valid_release_id(release_id) or release_id != overlay_release_id)):
        raise ReleaseError("overlay release attempt does not match the transaction")
    env = None
    state = load(tx / "state.json")
    if state.get("switch_uwsgi"):
        env = dict(os.environ, WAG_UWSGI_CONFIG=state["switch_uwsgi"])
    output, _ = run(["python3", helper, command, backup, *flags], "overlay " + command,
                    env=env, timeout=480)
    return json.loads(output)


def hold_senders(unit_dir, units, enabled):
    first_error = None
    for unit in units:
        try:
            file = unit_dir / (unit + ".d") / "90-wag-protection-rollback.conf"
            check_parents(file, unit_dir)
            if exists(file):
                if (file.is_symlink() or not file.is_file()
                        or file.read_text(encoding="ascii", errors="replace") != ROLLBACK_HOLD + "\n"):
                    raise ReleaseError("unknown rollback hold file")
                if not enabled:
                    file.unlink()
            elif enabled:
                file.parent.mkdir(exist_ok=True)
                text(file, ROLLBACK_HOLD)
            if file.parent.exists():
                for directory in (file.parent, unit_dir):
                    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
        except (ReleaseError, OSError) as error:
            if not enabled:
                raise
            # A bad drop-in must not leave the other search senders unguarded.
            if first_error is None:
                first_error = error
    run(["systemctl", "daemon-reload"], "rollback hold reload")
    if first_error is not None:
        raise first_error


def stop_senders():
    failed = False
    for unit in PROTECTED_SENDERS:
        try:
            run(["systemctl", "stop", unit], "rollback search hold", allowed=(0, 5))
        except (ReleaseError, OSError, subprocess.TimeoutExpired):
            failed = True
    if failed:
        raise ReleaseError("rollback could not stop all search senders")


def establish_hold(unit_dir):
    try:
        hold_senders(unit_dir, PROTECTED_SENDERS, True)
    finally:
        stop_senders()


def rollback_target(state, root):
    target = state.get("rollback_target")
    if target is None:
        return None
    try:
        binding = target["protection"]
        previous, old, _, _ = transaction(target["transaction"])
        if (previous.parent != root / "releases" or old.get("status") != "committed"
                or retained_pin(previous, old["inventory"]) != binding
                or old.get("protection") != binding or not set(ROLLBACK_CALLERS).issubset(old["inventory"])
                or protection_binding(binding["manifest"], mode="production") != binding):
            return None
        return binding, old["inventory"]
    except (ReleaseError, OSError, ValueError, TypeError, KeyError):
        return None


def gateway_update(root, old, new, *, restore=False, apply=False):
    """Only change the two literal pins. Never stage gateway secrets in a release."""
    file = root / "secrets/gateway.env"
    if file.resolve() != file or not file.is_file() or file.stat().st_nlink != 1:
        raise ReleaseError("unsafe gateway configuration")
    raw = file.read_bytes()
    keys = {"WAG_PROTECTION_MANIFEST": "manifest", "WAG_PROTECTION_MANIFEST_SHA256": "manifest_sha256"}
    lines = raw.splitlines(keepends=True)
    seen = set()
    for index, line in enumerate(lines):
        stripped = line.strip()
        exported = stripped.startswith(b"export ")
        expression = stripped.removeprefix(b"export ")
        name = expression.partition(b"=")[0].strip().decode()
        if name == "ARTIFACT_MANIFEST_PATH" or line.rstrip().endswith(b"\\"):
            raise ReleaseError("ambiguous gateway configuration")
        if name not in keys:
            continue
        if name in seen:
            raise ReleaseError("duplicate gateway pin")
        seen.add(name)
        value = line.rstrip(b"\r\n")
        prefix = b"export " if exported else b""
        before = prefix + (name + "=" + old[keys[name]]).encode()
        after = prefix + (name + "=" + new[keys[name]]).encode()
        if value != before and not (restore and value == after):
            raise ReleaseError("unexpected gateway pin")
        lines[index] = after + line[len(value):]
    if seen != keys.keys():
        raise ReleaseError("missing gateway pin")
    if apply and raw != b"".join(lines):
        info = file.stat()
        fd, name = tempfile.mkstemp(dir=file.parent)
        tmp = Path(name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.writelines(lines)
                stream.flush()
                os.fchown(fd, info.st_uid, info.st_gid)
                os.fchmod(fd, info.st_mode & 0o777)
                os.fsync(fd)
            if file.read_bytes() != raw:
                raise ReleaseError("gateway configuration changed during switch")
            tmp.replace(file)
            directory = os.open(file.parent, os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            tmp.unlink(missing_ok=True)


def verify_gateway_binding(root, binding):
    values = {}
    keys = ("WAG_PROTECTION_MANIFEST", "ARTIFACT_MANIFEST_PATH", "WAG_PROTECTION_MANIFEST_SHA256",
            "SEARXNG_PROTECTION_STORE")
    for line in (root / "secrets/gateway.env").read_text().splitlines():
        key, separator, raw = line.strip().removeprefix("export ").partition("=")
        if separator and key.strip() in keys:
            parts = shlex.split(raw, comments=True)
            if len(parts) != 1:
                raise ReleaseError("invalid gateway protection configuration")
            values[key.strip()] = parts[0]
    if values.get("SEARXNG_PROTECTION_STORE", "/var/lib/wag-route-probe") != "/var/lib/wag-route-probe":
        raise ReleaseError("gateway store is not canonical")
    path = values.get("WAG_PROTECTION_MANIFEST", values.get("ARTIFACT_MANIFEST_PATH"))
    if path != binding["manifest"] or values.get("WAG_PROTECTION_MANIFEST_SHA256") != binding["manifest_sha256"]:
        raise ReleaseError("gateway manifest does not match the release")


def verify_transaction_binding(tx, state, root):
    binding = state.get("protection")
    if binding != retained_pin(tx, state["inventory"]):
        raise ReleaseError("transaction protection differs from provenance")
    if binding is not None:
        if protection_binding(binding["manifest"], mode="production") != binding:
            raise ReleaseError("protection manifest changed after prepare")
        previous = state.get("switch_from")
        proof = load(tx / "provenance.json")
        if previous != proof.get("switch_from"):
            raise ReleaseError("artifact switch provenance changed")
        if previous:
            overlay = load(tx / "searxng/state.json")
            if (not state.get("searxng") or state["searxng"] != proof.get("searxng")
                    or state["searxng"].get("effective_digest") != binding["config_digest"]
                    or overlay.get("artifact_switch") is not True
                    or state.get("switch_settings") != proof.get("switch_settings")
                    or state.get("switch_uwsgi") != proof.get("switch_uwsgi")
                    or overlay.get("uwsgi") != state["switch_uwsgi"]):
                raise ReleaseError("artifact switch overlay mismatch")
        if previous and state["status"] == "prepared":
            if (not rollback_target(state, root) or state["rollback_target"]["protection"] != previous
                    or (root / ".release-current").read_text().strip() != state["rollback_target"]["transaction"]):
                raise ReleaseError("unavailable prior artifact")
            verify_gateway_binding(root, previous)
        else:
            verify_gateway_binding(root, binding)


def resume_compatible(tx, state, root, unit_dir, binding, inventory):
    verify(root, inventory)
    verify_gateway_binding(root, binding)
    if state.get("searxng"):
        prove_native(binding, "prove-rollback-settings", tx)
    native = "searxng.service"
    if state["rollback_native_active"]:
        hold_senders(unit_dir, (native,), False)
        run(["systemctl", "start", native], "rollback protected native start")
        prove_native(binding, allow_operator_hold=True)
    else:
        raise ReleaseError("prior native service was inactive")
    gateway = "web-access-gateway.service"
    hold_senders(unit_dir, (gateway,), False)
    if state["services"][gateway]["active"]:
        run(["systemctl", "start", gateway], "rollback protected gateway start")
        env = dict(os.environ, WAG_ROOT=str(root), WAG_SYSTEMD_DIR=str(unit_dir))
        run(["bash", root / "scripts/healthcheck.sh", "--core-only"], "rollback core readiness", env=env, timeout=47)
    timers = ("web-access-healthcheck.timer", "web-access-healthcheck.service")
    hold_senders(unit_dir, timers, False)
    if state["services"][timers[0]]["active"]:
        run(["systemctl", "start", timers[0]], "rollback health timer start")


def restore_protected(tx, state, root, unit_dir):
    target = rollback_target(state, root)
    if "rollback_native_active" not in state:
        state["rollback_native_active"] = bool(load(tx / "searxng/state.json")["active"]) if state.get("searxng") else True
    if state.get("switch_from"):
        # A stale descriptor cannot clear a failed admission or prove that the
        # previous binary can safely resume after a cross-artifact restore.
        state["rollback_native_verified"] = False
    if target and "rollback_native_verified" not in state:
        prior, _ = target
        current = state["protection"]
        state["rollback_native_verified"] = False
        bindings = [prior]
        if state.get("searxng") and all(prior[key] == current[key] for key in ("artifact_digest", "registry_digest")):
            bindings.append(current)
        for binding in bindings:
            try:
                prove_native(binding)
                state["rollback_native_verified"] = True
                break
            except (ReleaseError, OSError, ValueError, subprocess.TimeoutExpired):
                continue
    state["public_readiness"] = "degraded"
    state["rollback_readiness"] = "held"
    if state["status"] == "committed":
        text(root / ".release-pending", str(tx))
    write_state(tx, state, "restoring")
    try:
        establish_hold(unit_dir)
        previous = state.get("switch_from")
        if previous:
            if load(tx / "provenance.json").get("switch_from") != previous:
                raise ReleaseError("artifact rollback provenance mismatch")
            if load(tx / "searxng/state.json").get("artifact_switch") is not True:
                raise ReleaseError("missing artifact rollback snapshot")
            gateway_update(root, state["protection"], state["switch_from"], restore=True, apply=True)
        if state.get("searxng"):
            overlay_command(tx, "restore", "--hold-native")
        restore_runtime(tx, state, root, unit_dir, finalize=False, held_units=PROTECTED_SENDERS)
    except (ReleaseError, OSError, ValueError, Interrupted, subprocess.TimeoutExpired):
        state["restore_errors"] = sorted(set(state.get("restore_errors", []) + ["protected_restore"]))
        write_state(tx, state, "restore_failed")
        raise
    if (target and state.get("rollback_native_verified") and not state.get("recovery_verified")
            and "sender_recovery" not in state):
        try:
            resume_compatible(tx, state, root, unit_dir, *target)
            state["rollback_readiness"] = "compatible"
        except (ReleaseError, OSError, ValueError, Interrupted, subprocess.TimeoutExpired):
            try:
                establish_hold(unit_dir)
            except (ReleaseError, OSError, Interrupted, subprocess.TimeoutExpired):
                state["restore_errors"] = ["compatibility_hold"]
                write_state(tx, state, "restore_failed")
                raise
    state.pop("restore_errors", None)
    write_state(tx, state, "restored")
    (root / ".release-pending").unlink()


def restore(tx, state, root, unit_dir):
    # Runtime's automatic restoration alone cannot undo an external overlay.
    # Attempt both sides even if one fails; preserve a pending retryable journal.
    # Refuse stale/superseded transactions before touching either side.
    if state["status"] == "committed":
        file = root / ".release-pending"
        current = root / ".release-current"
        if ((file.exists() and file.read_text().strip() != str(tx)) or not current.is_file()
                or current.read_text().strip() != str(tx)):
            raise ReleaseError("cannot restore a superseded committed release")
    elif state["status"] != "restored":
        pending(root, tx)
    if state.get("protection") and state["status"] not in ("prepared", "restored"):
        restore_protected(tx, state, root, unit_dir)
        return
    if state.get("protection") and state["status"] == "restored":
        restore_runtime(tx, state, root, unit_dir)
        return
    overlay_errors = []
    if state.get("searxng"):
        try:
            # Cancelling a prepared rotation only retires the overlay journal.
            # Its CLI still requires the held mode to forbid service restarts.
            flags = ("--hold-native",) if state.get("switch_from") else ()
            overlay_command(tx, "restore", *flags)
            state.pop("overlay_restore_errors", None)
        except (ReleaseError, OSError, ValueError, subprocess.TimeoutExpired, Interrupted):
            overlay_errors.append("overlay_restore")
            try:
                errors = load(tx / "searxng/state.json").get("restore_errors", [])
                state["overlay_restore_errors"] = [e for e in errors if e in {
                    "snapshot_copy", "service_restore", "readiness_restore"}]
            except (OSError, ValueError):
                state["overlay_restore_errors"] = ["journal_unavailable"]
    runtime_error = None
    try:
        # Keep the pending marker until BOTH sides have restored. An overlay
        # failure must never briefly publish runtime's standalone success state,
        # even if the coordinator is interrupted before recording the failure.
        restore_runtime(tx, state, root, unit_dir, finalize=not state.get("searxng"))
    except (ReleaseError, OSError, Interrupted) as error:
        runtime_error = error
    if overlay_errors:
        state["restore_errors"] = sorted(set(state.get("restore_errors", []) + overlay_errors))
        text(root / ".release-pending", str(tx))
        write_state(tx, state, "restore_failed")
        raise ReleaseError("coordinated restoration failed: " + ",".join(state["restore_errors"]))
    if runtime_error:
        raise runtime_error
    if state.get("searxng"):
        write_state(tx, state, "restored")
        file = root / ".release-pending"
        if file.exists() and file.read_text().strip() == str(tx):
            file.unlink()


def validate_candidate(tx, state, root):
    verify_transaction_binding(tx, state, root)
    candidate = tx / "candidate"
    verify(candidate, state["inventory"])
    provenance = load(tx / "provenance.json")
    if state["inventory"] != provenance["inventory"]:
        raise ReleaseError("transaction inventory differs from provenance")
    for name in ("runtime/gateway",):
        if node_packages(candidate / name) != provenance["versions"]["node_packages"][name]:
            raise ReleaseError("staged Node dependency drift")
    env = dict(os.environ, PLAYWRIGHT_BROWSERS_PATH=str(root / "runtime/crawl4ai-browsers"),
               PLAYWRIGHT_SKIP_BROWSER_GC="1", PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD="1")
    if python_packages(candidate, env) != provenance["versions"]["python_packages"]:
        raise ReleaseError("staged Python dependency drift")
    if digest(canonical(safe_configuration(root, candidate, env))) != provenance["safe_configuration_digest"]:
        raise ReleaseError("safe configuration changed after prepare")
    node_version, _ = run([root / "runtime/node/bin/node", "--version"], "Node prerequisite")
    if node_version != provenance["versions"]["node"]:
        raise ReleaseError("Node runtime changed after prepare")
    if canonical(provider_gate(root / "runtime/node/bin/node", candidate)) != canonical(provenance["versions"].get("provider_gate")):
        raise ReleaseError("provider contract gate changed after prepare")
    for path, version in provenance["versions"]["browsers"].items():
        observed, _ = run([root / path, "--version"], "browser prerequisite", env=env, timeout=15)
        if observed != version:
            raise ReleaseError("browser changed after prepare")


def activation(tx, state, root, unit_dir, bootstrap=False):
    pending(root, tx)
    if state["status"] != "prepared":
        raise ReleaseError("only a prepared transaction can activate")
    if state.get("switch_from"):
        if bootstrap:
            raise ReleaseError("artifact switch cannot bootstrap")
        reject_sender_holds(unit_dir)
        held_activation(tx, state, root, unit_dir, rotating=True)
        try:
            start_held(tx, state, root, unit_dir, None)
        except BaseException:
            if state["status"] == "activated_held":
                restore(tx, state, root, unit_dir)
            raise
        return
    # A protected release must carry the coordinated native settings snapshot.
    # Starting only the gateway while native is held creates a guaranteed core
    # readiness failure and can obscure the actual migration prerequisite.
    if state.get("protection") and not state.get("searxng"):
        raise ReleaseError("protected activation requires coordinated native settings")
    if state.get("protection"):
        if bootstrap:
            current = root / ".release-current"
            if not current.is_file():
                raise ReleaseError("protected bootstrap requires a committed legacy release")
            previous, old, _, _ = transaction(current.read_text().strip())
            if previous.parent != root / "releases" or old.get("status") != "committed" or old.get("protection") is not None:
                raise ReleaseError("protected bootstrap requires an unprotected committed release")
            for unit in PROTECTED_SENDERS:
                file = unit_dir / (unit + ".d") / "90-wag-protection-rollback.conf"
                if not exists(file) or file.is_symlink() or not file.is_file() or file.read_text(encoding="ascii") != ROLLBACK_HOLD + "\n":
                    raise ReleaseError("protected bootstrap requires the standard rollback holds")
        else:
            reject_sender_holds(unit_dir)
    candidate = tx / "candidate"
    stage = "validate_candidate"
    try:
        if bootstrap:
            # This is the only first-install path that may remove the holds.
            # Any failure below enters restore(), which reinstalls them first.
            write_state(tx, state, "activating")
            hold_senders(unit_dir, PROTECTED_SENDERS, False)
        validate_candidate(tx, state, root)
        write_state(tx, state, "activating")
        if state.get("searxng"):
            stage = "overlay_apply"
            overlay_command(tx, "apply")
        stage = "service_stop"
        for unit in RUNTIME + TIMERS:
            # First deployments may not have every unit installed yet (exit 5).
            run(["systemctl", "stop", unit], "activation stop", allowed=(0, 5))
        for name in state["obsolete"]:
            stage = "obsolete_remove"
            remove(root / name)
        for name, item in state["inventory"].items():
            stage = "inventory_copy"
            file = root / name
            check_parents(file, root)
            remove(file)
            copy(candidate / name, file)
        for name in ("runtime/gateway/node_modules", "runtime/crawl4ai-venv"):
            stage = "dependency_link"
            file = root / name
            check_parents(file, root)
            remove(file)
            file.parent.mkdir(parents=True, exist_ok=True)
            file.symlink_to(candidate / name, target_is_directory=True)
        for unit in UNITS:
            stage = "unit_link"
            if unit.startswith("web-access-artifact-cleanup."):
                continue  # Reuse the cleanup installer's authoritative contract.
            file = unit_dir / unit
            remove(file)
            file.symlink_to(root / "systemd" / unit)
        env = dict(os.environ, WAG_ROOT=str(root), WAG_SYSTEMD_DIR=str(unit_dir))
        stage = "daemon_reload"
        run(["systemctl", "daemon-reload"], "activation reload")
        stage = "service_enable"
        run(["systemctl", "enable", *RUNTIME, TIMERS[0]], "activation enable")
        stage = "service_restart"
        run(["systemctl", "restart", *RUNTIME], "activation restart")
        stage = "timer_start"
        run(["systemctl", "start", TIMERS[0]], "activation timers")
        stage = "cleanup_install"
        run(["bash", root / "scripts/install-artifact-cleanup.sh"], "artifact cleanup installation", env=env)
        attempts = int(os.environ.get("WAG_RELEASE_ATTEMPTS", "12"))
        delay = float(os.environ.get("WAG_RELEASE_DELAY", "5"))
        seconds = int(os.environ.get("WAG_RELEASE_READY_SECONDS", "60"))
        if not (1 <= attempts <= 12 and 0 <= delay <= 5 and 1 <= seconds <= 600):
            raise ReleaseError("invalid readiness bounds")
        health = os.environ.get("WAG_RELEASE_HEALTHCHECK", str(root / "scripts/healthcheck.sh"))
        env = dict(os.environ, WAG_ROOT=str(root), WAG_SYSTEMD_DIR=str(unit_dir))
        deadline = time.monotonic() + seconds
        ready = False
        stage = "core_readiness"
        for _ in range(attempts):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            diagnostics = state.setdefault("readiness_diagnostics", [])
            try:
                before = len(diagnostics)
                check_activation_core(health, env, min(47, remaining), state)
                ready = True
                break
            except (ReleaseError, subprocess.TimeoutExpired) as error:
                if len(diagnostics) == before:
                    record_readiness_failure(diagnostics, error)
                # Persist the last sanitized observation before another retry or rollback.
                write_state(tx, state, "activating")
                pass
            time.sleep(min(delay, max(0, deadline - time.monotonic())))
        if not ready:
            raise ReleaseError("core readiness exhausted")
        state["public_readiness"] = "degraded"
        # A protected transaction's release check is eligible only after activation.
        if not state.get("protection"):
            stage = "public_readiness"
            try:
                run(["bash", health], "public readiness", env=env, timeout=47,
                    diagnostics=state.setdefault("readiness_diagnostics", []))
                state["public_readiness"] = "passed"
            except (ReleaseError, subprocess.TimeoutExpired):
                pass
        stage = "runtime_verify"
        verify(root, state["inventory"])
        write_state(tx, state, "activated")
    except BaseException:
        state["failure_stage"] = stage
        # Preserve a prepared state when validation failed before any mutation.
        # Changing it to activating would make restore stop services that were
        # never touched.
        write_state(tx, state, state.get("status", "activating"))
        restore(tx, state, root, unit_dir)
        raise


def held_activation(tx, state, root, unit_dir, *, rotating=False):
    pending(root, tx)
    if state["status"] != "prepared":
        raise ReleaseError("only a prepared transaction can activate held")
    if not state.get("protection") or not state.get("searxng"):
        raise ReleaseError("held activation requires coordinated protection")
    if bool(state.get("switch_from")) != rotating:
        raise ReleaseError("artifact switches require ordinary coordinated activation")
    candidate = tx / "candidate"
    stage = "validate_candidate"
    try:
        validate_candidate(tx, state, root)
        write_state(tx, state, "activating_held")
        stage = "sender_hold"
        establish_hold(unit_dir)
        if state.get("switch_from"):
            stage = "artifact_switch"
            for unit in PROTECTED_SENDERS:
                status, _ = run(["systemctl", "is-active", unit], "artifact switch stop proof", allowed=(3,))
                if status not in ("inactive", "failed"):
                    raise ReleaseError("artifact switch requires stopped senders")
            verify_recovery_ready(state["protection"], installed_cli=candidate / "scripts/searxng-protection-state.py")
            gateway_update(root, state["switch_from"], state["protection"], apply=True)
            verify_gateway_binding(root, state["protection"])
        stage = "overlay_apply"
        overlay_command(tx, "apply", "--hold-native")
        stage = "service_stop"
        for unit in RUNTIME + TIMERS:
            run(["systemctl", "stop", unit], "held activation stop", allowed=(0, 5))
        for name in state["obsolete"]:
            stage = "obsolete_remove"
            remove(root / name)
        for name, item in state["inventory"].items():
            stage = "inventory_copy"
            file = root / name
            check_parents(file, root)
            remove(file)
            copy(candidate / name, file)
        for name in ("runtime/gateway/node_modules", "runtime/crawl4ai-venv"):
            stage = "dependency_link"
            file = root / name
            check_parents(file, root)
            remove(file)
            file.parent.mkdir(parents=True, exist_ok=True)
            file.symlink_to(candidate / name, target_is_directory=True)
        for unit in UNITS:
            stage = "unit_link"
            if unit.startswith("web-access-artifact-cleanup."):
                continue
            file = unit_dir / unit
            remove(file)
            file.symlink_to(root / "systemd" / unit)
        stage = "daemon_reload"
        run(["systemctl", "daemon-reload"], "held activation reload")
        verify(root, state["inventory"])
        state["public_readiness"] = "degraded"
        write_state(tx, state, "activated_held")
    except BaseException:
        state["failure_stage"] = stage
        write_state(tx, state, state.get("status", "activating_held"))
        restore(tx, state, root, unit_dir)
        raise


def verified_current_helper(tx, state, root, unit_dir):
    """Under the coordinator lock, use only the committed release's verified pin."""
    marker = root / ".release-current"
    if (state.get("status") != "committed" or exists(root / ".release-pending")
            or marker.is_symlink() or not marker.is_file() or marker.read_text().strip() != str(tx)):
        raise ReleaseError("requires the current committed release with no pending transaction")
    if not state.get("protection") or not state.get("searxng"):
        raise ReleaseError("requires a coordinated protected release")
    reject_sender_holds(unit_dir)
    verify_transaction_binding(tx, state, root)
    helper = "scripts/searxng-protection-state.py"
    if helper not in state["inventory"]:
        raise ReleaseError("missing installed protection helper")
    verify(root, state["inventory"])
    return root / helper


def inspect_rollback(tx, state, root, unit_dir):
    """Check the retained runtime files without stopping or restoring services."""
    verified_current_helper(tx, state, root, unit_dir)
    target = rollback_target(state, root)
    if target is None:
        raise ReleaseError("missing compatible rollback target")
    previous = state["rollback_target"]["transaction"]
    if Path(previous) == tx:
        raise ReleaseError("rollback target is the current transaction")
    _, inventory = target
    folder = safe_root(tx / "snapshot")
    entries = state.get("snapshot")
    paths = snapshot_paths(state)
    if not isinstance(entries, list):
        raise ReleaseError("missing rollback snapshot")
    if len(entries) != len(paths) or len(set(paths)) != len(paths):
        raise ReleaseError("invalid rollback snapshot size")
    verified = 0
    for index, ((file, scope), entry) in enumerate(zip(paths, entries)):
        base = root if scope == "root" else unit_dir
        check_parents(file, base)
        name = str(file.relative_to(base))
        if (not isinstance(entry, dict) or entry.get("scope") != scope
                or entry.get("path") != name or entry.get("backup") != str(index)
                or type(entry.get("present")) is not bool):
            raise ReleaseError("invalid rollback snapshot entry")
        backup = folder / str(index)
        if exists(backup) != entry["present"]:
            raise ReleaseError("invalid rollback backup")
        if scope == "units" or name in DEPENDENCY_DIRS:
            expected = root / "systemd" / name if scope == "units" else Path(previous) / "candidate" / name
            if not backup.is_symlink() or os.readlink(backup) != str(expected):
                raise ReleaseError("unexpected rollback link")
            if scope == "units":
                if str(expected.relative_to(root)) not in inventory:
                    raise ReleaseError("missing rollback unit")
            else:
                safe_root(expected)
            continue
        if backup.is_symlink():
            raise ReleaseError("invalid rollback backup")
        if scope == "root" and name == ".release-current":
            if not backup.is_file() or backup.read_text().strip() != previous:
                raise ReleaseError("rollback marker mismatch")
        elif scope == "root" and name in inventory:
            if not backup.is_file() or digest(backup.read_bytes()) != inventory[name]["sha256"]:
                raise ReleaseError("rollback inventory mismatch")
            verified += 1
    if verified != len(inventory):
        raise ReleaseError("incomplete rollback inventory")
    return {"rollback_performed": False, "snapshot_entries": len(entries),
            "verified_inventory_files": verified,
            "target_provenance_sha256": digest((Path(previous) / "provenance.json").read_bytes())}


def check_current_admission(tx, state, root, unit_dir):
    helper = verified_current_helper(tx, state, root, unit_dir)
    verify_recovery_ready(state["protection"], installed_cli=helper)


def inspect_current_claim(tx, state, root, unit_dir):
    helper = verified_current_helper(tx, state, root, unit_dir)
    attempt = state.get("release_id")
    if not valid_release_id(attempt):
        raise ReleaseError("missing committed release ID")
    binding = state["protection"]
    manifest = Path(binding["manifest"])
    interpreter = load(manifest).get("python_executable")
    if not isinstance(interpreter, str) or not Path(interpreter).is_absolute():
        raise ReleaseError("missing approved interpreter")
    command = [interpreter, "-I", "-S", "-B", helper, "reconcile-release-claim",
               "--root", "/var/lib/wag-route-probe", "--manifest", manifest,
               "--manifest-digest", binding["manifest_sha256"], "--release-id", attempt]
    output, status = run(command, "committed claim audit", timeout=30, allowed=(0, 1))
    try:
        receipt = recovery_json(output)
    except (ValueError, RecursionError):
        raise ReleaseError("committed claim audit failed") from None
    if status:
        if (status == 1 and isinstance(receipt, dict) and set(receipt) == {"error", "reason"}
                and receipt["error"] is True and receipt["reason"] == "release_consumed"):
            raise ReleaseError("committed claim audit refused (release_consumed)")
        raise ReleaseError("committed claim audit failed")
    descriptor = dict(version=2, contract="wag.outbound.v2",
                      **{k: binding[k] for k in ("artifact_digest", "registry_digest", "config_digest")})
    claim = receipt.get("release_claim") if isinstance(receipt, dict) else None
    # The installed adapter validates age and state transitions. Return only bounded audit fields.
    if (not isinstance(claim, dict) or claim.get("release_id") != attempt
            or receipt.get("enabled") is not True or canonical(receipt.get("descriptor")) != canonical(descriptor)
            or claim.get("state") not in ("claimed", "complete", "unknown")
            or claim.get("evidence_state") not in ("absent", "invalid", "stale", "valid")
            or any(type(claim.get(k)) is not bool for k in ("ingress_used", "boot_matches"))):
        raise ReleaseError("committed claim mismatch")
    return {k: claim[k] for k in ("release_id", "state", "ingress_used", "evidence_state", "boot_matches")}


def recovery_json(output):
    def unique(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError("duplicate recovery field")
        return fields

    return json.loads(output, object_pairs_hook=unique)


def verify_recovery_ready(binding, *, installed_cli=None):
    manifest_path = Path(binding["manifest"])
    manifest = load(manifest_path)
    interpreter = manifest.get("python_executable")
    if not isinstance(interpreter, str) or not Path(interpreter).is_absolute():
        raise ReleaseError("recovery manifest has no approved interpreter")
    cli = installed_cli or Path(__file__).with_name("searxng-protection-state.py")
    output, _ = run([interpreter, "-I", "-S", "-B", cli, "check-admission", "--root",
                     "/var/lib/wag-route-probe", "--manifest", manifest_path,
                     "--manifest-digest", binding["manifest_sha256"]],
                    "native recovery snapshot", timeout=30)
    try:
        result = recovery_json(output)
        expected = {"version": 2, "contract": "wag.outbound.v2",
                    "artifact_digest": binding["artifact_digest"],
                    "config_digest": binding["config_digest"],
                    "registry_digest": binding["registry_digest"]}
        if canonical(result) != canonical({"enabled": True, "descriptor": expected, "admission": "available"}):
            raise ValueError("descriptor mismatch")
    except (ValueError, TypeError, KeyError):
        raise ReleaseError("native recovery snapshot is invalid") from None


def recovery_context(state):
    return {"release_id": state["release_id"], "manifest_sha256": state["protection"]["manifest_sha256"]}


def require_sender_holds(unit_dir):
    for unit in PROTECTED_SENDERS:
        file = unit_dir / (unit + ".d") / "90-wag-protection-rollback.conf"
        check_parents(file, unit_dir)
        if file.is_symlink() or not file.is_file() or file.read_bytes() != (ROLLBACK_HOLD + "\n").encode():
            raise ReleaseError("sender recovery requires intact rollback holds")


def recover_held(tx, state, root, unit_dir, authorization):
    pending(root, tx)
    if (state["status"] != "activated_held" or state.get("switch_from") or not state.get("searxng")
            or not state.get("protection") or not valid_release_id(state.get("release_id"))
            or "sender_recovery" in state or "recovery_id" in state):
        raise ReleaseError("recovery requires an unused coordinated hold")
    if not authorization.strip() or not authorization.isprintable() or len(authorization.encode()) > 256:
        raise ReleaseError("invalid maintenance reference")
    require_sender_holds(unit_dir)
    validate_candidate(tx, state, root)
    verify(root, state["inventory"])
    if overlay_command(tx, "verify", "--hold-native") != state["searxng"]:
        raise ReleaseError("held native overlay changed")
    binding = state["protection"]
    helper = "scripts/searxng-ledger-maintenance.py"
    interpreter = load(Path(binding["manifest"])).get("python_executable")
    if (not isinstance(interpreter, str) or not Path(interpreter).is_absolute()
            or helper not in state["inventory"] or "scripts/searxng-protection-state.py" not in state["inventory"]):
        raise ReleaseError("missing installed recovery binding")
    # Save the intent before invoking A. Even an interrupted or malformed reply
    # may follow a committed ledger update. Never repeat it or restart on abort.
    record = dict(recovery_context(state), outcome="unconfirmed", authorization_sha256=digest(authorization.encode()))
    state["sender_recovery"] = record
    write_state(tx, state, "activated_held")
    output, code = run([interpreter, "-I", "-S", "-B", root / helper, "--action", "terminated-sender",
                        "--manifest", binding["manifest"], "--manifest-digest", binding["manifest_sha256"],
                        "--authorization", authorization, "--senders-stopped"],
                       "terminated sender recovery", allowed=(0, 2))
    try:
        receipt = recovery_json(output)
        if not isinstance(receipt, dict):
            raise ValueError()
        if code:
            reference = receipt.get("recovery_reference")
            if type(reference) is int and 0 < reference < 10**18:
                record["reconciliation_reference"] = reference
            reason = receipt.get("status")
            if reason in ("no_unfinished_attempt", "lock_busy", "senders_not_stopped", "maintenance_refused"):
                record["reason"] = reason
            if reason in ("no_unfinished_attempt", "lock_busy") and "reconciliation_reference" not in record:
                record["outcome"] = "refused"
            write_state(tx, state, "activated_held")
            if record["outcome"] == "refused":
                raise ReleaseError(reason + "; sender holds retained")
            raise ReleaseError("maintenance failed; reconcile before proceeding")
        identifier, count, decision = (receipt["recovery_id"], receipt["terminated_count"],
                                       receipt["status"])
        valid_count = ((decision == "terminated_sender" and 0 < count < 2**63)
                       or (decision == "stale_poison" and count == 0))
        if (type(identifier) is not int or not 0 < identifier < 10**18 or type(count) is not int
                or not valid_count or decision not in {"terminated_sender", "stale_poison"}
                or receipt != {"status": decision, "recovery_id": identifier,
                               "terminated_count": count, "senders": "hold"}):
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        raise ReleaseError("invalid terminated sender receipt; sender holds retained") from None
    require_sender_holds(unit_dir)
    record.update(outcome="confirmed", recovery_id=identifier, terminated_count=count,
                  decision=decision)
    write_state(tx, state, "activated_held")


def resume_held(tx, state, root, unit_dir, recovery_id):
    if state.get("switch_from") or not isinstance(recovery_id, str) or not re.fullmatch(r"[1-9][0-9]{0,17}", recovery_id):
        raise ReleaseError("a native recovery receipt is required")
    record = state.get("sender_recovery")
    if (not isinstance(record, dict) or record.get("outcome") != "confirmed"
            or type(record.get("recovery_id")) is not int or record["recovery_id"] != int(recovery_id)
            or type(record.get("terminated_count")) is not int
            or not ((record.get("decision") == "stale_poison" and record["terminated_count"] == 0)
                    or (record.get("decision", "terminated_sender") == "terminated_sender"
                        and 0 < record["terminated_count"] < 2**63))
            or not isinstance(record.get("authorization_sha256"), str)
            or not re.fullmatch(r"[a-f0-9]{64}", record["authorization_sha256"])
            or "reconciliation_reference" in record or "reason" in record
            or not state.get("protection") or not valid_release_id(state.get("release_id"))
            or any(record.get(k) != v for k, v in recovery_context(state).items())):
        raise ReleaseError("no matching confirmed recovery for this release")
    require_sender_holds(unit_dir)
    start_held(tx, state, root, unit_dir, recovery_id)


def adopt_recovery(tx, state, root, unit_dir, receipt_path, authorization):
    """Bind an already-issued native recovery receipt to a held transaction.

    This is the recovery path for an operator who completed the native
    maintenance action before the release wrapper could persist its intent.
    The receipt is treated as an immutable native response.  Adoption only
    records the receipt in the transaction journal and never calls SQLite or
    the maintenance API again.
    """
    pending(root, tx)
    if (state["status"] != "activated_held" or state.get("switch_from")
            or not state.get("searxng") or not state.get("protection")
            or not valid_release_id(state.get("release_id"))
            or "sender_recovery" in state or "recovery_id" in state):
        raise ReleaseError("recovery adoption requires an unused coordinated hold")
    if not isinstance(receipt_path, str) or not receipt_path:
        raise ReleaseError("missing native recovery receipt")
    if not authorization.strip() or not authorization.isprintable() or len(authorization.encode()) > 256:
        raise ReleaseError("invalid maintenance reference")
    require_sender_holds(unit_dir)
    validate_candidate(tx, state, root)
    verify(root, state["inventory"])
    if overlay_command(tx, "verify", "--hold-native") != state["searxng"]:
        raise ReleaseError("held native overlay changed")
    verify_recovery_ready(state["protection"], installed_cli=root / "scripts/searxng-protection-state.py")
    try:
        raw = Path(receipt_path).read_bytes()
        if len(raw) > 4096:
            raise ValueError()
        receipt = recovery_json(raw.decode("utf-8"))
        identifier, count, decision = (receipt["recovery_id"], receipt["terminated_count"],
                                       receipt["status"])
        valid_count = ((decision == "terminated_sender" and 0 < count < 2**63)
                       or (decision == "stale_poison" and count == 0))
        if (type(identifier) is not int or not 0 < identifier < 10**18 or type(count) is not int
                or not valid_count or decision not in {"terminated_sender", "stale_poison"}
                or receipt != {"status": decision, "recovery_id": identifier,
                               "terminated_count": count, "senders": "hold"}):
            raise ValueError()
    except (OSError, UnicodeError, ValueError, KeyError, TypeError):
        raise ReleaseError("invalid native recovery receipt; sender holds retained") from None
    record = dict(recovery_context(state), outcome="confirmed", recovery_id=identifier,
                  terminated_count=count, decision=decision,
                  authorization_sha256=digest(authorization.encode()), adoption="existing_receipt")
    state["sender_recovery"] = record
    write_state(tx, state, "activated_held")


def start_held(tx, state, root, unit_dir, recovery_id):
    pending(root, tx)
    if state["status"] != "activated_held":
        raise ReleaseError("only a held activation can resume")
    binding = state.get("protection")
    if not binding or not state.get("searxng"):
        raise ReleaseError("held activation has no coordinated protection")
    if (recovery_id is None) != bool(state.get("switch_from")):
        raise ReleaseError("invalid activation mode")
    verify_transaction_binding(tx, state, root)
    validate_candidate(tx, state, root)
    observed = overlay_command(tx, "verify", "--hold-native")
    if observed != state["searxng"]:
        raise ReleaseError("held native overlay changed")
    verify(root, state["inventory"])
    verify_recovery_ready(binding, installed_cli=root / "scripts/searxng-protection-state.py")
    stage = "resume_holds"
    try:
        if recovery_id is not None:
            state["recovery_id"] = int(recovery_id)
            state["recovery_verified"] = True
        write_state(tx, state, "resuming_held")
        hold_senders(unit_dir, PROTECTED_SENDERS, False)
        run(["systemctl", "daemon-reload"], "held resume reload")
        stage = "service_enable"
        run(["systemctl", "enable", *RUNTIME, TIMERS[0]], "held resume enable")
        stage = "native_start"
        run(["systemctl", "start", "searxng.service"], "held native start")
        if state.get("switch_from"):
            prove_native(binding)
        stage = "service_restart"
        run(["systemctl", "restart", *RUNTIME], "held resume restart")
        env = dict(os.environ, WAG_ROOT=str(root), WAG_SYSTEMD_DIR=str(unit_dir))
        stage = "cleanup_install"
        run(["bash", root / "scripts/install-artifact-cleanup.sh"], "artifact cleanup installation", env=env)
        attempts = int(os.environ.get("WAG_RELEASE_ATTEMPTS", "12"))
        delay = float(os.environ.get("WAG_RELEASE_DELAY", "5"))
        seconds = int(os.environ.get("WAG_RELEASE_READY_SECONDS", "60"))
        if not (1 <= attempts <= 12 and 0 <= delay <= 5 and 1 <= seconds <= 600):
            raise ReleaseError("invalid readiness bounds")
        health = os.environ.get("WAG_RELEASE_HEALTHCHECK", str(root / "scripts/healthcheck.sh"))
        deadline = time.monotonic() + seconds
        ready = False
        stage = "core_readiness"
        for _ in range(attempts):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            diagnostics = state.setdefault("readiness_diagnostics", [])
            try:
                before = len(diagnostics)
                check_activation_core(health, env, min(47, remaining), state)
                ready = True
                break
            except (ReleaseError, subprocess.TimeoutExpired) as error:
                if len(diagnostics) == before:
                    record_readiness_failure(diagnostics, error)
                write_state(tx, state, "resuming_held")
                time.sleep(min(delay, max(0, deadline - time.monotonic())))
        if not ready:
            raise ReleaseError("core readiness exhausted")
        stage = "native_recovery_proof"
        prove_native(binding)
        stage = "health_timer_start"
        run(["systemctl", "start", TIMERS[0]], "held resume timer")
        state["public_readiness"] = "degraded"
        verify(root, state["inventory"])
        write_state(tx, state, "activated")
    except BaseException:
        state["failure_stage"] = stage
        write_state(tx, state, state.get("status", "resuming_held"))
        restore(tx, state, root, unit_dir)
        raise


def verify_unclaimed_startup(state, previous, binding, attempt):
    import sqlite3
    if state.get("failure_stage") != "native_start" or not reviewed_additions(previous, binding):
        raise ReleaseError("not a held image startup")
    try:
        with contextlib.closing(sqlite3.connect("file:/var/lib/wag-route-probe/ledger.sqlite?mode=ro", uri=True)) as db:
            if db.execute("SELECT 1 FROM release_checks WHERE release_id=?", (attempt,)).fetchone():
                raise ReleaseError("startup already has a release claim")
    except sqlite3.Error:
        raise ReleaseError("startup claim audit unavailable; sender holds retained") from None


def reconcile_rotation(tx, state, root, unit_dir, attempt, *, inspect_only=False, startup=False):
    """Restore core service after a held startup or a consumed unknown check."""
    previous, binding = state.get("switch_from"), state.get("protection")
    backup = tx / "searxng"
    archive = tx / "held-rollback"
    if (state["status"] != "restored" or state.get("rollback_readiness") != "held"
            or not previous or not binding or previous["registry_digest"] == binding["registry_digest"]
            or not valid_release_id(attempt) or state.get("release_id") != attempt
            or exists(root / ".release-pending") or exists(archive)
            or "sender_recovery" in state or "recovery_id" in state
            or exists(tx / "search-evidence.json")):
        raise ReleaseError("not an unused held source rotation")
    require_sender_holds(unit_dir)
    for unit in PROTECTED_SENDERS:
        status, _ = run(["systemctl", "is-active", unit], "rotation stop proof", allowed=(3,))
        if status not in ("inactive", "failed"):
            raise ReleaseError("rotation sender still running")
    prior = rollback_target(state, root)
    overlay = load(backup / "state.json")
    if (not prior or prior[0] != previous or overlay["status"] != "restored"
            or overlay.get("native_held") is not True or overlay.get("release_id") != attempt
            or overlay.get("provenance") != state["searxng"]):
        raise ReleaseError("held rotation snapshot mismatch")
    verify(root, prior[1])
    prove_native(previous, "prove-rollback-settings", tx)
    validate_candidate(tx, dict(state, status="prepared"), root)
    candidate = tx / "candidate"
    verify_artifact_registry_transition(previous, binding, candidate)
    cli = candidate / "scripts/searxng-protection-state.py"
    verify_recovery_ready(binding, installed_cli=cli)
    if startup:
        verify_unclaimed_startup(state, previous, binding, attempt)
        expected = {"release_id": attempt, "state": "absent"}
        receipt = {"startup": expected}
    else:
        interpreter = load(Path(binding["manifest"]))["python_executable"]
        output, _ = run([interpreter, "-I", "-S", "-B", cli, "reconcile-release-claim",
                         "--root", "/var/lib/wag-route-probe", "--manifest", binding["manifest"],
                         "--manifest-digest", binding["manifest_sha256"], "--release-id", attempt],
                        "rotation claim audit", timeout=30)
        expected = {"release_id": attempt, "state": "unknown", "ingress_used": True,
                    "evidence_state": "absent", "boot_matches": True, "age_s": None}
        receipt = recovery_json(output)
        descriptor = dict(version=2, contract="wag.outbound.v2",
                          **{k: binding[k] for k in ("artifact_digest", "registry_digest", "config_digest")})
        if canonical(receipt) != canonical(dict(enabled=True, descriptor=descriptor, release_claim=expected)):
            raise ReleaseError("rotation claim mismatch")
    if inspect_only:
        return
    archive.mkdir(mode=0o700)
    save(archive / "state.json", state)
    save(archive / "overlay.json", overlay)
    save(archive / "claim.json", receipt)
    text(root / ".release-pending", str(tx))
    state["reconciled_claim"] = expected
    state.pop("rollback_readiness")
    save(backup / "state.json", dict(overlay, status="prepared"))
    write_state(tx, state, "prepared")
    held_activation(tx, state, root, unit_dir, rotating=True)
    start_held(tx, state, root, unit_dir, None)


def interrupt(signum, frame):
    raise Interrupted("transaction interrupted")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    stage = sub.add_parser("prepare")
    stage.add_argument("source")
    stage.add_argument("--target", required=True)
    stage.add_argument("--units", required=True)
    stage.add_argument("--searxng-settings", help="opt in to coordinated reviewed overlay and runtime release")
    stage.add_argument("--protection-manifest", help="bind an externally approved A artifact to this release")
    stage.add_argument("--switch-manifest-sha256", help="rotate a committed artifact using this reviewed manifest pin")
    reconcile = sub.add_parser("reconcile-rotation", help="recover core only after held source rollback")
    reconcile.add_argument("transaction")
    reconcile.add_argument("--release-id", required=True)
    reconcile.add_argument("--inspect-only", action="store_true")
    reconcile.add_argument("--startup", action="store_true", help="recover a held image startup before any claim")
    sub.add_parser("inspect-current-claim").add_argument("transaction")
    sub.add_parser("inspect-rollback").add_argument("transaction")
    for name in ("activate", "bootstrap", "commit", "abort", "restore", "status", "check-admission"):
        sub.add_parser(name).add_argument("transaction")
    held = sub.add_parser("activate-held", help="install coordinated files while protected senders remain held")
    held.add_argument("transaction")
    recover = sub.add_parser("recover-held", help="perform one audited terminated-sender recovery without restarting")
    recover.add_argument("transaction")
    recover.add_argument("--authorization", required=True, help="approved nonsecret maintenance window reference")
    recover.add_argument("--senders-stopped", action="store_true", required=True)
    adopt = sub.add_parser("adopt-recovery", help="bind an existing native recovery receipt to a held release")
    adopt.add_argument("transaction")
    adopt.add_argument("--receipt", required=True, help="path to the exact native recovery JSON receipt")
    adopt.add_argument("--authorization", required=True, help="approved nonsecret maintenance window reference")
    resume = sub.add_parser("resume")
    resume.add_argument("transaction")
    resume.add_argument("--recovery-id", required=True,
                        help="recovery ID returned by the native terminated-sender maintenance action")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    signal.signal(signal.SIGHUP, interrupt)
    if args.command == "prepare":
        root = safe_root(args.target)
        with root_lock(root):
            if (root / ".release-pending").exists():
                raise ReleaseError("pending transaction must be committed or aborted first")
            tx = prepare(args)
            state = load(tx / "state.json")
            try:
                prior_protection(root, state)
                if args.switch_manifest_sha256 is not None:
                    target = rollback_target(state, root)
                    if not target or (target[0]["artifact_digest"] == state["protection"]["artifact_digest"]
                                      and not reviewed_config_switch(target[0], state["protection"])):
                        raise ReleaseError("artifact switch needs a verified distinct rollback target")
                    previous = target[0]
                    verify_artifact_registry_transition(previous, state["protection"], args.source)
                    verify_gateway_binding(root, previous)
                    gateway_update(root, previous, state["protection"])
                    state["switch_from"] = previous
                    state["switch_settings"] = str(Path(args.searxng_settings).resolve())
                    state["switch_uwsgi"] = str(Path(os.environ.get(
                        "WAG_UWSGI_CONFIG", "/data/searxng/config/uwsgi-wag-artifact.ini")).resolve())
                    proof = load(tx / "provenance.json")
                    save(tx / "provenance.json", dict(proof, switch_from=previous,
                                                       switch_settings=state["switch_settings"],
                                                       switch_uwsgi=state["switch_uwsgi"]))
                    save(tx / "state.json", state)
                state["obsolete"] = obsolete(root, state["inventory"])
                snapshot(tx, state)
                if args.searxng_settings:
                    overlay_env = (dict(os.environ, WAG_UWSGI_CONFIG=state["switch_uwsgi"])
                                   if state.get("switch_from") else None)
                    output, _ = run(["python3", Path(__file__).with_name("searxng-overlay.py"), "prepare",
                                     args.searxng_settings, tx / "candidate/config/searxng/settings-overlay.yml",
                                     "--backup", tx / "searxng", "--transaction", tx], "overlay snapshot",
                                    env=overlay_env)
                    state["searxng"] = json.loads(output)
                    provenance = load(tx / "provenance.json")
                    provenance["searxng"] = state["searxng"]
                    provenance["scope"] = "coordinated runtime and reviewed overlay; complete release acceptance pending"
                    save(tx / "provenance.json", provenance)
                save(tx / "state.json", state)
                text(root / ".release-pending", str(tx))
            except BaseException:
                shutil.rmtree(tx)
                raise
    else:
        tx, state, root, unit_dir = transaction(args.transaction)
        with root_lock(root):
            tx, state, locked_root, unit_dir = transaction(args.transaction)
            if root != locked_root:
                raise ReleaseError("release transaction moved between roots")
            if args.command == "inspect-rollback":
                print(json.dumps(inspect_rollback(tx, state, root, unit_dir)))
                return
            if args.command == "inspect-current-claim":
                print(json.dumps(inspect_current_claim(tx, state, root, unit_dir)))
                return
            if args.command == "check-admission":
                check_current_admission(tx, state, root, unit_dir)
                print(json.dumps({"release_id": state["release_id"], "admission": "available",
                                  "public_readiness": state.get("public_readiness")}))
                return
            if args.command == "reconcile-rotation":
                reconcile_rotation(tx, state, root, unit_dir, args.release_id, inspect_only=args.inspect_only,
                                   startup=args.startup)
            elif args.command == "activate":
                activation(tx, state, root, unit_dir)
            elif args.command == "activate-held":
                held_activation(tx, state, root, unit_dir)
            elif args.command == "recover-held":
                recover_held(tx, state, root, unit_dir, args.authorization)
            elif args.command == "adopt-recovery":
                adopt_recovery(tx, state, root, unit_dir, args.receipt, args.authorization)
            elif args.command == "resume":
                resume_held(tx, state, root, unit_dir, args.recovery_id)
            elif args.command == "bootstrap":
                activation(tx, state, root, unit_dir, bootstrap=True)
            elif args.command == "commit":
                pending(root, tx)
                if state["status"] != "activated":
                    raise ReleaseError("only an activated transaction can commit")
                if state.get("switch_from") and state["switch_from"]["registry_digest"] != state["protection"]["registry_digest"]:
                    run(["systemctl", "is-active", "searxng.service"], "native commit prerequisite")
                    run(["systemctl", "is-active", "web-access-gateway.service"], "gateway commit prerequisite")
                try:
                    validate_candidate(tx, state, root)
                    if state.get("searxng"):
                        observed = overlay_command(tx, "verify")
                        if observed != state["searxng"] or observed != load(tx / "provenance.json").get("searxng"):
                            raise ReleaseError("effective overlay provenance drift")
                    if state.get("protection"):
                        # Commit is the promotion boundary for a protected
                        # release. Re-check the read-only native descriptor so
                        # an operator hold or provenance failure cannot be
                        # committed after activation.
                        prove_native(state["protection"])
                    verify(root, state["inventory"])
                    for name in ("runtime/gateway/node_modules", "runtime/crawl4ai-venv"):
                        file = root / name
                        if not file.is_symlink() or os.readlink(file) != str(tx / "candidate" / name):
                            raise ReleaseError("active dependency location drift")
                    write_state(tx, state, "committing")
                    text(root / ".release-current", str(tx))
                    write_state(tx, state, "committed")
                    (root / ".release-pending").unlink()
                except BaseException:
                    restore(tx, state, root, unit_dir)
                    raise
            elif args.command in {"abort", "restore"}:
                if args.command == "abort" and state["status"] == "committed":
                    raise ReleaseError("use restore for a committed release")
                restore(tx, state, root, unit_dir)
    history = {}
    if args.command == "reconcile-rotation":
        history["rotation"] = "verified" if args.inspect_only else "core_restored"
    if args.command in {"recover-held", "adopt-recovery", "status"} and "sender_recovery" in state:
        record = state["sender_recovery"]
        history["sender_recovery"] = {k: record[k] for k in (
            "outcome", "reason", "recovery_id", "terminated_count", "reconciliation_reference") if k in record}
    if args.command == "status":
        supplied = state.get("recovery_id")
        history["recovery_reference"] = (
            supplied if state.get("recovery_verified") is True and type(supplied) is int
            and 0 < supplied < 10**18 else None)
    if state["status"] in ("activated", "committed") and (capacity := release_capacity(state.get("activation_capacity"))):
        history["activation_capacity"] = capacity
    print(json.dumps({"transaction": str(tx), "status": state["status"], **history,
                      "release_id": state.get("release_id"),
                      "public_readiness": state.get("public_readiness"),
                      "rollback_readiness": state.get("rollback_readiness"),
                       "failure_stage": state.get("failure_stage"),
                      "restore_errors": state.get("restore_errors", []),
                      "overlay_restore_errors": state.get("overlay_restore_errors", [])}))


if __name__ == "__main__":
    try:
        main()
    except (ReleaseError, Interrupted) as error:
        # ReleaseError messages are fixed stage labels and numeric exit codes.
        print(json.dumps({"ok": False, "error": str(error)}), file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError, KeyError, SyntaxError, subprocess.TimeoutExpired):
        # Never print raw subprocess/env/OS values (including dependency output).
        print('{"ok":false,"error":"runtime release prerequisite or filesystem failure"}', file=sys.stderr)
        sys.exit(1)



