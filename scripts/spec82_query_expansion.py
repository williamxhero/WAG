"""Bounded, offline query variants for the SPEC82 local index."""

import json
import re
from itertools import islice

from spec82_index import pretokenize


MAX_VARIANTS = 6
MAX_TERM_LENGTH = 256


def tokens(value):
    return tuple(pretokenize(value).lower().split())


def configured_term(value):
    if not isinstance(value, str) or len(value) > MAX_TERM_LENGTH or not tokens(value):
        raise ValueError("invalid query expansion term")
    return tokens(value)


def load_expansion(path):
    with path.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError("query expansion configuration exceeds 64 KiB")
    data = json.loads(raw)
    if not isinstance(data, dict) or data.keys() - {"aliases", "technology"}:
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
    return aliases, translations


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


def unique_phrases(forms, aliases, translations):
    seen = set()
    english = next((translations[form] for form in forms if form in translations), None)
    for phrase in (*forms, english):
        if phrase and phrase not in seen:
            seen.add(phrase)
            yield phrase
    for form in forms:
        for phrase in alias_variants(form, aliases):
            if phrase not in seen:
                seen.add(phrase)
                yield phrase


def query_variants(query, path=None, *, convert_chinese=False):
    if not path and not convert_chinese:
        return [query]
    if len(query) > MAX_TERM_LENGTH:
        raise ValueError("query expansion input exceeds 256 characters")
    aliases, translations = load_expansion(path) if path else ({}, {})
    raw_forms = {tokens(query): query}
    if convert_chinese and re.search(r"[㐀-鿿]", query):
        from opencc import OpenCC

        for name in ("s2t.json", "t2s.json"):
            converted = OpenCC(name).convert(query)
            raw_forms.setdefault(tokens(converted), converted)
    forms = list(raw_forms)
    if not forms[0]:
        return [query]
    supplemental = islice(unique_phrases(forms, aliases, translations), 1, MAX_VARIANTS + 1)
    return [query, *(raw_forms.get(phrase, " ".join(phrase)) for phrase in supplemental)]
