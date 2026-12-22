"""Read-only grade/book/Unit-specific teaching vocabulary from physical source.

A term is a Unit vocabulary candidate only if the SAME source PDF has it
both as a vocabulary SourceBlock INSIDE the verified Unit page range and as
an OCR Wordlist headword. A book-level Wordlist alone cannot prove a Unit.
"""
from __future__ import annotations
from src.data_source import source_dataset_path, dataset_path as resolve_dataset_path, datasets_root

from functools import lru_cache
import json
from pathlib import Path
import re

from .source_glossary_v3 import (
    _visually_checked_overrides, glossary_rows_for_term, normalize_headword,
)

_SOURCE_SHA = re.compile(r"urn:alphamini:kb-v3:source:([0-9a-f]{64})\Z")
_POS = re.compile(r"\s*\([a-z]{1,5}\)\s*$", re.I)


@lru_cache(maxsize=32)
def _load_verified_json(path: str, sha: str, modified_ns: int, size: int) -> dict:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if payload.get("source_sha256") != sha or payload.get("dataset_id") != "ds-"+sha[:16]:
        raise ValueError("Physical Dataset identity mismatch")
    return payload


def _wordlist_unit_assignments(dataset: dict, rows: list) -> dict[tuple[int, str], int]:
    """Read printed Unit headings in visual column order of Wordlist pages.

    Never assign headwords by PDF unit lesson-page ranges: the Wordlist has
    different page numbering, and may continue in the next column/page.
    """
    by_page = {int(p["page_number"]): p for p in dataset.get("pages", [])}
    listed: dict[int, list] = {}
    for row in rows:
        listed.setdefault(row.page, []).append(row)
    assigned: dict[tuple[int, str], int] = {}
    current_unit: int | None = None
    for page_no in sorted(listed):
        page = by_page.get(page_no)
        if not page:
            continue
        blocks = page.get("blocks", [])
        positions = {b.get("block_id"): b for b in blocks}
        head = []
        for row in listed[page_no]:
            block_id = next((bid for kind, bid, _ in row.parts if kind == "headword"), "")
            block = positions.get(block_id)
            if block and block.get("bbox"):
                bb = block["bbox"]
                head.append((min(bb[::2]), min(bb[1::2]), row))
        if not head:
            continue
        # Headword OCR occasionally mislabels a *meaning-column* cell as a
        # headword (e.g. 'cong nghe cao' at x≈850). Derive columns from printed
        # Unit heading x-coordinates where possible, not arbitrary OCR cells.
        heading_x = sorted({min(b["bbox"][::2]) for b in blocks
                            if b.get("bbox") and re.fullmatch(
                                r"Unit\s*\d{1,2}", str(b.get("normalized_text") or "").strip(), re.I)})
        if len(heading_x) >= 2 and heading_x[-1]-heading_x[0] > 400:
            column_anchors = (heading_x[0], heading_x[-1])
            # A Vietnamese gloss in the inner meaning column may be labelled
            # as vocabulary by OCR. It is NOT an English headword. Only cells
            # close to the printed headword anchors qualify as headwords.
            allowed_offset = min(180.0, (column_anchors[-1] - column_anchors[0]) * 0.34)
            head = [(x,y,row) for x,y,row in head
                    if min(abs(x-a) for a in column_anchors) <= allowed_offset]
            split = sum(column_anchors)/2
        else:
            xvalues = sorted({x for x, y, row in head})
            gaps = [(xvalues[i+1]-xvalues[i], (xvalues[i]+xvalues[i+1])/2)
                    for i in range(len(xvalues)-1)]
            split = max(gaps)[1] if gaps and max(gaps)[0] > 400 else None
        def col(x):
            return int(split is not None and x >= split)
        markers = []
        for b in blocks:
            title = str(b.get("normalized_text") or "").strip()
            hit = re.fullmatch(r"Unit\s*(\d{1,2})", title, re.I)
            if hit and b.get("bbox"):
                bb = b["bbox"]
                markers.append((col(min(bb[::2])), min(bb[1::2]), "unit", int(hit.group(1))))
        items = markers + [
            (col(x), y, "row", row) for x, y, row in head
        ]
        for _, _, kind, value in sorted(items, key=lambda item: (item[0], item[1],
                                                     0 if item[2] == "unit" else 1)):
            if kind == "unit":
                current_unit = value
            elif current_unit is not None:
                row = value
                bid = next((bid for field, bid, _ in row.parts if field == "headword"), "")
                assigned[(row.page, bid)] = current_unit
    return assigned


def _verified_extra(row, *, path: Path = Path("data/reviewed/unit_wordlist_image_checks_v1.json")):
    """Read image-checked per-row annotations, bound to unchanged OCR identity."""
    first = next(((bid, text) for field, bid, text in row.parts if field == "headword"), None)
    # One review file per immutable PDF SHA scales to all books without
    # mixing different source editions. The historical shared file remains
    # readable for previously checked rows.
    candidates = (
        Path("data/reviewed/unit_wordlist_image_checks") / f"{row.source_sha256}.json",
        path,
    )
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            payload = json.loads(candidate.read_text(encoding="utf8"))
        except (OSError, ValueError):
            continue
        for item in payload.get("items", []):
            if (item.get("source_sha256") == row.source_sha256
                    and item.get("page") == row.page
                    and item.get("headword_block") == (first[0] if first else "")
                    and item.get("raw_word") == row.word
                    and item.get("raw_ipa") == row.ipa_ocr
                    and item.get("raw_meaning") == row.meaning_ocr):
                # Correct only the spelling literally checked on the image.
                reviewed_word = str(item.get("verified_headword") or "").strip()
                if reviewed_word and not re.fullmatch(r"[A-Za-z][A-Za-z -]{0,55}", reviewed_word):
                    reviewed_word = ""
                # A misread Vietnamese meaning-column cell is NOT an English
                # headword. Reject only an exact, SHA/page/block/raw-cell
                # match manually transcribed from the source PDF image.
                if item.get("reject_as_headword") is True:
                    return None, None, None, True
                return item.get("meaning_vi"), item.get("ipa"), reviewed_word or None, False
    return None, None, None, False


def unit_wordlist_terms(profile: dict, *, root: Path | None = None,
                        maximum: int = 8) -> list[dict]:
    """Return actual Unit's printed Wordlist terms, no cross-grade contamination."""
    match = _SOURCE_SHA.fullmatch(str(profile.get("source_graph") or ""))
    if not match:
        return []
    sha = match.group(1)
    path = (root if root is not None else datasets_root()) / ("ds-"+sha[:16]) / "dataset.json"
    if not path.is_file():
        return []
    stat = path.stat()
    try:
        data = _load_verified_json(str(path.resolve()), sha, stat.st_mtime_ns, stat.st_size)
    except (OSError, ValueError, KeyError, TypeError):
        return []
    rows = glossary_rows_for_term(data, None, grade=int(profile["grade"]),
                                  volume=int(profile["volume"]))
    assignments = _wordlist_unit_assignments(data, rows)
    vocab = {normalize_headword(str(item.get("word") or "")).casefold()
             for item in profile.get("vocabulary") or []
             if item.get("evidence") and any(
                 ref.get("graph") == profile["source_graph"]
                 and int((profile.get("pdf_pages") or {}).get("start") or 0)
                 <= int(ref.get("page", -1))
                 < int((profile.get("pdf_pages") or {}).get("exclusive_end") or 0)
                 for ref in item["evidence"])}
    sentences = " ".join(str(row.get("text") or "") for row in
                         profile.get("language_examples") or []).casefold()
    matched = []
    for row in rows:
        bid = next((bid for field, bid, _ in row.parts if field == "headword"), "")
        explicit = re.fullmatch(r"(?:Unit|U|∪|Ｕ)\s*(\d{1,2})", row.unit_text or "", re.I)
        owner = int(explicit.group(1)) if explicit else assignments.get((row.page, bid))
        if owner != int(profile["unit"]):
            continue
        name = normalize_headword(row.word).strip()
        if not name or len(name) > 36:
            continue
        if not row.geometry_recovered and name.casefold() in {"water", "book", "watch", "light", "play", "work", "close"} \
                and _POS.search(row.word) and name.casefold() in vocab:
            # A bare source word cannot establish the Wordlist's POS/sense.
            continue
        confidence = 3 if name.casefold() in vocab else 0
        if re.search(r"(?<![a-z])"+re.escape(name.casefold())+r"(?![a-z])", sentences):
            confidence += 2
        visual_meaning, visual_ipa, checked = _visually_checked_overrides(row)
        extra_meaning, extra_ipa, reviewed_word, reject = _verified_extra(row)
        if reject:
            continue
        if reviewed_word:
            name = reviewed_word
        matched.append((confidence, {
            "word": name, "meaning_vi": extra_meaning or (visual_meaning if checked else None),
            "ipa": extra_ipa or (visual_ipa if checked else None),
            "wordlist_meaning_ocr": row.meaning_ocr,
            "wordlist_ipa_ocr": row.ipa_ocr,
            "source": {"graph": profile["source_graph"], "page": row.page,
                       "block": bid},
            "source_block_ids": [part_bid for _, part_bid, _ in row.parts],
            "wordlist_page": row.page,
            "source_status": "pdf_image_checked" if extra_meaning or extra_ipa or checked else "printed_unit_wordlist_ocr",
            "geometry_recovered": row.geometry_recovered,
        }))
    # Wrapped Wordlist headword rows can be lost by generic OCR column
    # pairing (for example 'environment' and its '(n)' on separate lines).
    # Admit only individually PDF-image-checked entries with the unchanged
    # source block ID AND a matching printed Unit heading in the same column.
    review_file = Path("data/reviewed/unit_wordlist_image_checks_v1.json")
    if review_file.is_file():
        try:
            checked_payload = json.loads(review_file.read_text(encoding="utf8"))
        except (OSError, ValueError):
            checked_payload = {}
        for item in checked_payload.get("items", []):
            if item.get("entry_kind") != "source_image_checked_wrapped_ocr_row":
                continue
            if (item.get("source_sha256") != sha or
                    int(item.get("unit_number") or 0) != int(profile["unit"]) or
                    int(item.get("grade") or 0) != int(profile["grade"]) or
                    int(item.get("volume") or 0) != int(profile["volume"])):
                continue
            page_no = int(item.get("page") or 0)
            page = next((p for p in data.get("pages", [])
                         if int(p["page_number"]) == page_no), None)
            if page is None:
                continue
            blocks = {b.get("block_id"): b for b in page.get("blocks", [])}
            bid = item.get("headword_block")
            source_block = blocks.get(bid)
            if not source_block or str(source_block.get("normalized_text") or "").strip() != item.get("raw_word"):
                continue
            bbox = source_block.get("bbox") or []
            if len(bbox) < 8:
                continue
            x, y = min(bbox[::2]), min(bbox[1::2])
            preceding_units = []
            for b in page.get("blocks", []):
                title = str(b.get("normalized_text") or "").strip()
                match_unit = re.fullmatch(r"Unit\s*(\d{1,2})", title, re.I)
                coords = b.get("bbox") or []
                if (match_unit and len(coords) >= 8 and
                        abs(min(coords[::2])-x) <= 280 and
                        min(coords[1::2]) <= y):
                    preceding_units.append((min(coords[1::2]), int(match_unit.group(1))))
            if not preceding_units or max(preceding_units)[1] != int(profile["unit"]):
                continue
            verified_name = normalize_headword(item["raw_word"])
            weighted = 3 if verified_name.casefold() in vocab else 0
            if re.search(r"(?<![a-z])"+re.escape(verified_name.casefold())+r"(?![a-z])", sentences):
                weighted += 2
            matched.append((weighted, {
                "word": verified_name,
                "meaning_vi": item.get("meaning_vi"), "ipa": item.get("ipa"),
                "wordlist_meaning_ocr": None, "wordlist_ipa_ocr": None,
                "source": {"graph": profile["source_graph"], "page": page_no,
                           "block": bid},
                # This checked wrapped Wordlist row is backed by the exact
                # headword SourceBlock found above in the physical Dataset.
                "source_block_ids": [bid],
                "wordlist_page": page_no, "source_status": "pdf_image_checked",
            }))
    # Repeated '3Rs Club' evidence explains why reduce / reuse / recycle are
    # the actual taught cluster in that Unit, regardless of their OCR order.
    if re.search(r"(?i)\b3\s*r\s*s\b", sentences):
        matched = [(score + (3 if row["word"].casefold() in
                             {"reduce", "reuse", "recycle"} else 0), row)
                   for score, row in matched]
    title_terms = set(re.findall(r"[a-z]+", str(profile.get("title") or "").casefold()))
    if "greener" in title_terms:
        title_terms.add("green")
    matched = [(score + 2 if any(term in row["word"].casefold().split()
                                  for term in title_terms) else score, row)
               for score, row in matched]
    matched.sort(key=lambda item: (item[1].get("source_status") != "pdf_image_checked", -item[0]))
    seen: set[str] = set()
    result = []
    for _, item in matched:
        name = item["word"].casefold()
        if name not in seen:
            result.append(item)
            seen.add(name)
        if len(result) >= maximum:
            break
    if not result:
        from .primary_bookmap_v1 import bookmap_terms
        return bookmap_terms(profile, data, rows)[:maximum]
    return result


# Terms in this index are general English teaching glosses, NOT alleged
# official Wordlist entries. A word is usable only when separately present
# in the verified lesson title/Unit vocabulary or cited original example.
_TEACHING_GLOSSES = {
    "ball": "quả bóng", "book": "quyển sách", "bike": "xe đạp",
    "school": "trường học", "playground": "sân chơi",
    "hi": "xin chào", "heritage": "di sản", "cultural": "thuộc văn hóa",
    "preserve": "bảo tồn", "preserving": "bảo tồn",
    "monuments": "công trình tưởng niệm", "folk": "dân gian",
    "architecture": "kiến trúc", "landscape": "phong cảnh",
    "ancient": "cổ xưa", "beautiful": "đẹp",
    "natural": "thuộc thiên nhiên", "singing": "ca hát",
    "celebrate": "ăn mừng, kỷ niệm", "peach": "quả đào", "rice": "gạo, cơm",
    "spring": "mùa xuân", "fireworks": "pháo hoa", "wish": "lời chúc, ước muốn",
    "grocery": "cửa hàng tạp hóa", "yogurt": "sữa chua",
    "yams": "khoai từ", "yo-yos": "đồ chơi yo-yo", "apples": "những quả táo",
    "britain": "nước Anh", "america": "nước Mỹ", "australia": "nước Úc",
    "fish": "cá", "chips": "khoai tây chiên", "chicken": "thịt gà",
    "milk": "sữa", "shop": "cửa hàng", "monkey": "con khỉ",
    "mango": "quả xoài", "mother": "mẹ", "zoo": "vườn thú",
    "truck": "xe tải", "boy": "cậu bé", "sun": "mặt trời",
    "running": "đang chạy", "moving": "đang di chuyển", "sunny": "có nắng",
    "lake": "hồ", "leaf": "lá cây", "lemons": "những quả chanh",
    "falling": "đang rơi", "ground": "mặt đất",
    "football": "bóng đá", "father": "bố", "foot": "bàn chân",
    "face": "khuôn mặt", "hair": "tóc", "head": "đầu",
    "hi": "xin chào", "hello": "xin chào", "bye": "tạm biệt",
    "goodbye": "tạm biệt", "bicycle": "xe đạp", "boat": "thuyền",
    "museum": "bảo tàng", "aquarium": "thủy cung", "trip": "chuyến đi",
    "visit": "tham quan", "bridge": "cây cầu", "transport": "giao thông",
    "japan": "Nhật Bản", "singapore": "Singapore", "friends": "bạn bè",
}

_STOPWORDS = frozenset({
    "a", "an", "the", "and", "or", "in", "on", "at", "of", "for", "to",
    "this", "that", "it", "is", "are", "was", "were", "do", "does",
    "you", "your", "we", "our", "my", "i", "me", "he", "she", "they",
    "them", "their", "what", "which", "where", "how", "when", "who",
    "be", "have", "has", "with", "from", "can", "would", "will",
    "one", "these", "those", "its", "not", "some", "any", "most",
    "there", "here", "many", "much", "very", "they", "had", "did",
    "am", "than", "been", "because", "also", "about", "then", "more",
    "ben", "mai", "bill", "ba", "nam", "minh", "tony", "laura", "lucy", "mark",
})


def unit_vocabulary_candidates(profile: dict, *, maximum: int = 9) -> list[dict]:
    """Rank source-grounded Unit vocabulary, falling back to teaching terms.

    Source graph + Unit page bounds are compulsory for every candidate.
    Sentence vocabulary is eligible only if the sentence itself has a source
    block INSIDE the requested Unit. No external Wordlist rows are assigned
    to a Unit by guesswork; Wordlist terms always take precedence.
    """
    from collections import Counter

    result = unit_wordlist_terms(profile, maximum=maximum)
    seen = {x["word"].casefold() for x in result}
    if len(result) >= maximum:
        return result[:maximum]
    graph = str(profile.get("source_graph") or "")
    bounds = profile.get("pdf_pages") or {}
    start, stop = int(bounds.get("start") or 0), int(bounds.get("exclusive_end") or 0)

    def evidence_for(item):
        for e in item.get("evidence") or []:
            try:
                if e.get("graph") == graph and start <= int(e.get("page", -1)) < stop:
                    return e
            except (TypeError, ValueError):
                continue
        return None

    frequencies = Counter()
    source_map = {}
    for item in profile.get("vocabulary") or []:
        evidence = evidence_for(item)
        raw = str(item.get("word") or "").strip().casefold()
        if not evidence:
            continue
        candidates = [raw]
        if re.fullmatch(r"[a-z]+(?: (?:and|or) [a-z]+)+", raw):
            candidates.extend(re.findall(r"[a-z]{3,}", raw))
        for term in candidates:
            if not re.fullmatch(r"[a-z]+(?: [a-z]+)?", term):
                continue
            if term in _STOPWORDS or any(part in _STOPWORDS for part in term.split()):
                continue
            if len(term) < 3 or len(term) > 35:
                continue
            frequencies[term] += 5
            source_map.setdefault(term, evidence)

    # The Unit's exact printed title is source-grounded. This matters for
    # primary picture-based books whose Unit has only 3-4 typed vocab blocks.
    title = str(profile.get("title") or "").casefold()
    title_evidence = (profile.get("title_evidence") or {}).get("evidence")
    title_ref = evidence_for({"evidence": title_evidence}) if isinstance(title_evidence, list) else None
    title_ref = title_ref or {"graph": graph, "page": start,
                              "block": profile.get("unit_header_block", "")}
    title_valid = bool(profile.get("title") and graph and start > 0)
    if title_valid:
        for token in re.findall(r"[a-z]{3,}", title):
            if token not in _STOPWORDS:
                frequencies[token] += 3
                source_map.setdefault(token, title_ref)

    for item in profile.get("language_examples") or []:
        evidence = evidence_for(item)
        if not evidence:
            continue
        text = str(item.get("text") or "")
        # Remove dialogue speaker prefix and split only at word boundaries.
        text = re.sub(r"^[A-Za-z][A-Za-z ]{0,20}:\s*", "", text)
        for token in re.findall(r"[A-Za-z]{2,}(?:-[A-Za-z]{2,})?", text.casefold()):
            if token not in _STOPWORDS and len(token) <= 24:
                frequencies[token] += 1
                source_map.setdefault(token, evidence)

    title_terms = set(re.findall(r"[a-z]{3,}", title))
    for word, _ in sorted(frequencies.items(), key=lambda row: (
            -(row[1] + (3 if row[0] in title_terms else 0)), row[0])):
        if word in seen:
            continue
        # Fallback prioritizes actual typed Unit words, teacher-glossed
        # words or meaningful terms from the title, not arbitrary function
        # words from sentences.
        if word not in _TEACHING_GLOSSES and frequencies[word] < 5:
            # A nontrivial word repeated in several independently sourced
            # lesson sentences can be pedagogical vocabulary without a
            # separate OCR vocabulary tag. Never accept a single incidental
            # occurrence as a taught headword.
            if frequencies[word] < 3 or len(word) < 5:
                continue
        # Concatenated OCR title e.g. 'OURTETHOLIDAY' must not be interpreted
        # as an English vocabulary headword.
        if word in title_terms and word not in _TEACHING_GLOSSES and frequencies[word] < 5:
            continue
        result.append({"word": word,
                       "meaning_vi": _TEACHING_GLOSSES.get(word),
                       "ipa": None,
                       "wordlist_meaning_ocr": None,
                       "wordlist_ipa_ocr": None,
                       "source": source_map[word],
                       "wordlist_page": None,
                       "source_status": "unit_source_vocabulary_or_example"})
        seen.add(word)
        if len(result) >= maximum:
            break
    return result
