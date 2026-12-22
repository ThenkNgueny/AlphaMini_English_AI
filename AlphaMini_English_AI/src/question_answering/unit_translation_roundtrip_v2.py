"""Generic, fail-closed round-trip QA for optional local-model sentence translation.

The forward translation and the independent reverse-translation prompt use only
the actual English source sentence and candidate Vietnamese text respectively.
No textbook title, unit number, food item, proper name, or model output is
encoded here. This is NOT a proof of correctness: weak back-translations are
withheld; accepted texts remain explicitly marked LLM suggestions.
"""
from __future__ import annotations

from functools import lru_cache
import json
import re
from urllib.request import Request, urlopen

# General grammatical words are excluded from lexical preservation checks.
# Content nouns, adjectives, verbs and negation remain checked.
_FUNCTION_WORDS = frozenset((
    "a an the i you he she it we they me him her us them my your his its "
    "our their this that these those is are was were be been being do does "
    "did have has had can could would should will shall may might must "
    "to of for from in on at by with as and or but if than so who what "
    "which where when why how into about there here then also very some "
    "any each every all one two three more many much often usually always"
).split())
_TOKEN = re.compile(r"[a-z]+(?:'[a-z]+)?", re.I)


def _content_tokens(text: str) -> list[str]:
    tokens = []
    for token in _TOKEN.findall(str(text or "").casefold()):
        if token not in _FUNCTION_WORDS and len(token) > 1:
            tokens.append(token)
    return tokens


def roundtrip_preserves_content(
    source_english: str, backtranslated_english: str,
    *, min_recall: float = 0.86,
) -> bool:
    """Ensure significant English source terms survive blind back-translation.

    Designed to catch a wrong concrete object or dropped educational key term.
    Strict false negatives are intentional: the original English text is still
    displayed, and an unsafe candidate is simply not shown.
    """
    source = _content_tokens(source_english)
    back = _content_tokens(backtranslated_english)
    if not source or not back:
        return False
    from collections import Counter
    src, rev = Counter(source), Counter(back)
    supported = sum(min(count, rev[token]) for token, count in src.items())
    coverage = supported / len(source)
    if coverage < min_recall:
        return False
    # Additional concrete nouns not present in the English source can change
    # the answer as much as omissions. Permit bounded paraphrase, not drift.
    intrusions = sum(max(0, count - src[token]) for token, count in rev.items())
    return intrusions <= max(1, len(source) // 4)


@lru_cache(maxsize=256)
def _reverse_translate(vi: str, model: str, endpoint: str) -> str | None:
    body = {
        "model": model, "stream": False, "think": False, "format": "json",
        "keep_alive": "5m",
        "options": {"temperature": 0, "num_ctx": 1024, "num_predict": 190},
        "messages": [
            {
                "role": "system",
                "content": (
                    "Translate Vietnamese to English literally. Preserve ALL "
                    "concrete nouns, foods, objects, numbers, names, negations "
                    "and actions. Never embellish, summarize or add context. "
                    "Output one JSON object: {\"english\": \"...\"}."
                ),
            },
            {"role": "user", "content": json.dumps({"vi": vi}, ensure_ascii=False)},
        ],
    }
    request = Request(
        endpoint,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=12) as response:
            raw = response.read(8193)
        if len(raw) > 8192:
            return None
        answer = json.loads(raw)
        text = json.loads(str((answer.get("message") or {}).get("content") or ""))
        value = str(text.get("english") or "").strip()
        return value if 4 <= len(value) <= 400 else None
    except (ValueError, TypeError, KeyError, OSError, TimeoutError):
        return None


def _grammar_consistent(source: str, reverse: str) -> bool:
    """Fail closed on person, question/negation and added conditionals.

    A semantically similar paraphrase can still reverse a question's
    grammatical subject (e.g. asking YOU versus asking about HE).
    """
    def tokens(value: str) -> set[str]:
        return set(_TOKEN.findall(value.casefold().replace("’","'")))
    a,b=tokens(source),tokens(reverse)
    # A translation must not change the interrogative intent.
    if source.strip().endswith("?") != reverse.strip().endswith("?"):
        return False
    for term in ("where","when","why","how","who","whose","which"):
        if term in a and term not in b:
            return False
    if "if" in b and "if" not in a:
        return False
    for pronouns in (
        {"i","me","my","mine"},
        {"you","your","yours"},
        {"we","us","our","ours"},
        {"he","him","his"},
        {"she","her","hers"},
        {"they","them","their","theirs"},
    ):
        # Compare grammatical persons only if represented in source. Some
        # possessives are conventionally omitted in Vietnamese and may be
        # restored differently by reverse translation; rejecting them is safe.
        if a & pronouns and not (b & pronouns):
            return False
    neg=lambda ts: any(x in ts for x in (
        "not","no","never","without","cannot","can't","won't",
        "didn't","doesn't","don't","isn't","aren't","wasn't","weren't",
    ))
    neg_a=neg(a) or bool(re.search(r"n['’]t\b",source.casefold()))
    neg_b=neg(b) or bool(re.search(r"n['’]t\b",reverse.casefold()))
    if neg_a and not neg_b:
        return False
    # Names explicitly present in the source (excluding sentence-initial
    # capitalisation) must stay in a source-preserving translation.
    names=[match.group(0) for match in re.finditer(r"\b[A-Z][a-z]{2,}\b",source)]
    # Capitalised sentence-initial content names must remain represented;
    # ordinary pronouns, determiners and question words are not names.
    non_names={"I","You","We","They","He","She","It","This","That",
               "These","Those","The","A","An","What","Where","When",
               "Why","Who","How","Which","Can","Do","Did","Does",
               "Is","Are","Were","Was","If","In","At","For","My",
               "Our","Your","His","Her","There","Please"}
    names=[name for name in names if name not in non_names]
    for name in names:
        if name.casefold() not in b:
            return False
    return True


def _token_recall(source: str, reverse: str) -> float:
    from collections import Counter
    a,b=Counter(_content_tokens(source)),Counter(_content_tokens(reverse))
    return sum(min(count,b[t]) for t,count in a.items())/max(1,sum(a.values()))


@lru_cache(maxsize=256)
def _semantic_similarity(english: str, reversed_english: str) -> float | None:
    """Independent frozen offline E5 representation, never a Gold verdict."""
    try:
        from src.rag.e5_embedder import E5SmallEmbedder
        from src.rag.embedder import cosine
        model=E5SmallEmbedder()
        va,vb=model.embed((english,reversed_english))
        return float(cosine(va,vb))
    except (ImportError,OSError,RuntimeError,ValueError):
        return None


def verified_model_sentence_translation(
    english: str, proposed_vi: str | None,
    *, book_lexicon: dict[str, dict] | None = None,
    reverse_translation: str | None = None,
    semantic_similarity: float | None = None,
) -> str | None:
    """Accept a proposed LLM rendering only after existing + roundtrip QA.

    reverse_translation may be injected in unit tests. Real callers obtain a
    bounded reverse translation using the configured LOCAL Ollama model.
    """
    from .unit_language_validation_v1 import accepted_sentence_translation

    candidate = accepted_sentence_translation(
        english, proposed_vi, book_lexicon=book_lexicon,
    )
    if not candidate:
        return None
    reverse = reverse_translation
    if reverse is None:
        try:
            from src.llm import cloud_provider
            if cloud_provider.is_active():
                schema={"type":"object","additionalProperties":False,
                        "properties":{"english":{"type":"string"}},"required":["english"]}
                value=cloud_provider.generate_json([
                    {"role":"system","content":"Translate this Vietnamese sentence back into natural English, preserving every source detail, subject, negation, names and questions. JSON field english only."},
                    {"role":"user","content":candidate}],schema,task="translation",timeout=10,tokens=140)
                reverse=value["english"]
            else:
                from src.llm.manager import config
                model, endpoint, *_ = config("unit_language")
                reverse = _reverse_translate(candidate, model, endpoint)
        except (KeyError, ValueError, TypeError, OSError):
            return None
    if not reverse or not _grammar_consistent(english, reverse):
        return None
    if roundtrip_preserves_content(english, reverse):
        return candidate
    # Strict lexical equality often rejects legitimate inflections or
    # synonymous back-translations. Use a SECOND local, offline embedding
    # model only for a narrow, source-preserving rescue. A high semantic
    # score is insufficient without substantial lexical agreement.
    if semantic_similarity is None:
        # Tests that supply a reverse translation remain deterministic
        # unless a semantic score is injected by the test itself.
        if reverse_translation is not None:
            return None
        semantic_similarity=_semantic_similarity(english,reverse)
    recall=_token_recall(english,reverse)
    if (semantic_similarity is not None
            and ((semantic_similarity >= .98 and recall >= .60)
                 or (semantic_similarity >= .965 and recall >= .75))):
        return candidate
    return None
