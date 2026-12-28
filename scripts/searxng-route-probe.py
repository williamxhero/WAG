#!/usr/bin/env python3
"""Guarded candidate generation and isolated single-parser route comparison.

The online command uses the installed native protection artifact and canonical
ledger. Reports carry bounded outcomes and known accounting counters.
"""
import argparse
import asyncio
import copy
from datetime import date, datetime, timezone
import errno
import hashlib
import importlib
import importlib.util
import json
import logging
import multiprocessing
import os
from pathlib import Path
import signal
import sys
import tempfile
import threading
import time
from contextlib import contextmanager, redirect_stdout, redirect_stderr
from types import SimpleNamespace
from urllib.parse import urlsplit

sys.dont_write_bytecode = True
DOMESTIC = ("quark", "chinaso news")
ENGINE_MODULES = {"quark": "quark", "chinaso news": "chinaso", "bing": "bing", "yandex": "yandex"}
ENGINE_HOSTS = {"quark": "quark.sm.cn", "chinaso news": "www.chinaso.com", "bing": "www.bing.com", "yandex": "yandex.com"}
CASES = {"general": ("中国 经济 政策", "general", None),
         "news": ("中国 科技 新闻", "news", None),
         "day": ("中国 经济 政策", "general", "day"),
         "news-day": ("中国 科技 新闻", "news", "day")}
_RESTRICT_NETWORK = 0
ARM_SECONDS = 3
PREFLIGHT_SECONDS = 15
MAX_MESSAGE = 16384
PAUSE_OUTCOMES = frozenset(("captcha", "access_denied", "rate_limited", "challenge_unknown"))
BASELINE_CORPUS = Path("eval/spec82-p0-baseline-20261028/test-queries.json")
BASELINE_CORPUS_SHA256 = "cb5465f450cdaf4d19db5a2ac6727a62fd280229d03eea6a6685e94659de77c2"


def _audit(event, args):
    if _RESTRICT_NETWORK and event in (
        "socket.connect", "socket.bind", "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr",
        "socket.getnameinfo", "socket.sendto", "socket.sendmsg",
    ):
        raise ProbeError("helper_network_refused")


sys.addaudithook(_audit)


@contextmanager
def no_network():
    global _RESTRICT_NETWORK
    _RESTRICT_NETWORK += 1
    try:
        yield
    finally:
        _RESTRICT_NETWORK -= 1


class ProbeError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def generate_candidate(settings, template):
    if template != {"engines": [{"name": n, "proxies": {}} for n in DOMESTIC]}:
        raise ProbeError("candidate_invalid")
    if not isinstance(settings, dict) or settings.get("use_default_settings"):
        raise ProbeError("settings_unresolved")
    entries = settings.get("engines", [])
    if (not isinstance(entries, list) or any(not isinstance(e, dict) or
            not isinstance(e.get("name"), str) for e in entries)):
        raise ProbeError("settings_invalid")
    engines = {e["name"]: e for e in entries}
    if len(engines) != len(entries):
        raise ProbeError("settings_invalid")
    for name in DOMESTIC:
        if name in engines:
            entry = engines[name]
            if type(entry.get("disabled")) is not bool or type(entry.get("inactive", False)) is not bool:
                raise ProbeError("settings_unresolved")
            if ("network" in entry and entry["network"] is not None and not isinstance(entry["network"], (str, dict))
                    or "proxies" in entry and entry["proxies"] is not None and not isinstance(entry["proxies"], dict)
                    or isinstance(entry.get("network"), dict) and "proxies" in entry["network"]
                    and entry["network"]["proxies"] is not None and not isinstance(entry["network"]["proxies"], dict)):
                raise ProbeError("settings_invalid")
    changes, overlay = [], []
    for name in DOMESTIC:
        engine = engines.get(name)
        reason = ("missing" if engine is None else "disabled" if engine.get("disabled")
                  else "inactive" if engine.get("inactive") else "filled")
        # SearXNG creates a private engine network when neither override is
        # present. That network inherits outgoing.proxies, so this is not a
        # direct route when the global egress is proxied. An empty engine
        # proxies mapping explicitly clears the inherited proxy.
        if engine is not None and ("network" in engine or ("proxies" in engine and engine["proxies"] is not None)):
            # Upstream ignores top-level network parameters when an explicit network exists.
            reason = "operator_choice"
        changes.append({"name": name, "status": "changed" if reason == "filled" else "not_changed", "reason": reason})
        if reason == "filled":
            overlay.append({"name": name, "proxies": {}})
    return {"overlay": {"engines": overlay}, "changes": changes}


def validate_candidate(settings, proposal, template):
    if proposal != generate_candidate(settings, template):
        raise ProbeError("candidate_drift")
    source = Path(__file__).with_name("searxng-overlay.py")
    spec = importlib.util.spec_from_file_location("wag_overlay", source)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(source.parent))
    try:
        spec.loader.exec_module(module)
        return module.merge(settings, proposal["overlay"])
    finally:
        sys.path.remove(str(source.parent))


def load_adapter():
    path = Path(__file__).resolve().with_name("searxng-protection-state.py")
    spec = importlib.util.spec_from_file_location("wag_probe_protection_state", path)
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    return adapter


class EngineRuntime:
    def __init__(self, package, module, entry, provenance):
        self.package, self.module, self.entry, self.provenance = package, module, entry, provenance

    def build(self, case, *, query_id=None):
        query, category, time_range = CASES[case]
        if query_id is not None:
            row = corpus_query(query_id)
            if row["type"] != case:
                raise ProbeError("baseline_query_invalid")
            query = row["query"]
        if category not in self.entry["categories"]:
            raise ProbeError("unsupported_category")
        if time_range and not getattr(self.module, "time_range_support", False):
            raise ProbeError("unsupported_time_range")
        params = {"method": "GET", "headers": {"Accept-Language": "zh-CN", "User-Agent": "WAG isolated route probe"},
                  "cookies": {}, "data": None, "language": "zh-CN", "searxng_locale": "zh-CN",
                  "pageno": 1, "time_range": time_range, "safesearch": 0, "category": category}
        with no_network():
            self.module.request(query, params)
        return params

    def parse(self, response, request):
        from httpx import HTTPStatusError
        from searx.exceptions import (SearxEngineAccessDeniedException, SearxEngineCaptchaException,
                                      SearxEngineTooManyRequestsException)
        from searx.network.raise_for_httperror import raise_for_httperror

        def reject_explicit_challenge():
            if response.headers.get("cf-mitigated", "").strip().lower() == "challenge":
                raise self.package.EngineFailure("challenge_unknown")

        response.search_params = request
        response.ok = not response.is_error
        try:
            with no_network():
                raise_for_httperror(response)
                if response.extensions.get("wag_response_limited"):
                    reject_explicit_challenge()
                    raise self.package.EngineFailure("response_limit")
                results = self.module.response(response)
        except self.package.EngineFailure:
            raise
        except SearxEngineCaptchaException as error:
            raise self.package.EngineFailure("captcha", suspension_s=error.suspended_time or 0) from None
        except SearxEngineTooManyRequestsException as error:
            raise self.package.EngineFailure("rate_limited", suspension_s=error.suspended_time or 0) from None
        except SearxEngineAccessDeniedException as error:
            raise self.package.EngineFailure("access_denied", suspension_s=error.suspended_time or 0) from None
        except HTTPStatusError:
            reject_explicit_challenge()
            raise self.package.EngineFailure("error") from None
        except Exception:
            reject_explicit_challenge()
            raise
        reject_explicit_challenge()
        if not isinstance(results, list) or len(results) > 100:
            raise self.package.EngineFailure("response_limit")
        return results


def resolve_categories(entry, profile, module):
    # Explicit empty lists disable category matching. Only an absent key may
    # inherit the native default from the already verified parser.
    if "categories" in entry:
        categories = entry["categories"]
    elif "categories" in profile:
        raise ProbeError("settings_unresolved")
    else:
        categories = getattr(module, "categories", None)
        if not categories:
            raise ProbeError("settings_unresolved")
    if not isinstance(categories, list) or any(not isinstance(c, str) or not c for c in categories):
        raise ProbeError("settings_unresolved")
    return {**entry, "categories": list(categories)}


def load_engine(package, manifest, entry):
    name = entry.get("name")
    approved = next((item for item in manifest["registry"] if item["engine"] == name), None)
    if approved is None or approved["module"] != ENGINE_MODULES[name]:
        raise ProbeError("provenance_error")
    if (entry.get("engine") != approved["module"]
            or type(entry.get("disabled")) is not bool or type(entry.get("inactive", False)) is not bool):
        raise ProbeError("settings_unresolved")
    parser_options = {"quark": {"quark_category": "general"}, "chinaso news": {"chinaso_news_source": "all"},
                      "yandex": {"search_type": "web"}}.get(name, {})
    profile = approved["profile"].get("settings") or {}
    options = {key: profile.get(key, default) for key, default in parser_options.items()}
    if ("base_url" in entry or any(entry.get(key, default) != options[key]
                                   for key, default in parser_options.items())):
        raise ProbeError("engine_configuration_unsupported")
    module_name = approved["module"]
    relative = f"searx/engines/{module_name}.py"
    if manifest["files"].get(relative) != approved["source_digest"]:
        raise ProbeError("provenance_error")
    expected = Path(manifest["module_root"]) / relative
    with no_network():
        module = importlib.import_module(f"searx.engines.{module_name}")
        if Path(module.__file__) != expected or Path(module.__spec__.origin) != expected:
            raise ProbeError("provenance_error")
        entry = resolve_categories(entry, profile, module)
        if name == "bing":
            from searx.data import ENGINE_TRAITS
            from searx.enginelib.traits import EngineTraits
            module.traits = EngineTraits(**copy.deepcopy(ENGINE_TRAITS["bing"]))
    for key, value in options.items():
        setattr(module, key, value)
    return EngineRuntime(package, module, entry, {"revision": manifest["fork_commit"],
                         "artifact_digest": manifest["artifact_digest"], "parser_sha256": approved["source_digest"]})


@contextmanager
def native_settings(manifest):
    import yaml

    origin = Path(manifest["module_root"]) / "searx/settings.yml"
    settings = yaml.safe_load(origin.read_text(encoding="utf-8"))
    settings.update({"use_default_settings": False, "engines": []})
    settings["general"]["debug"] = False
    settings["server"]["public_instance"] = False
    settings["outgoing"].update({"request_timeout": 3, "max_request_timeout": 3, "retries": 0, "proxies": {}})
    previous = {key: os.environ.get(key) for key in ("SEARXNG_SETTINGS_PATH", "SEARXNG_DISABLE_ETC_SETTINGS")}
    with tempfile.TemporaryDirectory(prefix="wag-probe-settings-") as folder:
        cfg = Path(folder) / "settings.yml"
        cfg.write_text(yaml.safe_dump(settings), encoding="utf-8")
        os.environ.update({"SEARXNG_SETTINGS_PATH": str(cfg), "SEARXNG_DISABLE_ETC_SETTINGS": "1"})
        try:
            yield
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def parser_response(*args, **kwargs):
    """Use the installed protected parser API, including pre-curl forks."""
    import httpx
    from searx.network import protected

    response_type = getattr(protected, "GuardedResponse", httpx.Response)
    return response_type(*args, **kwargs)


class OneSendTransport:
    """Explicit direct or HTTP proxy through the approved native guarded transport."""

    def __init__(self, proxies):
        if (not isinstance(proxies, dict) or not ({"all://", "https://"} & proxies.keys())
                or set(proxies) - {"all://", "https://", "http://"}):
            raise ProbeError("proxy_invalid")
        for value in proxies.values():
            if not isinstance(value, str):
                raise ProbeError("proxy_invalid")
            route = urlsplit(value)
            if (route.scheme != "http" or not route.hostname or route.username or route.password
                    or route.path not in ("", "/") or route.query or route.fragment or route.port == 0):
                raise ProbeError("proxy_invalid")
        self.proxies = proxies

    def proxy_for(self, runtime, arm):
        if arm not in ("direct", "proxy"):
            raise ProbeError("proxy_invalid")
        if arm == "direct":
            return None
        engine = runtime.entry
        if "network" in engine:
            network = engine["network"]
            if not isinstance(network, dict) or not network.get("proxies"):
                raise ProbeError("proxy_invalid")
            routes = network["proxies"]
        elif "proxies" in engine:
            routes = engine["proxies"]
        else:
            routes = self.proxies
        if not isinstance(routes, dict):
            raise ProbeError("proxy_invalid")
        value = routes.get("https://", routes.get("all://"))
        if isinstance(value, list):
            if len(value) != 1:
                raise ProbeError("proxy_invalid")
            value = value[0]
        if not isinstance(value, str):
            raise ProbeError("proxy_invalid")
        return value

    @contextmanager
    def runtime(self):
        import httpx
        from searx.network.protected import GuardedTransport

        self.httpx, self.transport = httpx, GuardedTransport
        self.loop = asyncio.new_event_loop()
        ready = threading.Event()
        self.loop.call_soon(ready.set)
        thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        thread.start()
        ready.wait()
        try:
            yield self
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)
            thread.join()
            self.loop.close()

    def send(self, context, request, runtime, arm):
        package = runtime.package
        url = request.get("url", "")
        target = urlsplit(url)
        if (arm not in ("direct", "proxy") or request.get("method") != "GET" or request.get("data") is not None
                or target.scheme != "https" or target.hostname != ENGINE_HOSTS[runtime.entry["name"]]
                or target.port not in (None, 443) or target.username or target.password or target.fragment
                or len(url) > 8192):
            raise package.EngineFailure("request_refused")
        try:
            proxy = self.proxy_for(runtime, arm)
        except ProbeError:
            raise package.EngineFailure("request_refused") from None

        async def exchange():
            httpx = self.httpx
            headers = httpx.Headers(request.get("headers", {}))
            headers["Accept-Encoding"] = "identity"
            headers["Connection"] = "close"
            try:
                async with httpx.AsyncClient(
                    transport=self.transport(proxy=proxy), trust_env=False, follow_redirects=False
                ) as client:
                    client.cookies = httpx.Cookies(request.get("cookies", {}))
                    async with client.stream("GET", url, headers=headers) as response:
                        if 300 <= response.status_code < 400:
                            raise package.EngineFailure("redirect_refused")
                        limited = response.headers.get("content-encoding", "identity").lower() != "identity"
                        body = bytearray()
                        if not limited:
                            async for chunk in response.aiter_raw(chunk_size=8192):
                                body.extend(chunk)
                                if len(body) > 262144:
                                    limited = True
                                    break
                        response_headers = httpx.Headers(response.headers)
                        if limited:
                            response_headers.pop("content-encoding", None)
                        return parser_response(response.status_code, headers=response_headers,
                                              content=b"" if limited else bytes(body), request=response.request,
                                              extensions={"wag_response_limited": limited})
            except httpx.TimeoutException:
                raise package.EngineFailure("timeout") from None
            except httpx.HTTPError:
                raise package.EngineFailure("error") from None

        return context.run_async(exchange, self.loop)


def sample_record(item, arm, status, **details):
    return {**item, "arm": arm, "status": status, "reserved": False, "attempted": False, **details}


def attempt_arm(store, runtime, transport, request, arm, deadline):
    value = store.run_engine(
        runtime.entry["name"], caller="probe", deadline_mono=deadline,
        build=lambda: request,
        send=lambda context, built: transport.send(context, built, runtime, arm),
        parse=lambda response: runtime.parse(response, request),
    )
    if isinstance(value, runtime.package.Refusal):
        unknown = value.reason in ("unfinished_attempt", "storage_error", "clock_error")
        return {"status": value.reason, "refused": True, "reserved": None if unknown else False,
                "attempted": None if unknown else False}
    attempted = None if value.connection_attempts is None else bool(value.connection_attempts)
    return {"status": value.outcome, "reserved": bool(value.reservations), "attempted": attempted,
            "reservations": value.reservations, "connection_attempts": value.connection_attempts,
            "http_attempts": value.http_attempts, "elapsed": value.elapsed_s,
            "deadline_exceeded": value.deadline_exceeded, "result_count": value.result_count}


def run_probe(plan, runtimes, store, transport, report):
    stopped, abort = set(), False
    for index, item in enumerate(plan):
        name = item["engine"]
        runtime = runtimes.get(name)
        build_elapsed = 0
        status = "aborted" if abort else "cooldown" if name in stopped else "disabled" if runtime is None else None
        request = None
        if status is None:
            started = time.monotonic()
            report("build", index, started + ARM_SECONDS)
            try:
                if "query_id" in item:
                    request = runtime.build(item["case"], query_id=item["query_id"])
                else:
                    request = runtime.build(item["case"])
            except ProbeError as error:
                status = error.code if error.code in ("unsupported_category", "unsupported_time_range") else "runtime_error"
            except Exception:
                status = "runtime_error"
            build_elapsed = time.monotonic() - started
        for arm in ("direct", "proxy"):
            result = {"status": "cooldown" if name in stopped else "aborted" if abort else status}
            if result["status"] is None:
                deadline = time.monotonic() + ARM_SECONDS - build_elapsed
                report("arm", index, arm, deadline)
                started_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                result = attempt_arm(store, runtime, transport, copy.deepcopy(request), arm, deadline)
                result["started_at"] = started_at
                if result.get("elapsed") is not None:
                    result["elapsed"] += build_elapsed
                if result["status"] in PAUSE_OUTCOMES:
                    stopped.add(name)
                    abort = True
                if result.pop("refused", False) or result["status"] in (
                        "interrupted", "runtime_error", "unfinished_attempt", "storage_error", "clock_error",
                        "helper_refused", "request_refused", "protocol_retry_refused", "redirect_refused"):
                    abort = True
                abort = abort or result.get("deadline_exceeded", False) or result["attempted"] is None
            report("result", sample_record(item, arm, result.pop("status"), **result))


def summarize(plan, samples, status=None, provenance=None, *, mode="live"):
    known = {(sample["engine"], sample["case"], sample["sample"], sample["arm"]) for sample in samples}
    samples.extend(sample_record(item, arm, status or "aborted")
                   for item in plan for arm in ("direct", "proxy")
                   if (item["engine"], item["case"], item["sample"], arm) not in known)
    report = {"schema": "wag.route-probe.v1", "mode": mode,
              "counts": {"planned": len(samples), "reserved": sum(s["reserved"] is True for s in samples),
                         "actual_attempted": sum(s["attempted"] is True for s in samples),
                         "skipped": sum(s["attempted"] is False for s in samples),
                         "unknown": sum(s["attempted"] is None for s in samples)},
              "samples": samples, "partial": any(s["status"] not in ("ok", "empty") for s in samples),
              "limitations": ["single-parser-not-production-processor", "no-publisher-date-proof"]}
    if status is not None:
        report["status"] = status
    if provenance is not None:
        report["provenance"] = provenance
    if len(plan) == 1 and "query_id" in plan[0]:
        report["corpus_sha256"] = BASELINE_CORPUS_SHA256
    return report


def isolate_worker_descriptors(reader, writer):
    # fork() copies even close-on-exec descriptors. The worker opens its own
    # store, so it must not keep the caller's lock alive after the caller exits.
    reader.close()
    report_fd = writer.fileno()
    # The pipe is the only output channel. Even stdin may be a redirected file.
    sink = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        if fd != sink:
            os.dup2(sink, fd, inheritable=False)
    for name in os.listdir("/proc/self/fd"):
        fd = int(name)
        if fd <= 2 or fd == report_fd:
            continue
        try:
            os.close(fd)
        except OSError as error:
            # listdir's own directory descriptor is already closed.
            if error.errno != errno.EBADF:
                raise


def probe_worker(writer, args, plan, *, fixture_root=None):
    logging.disable(logging.CRITICAL)

    def report(*message):
        writer.send_bytes(json.dumps(message, allow_nan=False).encode())

    adapter = load_adapter()
    try:
        if any(name == "searx" or name.startswith("searx.") for name in sys.modules):
            raise ProbeError("runtime_contaminated")
        package, manifest, root, mode = adapter.load_package(SimpleNamespace(
            manifest=args.manifest, root=str(fixture_root or adapter.PRODUCTION_ROOT), synthetic=fixture_root is not None),
            manifest_digest=args.manifest_digest)
        store = package.open_store(root, manifest=manifest, mode=mode)
        if isinstance(store, package.Refusal):
            raise ProbeError(store.reason)
        settings = read_input(isolated_path(args.settings, args.isolated_dir))
        template = read_input(Path(__file__).resolve().parents[1] / "config/searxng/cn-routing-candidate.yml")
        generate_candidate(settings, template)
        entries = {entry["name"]: entry for entry in settings["engines"]}
        proxies = read_input(isolated_path(args.proxy_map, args.isolated_dir))
        with native_settings(manifest), open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
            runtimes = {}
            for name in ENGINE_MODULES:
                entry = entries.get(name)
                if entry and not entry.get("disabled", True) and not entry.get("inactive", False):
                    runtimes[name] = load_engine(package, manifest, entry)
            with OneSendTransport(proxies).runtime() as transport:
                report("ready", {name: runtime.provenance for name, runtime in runtimes.items()})
                run_probe(plan, runtimes, store, transport, report)
        report("done")
    except (ImportError, SystemExit):
        report("error", "runtime_unavailable")
    except adapter.AdapterError as error:
        report("error", error.reason)
    except ProbeError as error:
        report("error", error.code)
    except (Exception, KeyboardInterrupt):
        report("error", "runtime_error")
    finally:
        writer.close()


def watch_probe(args, plan, *, fixture_root=None):
    mode = "synthetic" if fixture_root is not None else "live"
    if threading.active_count() != 1 or "wag_protection" in sys.modules:
        return summarize(plan, [], "runtime_contaminated", mode=mode)
    reader, writer = multiprocessing.Pipe(duplex=False)
    child = None
    samples, current, status, provenance = [], None, None, None
    deadline = time.monotonic() + PREFLIGHT_SECONDS
    try:
        # A caller may have closed multiple standard streams. Never let
        # normal stdout/stderr writes become framed worker reports.
        if writer.fileno() <= 2:
            return summarize(plan, [], "runtime_contaminated", mode=mode)
        child = os.fork()
        if child == 0:
            try:
                try:
                    isolate_worker_descriptors(reader, writer)
                except (OSError, ValueError):
                    writer.send_bytes(b'["error","runtime_contaminated"]')
                else:
                    probe_worker(writer, args, plan, fixture_root=fixture_root)
            finally:
                os._exit(0)
        writer.close()
        while reader.poll(max(0, deadline - time.monotonic())):
            type_, *args = json.loads(reader.recv_bytes(MAX_MESSAGE))
            if type_ == "ready":
                provenance, = args
            elif type_ == "build":
                _, deadline = args
            elif type_ == "arm":
                index, arm, deadline = args
                current = (index, arm)
            elif type_ == "result":
                result, = args
                samples.append(result)
                current = None
            elif type_ == "done":
                break
            elif type_ == "error":
                status, = args
                break
        else:
            status = "timeout"
    except KeyboardInterrupt:
        status = "interrupted"
    except (EOFError, OSError, ValueError):
        status = "runtime_error"
    finally:
        if child and not stop_worker(child):
            status = "unfinished_attempt"
        reader.close()
        writer.close()
    if current is not None:
        index, arm = current
        samples.append({**sample_record(plan[index], arm, "unfinished_attempt"),
                        "reserved": None, "attempted": None})
        status = "unfinished_attempt"
    return summarize(plan, samples, status, provenance, mode=mode)


def stop_worker(pid):
    # A stuck child must neither hold up CLI exit nor be reported as stopped.
    try:
        if os.waitpid(pid, os.WNOHANG)[0]:
            return True
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        deadline = time.monotonic() + 0.2
        while time.monotonic() < deadline:
            if os.waitpid(pid, os.WNOHANG)[0]:
                return True
            time.sleep(0.01)
    except OSError:
        return False
    return False


class SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise ProbeError("arguments_invalid")


def isolated_path(path, folder):
    target, root = Path(path).absolute(), Path(folder).resolve()
    if (root in (Path("/"), Path("/etc"), Path("/opt"), Path("/var/lib"))
            or root.is_relative_to("/etc") or root.is_relative_to("/var/lib")
            or not root.is_dir() or not target.resolve().is_relative_to(root)
            or any(p.is_symlink() for p in (target, *target.parents))):
        raise ProbeError("isolated_path_invalid")
    return target


def read_input(path):
    import yaml
    if not path.is_file() or path.stat().st_size > 1048576:
        raise ProbeError("input_invalid")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def reviewed_queries(raw):
    # Git checkouts on Windows may add carriage returns without changing the reviewed data.
    normalized = raw.replace(b"\r\n", b"\n")
    if hashlib.sha256(normalized).hexdigest() != BASELINE_CORPUS_SHA256:
        raise ProbeError("baseline_corpus_mismatch")
    return json.loads(normalized)["queries"]


def corpus_query(query_id):
    raw = (Path(__file__).resolve().parents[1] / BASELINE_CORPUS).read_bytes()
    for row in reviewed_queries(raw):
        if row["id"] == query_id:
            return row
    raise ProbeError("baseline_query_invalid")


def corpus_pair(engine, query_id):
    row = corpus_query(query_id)
    if engine not in ENGINE_MODULES:
        raise ProbeError("baseline_engine_invalid")
    if row["type"] == "strict_day":
        raise ProbeError("unsupported_historical_date")
    return [{"engine": engine, "case": row["type"], "sample": 1, "query_id": query_id}]


def baseline_plan(raw, selected):
    queries = reviewed_queries(raw)
    known_ids = {row["id"] for row in queries}
    if len(set(selected)) != len(selected) or set(selected) - known_ids:
        raise ProbeError("baseline_query_invalid")
    included = set(selected) or known_ids
    rows = []
    for row in queries:
        if row["id"] not in included:
            continue
        query_type = row["type"]
        historical = query_type == "strict_day"
        day = date.fromisoformat(row["query"].rsplit(" ", 1)[1]).isoformat() if historical else None
        rows.append({"id": row["id"], "type": query_type, "native_case": None if historical else query_type,
                     "reference_date": day, "requires_publisher_proof": historical})
    native_query_count = sum(row["native_case"] is not None for row in rows)
    # A direct GET and a proxy CONNECT plus GET require three reservations per pair.
    ceiling_per_engine = 3 * native_query_count
    return {"schema": "wag.route-probe.baseline-plan.v1", "mode": "offline",
            "corpus_sha256": BASELINE_CORPUS_SHA256, "corpus_bytes_sha256": hashlib.sha256(raw).hexdigest(),
            "engines": list(ENGINE_MODULES), "arms": ["direct", "proxy"], "queries": rows,
            "coverage": {"selected": len(rows), "native_category_queries": native_query_count,
                         "historical_date_queries": len(rows) - native_query_count},
            "design_reservation_ceiling": {"per_engine": ceiling_per_engine,
                                           "total": ceiling_per_engine * len(ENGINE_MODULES)}}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ["init-ledger"] or "--initialize" in argv:
        print(json.dumps({"status": "initialization_refused", "partial": True,
                          "action": "use_controlled_wag_protection_migration"}))
        return 2
    parser = SafeArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True, parser_class=SafeArgumentParser)
    offline = commands.add_parser("baseline-plan", help="describe the reviewed baseline corpus without network")
    offline.add_argument("--query-id", action="append", default=[])
    for command in ("candidate", "probe"):
        sub = commands.add_parser(command)
        sub.add_argument("--isolated-dir", required=True)
        sub.add_argument("--settings", required=True)
        sub.add_argument("--output")
        if command == "candidate":
            sub.add_argument("--proposal", help="validate an existing generated proposal against this input")
        else:
            sub.add_argument("--manifest", required=True)
            sub.add_argument("--manifest-digest", required=True, help="SHA-256 of the approved A manifest file")
            sub.add_argument("--proxy-map", required=True)
            sub.add_argument("--samples", type=int, choices=(1, 2, 3))
            sub.add_argument("--baseline-pair", nargs=2, metavar=("ENGINE", "QUERY_ID"), action="append")
            sub.add_argument("--news-day", action="store_true")
            sub.add_argument("--authorized-live", action="store_true", required=True)
    args = parser.parse_args(argv)
    if args.command == "baseline-plan":
        corpus = Path(__file__).resolve().parents[1] / BASELINE_CORPUS
        return emit_report(baseline_plan(corpus.read_bytes(), args.query_id))
    output = isolated_path(args.output, args.isolated_dir) if args.output else None
    if output and output.exists():
        raise ProbeError("output_exists")
    if args.command == "candidate":
        try:
            settings = read_input(isolated_path(args.settings, args.isolated_dir))
            template = read_input(Path(__file__).resolve().parents[1] / "config/searxng/cn-routing-candidate.yml")
            proposal = generate_candidate(settings, template)
            if args.proposal:
                proposal = read_input(isolated_path(args.proposal, args.isolated_dir))
            validate_candidate(settings, proposal, template)
            return emit_report(proposal, output)
        except ProbeError as error:
            return emit_preflight_error(error.code, output)
        except Exception:
            return emit_preflight_error("input_or_storage_error", output)

    if args.baseline_pair:
        if len(args.baseline_pair) != 1 or args.samples is not None or args.news_day:
            return emit_preflight_error("arguments_invalid", output)
        try:
            plan = corpus_pair(*args.baseline_pair[0])
        except ProbeError as error:
            return emit_preflight_error(error.code, output)
        except Exception:
            return emit_preflight_error("input_or_storage_error", output)
    else:
        cases = tuple(CASES) if args.news_day else ("general", "news", "day")
        plan = [{"engine": name, "case": case, "sample": sample} for name in ENGINE_MODULES
                for case in cases for sample in range(1, (args.samples or 1) + 1)]
    if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode):
        report = summarize(plan, [], "unsafe_interpreter")
    elif not sys.platform.startswith("linux"):
        report = summarize(plan, [], "runtime_unavailable")
    else:
        report = watch_probe(args, plan)
    exit_code = emit_report(report, output)
    return exit_code or (2 if report.get("status") else 0)


def emit_report(report, output=None):
    encoded = json.dumps(report, ensure_ascii=False, sort_keys=True) + "\n"
    if output:
        try:
            with output.open("x", encoding="utf-8") as target:
                target.write(encoded)
            return 0
        except (Exception, KeyboardInterrupt):
            report = {**report, "partial": True, "report_status": "output_error"}
            print(json.dumps(report, ensure_ascii=False, sort_keys=True))
            return 2
    print(encoded, end="")
    return 0


def emit_preflight_error(code, output=None):
    """Persist a failure that occurs before any worker or sender is started."""
    status = emit_report({"status": code, "partial": True}, output)
    return status or 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ProbeError as error:
        print(json.dumps({"status": error.code, "partial": True}))
        sys.exit(2)
    except KeyboardInterrupt:
        print(json.dumps({"status": "interrupted", "partial": True}))
        sys.exit(2)
    except Exception:
        print(json.dumps({"status": "input_or_storage_error", "partial": True}))
        sys.exit(2)
