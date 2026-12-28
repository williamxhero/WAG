"""Shared SPEC82 SQLite index and page-evidence bridge."""
import json
import re
import sqlite3
import subprocess
from difflib import SequenceMatcher
from time import perf_counter
from datetime import date, datetime, timedelta, timezone
from itertools import zip_longest
from pathlib import Path
from urllib.parse import unquote, urlsplit


SOURCE = Path(__file__).resolve().parents[1]
SOURCE_GATEWAY = SOURCE / "gateway"
SOURCE_LAYOUT = (SOURCE_GATEWAY / "spec82-index-evidence.mjs").is_file()
GATEWAY = SOURCE_GATEWAY if SOURCE_LAYOUT else SOURCE / "runtime/gateway"
NODE = "node" if SOURCE_LAYOUT else str(SOURCE / "runtime/node/bin/node")
BRIDGE = GATEWAY / "spec82-index-evidence.mjs"
RETAINED_FIELDS = ("title", "cluster_title", "body", "html", "source_id", "source_name", "source_tier", "route",
                   "registered_publisher",
                   "language", "cluster_id", "cluster_role", "auxiliary", "date_case", "expected_date_status",
                   "snapshot_sha256")
ASCII_STOP_WORDS = frozenset(
    "about after all also an and are as at be been by can could did do does for from had has have how "
    "in into is it its may of on or our should than that the their them then there these this those to "
    "was were what when where which who will with would you your".split()
)
RELEASE_VERSION = re.compile(
    r"(?<![a-z0-9.+])(?:v?\d+\.\d+(?:\.\d+)?(?:-[a-z0-9-]+(?:\.[a-z0-9-]+)*)?"
    r"(?:\+[a-z0-9-]+(?:\.[a-z0-9-]+)*)?|\d{8})(?![a-z0-9.+-])",
    re.I,
)
GITHUB_TAG_PATH = re.compile(r"/([a-zA-Z0-9_.-]+)/([a-zA-Z0-9_.-]+)/releases/tag/([^/]+)")
GITHUB_TAG_URL = re.compile(r"https://github\.com(/[^\s?#<>()]+)", re.I)
PORTAL_INTENT = re.compile(r"官方网站|官方入口|办事门户|网站首页|官网")
PORTAL_SHORT_NAME = re.compile(
    r"([㐀-鿿]{4,9}?)(?:官方网站|官方入口|官网)"
    r"(?:\s*(?:[和与及]\s*)?(?:政策|办事|政务服务|公共服务)?(?:入口|首页|网址|地址)"
    r"|\s*(?:在)?(?:哪里|哪裡|哪裏)|\s*(?:怎么进入|如何访问))?\s*[?？。]?"
)
PUBLICATION_CHANNEL = re.compile(r"(?:科研|学术|研究|政策)?(?:新闻|成果|公告|公报|文件)原始发布(?:在)?(?:哪里|哪裡|哪裏)[?？。]?$")
PORTAL_ENGLISH_INTENT = re.compile(
    r"\bofficial (?:(?:[a-z]+ ){0,5}(?:web\s?site|homepage|portal)|data and releases)\b", re.I,
)
PORTAL_LABEL = re.compile(r"官方网站|政府门户网站|政府网站|官方入口|网站首页|办事门户|官网|官方|门户|首页|中国国家")
PORTAL_PATH = re.compile(r"/(?:(?:[a-z]{2}(?:-[a-z]{2})?|web)/)?(?:index\.[a-z]+)?$", re.I)
PORTAL_WORDS = ASCII_STOP_WORDS | {"official", "website", "homepage", "home", "portal", "welcome"}
AGENCY_INFORMATION = re.compile(r"([a-z]{2,12}) official ([a-z]+(?:[ -][a-z]+){0,7}) information[.?!]?", re.I | re.ASCII)
DOCUMENT_DIRECTORY = re.compile(
    r"([㐀-鿿]{2,24}?)(?:发布|公布|印发)的([㐀-鿿]{2,16}?)[和与及、]([㐀-鿿]{2,16}?)"
    r"(?:(?:到|在)?(?:哪里|哪儿)|怎么|如何)查[看询]?到?原文[?？。]?"
)


def matches_portal_hints(row, url, agency, directory):
    hints = json.loads(row["portal_hints"] or "{}")
    if agency:
        name = agency[1].lower()
        topics = ascii_words(agency[2]) - {"and", "of", "the", "on", "for", name}
        return (url.path == "/" and name in url.hostname.split(".") and row["title"].strip().lower() == name
                and (row["site_name"] or "").strip().lower() == name and bool(topics)
                and topics <= ascii_words(hints.get("description", "")))
    authority, first, second = directory.groups()
    if first in second or second in first or not any(term in row["title"] for term in (first, second)):
        return False
    labels = set(hints.get("labels", []))

    def entries(topic, prefixes):
        return labels & {prefix + topic + suffix for prefix in prefixes
                         for suffix in ("库", "文件库", "汇编", "目录")}

    for named, other in ((first, second), (second, first)):
        named_entries = entries(named, (authority,))
        other_entries = entries(other, ("", authority, "国家", "地区", "地方", "全国"))
        if any(a != b for a in named_entries for b in other_entries):
            return True
    return False


def bridge(operation, records, now, window="rolling_24h"):
    result = subprocess.run([NODE, str(BRIDGE)], input=json.dumps({
        "operation": operation, "records": records, "now": now, "window": window,
    }, ensure_ascii=False), capture_output=True, text=True, encoding="utf-8", check=True, timeout=60)
    return json.loads(result.stdout)


CALENDAR_ZONE = timezone(timedelta(hours=8))


def instant(value):
    # fromisoformat accepts arbitrary date/time separators and normalizes
    # overflowing offset minutes. Neither is valid publisher or capture evidence.
    if not isinstance(value, str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?"
            r"(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):?[0-5][0-9])", value):
        return None
    try:
        parsed = datetime.fromisoformat(value.upper())
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else None
    except (ValueError, OverflowError):
        return None


def publication_in_window(row, window, evaluated_at):
    published_on = row.get("published_on")
    if not isinstance(published_on, str):
        return False
    try:
        civil_date = date.fromisoformat(published_on)
    except ValueError:
        return False
    if civil_date.isoformat() != published_on:
        return False
    local = evaluated_at.astimezone(CALENDAR_ZONE)
    if row.get("precision") == "day":
        return window == "calendar_today" and row.get("published_at") is None and civil_date == local.date()
    published = instant(row.get("published_at"))
    # temporalValue derives an instant's published_on from its UTC ISO string.
    # The UTC+8 calendar boundary applies only to window membership.
    if row.get("precision") != "instant" or published is None or civil_date != published.date():
        return False
    start = (evaluated_at - timedelta(days=1) if window == "rolling_24h"
             else local.replace(hour=0, minute=0, second=0, microsecond=0))
    return start <= published <= evaluated_at


def clock(value):
    parsed = instant(value)
    if parsed is None:
        raise ValueError("clock requires a valid timestamp with timezone")
    return parsed


def timestamp(value):
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def pretokenize(text):
    # Demonstration only: Han codepoints and contiguous ASCII words, no linguistic segmentation.
    return " ".join(re.findall(r"[㐀-鿿]|[A-Za-z0-9]+", text))


def interleave(ranked):
    expanded = {}
    for rank in zip_longest(*ranked):
        for row in rank:
            if row is not None:
                expanded.setdefault(row["document_id"], row)
                if len(expanded) == 20:
                    return list(expanded.values())
    return list(expanded.values())


def han_bigrams(text):
    phrases = {}
    for span in re.finditer(r"[㐀-鿿]+", text):
        run = span.group()
        for index in range(len(run) - 1):
            phrases.setdefault(run[index:index + 2], span.start() + index)
    return phrases


def ascii_words(text):
    return set(re.findall(r"[A-Za-z0-9]+", text.lower()))


def field_terms(text):
    terms = {}
    for span in re.finditer(r"[㐀-鿿]+|[A-Za-z0-9]+", text.lower()):
        value = span.group()
        if value.isascii():
            if len(value) >= 2 and not value.isdigit() and value not in ASCII_STOP_WORDS:
                terms.setdefault(value, span.span())
            continue
        for position in range(len(value) - 1):
            for size in range(2, min(4, len(value) - position) + 1):
                start = span.start() + position
                terms.setdefault(value[position:position + size], (start, start + size))
    return terms


def supports_field_query(terms, ascii_terms, title, body):
    minimum = max(2, (len(terms) + 1) // 2) if all(term.isascii() for term in terms) else 2
    positions = [position for term, position in terms.items()
                 if (term in ascii_terms if term.isascii() else term in title or term in body)]
    return len(positions) >= minimum and min(end for _, end in positions) <= max(start for start, _ in positions)


def release_version(value):
    return value[1:] if value[:1].lower() == "v" else value


def mentions_project(text, slug):
    words = re.findall(r"[a-z0-9]+", slug.lower())
    if not words:
        return False
    phrase = r"[-_.\s]+".join(words)
    return bool(re.search(rf"(?<![a-z0-9]){phrase}(?![a-z0-9])", text, re.I))


def portal_identity_score(query, title, hostname):
    query_han = re.findall(r"[㐀-鿿]{4,}", PORTAL_LABEL.sub(" ", query))
    title_han = re.findall(r"[㐀-鿿]{4,}", PORTAL_LABEL.sub(" ", title))
    han_score = max((SequenceMatcher(None, left, right, autojunk=False).find_longest_match().size
                     for left in query_han for right in title_han), default=0)
    terms = " ".join(word for word in re.findall(r"[a-z0-9]+", query.lower()) if word not in PORTAL_WORDS)
    scores = [han_score] if han_score >= 4 else []
    for part in re.split(r"[|·—:<>]", title):
        without_acronym = re.sub(r"\s+\([A-Z][A-Z0-9]{1,7}\)\s*$", "", part)
        for label in {part, without_acronym}:
            name = [word for word in re.findall(r"[a-z0-9]+", label.lower()) if word not in PORTAL_WORDS]
            if len(name) >= 2 or (len(name) == 1 and len(name[0]) >= 4 and name[0] in hostname.split(".")):
                if f" {' '.join(name)} " in f" {terms} ":
                    scores.append(3 * len(name) + 1)
    return max(scores, default=0)


RELEASE_INTENT_SUFFIX = r"(?:的?官方仓库)?(?:(?:发版|发布|版本|更新|预编译)(?:记录|说明|公告|内容|产物)?)?"


def matched_projects(text, projects):
    # A Han name may run directly into a release intent. Keep the full name
    # when a shorter alias occupies part of the same phrase (Tool / Tool Kit).
    text = re.sub(r"https?://\S+", " ", text.lower())
    # An intervening version leaves several spaces between project and owner.
    text = " ".join(RELEASE_VERSION.sub(" ", text).split())
    spans = []
    for name, target in projects.items():
        if name not in text:
            continue
        pattern = rf"(?<![\w./-]){re.escape(name)}(?={RELEASE_INTENT_SUFFIX}(?![\w./-]))"
        spans.extend((match.start(), match.end(), target) for match in re.finditer(pattern, text))
    projects_found = set()
    last_end = -1
    for _, end, target in sorted(spans, key=lambda span: (span[0], -span[1])):
        if end > last_end:
            projects_found.add(target)
            last_end = end
    return projects_found


def github_release_request(text, projects=None):
    """Return an exact version lookup only for an explicit GitHub release query."""
    if len(text) > 256:
        return None
    github = "github" in ascii_words(text)
    if not github and (not projects or "官方仓库" not in text or "/" in text
                       or ascii_words(text) & {"gitee", "gitlab", "bitbucket", "codeberg"}):
        return None
    linked_tags = {tag.groups() for path in GITHUB_TAG_URL.findall(text)
                   if (tag := GITHUB_TAG_PATH.fullmatch(unquote(path)))}
    if linked_tags:
        if len(linked_tags) != 1:
            return None
        (owner, repo, tag), = linked_tags
        return tag, (owner.lower(), repo.lower()), True
    if not re.search(r"(?<![a-z])(?:releases?|changelog|tags?|version)(?![a-z])|发版|发布|版本|更新|预编译", text, re.I):
        return None
    repo = re.search(r"github\.com/([a-z0-9_.-]+)/([a-z0-9_.-]+)", text, re.I) or re.search(
        r"(?<![a-z0-9_./-])([a-z0-9_.-]+)/([a-z0-9_.-]+)(?![a-z0-9_./-])", text, re.I,
    )
    repository = tuple(part.lower() for part in repo.groups()) if repo else None
    # A project slug can itself end in a version. Only parse tag text outside it.
    version_text = text[:repo.start()] + " " + text[repo.end():] if repo else text
    versions = set(RELEASE_VERSION.findall(version_text))
    if len(versions) != 1:
        return None
    version, = versions
    if version.isdigit():
        try:
            date.fromisoformat(version)
        except ValueError:
            return None
    # Match only curated project names in the original query. In particular,
    # expanding a phrase must never replace a caller's owner, tag or version.
    if projects and not repository:
        matches = matched_projects(text, projects)
        if len(matches) > 1:
            return ()
        if matches:
            repository = matches.pop()
    if not github and not repository:
        return None
    if repository:
        tag = rf"(?<![a-zA-Z0-9_.-])[a-zA-Z0-9_.-]+-{re.escape(version)}(?![a-zA-Z0-9_.+-])"
        prefixed = set(re.findall(tag, version_text))
        if len(prefixed) > 1:
            return ()
        if prefixed:
            return prefixed.pop(), repository, True
    return version, repository, False


class PublisherRegistryError(ValueError):
    """A batch or retained source disagrees with the configured registry."""


def validate_publishers(registry):
    if not isinstance(registry, dict) or not registry:
        raise PublisherRegistryError("missing publisher registry")
    tiers = {}
    for source, entry in registry.items():
        if not source or not isinstance(entry, dict) or entry.get("tier") not in ("T1", "T2", "T3", "T4", "T5"):
            raise PublisherRegistryError("invalid publisher entry")
        name = entry.get("publisher")
        if not isinstance(name, str) or not name or name != name.strip() or tiers.setdefault(name, entry["tier"]) != entry["tier"]:
            raise PublisherRegistryError("invalid publisher identity")


def check_source(registry, source, tier, publisher):
    registered = registry.get(source)
    if not registered or registered["tier"] != tier or registered["publisher"] != publisher:
        raise PublisherRegistryError("index source disagrees with publisher registry")


def validate_document(document):
    if "registered_publisher" in document:
        publisher = document["registered_publisher"]
        if not isinstance(publisher, str) or not publisher or publisher != publisher.strip():
            raise ValueError("invalid registered publisher")
    if any(not isinstance(document.get(field), str) or not document[field].strip()
           for field in ("document_id", "title", "source_id", "source_tier")):
        raise ValueError("invalid document fields")
    if not isinstance(document.get("body"), str):
        raise ValueError("invalid document body")
    if not isinstance(document.get("html"), str):
        raise ValueError("synthetic HTML required")
    if "cluster_title" in document:
        title = document["cluster_title"]
        if not isinstance(title, str) or not title.strip() or len(title) > 300:
            raise ValueError("invalid cluster title")
    for field in ("canonical_url", "page_url"):
        if field not in document and field == "page_url":
            continue
        address = document.get(field)
        if not isinstance(address, str):
            raise ValueError("invalid document URL")
        url = urlsplit(address)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
            raise ValueError("invalid document URL")
    for value in document.values():
        if isinstance(value, str):
            value.encode("utf-8")


class OfflineIndex:
    def __init__(self, path, arm="raw", *, read_only=False):
        if arm not in {"raw", "pretokenized"}:
            raise ValueError("unknown arm")
        self.arm = arm
        location = Path(path).resolve().as_uri() + "?mode=ro" if read_only else path
        self.db = sqlite3.connect(location, uri=read_only)
        self.db.row_factory = sqlite3.Row
        try:
            if read_only:
                stored = self.db.execute("SELECT arm FROM metadata").fetchone()
                if not stored or stored[0] != arm:
                    raise ValueError("database arm mismatch")
                return
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS metadata (arm TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS documents (
                    document_id TEXT PRIMARY KEY, canonical_url TEXT UNIQUE NOT NULL,
                    payload TEXT NOT NULL, expires_at TEXT NOT NULL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
                    document_id UNINDEXED, title, body, tokenize='unicode61'
                );
            """)
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                stored = self.db.execute("SELECT arm FROM metadata").fetchone()
                if stored and stored[0] != arm:
                    raise ValueError("database arm mismatch")
                if not stored:
                    self.db.execute("INSERT INTO metadata VALUES (?)", (arm,))
        except Exception:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def get(self, document_id):
        row = self.db.execute("SELECT payload FROM documents WHERE document_id=?", (document_id,)).fetchone()
        return json.loads(row["payload"]) if row else None

    def retention(self, now):
        now = timestamp(clock(now))
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return self._delete_expired(now)

    def _delete_expired(self, now):
        ids = [row[0] for row in self.db.execute(
            "SELECT document_id FROM documents WHERE expires_at < ? ORDER BY document_id", (now,))]
        for document_id in ids:
            self.db.execute("DELETE FROM documents_fts WHERE document_id=?", (document_id,))
            self.db.execute("DELETE FROM documents WHERE document_id=?", (document_id,))
        return ids

    def acknowledged_inbox(self, inbox, digest):
        table = self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='inbox_receipts'").fetchone()
        return bool(table and self.db.execute(
            "SELECT 1 FROM inbox_receipts WHERE inbox=? AND manifest_sha256=?", (inbox, digest)).fetchone())

    def check_publishers(self, registry, cutoff):
        for source, tier, publisher in self.db.execute("""
            SELECT DISTINCT json_extract(payload, '$.source_id'), json_extract(payload, '$.source_tier'),
                            json_extract(payload, '$.registered_publisher')
            FROM documents WHERE expires_at >= ?
        """, (cutoff,)):
            # Legacy snapshots predate publisher binding. Preserve their existing
            # source/tier contract until they expire or are independently refreshed.
            if publisher is None:
                publisher = registry.get(source, {}).get("publisher")
            check_source(registry, source, tier, publisher)

    def ingest(self, documents, now, *, prune=False, inbox_receipt=None, publishers=None):
        now = timestamp(clock(now))
        documents = list(documents)
        for document in documents:
            validate_document(document)
        extracted = bridge("extract", documents, now, "calendar_today") if documents else []
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            for document, proof in zip(documents, extracted, strict=True):
                document_id = document["document_id"]
                owner = self.db.execute("SELECT document_id FROM documents WHERE canonical_url=?",
                                        (proof["canonical_url"],)).fetchone()
                if owner and owner[0] != document_id:
                    if self.get(document_id):
                        raise ValueError("document ID and URL belong to different records")
                    document_id = owner[0]
                previous = self.get(document_id)
                indexed_at = previous["indexed_at"] if previous else now
                first_observed = previous.get("first_observed_at") if previous else None
                observed = document.get("observed_at")
                if observed is not None:
                    observed = timestamp(clock(observed))
                    if observed > now:
                        raise ValueError("snapshot observation is after the indexing clock")
                    if first_observed and observed < timestamp(clock(previous["page"]["retrieved_at"])):
                        # A delayed batch can move the retention anchor earlier, but it cannot replace
                        # the newer page evidence, searchable text or source attribution.
                        if (observed < first_observed and previous["canonical_url"] == proof["canonical_url"]
                                and proof["evidence"]["reason"] != "mismatched_evidence_url"):
                            previous["first_observed_at"] = observed
                            if previous["retention_basis"] == "first_observed_at":
                                previous["expires_at"] = timestamp(clock(observed) + timedelta(days=90))
                            self.db.execute("UPDATE documents SET payload=?, expires_at=? WHERE document_id=?",
                                            (json.dumps(previous, ensure_ascii=False), previous["expires_at"], document_id))
                        continue
                    first_observed = min(first_observed or indexed_at, observed)
                fallback = first_observed or indexed_at
                basis = proof["publication"] or fallback
                expires_at = timestamp(clock(basis) + timedelta(days=90))
                payload = {**{field: document[field] for field in RETAINED_FIELDS if field in document}, **proof,
                           "document_id": document_id, "published_at": proof["evidence"]["published_at"],
                           "published_on": proof["evidence"]["published_on"], "precision": proof["evidence"]["precision"],
                           "indexed_at": indexed_at, "expires_at": expires_at,
                           "retention_basis": "page_publication" if proof["publication"] else
                           "first_observed_at" if first_observed else "first_indexed_at"}
                if previous and "registered_publisher" in previous and "registered_publisher" not in payload:
                    # A legacy refresh cannot remove an existing identity binding.
                    if any(previous[key] != payload[key] for key in ("source_id", "source_tier", "canonical_url")):
                        raise ValueError("unbound refresh would change source attribution")
                    payload["registered_publisher"] = previous["registered_publisher"]
                if first_observed:
                    payload["first_observed_at"] = first_observed
                self.db.execute("DELETE FROM documents_fts WHERE document_id=?", (document_id,))
                self.db.execute("INSERT OR REPLACE INTO documents VALUES (?,?,?,?)",
                                (document_id, proof["canonical_url"], json.dumps(payload, ensure_ascii=False), expires_at))
                transform = pretokenize if self.arm == "pretokenized" else str
                self.db.execute("INSERT INTO documents_fts VALUES (?,?,?)",
                                (document_id, transform(document["title"]), transform(document["body"])))
            if publishers is not None:
                self.check_publishers(publishers, now)
            if inbox_receipt is not None:
                self.db.execute("""CREATE TABLE IF NOT EXISTS inbox_receipts (
                    inbox TEXT NOT NULL, manifest_sha256 TEXT NOT NULL,
                    PRIMARY KEY (inbox, manifest_sha256)
                )""")
                self.db.execute("INSERT OR IGNORE INTO inbox_receipts VALUES (?,?)", inbox_receipt)
            if prune:
                return self._delete_expired(now)

    def candidates(self, text, now):
        text = pretokenize(text) if self.arm == "pretokenized" else text
        if not text.strip():
            return []
        match = '"' + text.replace('"', '""') + '"'
        return self._match_candidates(match, now)

    def _match_candidates(self, match, now, source_id=None, scan_limit=-1, title_weight=1):
        now = timestamp(clock(now))
        started = perf_counter()
        rows = self.db.execute("""
            SELECT d.payload, bm25(documents_fts, 0, ?, 1) AS score
            FROM documents_fts JOIN documents d USING (document_id)
            WHERE documents_fts MATCH ? AND d.expires_at >= ?
              AND (? IS NULL OR json_extract(d.payload, '$.source_id') = ?)
            ORDER BY score, document_id LIMIT ?
        """, (title_weight, match, now, source_id, source_id, scan_limit)).fetchall()
        self.last_sqlite_query_ms = (perf_counter() - started) * 1000
        return [{**json.loads(row["payload"]), "raw_score": row["score"]} for row in rows]

    def han_fallback(self, text, now, source_id=None, *, conversions=()):
        if self.arm != "pretokenized" or len(text) > 256:
            return []
        phrases = han_bigrams(text)
        if not 2 <= len(phrases) <= 24:
            return []
        forms = [phrases]
        for form in conversions[:2]:
            if len(form) <= 256:
                pairs = han_bigrams(form)
                if 2 <= len(pairs) <= 24 and pairs not in forms:
                    forms.append(pairs)
        # The original spelling keeps its full scan. Conversions may only use
        # spare capacity, and each spelling must establish its own two spans.
        remaining = 80
        ranked = []
        for pairs in forms:
            if not remaining:
                break
            match = " OR ".join(f'"{a} {b}"' for a, b in pairs)
            rows = self._match_candidates(match, now, source_id, scan_limit=remaining)
            remaining -= len(rows)
            candidates = []
            for row in rows:
                positions = [position for phrase, position in pairs.items()
                             if phrase in row["title"] or phrase in row["body"]]
                if len(positions) >= 2 and max(positions) - min(positions) >= 2:
                    candidates.append((len(positions), row))
            candidates.sort(key=lambda item: item[0], reverse=True)
            ranked.append([row for _, row in candidates[:20]])
        return interleave(ranked)

    def ascii_fallback(self, text, now, source_id=None):
        if self.arm != "pretokenized" or len(text) > 256:
            return []
        terms = {term for term in ascii_words(text) - ASCII_STOP_WORDS if len(term) >= 2 and not term.isdigit()}
        if not 2 <= len(terms) <= 24:
            return []
        minimum_match = (2 * len(terms) + 2) // 3
        match = " OR ".join(f'"{term}"' for term in sorted(terms))
        candidates = []
        for row in self._match_candidates(match, now, source_id, scan_limit=80):
            title_matches = terms & ascii_words(row["title"])
            matches = title_matches | (terms & ascii_words(row["body"]))
            if len(matches) >= minimum_match:
                candidates.append((len(title_matches), len(matches), row))
        candidates.sort(key=lambda item: (-item[0], -item[1], item[2]["raw_score"], item[2]["document_id"]))
        return [row for _, _, row in candidates[:20]]

    def field_fallback(self, text, now, source_id=None, *, variants=()):
        if self.arm != "pretokenized" or len(text) > 256:
            return []
        forms = []
        terms = {}
        for form in (text, *variants):
            if len(form) > 256:
                continue
            spans = field_terms(form)
            if 2 <= len(spans) <= 120 and len(terms.keys() | spans.keys()) <= 240:
                forms.append(spans)
                terms.update(spans)
        if not forms:
            return []
        match = " OR ".join(f'"{pretokenize(term)}"' for term in terms)
        candidates = []
        for row in self._match_candidates(match, now, source_id, scan_limit=80, title_weight=3):
            words = ascii_words(row["title"]) | ascii_words(row["body"])
            if any(supports_field_query(form, words, row["title"], row["body"]) for form in forms):
                candidates.append(row)
        return candidates[:20]

    def github_release(self, text, now, source_id=None, *, projects=None):
        request = github_release_request(text, projects)
        if request is None:
            return None
        if not request:
            return []
        version, explicit_repo, exact_tag = request
        candidates = []
        rows = self.db.execute("""
            SELECT canonical_url, document_id FROM documents
            WHERE canonical_url GLOB 'https://github.com/*/releases/tag/*'
              AND expires_at >= ?
              AND (? IS NULL OR json_extract(payload, '$.source_id') = ?)
            ORDER BY canonical_url
        """, (timestamp(clock(now)), source_id, source_id))
        for row in rows:
            matched = GITHUB_TAG_PATH.fullmatch(unquote(urlsplit(row["canonical_url"]).path))
            if not matched:
                continue
            owner, repo, tag = matched.groups()
            repo = repo.lower()
            if explicit_repo and (owner.lower(), repo) != explicit_repo:
                continue
            if exact_tag:
                if tag != version:
                    continue
            else:
                prefixed = re.search(rf"(?<![a-z0-9_.-]){re.escape(repo)}-{re.escape(version)}"
                                     rf"(?![a-z0-9_.+-])", text, re.I)
                if prefixed:
                    if tag != prefixed.group():
                        continue
                else:
                    tag_version = tag[len(repo) + 1:] if tag.lower().startswith(repo + "-") else tag
                    if release_version(tag_version) != release_version(version):
                        continue
            candidate = self.get(row["document_id"])
            if not explicit_repo and not mentions_project(text, repo):
                # The GitHub title suffix repeats the owner for every repository.
                headline = candidate["title"].split("·", 1)[0]
                if not (mentions_project(text, owner) and mentions_project(headline, owner)):
                    continue
            candidates.append(candidate)
            if len(candidates) == 20:
                break
        return candidates

    def official_portal(self, text, now, registry, source_id=None):
        if len(text) > 256:
            return None
        english = PORTAL_ENGLISH_INTENT.search(text)
        chinese = PORTAL_INTENT.search(text)
        publication = PUBLICATION_CHANNEL.search(text)
        agency = directory = None
        if not (english or chinese or publication):
            agency = AGENCY_INFORMATION.fullmatch(text.strip())
            directory = DOCUMENT_DIRECTORY.fullmatch(text.strip())
        if not (english or chinese or publication or agency or directory):
            return None
        shorthand = PORTAL_SHORT_NAME.fullmatch(text.strip())
        short_name = shorthand[1] if shorthand else ""
        named_publisher = text[:publication.start()].strip() if publication else ""
        rows = self.db.execute("""
            SELECT canonical_url, document_id, json_extract(payload, '$.title') AS title,
                   json_extract(payload, '$.portal_hints') AS portal_hints,
                   json_extract(payload, '$.page.source.site_name') AS site_name,
                   json_extract(payload, '$.source_id') AS source_id
            FROM documents WHERE expires_at >= ?
              AND (? IS NULL OR json_extract(payload, '$.source_id') = ?)
        """, (timestamp(clock(now)), source_id, source_id))
        best_id = None
        best_rank = (False, 0)
        for row in rows:
            url = urlsplit(row["canonical_url"])
            if url.query:
                continue
            if agency or directory:
                if matches_portal_hints(row, url, agency, directory):
                    if best_id is not None:
                        return None
                    best_id = row["document_id"]
                continue
            if not PORTAL_PATH.fullmatch(url.path):
                continue
            title = row["title"][:256]
            score = portal_identity_score(text, title, url.hostname) if chinese or english else 0
            registered_alias = False
            if url.path == "/":
                if named_publisher == title and len(title) >= 4:
                    score = max(score, len(title))
                if short_name:
                    registered_portal = registry.get(row["source_id"], {}).get("portal")
                    registered_alias = (
                        isinstance(registered_portal, dict)
                        and registered_portal.get("url") == row["canonical_url"]
                        and registered_portal.get("title") == row["title"]
                        and isinstance(registered_portal.get("aliases"), list)
                        and short_name in registered_portal["aliases"]
                    )
            site = (row["site_name"] or "").lower()
            if english and re.fullmatch(r"[a-z]{2,6}", site) and site in url.hostname.split("."):
                if site in ascii_words(text):
                    score = max(score, len(site) + 1)
                # An initialism by itself cannot resolve a different organization with the same initials.
                name = re.findall(r"[a-z]+", text[:english.start()].lower())[-len(site):]
                if "".join(word[0] for word in name) == site:
                    body = self.get(row["document_id"])["body"]
                    if mentions_project(body, " ".join(name)):
                        score = max(score, 3 * len(name) + 1)
            rank = (True, 0) if registered_alias else (False, score)
            if rank > best_rank:
                best_id, best_rank = row["document_id"], rank
            elif rank == best_rank:
                best_id = None
        return self.get(best_id) if best_id is not None else None

    def retained_documents(self, now):
        cutoff = timestamp(clock(now))
        for row in self.db.execute("SELECT payload FROM documents WHERE expires_at >= ? ORDER BY document_id", (cutoff,)):
            yield json.loads(row["payload"])

    def query(self, text, now, window="rolling_24h", strict=False, limit=10, source_id=None):
        if type(limit) is not int or limit < 1:
            raise ValueError("positive integer limit required")
        records = self.candidates(text, now)
        now = timestamp(clock(now))
        evaluated = bridge("evaluate", records, now, window) if records else []
        results = [{**record, "evidence": proof["evidence"]} for record, proof in zip(records, evaluated, strict=True)]
        if strict:
            results = [row for row in results if row["evidence"]["status"] == "verified"]
        if source_id is not None:
            results = [row for row in results if row["source_id"] == source_id]
        return results[:limit]
