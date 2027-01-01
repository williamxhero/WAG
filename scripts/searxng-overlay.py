#!/usr/bin/env python3
"""WAG-owned merge-by-engine overlay, snapshot and sanitized verification CLI.

prepare SETTINGS OVERLAY --backup DIRECTORY snapshots without mutation. apply,
verify and restore DIRECTORY operate on that retained snapshot. No remote calls.
PyYAML is the same prerequisite as searxng-apply-overlay.sh, not a runtime install.
"""
import argparse
import copy
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from urllib.parse import urlsplit

# CLI imports must not create caches in installation or inherited package roots.
sys.dont_write_bytecode = True
import yaml

from release import (ReleaseError, Interrupted, canonical, digest, load, run,
                     save, safe_root, interrupt, valid_release_id, protection_binding, chinaso_route_transition,
                     reviewed_additions, reviewed_config_switch, CHINASO_ROUTE, IMAGE_TARGET, IMAGE_ROLLBACK,
                     REVIEWED_IMAGE_ADDITIONS, WEB_TARGET, WEB_ROLLBACK, WEB_CATEGORIES, SO_TARGET, SO_ROLLBACK,
                     GENERAL_TARGET, GENERAL_ROLLBACK, GENERAL_ENGINES, FYND_TARGET, FYND_ROLLBACK, FYND_ENGINES,
                     SINA_TARGET, SINA_ROLLBACK, KOZMONAVT_TARGET, KOZMONAVT_ROLLBACK, PHOTO_TARGET, PHOTO_ROLLBACK,
                     YACY_TARGET, YACY_ROLLBACK, SOGOU_TARGET, SOGOU_ROLLBACK)

UNIT = "searxng.service"
OUTGOING = ("request_timeout", "max_request_timeout", "pool_connections", "pool_maxsize",
            "retries", "retry_on_http_error", "using_tor", "enable_http2")
NATIVE_ENGINE_FIELDS = frozenset((
    "name", "engine", "categories", "shortcut", "timeout", "disabled", "inactive", "weight",
    "language_support", "quark_category", "chinaso_news_source", "search_type", "naver_category", "wc_search_type",
))
NATIVE_NETWORK_FIELDS = (
    "enable_http", "verify", "enable_http2", "pool_connections", "pool_maxsize", "keepalive_expiry",
    "source_ips", "local_addresses", "using_tor_proxy", "max_redirects", "retries",
    "retry_on_http_error", "request_timeout", "max_request_timeout",
)


def mapping(file):
    # Do not expose YAML parser excerpts (they may include credentials).
    try:
        value = yaml.safe_load(file.read_text(encoding="utf-8"))
    except (yaml.YAMLError, UnicodeError):
        raise ReleaseError("invalid SearXNG YAML") from None
    if not isinstance(value, dict):
        raise ReleaseError("SearXNG settings and overlay must be mappings")
    engines = value.get("engines", [])
    if (not isinstance(engines, list) or any(not isinstance(e, dict) or
            not isinstance(e.get("name"), str) or not e["name"] for e in engines)
            or len({e["name"] for e in engines}) != len(engines)):
        raise ReleaseError("SearXNG engines must have unique names")
    if not isinstance(value.get("outgoing", {}), dict):
        raise ReleaseError("SearXNG outgoing must be a mapping")
    return value


def merge(base, overlay, key=None):
    if isinstance(base, dict) and isinstance(overlay, dict):
        result = copy.deepcopy(base)
        for name, value in overlay.items():
            # Operator/backend proxy choices are authoritative; fill only absent
            # proxy maps. This includes per-engine overrides, not just outgoing.
            if name in {"proxies", "wag_protection"} and name in result:
                continue
            result[name] = merge(result[name], value, name) if name in result else copy.deepcopy(value)
        return result
    if key == "engines":
        result = copy.deepcopy(base)
        positions = {e["name"]: i for i, e in enumerate(result)}
        for engine in overlay:
            name = engine["name"]
            if name in positions:
                result[positions[name]] = merge(result[positions[name]], engine)
            else:
                positions[name] = len(result)
                result.append(copy.deepcopy(engine))
        return result
    return copy.deepcopy(overlay)


def proxies(value):
    if not isinstance(value, dict):
        raise ReleaseError("invalid outbound proxy configuration")
    result = {}
    for route, urls in value.items():
        if route not in {"all://", "http://", "https://"}:
            raise ReleaseError("unsupported outbound proxy route")
        if isinstance(urls, str):
            urls = [urls]
        if not isinstance(urls, list) or not urls:
            raise ReleaseError("invalid outbound proxy list")
        result[route] = []
        for url in urls:
            if not isinstance(url, str):
                raise ReleaseError("invalid outbound proxy URL")
            try:
                parsed = urlsplit(url)
                port = parsed.port
            except ValueError:
                raise ReleaseError("invalid outbound proxy URL") from None
            if parsed.scheme not in {"http", "https", "socks4", "socks5", "socks5h"} or not parsed.hostname:
                raise ReleaseError("invalid outbound proxy URL")
            # Never include userinfo, path/query/fragment or original URL text.
            result[route].append({"scheme": parsed.scheme, "hostname": parsed.hostname, "port": port})
    return result


def effective(settings, names):
    outgoing = settings.get("outgoing", {})
    result = {"outgoing": {}, "engines": []}
    for name in OUTGOING:
        if name in outgoing:
            value = outgoing[name]
            if type(value) not in (bool, int, float) or (isinstance(value, float) and not (-1e10 < value < 1e10)):
                raise ReleaseError("invalid effective outgoing setting")
            result["outgoing"][name] = value
    result["outgoing"]["proxies"] = proxies(outgoing.get("proxies", {}))
    engines = {e["name"]: e for e in settings.get("engines", [])}
    for name in sorted(names):
        if name not in engines:
            raise ReleaseError("effective reviewed engine missing")
        engine = engines[name]
        item = {"name": name, "disabled": engine.get("disabled", False),
                "inactive": engine.get("inactive", False)}
        if type(item["disabled"]) is not bool or type(item["inactive"]) is not bool:
            raise ReleaseError("invalid effective engine state")
        for key in ("engine", "categories", "timeout"):
            if key in engine:
                value = engine[key]
                if key == "engine" and (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", value)):
                    raise ReleaseError("invalid engine backend name")
                if key == "categories" and (not isinstance(value, list) or any(
                        not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9 _-]+", v) for v in value)):
                    raise ReleaseError("invalid engine categories")
                # A reviewed engine timeout shares the query budget with
                # outgoing.max_request_timeout, so it stays a plain finite number.
                if key == "timeout":
                    if isinstance(value, bool) or not isinstance(value, (int, float)):
                        raise ReleaseError("invalid engine timeout")
                    if not (0 < value < 1e6):
                        raise ReleaseError("invalid engine timeout")
                item[key] = sorted(value) if isinstance(value, list) else value
        if "proxies" in engine:
            item["proxies"] = proxies(engine["proxies"])
        result["engines"].append(item)
    return result


def native_digest_projection(settings):
    """Build the same non-secret projection used by native resolved_config_digest."""
    outgoing = settings.get("outgoing", {})

    def native_proxies(value):
        result = {}
        for route, urls in (value or {}).items():
            urls = [urls] if isinstance(urls, str) else urls
            result[route] = []
            for url in urls:
                parsed = urlsplit(url)
                result[route].append({"scheme": parsed.scheme, "host": parsed.hostname, "port": parsed.port})
        return result

    def native_engine_proxy_digest(value):
        routes = {}
        for route, urls in (value or {}).items():
            urls = [urls] if isinstance(urls, str) else urls
            routes[route.rstrip(":/")] = [
                {"scheme": urlsplit(url).scheme, "host": urlsplit(url).hostname, "port": urlsplit(url).port}
                for url in urls
            ]
        return digest(canonical(routes))

    def network_projection(value):
        result = {key: value[key] for key in NATIVE_NETWORK_FIELDS if key in value}
        result["proxies"] = native_proxies(value.get("proxies", {}))
        return result

    engines = []
    for engine in sorted(settings.get("engines", []), key=lambda item: item["name"]):
        item = {key: engine[key] for key in sorted(NATIVE_ENGINE_FIELDS) if key in engine}
        if "proxies" in engine:
            item["proxy_digest"] = native_engine_proxy_digest(engine["proxies"])
        engines.append(item)
    return {"engines": engines, "outgoing": network_projection(outgoing),
            "networks": {name: network_projection(value)
                         for name, value in sorted((outgoing.get("networks") or {}).items())}}


def resolved_native_digest(merged, binding=None):
    """Ask the installed SearXNG runtime for the digest of its final settings.

    SearXNG fills defaults and expands engine definitions while loading settings.
    Computing the digest from the raw YAML here would therefore disagree with the
    native runtime.  The uwsgi file is the deployment authority for the artifact
    interpreter and pythonpath, so use those same values for this check.
    """
    uwsgi = Path(os.environ.get("WAG_UWSGI_CONFIG", "/data/searxng/config/uwsgi-wag-artifact.ini"))
    virtualenv = None
    pythonpath = None
    if uwsgi.is_file():
        for line in uwsgi.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if not sep:
                continue
            key, value = key.strip(), value.strip()
            if key == "virtualenv":
                virtualenv = value
            elif key == "pythonpath":
                pythonpath = value
    interpreter = None
    if virtualenv:
        interpreter = Path(virtualenv) / "bin" / "python3"
        if not interpreter.is_file():
            interpreter = Path(virtualenv) / "bin" / "python"
    if (interpreter is None or not interpreter.is_file()) and pythonpath:
        # Production A artifacts pin the interpreter in the external manifest
        # while uWSGI supplies only the package path.
        protection = merged.get("outgoing", {}).get("wag_protection", {})
        manifest_path = protection.get("artifact_manifest") if isinstance(protection, dict) else None
        try:
            manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
            candidate = Path(manifest.get("python_executable", ""))
            if candidate.is_file():
                interpreter = candidate
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    if binding:
        manifest = load(Path(binding["manifest"]))
        executable = manifest.get("python_executable")
        expected_python = manifest.get("python_digest")
        if (not isinstance(executable, str) or not Path(executable).is_absolute()
                or not isinstance(expected_python, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_python)):
            raise ReleaseError("invalid native artifact interpreter")
        interpreter = Path(executable)
        pythonpath = manifest["module_root"]
        if (protection_binding(binding["manifest"], mode="production") != binding
                or interpreter.resolve() != interpreter or not interpreter.is_file()
                or digest(interpreter.read_bytes()) != expected_python
                or not Path(pythonpath, "searx").is_dir()):
            raise ReleaseError("invalid native artifact runtime")
    if interpreter is None or not interpreter.is_file() or not pythonpath:
        # Offline CI and standalone overlay tests do not have the production
        # SearXNG installation. Keep those checks deterministic with the same
        # projection used before native resolution was available.
        return digest(canonical(native_digest_projection(merged)))
    with tempfile.NamedTemporaryFile("w", suffix=".yml", encoding="utf-8", delete=False) as handle:
        yaml.safe_dump(merged, handle, sort_keys=False, allow_unicode=True)
        settings_path = handle.name
    code = ("from searx import settings\n"
            "from searx.network.protected import resolved_config_digest\n"
            "print(resolved_config_digest(settings['engines'], settings['outgoing']))")
    env = os.environ.copy()
    env["SEARXNG_SETTINGS_PATH"] = settings_path
    env["PYTHONPATH"] = pythonpath + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    try:
        command = [str(interpreter), "-c", code]
        if binding:
            command = [str(interpreter), "-I", "-S", "-B", "-c",
                       "import sys; sys.path.insert(0, sys.argv[1])\n" + code, pythonpath]
        result = subprocess.run(command, env=env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=60, check=False)
    finally:
        try:
            os.unlink(settings_path)
        except OSError:
            pass
    if result.returncode != 0 or not result.stdout.strip():
        raise ReleaseError("native SearXNG settings resolution failed")
    value = result.stdout.strip().splitlines()[-1]
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ReleaseError("native SearXNG digest response invalid")
    return value


def preserve_approved_native_config(settings):
    """Keep an already-approved native settings projection byte-for-byte stable."""
    protection = settings.get("outgoing", {}).get("wag_protection", {})
    if not isinstance(protection, dict) or protection.get("enabled") is not True:
        return False
    manifest_path = protection.get("artifact_manifest")
    if not isinstance(manifest_path, str):
        return False
    try:
        manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
        expected = manifest.get("config_digest")
        return (isinstance(expected, str) and re.fullmatch(r"[0-9a-f]{64}", expected)
                and resolved_native_digest(settings) == expected)
    except (OSError, ValueError, TypeError, KeyError, ReleaseError):
        return False


def provenance(projection):
    return {"schema": 1, "tool_versions": {"PyYAML": yaml.__version__},
            "effective_digest": projection.get("native_digest", digest(canonical(projection))),
            "engines_digest": digest(canonical(projection["engines"])),
            "outgoing_digest": digest(canonical(projection["outgoing"]))}


def switched_settings(base, previous, candidate):
    native = base["outgoing"].get("wag_protection")
    if (native != {"enabled": True, "root": "/var/lib/wag-route-probe",
                   "artifact_manifest": previous["manifest"]} or native["enabled"] is not True):
        raise ReleaseError("unexpected native artifact binding")
    merged = copy.deepcopy(base)
    additions = reviewed_additions(previous, candidate)
    config_only = reviewed_config_switch(previous, candidate)
    web = candidate.get("registry_digest") == WEB_TARGET[0] and (additions or config_only)
    sina = candidate.get("registry_digest") == SINA_TARGET[0] and (additions or config_only)
    sogou = candidate.get("registry_digest") == SOGOU_TARGET[0] and (additions or config_only)
    domestic = sogou or sina or candidate.get("registry_digest") == SO_TARGET[0] and (additions or config_only)
    fynd = candidate.get("registry_digest") == FYND_TARGET[0] and (additions or config_only)
    yacy = candidate.get("registry_digest") == YACY_TARGET[0] and (additions or config_only)
    photo = candidate.get("registry_digest") == PHOTO_TARGET[0] and (additions or config_only)
    kozmonavt = candidate.get("registry_digest") == KOZMONAVT_TARGET[0] and (additions or config_only)
    general = yacy or kozmonavt or fynd or candidate.get("registry_digest") == GENERAL_TARGET[0] and (additions or config_only)
    rollback = (SOGOU_ROLLBACK if sogou else YACY_ROLLBACK if yacy else PHOTO_ROLLBACK if photo else KOZMONAVT_ROLLBACK if kozmonavt else SINA_ROLLBACK if sina else FYND_ROLLBACK if fynd else GENERAL_ROLLBACK if general
                else SO_ROLLBACK if domestic else WEB_ROLLBACK if web else IMAGE_ROLLBACK)
    if config_only:
        additions = (("sogou images",) if sogou else ("yacy",) if yacy else ("500px",) if photo else ("kozmonavt",) if kozmonavt else ("sina",) if sina else FYND_ENGINES if fynd else GENERAL_ENGINES if general
                     else ("360search",) if domestic else tuple(WEB_CATEGORIES) if web
                     else REVIEWED_IMAGE_ADDITIONS[CHINASO_ROUTE[1], IMAGE_TARGET])
    if config_only and candidate["config_digest"] == rollback[1]:
        names = sorted(entry["name"] for entry in merged["engines"])
        if (merged.get("use_default_settings") != {"engines": {"keep_only": names}}
                or not set(additions).issubset(names) or len(names) != len(set(names))):
            raise ReleaseError("unexpected image rollback baseline")
        merged["engines"] = [e for e in merged["engines"] if e["name"] not in additions]
        merged["use_default_settings"]["engines"]["keep_only"] = sorted(set(names) - set(additions))
        if not (web or domestic or general or photo):
            merged["outgoing"].update(request_timeout=3.0, max_request_timeout=3.0)
    elif additions:
        names = sorted(entry["name"] for entry in merged["engines"])
        if (merged.get("use_default_settings") != {"engines": {"keep_only": names}}
                or len(set(names + list(additions))) != len(names) + len(additions)):
            raise ReleaseError("unexpected image engine baseline")
        if not (web or domestic or general or photo):
            merged["outgoing"].update(request_timeout=5.0, max_request_timeout=5.0)
        merged["use_default_settings"]["engines"]["keep_only"] = sorted(names + list(additions))
        if photo:
            merged["engines"].append({"name": "500px", "engine": "photo500px", "categories": ["images"],
                                      "disabled": False, "inactive": False})
        elif domestic:
            merged["engines"].append({"name": "sogou images" if sogou else "sina" if sina else "360search",
                                      "categories": ["images" if sogou else "news" if sina else "general"], "disabled": False,
                                      "inactive": False, "proxies": {}, "timeout": 3.0})
        else:
            merged["engines"].extend({"name": name, "categories": ["general" if general else WEB_CATEGORIES[name] if web else "images"],
                                      "disabled": False, "inactive": False} for name in additions)
    elif chinaso_route_transition(previous, candidate):
        engines = {entry["name"]: entry for entry in merged["engines"]}
        expected = {"bing", "yandex", "quark", "chinaso news"}
        proxy = merged["outgoing"].get("proxies")
        domestic = engines.get("chinaso news", {})
        if (set(engines) != expected or len(merged["engines"]) != len(expected)
                or merged.get("use_default_settings") != {"engines": {"keep_only": sorted(expected)}}
                or proxy != {"all://": ["http://127.0.0.1:7890"]}
                or any("network" in entry for entry in engines.values())
                or any(engines[name].get("proxies") != proxy for name in ("bing", "yandex"))
                or engines["quark"].get("disabled") is not True
                or domestic.get("engine") != "chinaso" or "proxies" in domestic
                or domestic.get("disabled") is not False or domestic.get("inactive") is not False):
            raise ReleaseError("unexpected ChinaSo route baseline")
        domestic["proxies"] = {}
    merged["outgoing"]["wag_protection"]["artifact_manifest"] = candidate["manifest"]
    return merged


def switched_ini(raw, settings, previous, candidate):
    old, new = [load(Path(item["manifest"]))["module_root"] for item in (previous, candidate)]
    lines = raw.decode().splitlines(keepends=True)
    seen = set()
    for index, line in enumerate(lines):
        field, sep, value = line.strip().partition("=")
        field, value = field.strip(), value.strip()
        if not field or field.startswith(("#", ";")):
            continue
        if field.startswith("["):
            if field != "[uwsgi]" or field in seen:
                raise ReleaseError("unexpected uWSGI section")
            seen.add(field)
        if field == "env" and value.startswith("SEARXNG_SETTINGS_PATH="):
            if value != f"SEARXNG_SETTINGS_PATH={settings}" or field in seen:
                raise ReleaseError("unexpected uWSGI settings")
            seen.add(field)
        if field in ("home", "virtualenv", "venv", "pyhome", "python-path", "pp", "ini", "include", "inherit"):
            raise ReleaseError("unsupported uWSGI runtime override")
        if field in ("chdir", "pythonpath"):
            suffix = "/searx" if field == "chdir" else ""
            if "[uwsgi]" not in seen or field in seen or not sep or value != old + suffix:
                raise ReleaseError("unexpected uWSGI artifact binding")
            seen.add(field)
            lines[index] = line.replace(old, new, 1)
    if seen != {"[uwsgi]", "env", "chdir", "pythonpath"}:
        raise ReleaseError("incomplete uWSGI artifact binding")
    return "".join(lines).encode()


def switch_context(backup, state):
    tx = backup.parent
    release = load(tx / "state.json")
    proof = load(tx / "provenance.json")
    if (release.get("release_id") != state["release_id"] or backup != tx / "searxng"
            or state["settings"] != release["switch_settings"]
            or state.get("uwsgi") != release["switch_uwsgi"]
            or any(release.get(k) != proof.get(k) for k in
                   ("switch_from", "protection", "switch_settings", "switch_uwsgi"))):
        raise ReleaseError("native switch transaction mismatch")
    ini = Path(release["switch_uwsgi"])
    if (ini.resolve() != ini or ini.parent != Path(state["settings"]).parent
            or not ini.is_file() or ini.is_symlink() or ini.stat().st_nlink != 1):
        raise ReleaseError("unsafe uWSGI configuration")
    return ini, release["switch_from"], release["protection"]


def prepare(settings, overlay, backup, transaction=None):
    settings = Path(settings)
    if (not settings.is_absolute() or settings.resolve() != settings or
            not settings.is_file() or settings.is_symlink()):
        raise ReleaseError("settings must be an existing canonical regular file")
    base, addition = mapping(settings), mapping(Path(overlay))
    backup = Path(backup)
    release = load(safe_root(str(transaction)) / "state.json") if transaction is not None else {}
    switch = bool(release.get("switch_from"))
    binding = None
    if switch:
        uwsgi = str(Path(release["switch_uwsgi"]).resolve())
        ini, previous, binding = switch_context(
            backup, dict(settings=str(settings), uwsgi=uwsgi, release_id=release["release_id"]))
        merged = switched_settings(base, previous, binding)
        if resolved_native_digest(base, previous) != previous["config_digest"]:
            raise ReleaseError("prior native configuration drift")
        preserve_native = True
    else:
        preserve_native = preserve_approved_native_config(base)
        merged = copy.deepcopy(base) if preserve_native else merge(base, addition)
    base_names = {e["name"] for e in base.get("engines", [])}
    if switch:
        base_names = {e["name"] for e in merged["engines"]}
    names = sorted(e["name"] for e in addition.get("engines", [])
                   if not preserve_native or e["name"] in base_names)
    if not names:
        raise ReleaseError("reviewed overlay engines missing")
    projection = effective(merged, names)
    safe_root(str(backup.parent))
    release_id = uuid.uuid4().hex if transaction is None else None
    if transaction is not None:
        tx = safe_root(str(transaction))
        if backup != tx / "searxng":
            raise ReleaseError("overlay backup does not belong to the release transaction")
        release_id = load(tx / "state.json").get("release_id")
        if not valid_release_id(release_id):
            raise ReleaseError("release transaction requires a valid attempt ID")
    # Exclusive creation: a same-stamp backup is never reused or overwritten.
    backup.mkdir(mode=0o750)
    info = settings.stat()
    snapshot = backup / "settings.yml"
    import shutil
    shutil.copy2(settings, snapshot)
    os.chown(snapshot, info.st_uid, info.st_gid)
    candidate = backup / "merged.yml"
    candidate.write_text(yaml.safe_dump(merged, sort_keys=False, allow_unicode=True), encoding="utf-8")
    os.chmod(candidate, stat.S_IMODE(info.st_mode))
    os.chown(candidate, info.st_uid, info.st_gid)
    for file in (snapshot, candidate):
        with file.open("rb") as handle:
            os.fsync(handle.fileno())
    active, _ = run(["systemctl", "is-active", UNIT], "overlay service snapshot", allowed=(0, 3, 4))
    if active not in {"active", "inactive", "failed", "unknown"}:
        raise ReleaseError("unsupported prior overlay service state")
    projection["native_digest"] = resolved_native_digest(merged, binding)
    if switch:
        if projection["native_digest"] != binding["config_digest"]:
            raise ReleaseError("candidate native configuration drift")
        original = backup / "uwsgi.ini"
        replace(ini, original)
        switched_ini(original.read_bytes(), settings, previous, binding)
    save(backup / "state.json", {"schema": 1, "status": "prepared", "settings": str(settings),
                                "release_id": release_id,
                                "artifact_switch": switch,
                                **({"uwsgi": release["switch_uwsgi"]} if switch else {}),
                                "active": active == "active", "names": names,
                                "preserve_approved_native": preserve_native,
                                "overlay": str(Path(overlay).resolve()),
                                "expected": projection, "provenance": provenance(projection)})
    return provenance(projection)


def replace(source, target, data=None):
    import shutil
    info = source.stat()
    fd, name = tempfile.mkstemp(prefix=".wag-settings-", dir=target.parent)
    os.close(fd)
    tmp = Path(name)
    try:
        shutil.copy2(source, tmp)
        if data is not None:
            tmp.write_bytes(data)
        os.chown(tmp, info.st_uid, info.st_gid)
        with tmp.open("rb") as handle:
            os.fsync(handle.fileno())
        tmp.replace(target)
        fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        tmp.unlink(missing_ok=True)


def unique_config_fields(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ReleaseError("duplicate native config field")
    return value


def healthy(expected_protection=None, allow_operator_hold=False):
    attempts = int(os.environ.get("WAG_OVERLAY_ATTEMPTS", "30"))
    delay = float(os.environ.get("WAG_OVERLAY_DELAY", "1"))
    if not (1 <= attempts <= 30 and 0 <= delay <= 1):
        raise ReleaseError("invalid overlay readiness bounds")
    with tempfile.TemporaryDirectory(prefix="wag-overlay-check-") as folder:
        response = Path(folder) / "response.json"
        for attempt in range(attempts):
            try:
                listeners, _ = run(["ss", "-ltn"], "overlay listener", timeout=10)
                if not re.search(r"(?:^|\s)\S*:8801(?:\s|$)", listeners):
                    raise ReleaseError("overlay listener missing")
                run(["curl", "--silent", "--show-error", "--fail", "--max-time", "10",
                     "--max-filesize", str(4 * 1024 * 1024), "--noproxy", "*",
                     "http://yosef-server:8801/config", "--output", response], "overlay config", timeout=12)
                if response.stat().st_size > 4 * 1024 * 1024:
                    raise ReleaseError("overlay response too large")
                body = (json.loads(response.read_bytes(), object_pairs_hook=unique_config_fields)
                        if expected_protection is not None else load(response))
                if (not isinstance(body, dict) or not isinstance(body.get("categories"), list)
                        or any(not isinstance(category, str) or not category for category in body["categories"])
                        or not isinstance(body.get("engines"), list)
                        or any(not isinstance(engine, dict) or not isinstance(engine.get("name"), str)
                               or not engine["name"] for engine in body["engines"])):
                    raise ReleaseError("invalid overlay config response")
                if expected_protection is not None:
                    # An available v2 descriptor must explicitly clear the refusal reason.
                    # Canonical JSON also distinguishes true from the integer 1.
                    expected = {"enabled": True, "version": 2, "contract": "wag.outbound.v2",
                                "admission": "available", "reason": None,
                                **{key: expected_protection[key] for key in
                                   ("artifact_digest", "registry_digest", "config_digest")}}
                    observed = canonical(body.get("outbound_protection"))
                    allowed = [canonical(expected)]
                    if allow_operator_hold:
                        allowed.append(canonical(dict(expected, admission="blocked", reason="operator_hold")))
                    if observed not in allowed:
                        raise ReleaseError("native rollback protection is unavailable")
                return
            except (ReleaseError, OSError, ValueError):
                if attempt + 1 < attempts:
                    time.sleep(delay)
    raise ReleaseError("overlay readiness failed")


def verify(backup, state, service=True):
    full = mapping(Path(state["settings"]))
    binding = None
    if state.get("artifact_switch"):
        ini, previous, binding = switch_context(backup, state)
        if (full != switched_settings(mapping(backup / "settings.yml"), previous, binding)
                or ini.read_bytes() != switched_ini((backup / "uwsgi.ini").read_bytes(),
                                                   state["settings"], previous, binding)):
            raise ReleaseError("installed artifact binding drift")
    observed = effective(full, state["names"])
    observed["native_digest"] = resolved_native_digest(full, binding)
    if observed != state["expected"] or provenance(observed) != state["provenance"]:
        raise ReleaseError("effective overlay configuration drift")
    if service:
        healthy()
    else:
        if state.get("native_held") is not True:
            raise ReleaseError("held verification requires a held native service")
        run(["systemctl", "is-active", UNIT], "held native status", allowed=(3, 4))
    return state["provenance"]


def operate(command, backup, *, hold_native=False, expected_protection=None):
    backup = safe_root(str(backup))
    state = load(backup / "state.json")
    settings = Path(state["settings"])
    binding = None
    if state.get("artifact_switch"):
        ini, previous, binding = switch_context(backup, state)
        original = backup / "uwsgi.ini"
        if command in ("apply", "restore") and not hold_native:
            raise ReleaseError("artifact switch requires held senders")
        if command == "prove-rollback-settings" and ini.read_bytes() != original.read_bytes():
            raise ReleaseError("uWSGI rollback drift")
    if (settings.resolve() != settings or settings.is_symlink() or not settings.parent.is_dir()
            or (settings.exists() and not settings.is_file())
            or (command != "restore" and not settings.is_file())):
        raise ReleaseError("unsafe overlay settings target")
    if command == "prove-rollback-settings":
        if settings.read_bytes() != (backup / "settings.yml").read_bytes():
            raise ReleaseError("rollback settings differ from their snapshot")
        protection = mapping(settings).get("outgoing", {}).get("wag_protection")
        if protection != {"enabled": True, "root": "/var/lib/wag-route-probe",
                          "artifact_manifest": expected_protection["manifest"]}:
            raise ReleaseError("rollback settings do not enable the approved native artifact")
    elif command == "restore":
        if state["status"] == "restored":
            return state["provenance"]
        if state["status"] == "prepared":
            state["status"] = "restored"
            save(backup / "state.json", state)
            return state["provenance"]
        state["status"] = "restoring"
        save(backup / "state.json", state)
        stage = "snapshot_copy"
        try:
            if binding:
                replace(original, ini)
            replace(backup / "settings.yml", settings)
            if not hold_native and not state.get("native_held"):
                stage = "service_restore"
                run(["systemctl", "restart" if state["active"] else "stop", UNIT], "overlay service restore")
                if state["active"]:
                    stage = "readiness_restore"
                    healthy()
        except BaseException:
            state["status"] = "restore_failed"
            state["restore_errors"] = [stage]
            save(backup / "state.json", state)
            raise
        state["status"] = "restored"
        state.pop("restore_errors", None)
        save(backup / "state.json", state)
    elif command == "apply":
        if state["status"] != "prepared":
            raise ReleaseError("only a prepared overlay can apply")
        snapshot = backup / "settings.yml"
        if settings.read_bytes() != snapshot.read_bytes():
            raise ReleaseError("SearXNG settings changed after snapshot")
        staged = mapping(backup / "merged.yml")
        # Compare full values in memory to catch secret/unrelated-field drift,
        # without persisting or printing a hash of secret-bearing settings.
        staged_expected = effective(staged, state["names"])
        staged_expected["native_digest"] = resolved_native_digest(staged, binding)
        expected_staged = (mapping(snapshot) if state.get("preserve_approved_native")
                           else merge(mapping(snapshot), mapping(Path(state["overlay"]))))
        if binding:
            if ini.read_bytes() != original.read_bytes():
                raise ReleaseError("uWSGI configuration changed after snapshot")
            updated = switched_ini(original.read_bytes(), settings, previous, binding)
            expected_staged = switched_settings(expected_staged, previous, binding)
            run(["systemctl", "is-active", UNIT], "held native status", allowed=(3,))
        if (staged != expected_staged
                or staged_expected != state["expected"]):
            raise ReleaseError("staged effective overlay drift")
        state["status"] = "applying"
        state["native_held"] = hold_native
        save(backup / "state.json", state)
        if binding:
            replace(original, ini, updated)
        replace(backup / "merged.yml", settings)
        if hold_native:
            run(["systemctl", "stop", UNIT], "overlay held stop", allowed=(0, 5))
        else:
            run(["systemctl", "restart", UNIT], "overlay restart")
        verify(backup, state, service=not hold_native)
        state["status"] = "applied"
        save(backup / "state.json", state)
    elif command == "verify":
        if state["status"] != "applied":
            raise ReleaseError("overlay is not applied")
        verify(backup, state, service=not hold_native)
    return state["provenance"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    stage = sub.add_parser("prepare")
    stage.add_argument("settings")
    stage.add_argument("overlay")
    stage.add_argument("--backup", required=True)
    stage.add_argument("--transaction")
    for name in ("apply", "verify", "restore"):
        command = sub.add_parser(name)
        command.add_argument("backup")
        if name in ("apply", "verify"):
            command.add_argument("--hold-native", action="store_true")
        if name == "restore":
            command.add_argument("--hold-native", action="store_true")
    for name in ("prove-protection", "prove-rollback-settings"):
        command = sub.add_parser(name)
        command.add_argument("--allow-operator-hold", action="store_true")
        if name == "prove-rollback-settings":
            command.add_argument("backup")
        command.add_argument("--manifest", required=True)
        command.add_argument("--manifest-digest", required=True)
    args = parser.parse_args()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, interrupt)
    if args.command in ("prove-protection", "prove-rollback-settings"):
        binding = protection_binding(args.manifest, mode="production")
        if binding["manifest_sha256"] != args.manifest_digest:
            raise ReleaseError("rollback protection manifest changed")
        if args.command == "prove-protection":
            healthy(binding, allow_operator_hold=args.allow_operator_hold)
            result = {"protected": True}
        else:
            result = operate(args.command, args.backup, expected_protection=binding)
    elif args.command == "prepare":
        result = prepare(args.settings, args.overlay, args.backup, args.transaction)
    else:
        result = operate(args.command, args.backup, hold_native=getattr(args, "hold_native", False))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (ReleaseError, Interrupted) as error:
        print(json.dumps({"ok": False, "error": str(error)}), file=sys.stderr)
        sys.exit(1)
    except Exception:
        print('{"ok":false,"error":"overlay prerequisite or filesystem failure"}', file=sys.stderr)
        sys.exit(1)
