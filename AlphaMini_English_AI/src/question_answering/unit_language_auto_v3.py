"""Corpus-wide, source-identity-bound local language enrichment for ANY Unit.

No grade, Unit, title, vocabulary headword or fixed answer appears in code.
Only supplied, already-retrieved source items may receive AI annotations.
A derived cache is optional and never counts as teacher/independent Gold.
"""
from __future__ import annotations

import json
import hashlib
import os
from pathlib import Path
import re
import tempfile
from typing import Any

from .unit_ollama_language_v1 import optional_unit_language
from .unit_language_validation_v1 import (
    accepted_ai_word_meaning, accepted_word_meaning, accepted_sentence_translation,
)

_ROOT = Path(__file__).resolve().parents[2]
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_GRAPH = re.compile(r"urn:alphamini:kb-v3:source:([0-9a-f]{64})\Z")
_WORD = re.compile(r"[a-z][a-z '-]{1,55}\Z", re.I)
_CACHE_VERSION = "source-bound-unit-language-v3"


def _model_name() -> str:
    return (os.getenv("ALPHAMINI_UNIT_LANGUAGE_MODEL")
            or os.getenv("ALPHAMINI_NL2SPARQL_MODEL") or "qwen3:0.6b").strip()


def _semantic_filter(payload: dict, words: dict, sentences: dict) -> dict:
    """Reject cached/model suggestions that contradict source OCR/calendar."""
    accepted_words = {}
    for key, item in (payload.get("words") or {}).items():
        bound = words.get(key)
        if not bound or not isinstance(item, dict):
            continue
        raw = bound.get("source_meaning_ocr")
        suggestion = item.get("meaning_vi")
        valid = (accepted_word_meaning(raw, suggestion) if raw
                 else accepted_ai_word_meaning(bound["word"], suggestion))
        if valid:
            accepted_words[key] = {"meaning_vi": valid}
    accepted_sentences = {
        en: accepted
        for en, translation in (payload.get("sentences") or {}).items()
        if en in sentences
        for accepted in [accepted_sentence_translation(en, translation)]
        if accepted is not None
    }
    return {"words": accepted_words, "sentences": accepted_sentences}


def _identity(profile: dict) -> tuple[Path, str] | None:
    match = _GRAPH.fullmatch(str(profile.get("source_graph") or ""))
    fingerprint = str(profile.get("content_sha256") or "")
    if not match or not _SHA.fullmatch(fingerprint):
        return None
    try:
        grade, volume, unit = [int(profile[k]) for k in ("grade", "volume", "unit")]
        first = int(profile["pdf_pages"]["start"])
        stop = int(profile["pdf_pages"]["exclusive_end"])
    except (ValueError, KeyError, TypeError):
        return None
    if not (1 <= grade <= 12 and 1 <= volume <= 2
            and 1 <= unit <= 30 and 1 <= first < stop):
        return None
    sha = match.group(1)
    # Compact Windows paths; FULL source SHA/fingerprint remain in cache payload.
    model_key = hashlib.sha256((_model_name() + "|semantic-v4").encode("utf8")).hexdigest()[:10]
    filename = (_ROOT / "data/working/unit_language_auto_v3" / sha[:16]
                / f"g{grade:02d}v{volume}u{unit:02d}-{fingerprint[:16]}-{model_key}.json")
    return filename, sha


def _locked_words(profile: dict, selected: list[dict]) -> dict[str, dict]:
    graph = profile.get("source_graph")
    start = int(profile["pdf_pages"]["start"])
    stop = int(profile["pdf_pages"]["exclusive_end"])
    result = {}
    for item in selected:
        word = str(item.get("word") or "").strip()
        if not _WORD.fullmatch(word):
            continue
        proof = item.get("source") or {}
        if not proof and item.get("evidence"):
            proof = item["evidence"][0]
        if (proof.get("graph") != graph or not proof.get("block")
                or not isinstance(proof.get("page"), int)
                and not str(proof.get("page") or "").isdigit()):
            continue
        page = int(proof["page"])
        if not (start <= page < stop or (item.get("wordlist_page") is not None
                 and page == int(item["wordlist_page"]))):
            continue
        result[word.casefold()] = {
            "word": word, "block": proof["block"], "page": page,
            "source_meaning_ocr": item.get("source_meaning_ocr"),
        }
    return result


def _locked_sentences(profile: dict, selected: list[str]) -> dict[str, dict]:
    graph = profile.get("source_graph")
    first, stop = (int(profile["pdf_pages"][x]) for x in ("start", "exclusive_end"))
    wanted = set(selected)
    answer = {}
    for ex in profile.get("language_examples") or []:
        sentence = str(ex.get("text") or "")
        if sentence not in wanted:
            continue
        for proof in ex.get("evidence") or []:
            if (proof.get("graph") == graph and proof.get("block")
                    and first <= int(proof.get("page") or -1) < stop):
                answer[sentence] = {"block": proof["block"], "page": int(proof["page"])}
                break
    return answer


def _restore(filename: Path, profile: dict, words: dict, sentences: dict) -> dict:
    if not filename.is_file():
        return {"words": {}, "sentences": {}}
    try:
        data = json.loads(filename.read_text(encoding="utf8"))
        if (data.get("schema") != _CACHE_VERSION or
                data.get("source_graph") != profile["source_graph"] or
                data.get("content_sha256") != profile["content_sha256"] or
                data.get("unit") != profile["unit"] or
                data.get("local_model") != _model_name()):
            return {"words": {}, "sentences": {}}
        ai_words = {}
        for row in data.get("words", []):
            key = str(row.get("word") or "").casefold()
            bound = words.get(key)
            if (bound and row.get("block") == bound["block"]
                    and row.get("page") == bound["page"]):
                ai_words[key] = {"meaning_vi": row.get("meaning_vi")}
        ai_sentences = {}
        for row in data.get("sentences", []):
            text = row.get("en")
            bound = sentences.get(text)
            if (bound and row.get("block") == bound["block"]
                    and row.get("page") == bound["page"]):
                ai_sentences[text] = row.get("vi")
        return _semantic_filter({"words": ai_words, "sentences": ai_sentences},
                                words, sentences)
    except (OSError, ValueError, TypeError, KeyError):
        return {"words": {}, "sentences": {}}


def _persist(filename: Path, profile: dict, words: dict, sentences: dict,
             verified: dict) -> None:
    # Derived data only, never Wordlist source, Dataset, canonical, Fuseki.
    payload = {
        "schema": _CACHE_VERSION,
        "source_graph": profile["source_graph"],
        "content_sha256": profile["content_sha256"],
        "unit": profile["unit"], "grade": profile["grade"],
        "volume": profile["volume"],
        "local_model": _model_name(),
        "origin": "LOCAL_LLM_ANNOTATION_DRAFT_NOT_TEACHER_GOLD",
        "words": [
            {**bound, "meaning_vi": (verified["words"][key].get("meaning_vi") or "")}
            for key, bound in words.items()
            if (verified.get("words") or {}).get(key, {}).get("meaning_vi")
        ],
        "sentences": [
            {"en": text, **bound, "vi": verified["sentences"][text]}
            for text, bound in sentences.items()
            if text in (verified.get("sentences") or {})
        ],
    }
    try:
        filename.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(prefix=".language-", suffix=".json",
                                    dir=str(filename.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf8") as stream:
                json.dump(payload, stream, ensure_ascii=False, indent=2)
            os.replace(temp, filename)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)
    except OSError:
        pass  # QA answer must still work when derived-cache disk is read-only


def unit_language_annotations(profile: dict, selected: list[dict],
                              examples: list[str], *,
                              use_model: bool = False) -> dict:
    """Reuse source-bound AI language cache; use Ollama only if selected.

    Every cache record must match exact source fingerprint, Unit, word/sentence,
    SourceBlock and physical PDF page. The caller validates semantic meaning.
    """
    identity = _identity(profile)
    if identity is None:
        return {"words": {}, "sentences": {}}
    filename, _ = identity
    words = _locked_words(profile, selected)
    sentences = _locked_sentences(profile, examples)
    cached = _restore(filename, profile, words, sentences)
    if not use_model:
        return cached

    missing_words = [x["word"] for key, x in words.items()
                     if key not in cached["words"]]
    missing_examples = [x for x in examples if x in sentences
                        and x not in cached["sentences"]]
    if not missing_words and not missing_examples:
        return cached
    source_hints = {
        item["word"]: str(item.get("source_meaning_ocr") or "")
        for item in selected
        if item.get("word") in missing_words and item.get("source_meaning_ocr")
    }
    proposed = optional_unit_language(profile, missing_words, missing_examples,
                                      enabled=True, wordlist_hints=source_hints)
    if not proposed.get("words") and not proposed.get("sentences"):
        return cached
    merged = {
        "words": {**cached["words"], **{
            k: v for k, v in (proposed.get("words") or {}).items() if k in words
        }},
        "sentences": {**cached["sentences"], **{
            k: v for k, v in (proposed.get("sentences") or {}).items() if k in sentences
        }}
    }
    validated = _semantic_filter(merged, words, sentences)
    _persist(filename, profile, words, sentences, validated)
    return validated
