"""Student-facing source-safe vocabulary and simple sentence rendering.

Never exposes internal AI/OCR review status or prints visibly malformed glosses.
Source-image checks are traceable, not independent-human Gold.
Uncertain machine drafts stay in working/review data, not student answer text.
All source-image entries are DATA keyed by physical SHA/page/Block, never
grade/Unit/headword conditionals in QA code.
"""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

from .unit_source_glossary_v2 import ROOT, _cached_verified_pdf

VISUAL_ROOT = Path("data/working/unit_wordlist_visual_checks_v5")
_GRAPH = re.compile(r"^urn:alphamini:kb-v3:source:([a-f0-9]{64})$")
_ASCII_WORD = re.compile(r"^[a-z][a-z' -]*$", re.I)
# Only Vietnamese orthographic letters, not unrelated Latin accents introduced by
# mixed OCR (e.g. nǎng/döng). Diacritics are normalized by Unicode NFC.
_VI_LETTERS = ("abcdefghijklmnopqrstuvwxyz"
               "àáảãạăằắẳẵặâầấẩẫậ"
               "èéẻẽẹêềếểễệìíỉĩị"
               "òóỏõọôồốổỗộơờớởỡợ"
               "ùúủũụưừứửữựỳýỷỹỵđ")
_VI_TEXT = re.compile(r"^[" + re.escape(_VI_LETTERS + _VI_LETTERS.upper()) + r" ,;()/-]{2,160}$")
_SOURCE_MARKERS = ("ocr wordlist", "chưa duyệt", "chưa xác minh",
                   "chưa phải gold", "wordlist cần", "dịch tham khảo")


def _sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as file:
        for part in iter(lambda: file.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


@lru_cache(maxsize=32)
def _read_checks(path: str, size: int, modified_ns: int) -> dict:
    try:
        data = json.loads(Path(path).read_text("utf8"))
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def source_image_word_meanings(profile: dict, selected: list[dict],
                               book_glosses: dict[str, dict]) -> dict[str, dict]:
    """Only accept image readings anchored to a real Wordlist row and PDF SHA."""
    match = _GRAPH.fullmatch(str(profile.get("source_graph") or ""))
    if not match:
        return {}
    sha = match.group(1)
    pdf = ROOT / "data/canonical" / ("s-" + sha[:32]) / "sources/original.pdf"
    ledger = ROOT / VISUAL_ROOT / (sha + ".json")
    if not pdf.is_file() or not ledger.is_file():
        return {}
    st = pdf.stat()
    if _cached_verified_pdf(str(pdf), st.st_size, st.st_mtime_ns) != sha:
        return {}
    stat = ledger.stat()
    data = _read_checks(str(ledger), stat.st_size, stat.st_mtime_ns)
    if (data.get("source_sha256") != sha or
            data.get("status") != "MODEL_VISUAL_PDF_SOURCE_CHECK_NOT_HUMAN_GOLD" or
            data.get("independent_human_gold") is not False):
        return {}
    words = {str(term.get("word") or "").casefold(): term for term in selected}
    result: dict[str, dict] = {}
    for row in data.get("items", []):
        if not isinstance(row, dict) or row.get("human_gold") is not False:
            continue
        key = str(row.get("word") or "").casefold()
        term, book = words.get(key), book_glosses.get(key)
        if not term or not book or key in result:
            continue
        if (row.get("source_sha256") != sha
                or row.get("wordlist_page") != book.get("wordlist_page")
                or row.get("wordlist_block") != book.get("wordlist_block")
                or row.get("raw_meaning_ocr") != book.get("meaning_vi")
                or book.get("status") != "unreviewed_wordlist_ocr"):
            continue
        meaning = str(row.get("meaning_vi") or "").strip()
        if not _VI_TEXT.fullmatch(meaning):
            continue
        image_name = str(row.get("visual_evidence") or "")
        image_root = (ROOT / "data/reports/qa/unit_wordlist_pdf_visual_v5").resolve()
        image = (ROOT / image_name).resolve()
        # A ledger may include multiple original-PDF images only from this
        # dedicated SHA-pinned evidence location; never arbitrary file access.
        if not (image.is_relative_to(image_root)
                and image.is_file()
                and _sha_file(image) == row.get("visual_evidence_sha256")):
            continue
        result[key] = {"meaning_vi": meaning, "source_sha256": sha,
                       "wordlist_page": row["wordlist_page"],
                       "wordlist_block": row["wordlist_block"],
                       "machine_visual_not_gold": True}
    return result


def is_name_in_source(profile: dict, word: str) -> bool:
    """A capitalized character name mentioned in an exercise is not a gloss."""
    found = [
        str(row.get("word") or "")
        for row in profile.get("vocabulary") or []
        if str(row.get("word") or "").casefold() == word.casefold()
    ]
    return bool(found) and all(x[:1].isupper() and x[1:].islower() for x in found)


def meaningful_gloss(value: str | None) -> str | None:
    result = str(value or "").strip(" ,;.")
    # The standalone OCR-letter guard must not reject normal Vietnamese
    # medical terms with the valid one-letter syllable “y”.
    letter_check = re.sub(r"\by\s+(?=(?:tá|tế|học|khoa)\b)", "", result.casefold())
    letter_check = re.sub(r"\bbò\s+u\b", "bò", letter_check)
    if (not _VI_TEXT.fullmatch(result)
            or any(term in result.casefold() for term in _SOURCE_MARKERS)
            or re.search(r"(?:^|[ ,;])(?:[a-zđ])(?:$|[ ,;])", letter_check)):
        return None
    return result


def choose_student_gloss(*, reviewed: str | None, visual: str | None,
                         curated: str | None, machine_visual: str | None,
                         dictionary: str | None,
                         model_source: str | None = None) -> str | None:
    for candidate in (reviewed, visual, curated, model_source, machine_visual, dictionary):
        good = meaningful_gloss(candidate)
        if good:
            return good
    return None


def compositional_sentence_translation(english: str,
                                       vocabulary: dict[str, str]) -> str | None:
    """Tiny deterministic grammar for source sentences; never calls a model.

    If any content word is not grounded in the current checked vocabulary or
    curated dictionary, decline instead of producing half a sentence.
    """
    original = str(english or "").strip()
    en = original.replace("’", "'")
    subject = {
        "she": "Cô ấy", "he": "Cậu ấy", "it": "Nó", "they": "Họ",
        "we": "Chúng tôi", "you": "Bạn", "i": "Tôi",
    }
    # Common pronoun + copula + adjective coordination, across any book.
    pattern = re.fullmatch(
        r"(She|He|It|They|We|You|I)(?:'s|'re|'m| is| are| am) "
        r"([A-Za-z]+) and ([A-Za-z]+)[.!?]?", en, re.I,
    )
    if pattern:
        who, first, second = (x.casefold() for x in pattern.groups())
        a, b = vocabulary.get(first), vocabulary.get(second)
        if a and b:
            return subject[who] + " " + a.split(",")[0].strip() + " và " + b.split(",")[0].strip() + "."
    # Basic subject + 'have a new noun at/in place': no invented context.
    possession = re.fullmatch(
        r"(I|We|They|You|He|She) (?:have|has) (?:a|an) new "
        r"([A-Za-z]+) (at|in) ([A-Za-z]+)[.!?]?", en, re.I,
    )
    if possession:
        who, noun, position, location = (x.casefold() for x in possession.groups())
        a, b = vocabulary.get(noun), vocabulary.get(location)
        if a and b:
            prep = "ở" if position == "at" else "trong"
            noun_vi = a.split(",")[0].strip()
            if noun_vi == "bạn bè":
                noun_vi = "người bạn"
            return (subject[who] + " có một " + noun_vi + " mới " +
                    prep + " " + b.split(",")[0].strip() + ".")
    # Reusable present-simple activity frame: subject + verb + object,
    # optionally preceded or followed by a day. Every translated object
    # must be grounded in the current Unit source or curated dictionary.
    weekly = re.fullmatch(
        r"(?:(On [A-Za-z]+s?),\s+)?"
        r"(I|We|You|They|He|She)\s+(listen to|play|do)\s+"
        r"([A-Za-z]+)(?:\s+on\s+([A-Za-z]+s?))?[.!?]?",
        en, re.I,
    )
    if weekly:
        prefix, who, verb, noun, suffix = weekly.groups()
        who, noun, verb = who.casefold(), noun.casefold(), verb.casefold()
        object_vi = vocabulary.get(noun)
        day = (prefix.split(" ", 1)[1] if prefix else suffix)
        day_key = (day or "").casefold()
        day_vi = vocabulary.get(day_key)
        if day and not day_vi:
            from .unit_language_validation_v1 import _WEEKDAY_GLOSSES
            day_vi = _WEEKDAY_GLOSSES.get(day_key.rstrip("s"))
        if (object_vi and (not day or day_vi) and
                verb in {"listen to", "play", "do"}):
            object_text = object_vi.split(",")[0].strip()
            if verb == "listen to" and object_text.casefold().startswith("môn "):
                object_text = object_text[4:].lower()
            action = {"listen to": "nghe", "play": "chơi", "do": "làm"}[verb]
            base = subject[who] + " " + action + " " + object_text
            if day_vi:
                day_text = "các ngày " + day_vi if day_key.endswith("s") else day_vi
                if prefix:
                    return "Vào " + day_text + ", " + base[:1].lower() + base[1:] + "."
                return base + " vào " + day_text + "."
            return base + "."
    return None
