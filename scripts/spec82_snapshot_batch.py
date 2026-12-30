"""Private, content-addressed snapshots for an explicitly admitted discovery run."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from urllib.parse import urlsplit


MAX_HTML_BYTES = 1048576


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate configuration field")
    return fields


def read_policy(path, catalog, *, origin=None, catalog_sha256=None):
    try:
        content = Path(path).read_bytes()
        data = json.loads(content, object_pairs_hook=unique_fields)
        routes = data["routes"]
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        raise ValueError("invalid snapshot source policy") from None
    for key, value in (("origin", origin), ("catalog_sha256", catalog_sha256)):
        if key in data and (value is None or data[key] != value):
            raise ValueError("source policy binding mismatch")
    catalog_routes = {row["route"] for row in catalog}
    def valid_route_key(route):
        if not isinstance(route, str):
            return False
        if route.startswith("/"):
            return not (route.startswith("//") or any(char in route for char in "?#\\\r\n"))
        try:
            parsed = urlsplit(route)
            return (parsed.scheme == "https" and bool(parsed.hostname)
                    and not parsed.username and not parsed.password
                    and parsed.query == "" and parsed.fragment == ""
                    and parsed.port in {None, 443} and parsed.path.startswith("/"))
        except ValueError:
            return False

    if (type(data.get("version")) is not int or data["version"] != 1
            or not isinstance(routes, dict) or not routes
            or any(not valid_route_key(route) for route in routes)
            or routes.keys() - catalog_routes
            or any(not isinstance(entry, dict) for entry in routes.values())):
        raise ValueError("invalid snapshot source policy")
    required = {"source_id", "publisher", "tier", "host"}
    if any(not required.issubset(entry) for entry in routes.values()):
        raise ValueError("invalid snapshot source policy")
    if any(entry.get("robots_terms_approved") is not True for entry in routes.values()):
        raise ValueError("publisher not approved")
    if ("rsshub_transport" in data or "rsshub_article_limit" in data
            or (any("rsshub_transport" in entry for entry in routes.values())
                and data.keys() - {"version", "routes", "origin", "catalog_sha256"})):
        raise ValueError("invalid RSSHub source policy")
    try:
        sources = validate_source_identities(routes)
    except (KeyError, TypeError, ValueError):
        raise ValueError("invalid snapshot source policy") from None
    return routes, sources, hashlib.sha256(content).hexdigest()


def validate_source_identities(routes):
    sources = {}
    publishers = {}
    for entry in routes.values():
        source = entry["source_id"]
        publisher, tier = entry["publisher"], entry["tier"]
        host = entry["host"]
        selectors = [entry.get("body_selector", "article, main")]
        selectors.extend(entry[key] for key in ("title_selector", "cluster_title_selector") if key in entry)
        if (not all(isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,96}", value)
                    for value in (source, publisher))
                or tier not in {"T1", "T2", "T3", "T4", "T5"} or source in sources
                or (publisher in publishers and publishers[publisher] != tier)
                or not isinstance(host, str) or len(host) > 253
                or not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host)
                or any(not isinstance(selector, str) or not 1 <= len(selector) <= 160 for selector in selectors)):
            raise ValueError("invalid snapshot source identity")
        sources[source] = {"publisher": publisher, "tier": tier}
        publishers[publisher] = tier
    return sources


def permitted(url, entry):
    parsed = urlsplit(url)
    return parsed.scheme == "https" and parsed.hostname == entry["host"]


def private_directory(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError("snapshot handoff directory must be private")


def publish(path, payload):
    fd, temporary = tempfile.mkstemp(prefix=".snapshot-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(temporary).unlink(missing_ok=True)


class SnapshotBatch:
    def __init__(self, artifact, routes, sources):
        if os.name != "posix":
            raise ValueError("snapshot handoff requires a private POSIX spool")
        private_directory(artifact.parent)
        self.artifact = artifact
        self.paths = artifact.parent / (artifact.stem + "-snapshots")
        self.paths.mkdir(mode=0o700, exist_ok=True)
        private_directory(self.paths)
        self.routes = routes
        self.sources = sources

    def snapshot_path(self, sha256):
        if not re.fullmatch(r"[a-f0-9]{64}", sha256):
            raise ValueError("invalid snapshot digest")
        return self.paths / (sha256 + ".html")

    def save(self, response):
        payload = response["body"]
        path = self.snapshot_path(response["sha256"])
        if len(payload) > MAX_HTML_BYTES or hashlib.sha256(payload).hexdigest() != response["sha256"]:
            raise ValueError("snapshot digest mismatch")
        if path.exists() or path.is_symlink():
            self.read(response["sha256"])
        else:
            publish(path, payload)

    def read(self, sha256):
        path = self.snapshot_path(sha256)
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
                raise ValueError("snapshot file must be private")
            payload = stream.read(MAX_HTML_BYTES + 1)
        if len(payload) > MAX_HTML_BYTES or hashlib.sha256(payload).hexdigest() != sha256:
            raise ValueError("snapshot digest mismatch")
        return payload.decode("utf-8-sig")

    def export(self, events, article):
        pages = {event["id"]: event for event in events if event["type"] == "page"}
        documents = {}
        for sample in events:
            if sample["type"] != "sample":
                continue
            source = self.routes[sample["route"]]
            page = pages[sample["page_id"]]
            final = page.get("final_url")
            evidence = page.get("evidence") or {}
            canonical = evidence.get("evidence_url")
            if (page["status"] != "ok" or evidence.get("reason") == "mismatched_evidence_url"
                    or not final or not permitted(final, source) or not canonical or not permitted(canonical, source)
                    or canonical in documents):
                continue
            sha256 = page["sha256"]
            content = article(self.read(sha256), final, source)
            if content is None:
                continue
            documents[canonical] = {
                "document_id": hashlib.sha256(canonical.encode()).hexdigest(),
                "canonical_url": canonical, "page_url": final, "source_id": source["source_id"],
                "registered_publisher": source["publisher"],
                "source_tier": source["tier"], "route": sample["route"], "sha256": sha256,
                "retrieved_at": page["retrieved_at"], "snapshot": self.snapshot_path(sha256).relative_to(self.artifact.parent).as_posix(),
                "title": content["title"], "body": content["body"],
            }
            if "cluster_title" in content:
                documents[canonical]["cluster_title"] = content["cluster_title"]
        manifest = self.artifact.with_suffix(".batch.json")
        registry = self.artifact.with_suffix(".publishers.json")
        publish(registry, json.dumps(self.sources, ensure_ascii=False, sort_keys=True).encode())
        payload = json.dumps({"version": 1, "documents": list(documents.values())}, ensure_ascii=False, sort_keys=True).encode()
        publish(manifest, payload)
        return {"manifest": manifest.name, "publishers": registry.name,
                "manifest_sha256": hashlib.sha256(payload).hexdigest(), "documents": len(documents)}
