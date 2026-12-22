"""Exact, source-bound proper-noun IPA exemptions for AlphaMini English AI.

User policy: proper names do not require IPA. Only explicitly curated named
entities with the same registered PDF SHA, grade, volume, Unit, page and
SourceBlock are exempt. Generic nouns/demonyms remain vocabulary that
requires IPA. This is a *scope rule*, not human phonetic approval.
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path


@lru_cache(maxsize=1)
def _index() -> dict:
    path = Path(__file__).with_name("wordlist_proper_nouns_v1.json")
    doc = json.loads(path.read_text(encoding="utf8"))
    if (doc.get("schema") != "wordlist-proper-noun-pronunciation-exempt-v1"
            or doc.get("policy") != "USER_DECISION_PROPER_NAMES_NEED_NO_IPA"):
        raise ValueError("Unexpected proper-noun policy file")
    idx = {}
    for item in doc["entries"]:
        sha = str(item["source_sha256"])
        key = (
            sha, int(item["grade"]), int(item["volume"]), int(item["unit"]),
            int(item["source_page"]), str(item["source_block"]),
            " ".join(str(item["word"]).casefold().split()),
        )
        if len(sha) != 64 or key in idx:
            raise ValueError("Malformed or duplicate named-entity identity")
        idx[key] = item
    return idx


def proper_noun_exempt(profile: dict, row: dict) -> bool:
    try:
        graph = str(profile["source_graph"])
        sha = graph.removeprefix("urn:alphamini:kb-v3:source:")
        source = row["source"]
        if graph != source["graph"]:
            return False
        key = (sha, int(profile["grade"]), int(profile["volume"]),
               int(profile["unit"]), int(source["page"]),
               str(source["block"]), " ".join(str(row["word"]).casefold().split()))
    except (KeyError, ValueError, TypeError):
        return False
    return key in _index()


def enforce_proper_noun_policy(profile: dict, rows: list[dict]) -> list[dict]:
    result = []
    for row in rows:
        out = dict(row)
        if proper_noun_exempt(profile, out):
            out["ipa"] = None
            out["ipa_required"] = False
            out["display_ipa_origin"] = "not_required_proper_noun"
            out["lexical_type"] = "proper_noun"
            out["pronunciation_status"] = "not_required_proper_noun"
        result.append(out)
    return result
