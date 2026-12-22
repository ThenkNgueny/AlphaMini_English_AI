"""Unified source-backed lookup for individual English vocabulary headwords.

A full Unit Wordlist and a single-headword question MUST consume identical
source-image-reviewed entries. This reader never adds a dictionary gloss or
IPA: every returned lexical value is from SHA-bound original-PDF reviews or
from the published Fuseki Wordlist with exact physical SourceBlock readback.

Do not put vocabulary words, book names or grades in production routing code.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import TYPE_CHECKING

from .source_glossary_v3 import normalize_headword

if TYPE_CHECKING:
    from .service import QAService, QAResult
    from .intent_classifier import IntentDecision
    from .entity_linker import EntityLinkingResult


_SOURCE_PREFIX = "urn:alphamini:kb-v3:source:"
_SHA_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
_UNIT_FILE = re.compile(r"unit-([0-9]{2})\.json\Z")
_ENGLISH_WORD = re.compile(r"[A-Za-z][A-Za-z '\-]{0,75}\Z")



def _qa_reader():
    """Use the established mtime-keyed Dataset cache across QA lexical turns.

    Full PDF JSON (hundreds of pages) was being reloaded separately for every
    single-word query, costing seconds per turn. Share the existing cache
    used by source_glossary_v3, not a new stale Wordlist/translation cache.
    """
    from src.rag.kb_adapter import KBDataReader
    from .source_glossary_v3 import _load_physical_dataset_cached

    class CachedSourceReader(KBDataReader):
        def _dataset(self, source):
            path = source.dataset_path
            stat = path.stat()
            return _load_physical_dataset_cached(
                str(path.resolve()), source.source_sha256,
                stat.st_mtime_ns, stat.st_size,
            )

    return CachedSourceReader()


def scoped_books(service: "QAService", entities: "EntityLinkingResult") -> list[tuple[str, int, int]]:
    idx = service._graph_index()
    grades, volumes = set(entities.grades), set(entities.volumes)
    books: list[tuple[str, int, int]] = []
    for graph in idx.dataset_graphs:
        rows = idx.dataset_books.get(graph)
        if not rows:
            continue
        grade, volume = int(rows[0].grade), int(rows[0].volume)
        sha = graph.removeprefix(_SOURCE_PREFIX)
        if (not graph.startswith(_SOURCE_PREFIX)
                or not _SHA_PATTERN.fullmatch(sha)
                or (grades and grade not in grades)
                or (volumes and volume not in volumes)):
            continue
        books.append((graph, grade, volume))
    return books


def reviewed_source_terms(
    service: "QAService", term: str,
    entities: "EntityLinkingResult",
    *, books: list[tuple[str, int, int]] | None = None,
) -> list[dict]:
    """Read existing image-checked Unit glossary entries with full provenance.

    Quick term-filter before SHA/PDF-image verification prevents reading and
    hashing every textbook PDF for every short lexical question.
    Verification itself is delegated to the SAME validator used by full Unit
    wordlist output; no second, easier evidence gate is introduced.
    """
    from .unit_source_glossary_v2 import ROOT
    from .unit_glossary_image_review_v1 import image_reviewed_unit_wordlist

    word = normalize_headword(term)
    if not _ENGLISH_WORD.fullmatch(word):
        return []
    selected = books if books is not None else scoped_books(service, entities)
    requested_units = set(entities.units)
    reader = _qa_reader()
    found: list[dict] = []
    for graph, grade, volume in selected:
        sha = graph.removeprefix(_SOURCE_PREFIX)
        source_folder = ROOT / "data" / "reviewed" / "unit_glossary_image_transcriptions" / sha
        if not source_folder.is_dir():
            continue
        for ledger_path in sorted(source_folder.glob("unit-??.json")):
            m = _UNIT_FILE.fullmatch(ledger_path.name)
            if not m:
                continue
            unit = int(m.group(1))
            if requested_units and unit not in requested_units:
                continue
            try:
                ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                continue
            if (not isinstance(ledger, dict)
                    or ledger.get("source_sha256") != sha
                    or ledger.get("grade") != grade
                    or ledger.get("volume") != volume
                    or ledger.get("unit") != unit):
                continue
            items = ledger.get("items")
            if not isinstance(items, list) or not any(
                isinstance(item, dict)
                and normalize_headword(str(item.get("word") or "")) == word
                for item in items
            ):
                continue
            profile_path = reader.profiles_root / sha / ledger_path.name
            try:
                profile = json.loads(profile_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                continue
            if (profile.get("source_graph") != graph
                    or profile.get("grade") != grade
                    or profile.get("volume") != volume
                    or profile.get("unit") != unit):
                continue
            reviewed = image_reviewed_unit_wordlist(profile, reader, [])
            for item in reviewed:
                if normalize_headword(str(item.get("word") or "")) != word:
                    continue
                ref = item.get("source") or {}
                if ref.get("graph") != graph:
                    continue
                found.append({
                    "word": str(item["word"]).strip(),
                    "meaning_vi": item.get("meaning_vi"),
                    # IPA exists only when separately validated against the
                    # same-row original SourceBlock and evidence photo.
                    "ipa": item.get("ipa"),
                    "ipa_block": ref.get("ipa_block"),
                    "grade": grade, "volume": volume, "unit": unit,
                    "title": str(profile.get("title") or ""),
                    "graph": graph, "page": int(ref["page"]),
                    "block": str(ref["block"]),
                    "origin": "sha_pdf_image_checked",
                })
    return found


def format_reviewed_answer(
    service: "QAService", question: str, term: str,
    intent: "IntentDecision", entities: "EntityLinkingResult",
    found: list[dict],
) -> "QAResult":
    from .service import QAResult

    if not found:
        raise ValueError("Cannot format an unverified empty lexical result")
    reader = _qa_reader()
    lines = [f"Từ “{term}”:"]
    rows: list[dict] = []
    shown: set[tuple] = set()
    requested_ipa = intent.intent in ("GET_WORD_ENTRY", "GET_WORD_PRONUNCIATION")
    for hit in sorted(found, key=lambda h: (h["grade"], h["volume"], h["unit"], h["page"])):
        key = (hit["graph"], hit["page"], hit["block"], normalize_headword(hit["word"]))
        if key in shown:
            continue
        shown.add(key)
        grade, volume, unit = hit["grade"], hit["volume"], hit["unit"]
        page, block_id = hit["page"], hit["block"]
        # The validator in reviewed_source_terms has already checked PDF SHA,
        # evidence-image SHA, exact source block and original headword.
        source = reader.registered_source(grade, volume)
        source_dataset = reader._dataset(source)
        physical = next((
            blk for pg in source_dataset.get("pages", [])
            if int(pg.get("page_number") or 0) == page
            for blk in pg.get("blocks", [])
            if str(blk.get("block_id") or "") == block_id
        ), None)
        if not physical or not str(physical.get("normalized_text") or "").strip():
            continue
        title = hit.get("title") or f"Unit {unit}"
        lines.append(f"• Lớp {grade}, tập {volume}, Unit {unit} – {title}, trang PDF {page}:")
        meaning = str(hit.get("meaning_vi") or "").strip()
        if meaning:
            lines.append(f"  Nghĩa tiếng Việt: {meaning}")
        if requested_ipa:
            ipa = str(hit.get("ipa") or "").strip()
            if ipa:
                label = ("Phiên âm IPA trong Glossary"
                         if hit.get("origin") == "sha_pdf_image_checked"
                         else "Phiên âm IPA tham khảo")
                lines.append(f"  {label}: {ipa}")
            else:
                lines.append("  Phiên âm IPA: sách chưa có bản đối chiếu đủ rõ để hiển thị.")
        rows.append({
            "word": hit["word"],
            "meaning_vi": meaning,
            "ipa": hit.get("ipa"),
            "grade": str(grade), "volume": str(volume),
            "unit_number": str(unit), "unit_title": title,
            "page": str(page), "block": block_id,
            "graph": hit["graph"],
            "kind": str(physical.get("content_type") or "vocabulary"),
            "label": str(physical["normalized_text"]).strip(),
            "source_type": "verified_source_block",
            "evidence_kind": hit["origin"],
            **({"ipa_source_block_id": hit["ipa_block"]}
               if hit.get("ipa_block") else {}),
        })
    if not rows:
        raise RuntimeError("Reviewed vocabulary lost its source blocks")
    return QAResult(
        question=question, intent=intent, entities=entities,
        planned=None, sparql_query=None, rows=rows, answer_text="\n".join(lines),
        error=None, graphs=sorted({r["graph"] for r in rows}), context=service.context,
    )


def answer_reviewed_word(
    service: "QAService", question: str, *, term: str,
    intent: "IntentDecision", entities: "EntityLinkingResult",
) -> "QAResult | None":
    found = reviewed_source_terms(service, term, entities)
    return (format_reviewed_answer(service, question, term, intent, entities, found)
            if found else None)



def published_source_terms(
    service: "QAService", term: str,
    entities: "EntityLinkingResult",
    *, books: list[tuple[str, int, int]] | None = None,
) -> list[dict]:
    """One scoped SPARQL read of all published Wordlist entries for a headword.

    The old independent OCR glossary parser misses some fully published RDF
    vocabulary rows. The RDF alone is insufficient: each candidate must still
    resolve to the *same* original PDF SourceBlock and a meaningful, reviewed
    Vietnamese gloss; unreviewed OCR and AI draft glosses never become facts.
    """
    from .unit_student_presentation_v5 import meaningful_gloss
    from .unit_vocab_display_v1 import valid_ipa

    word = normalize_headword(term)
    if not _ENGLISH_WORD.fullmatch(word):
        return []
    selected = books if books is not None else scoped_books(service, entities)
    if not selected:
        return []
    allowed = {(graph, grade, volume) for graph, grade, volume in selected}
    literal_rows = " ".join(
        f"({json.dumps(graph, ensure_ascii=True)} {grade} {volume})"
        for graph, grade, volume in sorted(allowed)
    )
    unit_filter = ""
    if entities.units:
        units = sorted({int(unit) for unit in entities.units if 1 <= int(unit) <= 30})
        if not units:
            return []
        unit_filter = "FILTER(?unit IN (" + ", ".join(str(i) for i in units) + "))"
    q = f"""PREFIX v: <urn:alphamini:vocab:v1:>
SELECT ?sourceGraph ?grade ?volume ?unit ?word ?meaning ?ipa ?page ?block
       ?origin ?meaningOrigin ?verification WHERE {{
 GRAPH <urn:alphamini:kb-v3:wordlist-enrichment:v1> {{
  VALUES (?sourceGraph ?grade ?volume) {{ {literal_rows} }}
  ?entry a v:WordlistEntry ;
     v:word ?word ; v:grade ?grade ; v:volume ?volume ;
     v:sourceGraph ?sourceGraph ; v:sourcePage ?page ;
     v:sourceBlockId ?block ; v:verificationStatus ?verification ;
     v:ipaOrigin ?origin .
  OPTIONAL {{ ?entry v:unit ?unit }}
  OPTIONAL {{ ?entry v:meaningVi ?meaning }}
  OPTIONAL {{ ?entry v:ipa ?ipa }}
  OPTIONAL {{ ?entry v:meaningOrigin ?meaningOrigin }}
  FILTER(LCASE(STR(?word)) = {json.dumps(word, ensure_ascii=True)})
  {unit_filter}
 }}
}} ORDER BY ?grade ?volume ?unit ?page ?block LIMIT 250"""
    result = service.fuseki.query(q)
    rows = (result.get("results") or {}).get("bindings") or []
    reader = _qa_reader()
    physical_cache: dict[tuple[int, int], dict] = {}
    verified = []
    # Allow only the source-checked origin levels that full Unit vocabulary
    # already accepts, not unrelated raw OCR or draft LLM translations.
    allowed_meaning_origins = {
        "pdf_visual_model_transcription_not_human_approved",
        "pdf_glossary_visual_source_not_teacher_approved",
        "same_book_wordlist_visual_source_not_teacher_approved",
        "source_crossbook_same_sense_not_human_approved",
    }
    for row in rows:
        field = lambda name: str((row.get(name) or {}).get("value") or "")
        graph = field("sourceGraph")
        try:
            grade, volume, unit, page = (
                int(field("grade")), int(field("volume")),
                int(field("unit") or "0"), int(field("page")),
            )
        except ValueError:
            continue
        if (graph, grade, volume) not in allowed:
            continue
        if entities.units and unit not in entities.units:
            continue
        headword = field("word").strip()
        if normalize_headword(headword) != word:
            continue
        block_id = field("block")
        meaning = (
            meaningful_gloss(field("meaning"))
            if field("meaningOrigin") in allowed_meaning_origins else None
        )
        # Recorded CMUDict/attested IPA is a dictionary reference, NOT a
        # pronunciation invented by a prompt or OCR column guess.
        ipa_origin = field("origin")
        ipa = (
            valid_ipa(field("ipa"))
            if (ipa_origin in ("cmudict_0_7b_en_us", "attested_source_wordlist_dictionary")
                and field("ipa")) else None
        )
        if not meaning and not ipa:
            continue
        key = (grade, volume)
        try:
            if key not in physical_cache:
                source = reader.registered_source(grade, volume)
                if _SOURCE_PREFIX + source.source_sha256 != graph:
                    continue
                physical_cache[key] = reader._dataset(source)
            dataset = physical_cache[key]
        except (OSError, KeyError, ValueError, TypeError):
            continue
        block = next((
            raw for source_page in dataset.get("pages", [])
            if int(source_page.get("page_number") or 0) == page
            for raw in source_page.get("blocks", [])
            if str(raw.get("block_id") or "") == block_id
        ), None)
        if block is None:
            continue
        printed = str(block.get("normalized_text") or "").strip()
        if not re.match(r"^" + re.escape(headword) + r"(?=\s|\(|$)", printed, re.I):
            # A word inside a different/multiword headword is NOT the same
            # lexical entry, even if OCR assigned it an RDF occurrence.
            continue
        title = ""
        profile = reader.profiles_root / graph.removeprefix(_SOURCE_PREFIX) / f"unit-{unit:02d}.json"
        try:
            doc = json.loads(profile.read_text(encoding="utf-8"))
            if (doc.get("source_graph") == graph and doc.get("grade") == grade
                    and doc.get("volume") == volume and doc.get("unit") == unit):
                title = str(doc.get("title") or "")
        except (OSError, TypeError, ValueError):
            pass
        verified.append({
            "word": headword, "meaning_vi": meaning, "ipa": ipa,
            "grade": grade, "volume": volume, "unit": unit,
            "title": title, "graph": graph, "page": page,
            "block": block_id, "origin": "rdf_source_block_checked",
            "ipa_origin": ipa_origin if ipa else None,
        })
    return verified


def answer_published_word(
    service: "QAService", question: str, *, term: str,
    intent: "IntentDecision", entities: "EntityLinkingResult",
) -> "QAResult | None":
    rows = published_source_terms(service, term, entities)
    return (format_reviewed_answer(service, question, term, intent, entities, rows)
            if rows else None)
