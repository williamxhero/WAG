"""Bounded, offline query variants for the SPEC82 local index."""

import hashlib
import json
import re
from itertools import islice

from spec82_index import RELEASE_INTENT_SUFFIX, RELEASE_VERSION, pretokenize


MAX_VARIANTS = 6
MAX_TERM_LENGTH = 256
RELEASE_TERMS = {"github", "github.com", "gitlab", "gitee", "release", "releases", "changelog", "tag", "tags",
                 "version", "official", "官方仓库", "版本", "发布", "发版", "预编译", "更新"}


def tokens(value):
    return tuple(pretokenize(value).lower().split())


def configured_term(value):
    if not isinstance(value, str) or len(value) > MAX_TERM_LENGTH or not tokens(value):
        raise ValueError("invalid query expansion term")
    return tokens(value)


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate query expansion field")
        result[key] = value
    return result


def load_expansion(path, expected_digest=None):
    with path.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError("query expansion configuration exceeds 64 KiB")
    if expected_digest is not None and hashlib.sha256(raw).hexdigest() != expected_digest:
        raise ValueError("query expansion configuration changed")
    data = json.loads(raw, object_pairs_hook=unique_fields)
    if not isinstance(data, dict) or data.keys() - {"aliases", "technology", "github_projects", "glossaries"}:
        raise ValueError("invalid query expansion configuration")

    aliases = {}
    groups = data.get("aliases", [])
    if not isinstance(groups, list):
        raise ValueError("invalid entity alias groups")
    for group in groups:
        if not isinstance(group, list) or not 2 <= len(group) <= MAX_VARIANTS + 1:
            raise ValueError("invalid entity alias group")
        phrases = tuple(configured_term(phrase) for phrase in group)
        if len(set(phrases)) != len(phrases) or any(phrase in aliases for phrase in phrases):
            raise ValueError("duplicate entity alias")
        for phrase in phrases:
            aliases[phrase] = tuple(other for other in phrases if other != phrase)

    translations = {}
    technology = data.get("technology", {})
    if not isinstance(technology, dict):
        raise ValueError("invalid technology query mappings")
    for source, target in technology.items():
        phrase = configured_term(source)
        if phrase in translations or not isinstance(target, str) or not re.fullmatch(r"[a-zA-Z0-9 -]+", target):
            raise ValueError("invalid technology query mapping")
        translations[phrase] = configured_term(target)
    return aliases, translations, project_aliases(data.get("github_projects", {})), glossaries(data.get("glossaries", {}))


def glossaries(groups):
    """Map unambiguous ASCII product tokens to reviewed Chinese terminology."""
    result = {}
    if not isinstance(groups, dict):
        raise ValueError("invalid glossary")
    for product, entries in groups.items():
        key = product.lower()
        if (not re.fullmatch(r"[a-z][a-z0-9]{1,31}", key) or key in result
                or not isinstance(entries, dict) or not entries):
            raise ValueError("invalid glossary product")
        result[key] = {}
        for term, english in entries.items():
            if (not re.fullmatch(r"[㐀-鿿]{2,16}", term) or not isinstance(english, str)
                    or not re.fullmatch(r"[A-Za-z]{2,32}(?: [A-Za-z]{2,32}){0,3}", english)):
                raise ValueError("invalid glossary term")
            result[key][term] = english.lower().split()
    return result


def glossary_variant(query, groups):
    products = groups.keys() & set(tokens(query))
    if len(products) != 1:
        return None
    product, = products
    entries = groups[product]
    # Match longest first, never count overlapping terms twice.
    words = {product: None}
    matched = set()
    for match in re.finditer("|".join(sorted(entries, key=len, reverse=True)), query):
        matched.add(match[0])
        words.update(dict.fromkeys(entries[match[0]]))
    if len(matched) >= 2 and 3 <= len(words) <= 24 and len(" ".join(words)) <= MAX_TERM_LENGTH:
        return tuple(words)
    return None


def project_aliases(repositories):
    projects = {}
    if not isinstance(repositories, dict) or len(repositories) > 256:
        raise ValueError("invalid GitHub project mappings")
    seen = set()
    for repository, names in repositories.items():
        if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}", repository)
                or repository.lower() in seen or not isinstance(names, list) or not 1 <= len(names) <= MAX_VARIANTS):
            raise ValueError("invalid GitHub project")
        seen.add(repository.lower())
        for name in names:
            if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z㐀-鿿][A-Za-z0-9㐀-鿿_. -]{0,62}[A-Za-z0-9㐀-鿿]", name)
                    or RELEASE_VERSION.search(name) or name.lower() in projects
                    or all(term in RELEASE_TERMS or re.fullmatch(RELEASE_INTENT_SUFFIX, term)
                           for term in name.lower().split())):
                raise ValueError("invalid GitHub project alias")
            projects[name.lower()] = tuple(repository.lower().split("/"))
    return projects


def alias_variants(query, aliases):
    sizes = sorted({len(phrase) for phrase in aliases}, reverse=True)
    for start in range(len(query)):
        for size in sizes:
            end = start + size
            if end > len(query):
                continue
            alternatives = aliases.get(query[start:end])
            if alternatives:
                for alternative in alternatives:
                    yield query[:start] + alternative + query[end:]
                break


def unique_phrases(forms, aliases, translations, glossary=None):
    seen = set()
    english = next((translations[form] for form in forms if form in translations), None)
    for phrase in (*forms, english or glossary):
        if phrase and phrase not in seen:
            seen.add(phrase)
            yield phrase
    for form in forms:
        for phrase in alias_variants(form, aliases):
            if phrase not in seen:
                seen.add(phrase)
                yield phrase


def expand_query_forms(query, path=None, *, convert_chinese=False, expected_digest=None):
    """Keep whole-script conversions separate from translations and entity aliases."""
    if not path and not convert_chinese:
        return [query], {}, []
    if len(query) > MAX_TERM_LENGTH:
        raise ValueError("query expansion input exceeds 256 characters")
    aliases, translations, projects, groups = load_expansion(path, expected_digest) if path else ({}, {}, {}, {})
    raw_forms = {tokens(query): query}
    if convert_chinese and re.search(r"[㐀-鿿]", query):
        from opencc import OpenCC

        for name in ("s2t.json", "t2s.json"):
            converted = OpenCC(name).convert(query)
            raw_forms.setdefault(tokens(converted), converted)
    forms = list(raw_forms)
    if not forms[0]:
        return [query], projects, []
    supplemental = islice(unique_phrases(forms, aliases, translations, glossary_variant(query, groups)), 1, MAX_VARIANTS + 1)
    queries = [query, *(raw_forms.get(phrase, " ".join(phrase)) for phrase in supplemental)]
    return queries, projects, list(raw_forms.values())[1:]


def expand_query(query, path=None, *, convert_chinese=False):
    queries, projects, _ = expand_query_forms(query, path, convert_chinese=convert_chinese)
    return queries, projects


def query_variants(query, path=None, *, convert_chinese=False):
    return expand_query(query, path, convert_chinese=convert_chinese)[0]
