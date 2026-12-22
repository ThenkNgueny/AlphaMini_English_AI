"""Optional, bounded local Ollama paraphrase of locked KB language facets.

NEVER selects source words/sentences, creates citations, or changes the KB.
AI translations and pronunciations are clearly marked as suggestions.
"""
from __future__ import annotations

from functools import lru_cache
import json
import os
import re
from urllib.request import Request, urlopen

from .local_llm_v3 import _config

_IPA = re.compile(r"^/[\wɐɑɒæəɜɛɪʊʌɔɹɾʃʒθðŋˈˌːˑ.ˌˈ -]{2,45}/$", re.U)


def _decode_suggestions(data: object, allowed_words: list[str],
                        allowed_examples: list[str]) -> dict:
    """Enforce that no model-generated new English source item is emitted."""
    if not isinstance(data, dict):
        return {"words": {}, "sentences": {}}
    words: dict[str, dict] = {}
    allow = {w.casefold(): w for w in allowed_words}
    for row in data.get("words", []) if isinstance(data.get("words"), list) else []:
        if not isinstance(row, dict):
            continue
        word = str(row.get("word") or "").strip()
        if word.casefold() not in allow or word.casefold() in words:
            continue
        meaning = str(row.get("meaning_vi") or "").strip()
        ipa = str(row.get("ipa") or "").strip()
        # The 0.6b local model can simply echo an English headword, which
        # must never be presented as a Vietnamese translation.
        if (len(meaning) > 70 or not re.search(r"[À-ỹđĐ]", meaning)
                or meaning.casefold() == word.casefold()
                or re.search(r"(?i)(?:/no[_ -]?think|<think>|\bjson\b)",meaning)):
            meaning = ""
        if not _IPA.fullmatch(ipa) or any(ch.isdigit() for ch in ipa):
            ipa = ""
        if meaning or ipa:
            words[word.casefold()] = {"meaning_vi": meaning, "ipa": ipa}
    sentences: dict[str, str] = {}
    allowed = set(allowed_examples)
    for row in data.get("sentences", []) if isinstance(data.get("sentences"), list) else []:
        if not isinstance(row, dict):
            continue
        text = str(row.get("en") or "").strip()
        translated = str(row.get("vi") or "").strip()
        if text in allowed and 5 <= len(translated) <= 240 and text not in sentences:
            sentences[text] = translated
    return {"words": words, "sentences": sentences}


@lru_cache(maxsize=128)
def _cached_request(model: str, endpoint: str, source_key: str,
                    words: tuple[str, ...], examples: tuple[str, ...],
                    wordlist_hints: tuple[tuple[str,str], ...] = ()) -> dict:
    prompt = {
        "task": "Translate only the listed EXISTING English items into natural Vietnamese. Preserve all source nouns, actions, quantities, negations, names and concrete objects without substituting another one. Where a same-book Vietnamese Wordlist OCR hint is supplied, restore accents or OCR dropped letters while keeping its SAME meaning (no new sense). If unsure omit a translation. Never alter English, source words, examples, page numbers or add new words. Return strict JSON words:[{word,meaning_vi,ipa}],sentences:[{en,vi}].",
        "words": list(words), "sentences": list(examples),
        "wordlist_ocr_hints": dict(wordlist_hints),
        "source_fingerprint": source_key,
    }
    body = {
        "model": model, "stream": False, "format": "json", "think": False,
        "keep_alive": "5m",
        "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 700},
        "messages": [
            {"role": "system", "content": "You translate English to natural Vietnamese. Preserve each source noun, object, action, number, name and negation without substitutions or omissions. If uncertain, omit the candidate instead of guessing. No new facts, English source words or source sentences. JSON only. /no_think"},
            {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
        ],
    }
    req = Request(endpoint, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                  headers={"Content-Type": "application/json"}, method="POST")
    timeout = int(os.environ.get("ALPHAMINI_UNIT_LANGUAGE_TIMEOUT", "14"))
    if not 5 <= timeout <= 120:
        raise ValueError("Invalid bounded unit language timeout")
    with urlopen(req, timeout=timeout) as response:
        raw = response.read(24_577)
    if len(raw) > 24_576:
        raise ValueError("Unexpectedly large Ollama reply")
    outer = json.loads(raw)
    content = (outer.get("message") or {}).get("content")
    if not isinstance(content, str) or "<think>" in content:
        raise ValueError("Ollama did not return safe JSON")
    return _decode_suggestions(json.loads(content), list(words), list(examples))


def optional_unit_language(profile: dict, words: list[str], examples: list[str],
                           *, enabled: bool = False,
                           wordlist_hints: dict[str, str] | None = None) -> dict:
    if not enabled or (not words and not examples):
        return {"words": {}, "sentences": {}}
    try:
        from src.llm import cloud_provider
        if cloud_provider.is_active():
            selected_words=list(words[:9]); selected_examples=list(examples[:3])
            hints={k:v for k,v in (wordlist_hints or {}).items()
                   if k in selected_words and isinstance(v,str) and 2<=len(v)<=120}
            schema={"type":"object","additionalProperties":False,
                    "properties":{"words":{"type":"array","items":{"type":"object"},"maxItems":9},
                                  "sentences":{"type":"array","items":{"type":"object"},"maxItems":3}},
                    "required":["words","sentences"]}
            suggestion=cloud_provider.generate_json(
                [{"role":"system","content":"Only translate these existing English source words and sentences into natural Vietnamese. If uncertain omit. Never add source claims. Do not invent book facts, citations or IPA. JSON words:[{word,meaning_vi,ipa}], sentences:[{en,vi}]."},
                 {"role":"user","content":json.dumps({"words":selected_words,"sentences":selected_examples,"ocr_hints":hints},ensure_ascii=False)}],
                schema,task="unit_language",timeout=14,tokens=700)
            return _decode_suggestions(suggestion,selected_words,selected_examples)
        from src.llm.manager import config
        model, endpoint, *_ = config("unit_language")
        return _cached_request(model, endpoint, str(profile.get("content_sha256", "")),
                               tuple(words[:9]), tuple(examples[:3]),
                               tuple(sorted((k,v) for k,v in (wordlist_hints or {}).items()
                                            if k in words and 2 <= len(v) <= 120))[:9])
    except (OSError, TimeoutError, ValueError, TypeError, KeyError,
            json.JSONDecodeError):
        return {"words": {}, "sentences": {}}
