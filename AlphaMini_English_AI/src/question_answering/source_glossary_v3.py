"""Source-backed dictionary QA from Global Success glossary/Wordlist tables.

Why this exists: glossary row cells are separate SourceBlocks:
headword=content_type 'vocabulary', IPA='other', Vietnamese gloss='other',
sometimes unit='other'. Original QA only queried VocabularyItem, silently
discarding two columns. This module reconstructs rows by source page/bbox,
then requires exact RDF readback of EVERY cited SourceBlock from the isolated
staging graph before displaying anything as KB evidence.

No new WordSense/sameAs assertion, no source Dataset/RDF writes, no ad-hoc
dictionary definitions. Unreviewed OCR is explicitly labelled as such.
"""
from __future__ import annotations
from src.data_source import source_dataset_path, dataset_path as resolve_dataset_path, datasets_root

import json
import re
import unicodedata
from functools import lru_cache
from dataclasses import dataclass
from pathlib import Path
from src.question_answering.entity_linker import EntityLinkingResult, link_entities
from src.question_answering.intent_classifier import IntentDecision
from src.question_answering.service import QAResult, QAService


SOURCE_GRAPH_PREFIX = "urn:alphamini:kb-v3:source:"
_GLOSSARY_HEADING = re.compile(
    r"^\s*(?:\d{1,3}\s+)?(?:word\s*list|wordlist|glossary)(?:\s+\d{1,3})?\s*$",
    re.I,
)
# OCR of the continuation-page footer can be "Wordlist 79" or "80 Wordlist".
# The marker is still scoped to the physical page and original SourceBlocks.
_PHONETIC = re.compile(r"^/[^/\n]{1,85}/?$")
_UNIT = re.compile(r"^[\sＵ∪Uu]*[UuＵ∪]\s*\d{1,2}$")
_LEXICAL = re.compile(r"^[a-z][a-z\- '(),.]{0,70}$", re.I)
_POS = re.compile(r"\s*\((?:n|v|adj|adi|ad|adv|prep|pre|pron|pro|det|conj|con|pl|np|vp)(?:\s*[,/]\s*(?:n|v|adj|adi|ad|adv|prep|pre|pron|pro|det|conj|con|pl|np|vp))*\)\s*$", re.I)


def normalize_headword(value: str) -> str:
    return re.sub(r"\s+", " ", _POS.sub("", unicodedata.normalize("NFKC", value.translate(str.maketrans({"’": "'", "‘": "'"}))))
                  .strip().casefold()).strip(" ,.;")


def _box(block: dict) -> tuple[float, float, float, float] | None:
    try:
        points = [float(x) for x in block.get("bbox") or []]
    except (TypeError, ValueError):
        return None
    if len(points) < 8:
        return None
    x, y = points[::2], points[1::2]
    return min(x), min(y), max(x), max(y)


def _near_row(left: tuple, right: tuple) -> bool:
    # Each scanned PDF has a different scale. Match optical row centres,
    # never adjacent list position alone (OCR block order can be shuffled).
    yl = (left[1] + left[3]) / 2
    yr = (right[1] + right[3]) / 2
    height = max(left[3] - left[1], right[3] - right[1])
    return abs(yl - yr) <= max(12.0, height * 0.32)


@dataclass(frozen=True)
class GlossaryRow:
    word: str
    ipa_ocr: str | None
    meaning_ocr: str | None
    unit_text: str | None
    page: int
    grade: int
    volume: int
    source_sha256: str
    parts: tuple[tuple[str, str, str], ...]  # (field, block ID, OCR text)
    pdf: str
    geometry_recovered: bool = False
    visual_meaning: str | None = None
    visual_ipa: str | None = None

    @property
    def graph_uri(self) -> str:
        return SOURCE_GRAPH_PREFIX + self.source_sha256


def glossary_rows_for_term(dataset: dict, term: str | None, *, grade: int, volume: int) -> list[GlossaryRow]:
    """Match the OCR table's same-row columns using coordinate provenance.

    Both coordinates and fields must be present. If a cell is unlocated,
    do not borrow the text of the next row; the absent field stays unknown.
    """
    result = []
    canonical_term = normalize_headword(term) if term is not None else None
    # OCR sometimes loses a continuation-page footer, even when its adjacent
    # pages print "Glossary 137" and "Glossary 139". Recover ONLY internal
    # gaps between verified Glossary pages, requiring a printed Unit heading,
    # multiple word/IPA cells and physical page adjacency. Never infer that a
    # random lesson page is a glossary from vocabulary words alone.
    glossary_pages = sorted({
        int(p.get("page_number") or 0) for p in dataset.get("pages", [])
        if any(_GLOSSARY_HEADING.fullmatch(str(b.get("normalized_text", "")).strip())
               for b in p.get("blocks") or [])
    })
    # Dense two-column continuation tables may omit a repeated glossary title.
    # Prefer their column-order reconstruction only when it recovers pages
    # beyond the old explicit heading coverage.
    from .wordlist_geometry_v1 import table_rows
    geometric = table_rows(dataset)
    geometric_pages = {r["page"] for r in geometric}
    # Roll out the new extraction by source identity, not a hardcoded grade or
    # Unit. A source-reviewed ledger enables the parser for that book; other
    # editions retain the established behavior until visually audited.
    review_path = Path("data/reviewed/wordlist_geometry") / (str(dataset["source_sha256"]) + ".json")
    review_enabled = False
    if re.fullmatch(r"[0-9a-f]{64}", str(dataset["source_sha256"])):
        try:
            review_enabled = (json.loads(review_path.read_text(encoding="utf8")).get("source_sha256")
                              == dataset["source_sha256"])
        except (OSError, ValueError, TypeError):
            pass
    if review_enabled and geometric_pages - set(glossary_pages):
        for r in geometric:
            if canonical_term is not None and r["word"] != canonical_term:
                continue
            result.append(GlossaryRow(
                word=r["word"], ipa_ocr=r["ipa_ocr"], meaning_ocr=r["meaning_ocr"],
                unit_text=f"Unit {r['unit']}", page=r["page"], grade=grade,
                volume=volume, source_sha256=str(dataset["source_sha256"]),
                parts=tuple(r["parts"]), pdf=str(dataset.get("source_filename") or ""),
                geometry_recovered=True))
    else:
        tail_pages = geometric_pages - set(glossary_pages)
        # Only contiguous table continuation after the final explicit heading,
        # with the geometry parser's positive two-column/IPA/Unit evidence.
        # Do not replace older recognized rows or source-image corrections.
        last_explicit = max(glossary_pages, default=0)
        allowed_tail = set()
        cursor = last_explicit + 1
        while cursor in tail_pages:
            allowed_tail.add(cursor)
            cursor += 1
        for r in geometric:
            if r["page"] not in allowed_tail:
                continue
            if canonical_term is not None and normalize_headword(r["word"]) != canonical_term:
                continue
            result.append(GlossaryRow(
                word=r["word"], ipa_ocr=r["ipa_ocr"], meaning_ocr=r["meaning_ocr"],
                unit_text=f"Unit {r['unit']}", page=r["page"], grade=grade,
                volume=volume, source_sha256=str(dataset["source_sha256"]),
                parts=tuple(r["parts"]), pdf=str(dataset.get("source_filename") or ""),
                geometry_recovered=True))
        geometric_pages = allowed_tail
    for page in dataset.get("pages", []):
        if int(page.get("page_number") or 0) in geometric_pages:
            continue
        blocks = page.get("blocks") or []
        page_no = int(page.get("page_number") or 0)
        explicit = page_no in glossary_pages
        if not explicit:
            bracketed = (
                glossary_pages and glossary_pages[0] < page_no < glossary_pages[-1]
                and any(n < page_no for n in glossary_pages)
                and any(n > page_no for n in glossary_pages)
            )
            if not bracketed:
                continue
            unit_markers = sum(bool(re.fullmatch(
                r"Unit\s*\d{1,2}", str(b.get("normalized_text") or "").strip(), re.I
            )) for b in blocks)
            ipa_cells = sum(bool(_PHONETIC.fullmatch(
                str(b.get("normalized_text") or "").strip()
            )) for b in blocks)
            vocab_cells = sum(b.get("content_type") == "vocabulary" for b in blocks)
            if unit_markers < 1 or ipa_cells < 5 or vocab_cells < 5:
                continue
        cells = []
        for block in blocks:
            bbox = _box(block)
            text = str(block.get("normalized_text") or "").strip()
            if bbox and text and block.get("block_id"):
                cells.append((block, bbox, text))
        for head, head_box, word in cells:
            if canonical_term is not None and normalize_headword(word) != canonical_term:
                continue
            if not _LEXICAL.fullmatch(word) or len(word) > 72:
                continue
            if head.get("content_type") not in ("vocabulary", "other", "needs_review"):
                continue
            # One spelling without a glossary IPA column is insufficient
            # evidence of a dictionary row.
            matching_ipas = [
                (b, box, text)
                for b, box, text in cells
                if _PHONETIC.fullmatch(text)
                and box[0] > head_box[2]
                and _near_row(head_box, box)
            ]
            # A Grade-5 Wordlist can contain another column of abbreviation
            # labels at the SAME y coordinate. A nearby right-hand headword
            # must prevent borrowing its IPA for a more distant left label.
            matching_ipas = [
                candidate for candidate in matching_ipas
                if not any(
                    peer["block_id"] != head["block_id"]
                    and _LEXICAL.fullmatch(peer_text)
                    and peer.get("content_type") in ("vocabulary", "other")
                    and not _UNIT.fullmatch(peer_text)
                    and peer_box[0] > head_box[2]
                    and peer_box[2] < candidate[1][0]
                    and _near_row(head_box, peer_box)
                    and _near_row(peer_box, candidate[1])
                    for peer, peer_box, peer_text in cells
                )
            ]
            if not matching_ipas:
                continue
            ipa, ipa_box, ipa_text = min(
                matching_ipas,
                key=lambda item: (item[1][0]-head_box[2], abs(item[1][1]-head_box[1])),
            )
            definitions = [
                (b, box, text)
                for b, box, text in cells
                if box[0] > ipa_box[2] + 3
                and _near_row(ipa_box, box)
                and not _PHONETIC.fullmatch(text)
                and not _UNIT.fullmatch(text)
                and not _GLOSSARY_HEADING.fullmatch(text)
                and b["block_id"] not in (head["block_id"], ipa["block_id"])
            ]
            definition = (
                min(definitions, key=lambda item: (item[1][0]-ipa_box[2],
                    abs(item[1][1]-ipa_box[1])))
                if definitions else None
            )
            unit_candidates = [
                (b, box, text)
                for b, box, text in cells
                if _UNIT.fullmatch(text) and box[0] > ipa_box[2]
                and _near_row(head_box, box)
            ]
            unit = (
                min(unit_candidates, key=lambda item: item[1][0])
                if unit_candidates else None
            )
            parts = [("headword", head["block_id"], word),
                     ("pronunciation", ipa["block_id"], ipa_text)]
            if definition:
                parts.append(("meaning", definition[0]["block_id"], definition[2]))
            if unit:
                parts.append(("unit", unit[0]["block_id"], unit[2]))
            result.append(GlossaryRow(
                word=word, ipa_ocr=ipa_text, meaning_ocr=definition[2] if definition else None,
                unit_text=unit[2] if unit else None,
                page=int(page["page_number"]), grade=grade, volume=volume,
                source_sha256=str(dataset["source_sha256"]),
                parts=tuple(parts),
                pdf=str(dataset.get("source_filename") or ""),
            ))
    # A visual transcription can restore a missing or merged OCR table row.
    # The original dataset and every participating cell are immutable.
    # Never use a lexical dictionary to manufacture a printed Unit row.
    sha = str(dataset.get("source_sha256") or "")
    if re.fullmatch(r"[0-9a-f]{64}", sha):
        ledger = Path("data/reviewed/wordlist_visual_rows") / (sha + ".json")
        try:
            review = json.loads(ledger.read_text(encoding="utf8"))
            if (review.get("source_sha256"), review.get("grade"), review.get("volume")) == (sha, grade, volume):
                cells = {(int(p["page_number"]), b["block_id"]): str(b.get("normalized_text") or "").strip()
                         for p in dataset.get("pages", []) for b in p.get("blocks", [])}
                restored = []
                anchors = set()
                valid_pages = {}
                expected_pages = {}
                for item in review.get("items", []):
                    expected_pages[int(item["page"])] = expected_pages.get(int(item["page"]), 0) + 1
                for item in review.get("items", []):
                    page = int(item["page"])
                    unit = int(item["unit"])
                    word = str(item["word"])
                    parts = tuple(tuple(part) for part in item["parts"])
                    head = [part for part in parts if part[0] == "headword"]
                    if (not 1 <= unit <= 30 or not re.fullmatch(r"[A-Za-z][A-Za-z ’'-]{0,55}", word)
                        or len(head) != 1 or not all(cells.get((page, bid)) == value for _, bid, value in parts)
                        or not re.fullmatch(r"/[^/\r\n]+/", item.get("ipa") or "")
                        or not item.get("meaning_vi")):
                        continue
                    anchors.add((page, head[0][1]))
                    valid_pages[page] = valid_pages.get(page, 0) + 1
                    if canonical_term is not None and normalize_headword(word) != canonical_term:
                        continue
                    restored.append(GlossaryRow(
                        word=word, ipa_ocr=" ".join(x[2] for x in parts if x[0]=="pronunciation") or None,
                        meaning_ocr=" ".join(x[2] for x in parts if x[0]=="meaning") or None,
                        unit_text=f"Unit {unit}", page=page, grade=grade, volume=volume,
                        source_sha256=sha, parts=parts, pdf=str(dataset.get("source_filename") or ""),
                        geometry_recovered=True, visual_meaning=item["meaning_vi"], visual_ipa=item["ipa"]))
                complete_pages = {int(page) for page in review.get("complete_pages", [])
                                  if expected_pages.get(int(page),0)>0
                                  and valid_pages.get(int(page)) == expected_pages.get(int(page))}
                result = [r for r in result if r.page not in complete_pages
                          and (r.page, next((b for k,b,_ in r.parts if k=="headword"),"")) not in anchors]
                result.extend(restored)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return [row for row in result if not _reviewed_multiword_fragment(row)]


@lru_cache(maxsize=4)
def _fragment_review_entries(path: str, mtime_ns: int, size: int) -> tuple[dict, ...]:
    payload = json.loads(Path(path).read_text(encoding="utf8"))
    return tuple(
        item for item in payload.get("source_image_checks", [])
        if item.get("row_status") == "FRAGMENT_OF_MULTIWORD_HEADWORD"
    )


def _reviewed_multiword_fragment(
    row: GlossaryRow,
    review_path: Path = Path("data/reviewed/v3_glossary_source_checks.json"),
) -> bool:
    """Exclude an OCR fragment only with exact SHA/page/SourceBlock review anchors."""
    if not review_path.is_file():
        return False
    stat = review_path.stat()
    items = _fragment_review_entries(str(review_path.resolve()), stat.st_mtime_ns, stat.st_size)
    for item in items:
        if (
            item.get("source_sha256") == row.source_sha256
            and item.get("grade") == row.grade
            and item.get("volume") == row.volume
            and item.get("page") == row.page
            and item.get("headword") == normalize_headword(row.word)
            and item.get("review_kind") == "MODEL_VISUAL_TRANSCRIPTION_FROM_EXACT_SHA_PDF"
            and item.get("raw_source_cells") == [list(part) for part in row.parts]
        ):
            return True
    return False


def _sparql_for_source_cells(rows: list[GlossaryRow]) -> str:
    if not rows:
        raise ValueError("No glossary source blocks to check")
    # Only SHA-verifiable GRAPH names and fixed OCR-generated block IDs.
    values = sorted({
        (row.graph_uri, block_id)
        for row in rows for _, block_id, _ in row.parts
    })
    literals = " ".join(
        f"(<{graph}> {json.dumps(block_id,ensure_ascii=True)})"
        for graph, block_id in values
    )
    return f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT ?g ?blockId ?pageNum ?label WHERE {{
  VALUES (?g ?blockId) {{ {literals} }}
  GRAPH ?g {{
    ?b a ex:SourceBlock ;
       ex:sourceBlockId ?blockId ;
       ex:partOfPage ?page ;
       ex:labelEn ?label .
    ?page ex:pageNumber ?pageNum .
  }}
}}
ORDER BY ?g ?pageNum ?blockId"""


def _validated_rows(
    service: QAService, candidates: list[GlossaryRow],
) -> tuple[list[GlossaryRow], str, dict]:
    sparql = _sparql_for_source_cells(candidates)
    payload = service.fuseki.query(sparql)
    bindings = service._bindings_to_rows(
        payload.get("results", {}).get("bindings", [])
    )
    readback: dict[tuple[str, str], tuple[int, str]] = {}
    for row in bindings:
        try:
            key = (row["g"], row["blockId"])
            page = int(row["pageNum"])
            label = str(row["label"])
            if key in readback and readback[key] != (page, label):
                raise ValueError("A source block ID resolves to inconsistent RDF values")
            readback[key] = (page, label)
        except (KeyError, ValueError) as exc:
            raise ValueError(f"Malformed source RDF for glossary row: {exc}") from exc
    verified = []
    for row in candidates:
        if all(
            readback.get((row.graph_uri, block_id)) == (row.page, text)
            for _, block_id, text in row.parts
        ):
            verified.append(row)
    return verified, sparql, payload


def _visually_checked_overrides(
    row: GlossaryRow, *, review_path: Path = Path("data/reviewed/v3_glossary_source_checks.json"),
) -> tuple[str | None, str | None, bool]:
    """Optional source-image checked corrections, guarded by immutable cell IDs.

    This is NOT an independently human-reviewed Word Sense decision.
    If SHA, book/volume/page, *or raw OCR* changes, ignore the overlay.
    """
    if row.visual_meaning and row.visual_ipa:
        return row.visual_meaning, row.visual_ipa, True
    # Shared source-bound image-review data used by the KB Unit vocabulary:
    # no SHA, page, SourceBlock or raw OCR mismatch is tolerated.
    from .unit_lexical_facets_v1 import _verified_extra
    reviewed_meaning, reviewed_ipa, _, rejected = _verified_extra(row)
    if rejected:
        return None, None, False
    if reviewed_meaning or reviewed_ipa:
        return reviewed_meaning, reviewed_ipa, True
    if row.geometry_recovered and re.fullmatch(r"[0-9a-f]{64}",row.source_sha256):
        path = Path("data/reviewed/wordlist_geometry") / (row.source_sha256 + ".json")
        try:
            data = json.loads(path.read_text(encoding="utf8"))
            head = next((p for p in row.parts if p[0] == "headword"),None)
            if data.get("source_sha256") == row.source_sha256 and head:
                for item in data.get("items",[]):
                    if (item.get("page"),item.get("block"),item.get("raw_word"),
                        item.get("word"),f"Unit {item.get('unit')}") == (
                        row.page,head[1],head[2],row.word,row.unit_text):
                        return item.get("meaning_vi"),item.get("ipa"),True
        except (OSError,ValueError,TypeError):
            pass
    if not review_path.is_file():
        return None, None, False
    payload = json.loads(review_path.read_text(encoding="utf-8"))
    for item in payload.get("source_image_checks", []):
        if (item.get("source_sha256") == row.source_sha256
                and item.get("page") == row.page
                and item.get("grade") == row.grade
                and item.get("volume") == row.volume
                and item.get("headword") == normalize_headword(row.word)):
            fields = {field: (block_id, value) for field, block_id, value in row.parts}
            if any(fields.get(field) != (item.get(field+"_block_id"), item.get("raw_"+field))
                   for field in ("headword", "pronunciation", "meaning")):
                continue
            return item.get("verified_meaning_vi"), item.get("verified_pronunciation"), True
    return None, None, False


def _source_example_translations(
    path: Path = Path("data/reviewed/v3_qa_example_translations.json"),
) -> dict[tuple[str, str, str], str]:
    """Only attach a Vietnamese translation to the exact verified RDF text.

    These optional suggestions are explicitly NOT facts taken from the PDF.
    No loose word-form or Word Sense matching across books is permitted.
    """
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {
        (item["source_sha256"], item["block_id"], item["raw_english"]): item["translation_vi"]
        for item in data.get("items", [])
        if item.get("translation_vi") and item.get("block_id")
    }


@lru_cache(maxsize=12)
def _load_physical_dataset_cached(
    dataset_path: str, source_sha256: str, mtime_ns: int, size_bytes: int,
) -> dict:
    """Memoize immutable SHA-addressed Dataset JSON for chat lookup.

    The file metadata is part of the cache key, so an incremental ingest
    rewriting Dataset JSON automatically invalidates an older snapshot.
    The SHA remains a fixed physical PDF identity, not a build version.
    """
    path = Path(dataset_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if (
        payload.get("source_sha256") != source_sha256
        or payload.get("dataset_id") != "ds-" + source_sha256[:16]
    ):
        raise ValueError("Source Dataset identity mismatch")
    return payload


def _examples_sparql(
    term: str, graph_uris: list[str], *, max_candidates: int = 120,
    page_ranges: list[tuple[str, int, int]] | None = None,
    include_other_sentence_sources: bool = False,
) -> str:
    if not 1 <= max_candidates <= 500:
        raise ValueError("Out-of-range example candidate cap")
    allowed = set(graph_uris)
    values = " ".join(f"<{uri}>" for uri in sorted(allowed))
    restrictions = ""
    if page_ranges is not None:
        if not page_ranges:
            raise ValueError("No source page bounds for example query")
        clauses = []
        for graph, start, stop in page_ranges:
            if (graph not in allowed or
                not re.fullmatch(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}", graph)
                or not 1 <= start < stop <= 100000):
                raise ValueError("Untrusted source graph or page bounds")
            clauses.append(
                f"(?g = <{graph}> && ?pageNum >= {start} && ?pageNum < {stop})"
            )
        restrictions = "FILTER(" + " || ".join(clauses) + ")"
    # Some source paragraphs/grammar/examples are misclassified as "other"
    # or "sentence_pattern" by OCR. Include their blocks only when the
    # downstream sentence-quality and exact-term checks are enabled.
    source_kinds = (
        '"example_sentence", "dialogue", "sentence_pattern", "other", '
        '"exercise", "grammar"'
        if include_other_sentence_sources else '"example_sentence", "dialogue"'
    )
    return f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT ?g ?blockId ?pageNum ?label WHERE {{
  VALUES ?g {{ {values} }}
  GRAPH ?g {{
    ?b a ex:SourceBlock ;
       ex:sourceBlockId ?blockId ;
       ex:sourceContentType ?kind ;
       ex:partOfPage ?page ;
       ex:labelEn ?label .
    ?page ex:pageNumber ?pageNum .
    FILTER(STR(?kind) IN ({source_kinds}))
    FILTER(CONTAINS(LCASE(STR(?label)), {json.dumps(term,ensure_ascii=True)}))
  }}
  {restrictions}
}}
ORDER BY ?g ?pageNum ?blockId
LIMIT {max_candidates}"""


def answer_word_entry(
    service: QAService, question: str, *, term: str, intent: IntentDecision,
    entities: EntityLinkingResult | None = None,
) -> QAResult:
    """Resolve requested facets from source-backed, checked glossary rows."""
    if entities is None:
        entities = link_entities(question)
    # An explicit Unit headword MUST use the same single RDF fact as the full
    # Unit Wordlist. Glossary OCR is evidence, not a second pronunciation KB.
    from .unit_wordlist_answer_v1 import answer_exact_unit_word
    canonical=answer_exact_unit_word(
        service,question,term=term,intent=intent,entities=entities)
    if canonical is not None:
        return canonical
    # Short headwords and multiword phrases now share the SAME source-bound
    # published Wordlist + PDF overlay as full Unit vocabulary. No hand-built
    # mapping of English words or IPA is used, even with no Unit scope.
    from .source_wordlist_phrase_v1 import (
        is_registered_wordlist_headword, find_source_wordlist_entry, phrase_answer_lines,
    )
    if (is_registered_wordlist_headword(term) and len(entities.grades) <= 1
            and len(entities.volumes) <= 1 and len(entities.units) <= 1
            and not entities.pages and not entities.lessons):
        from .source_lexical_unified_v1 import _qa_reader
        matches = find_source_wordlist_entry(
            term,
            grade=(entities.grades[0] if entities.grades else None),
            volume=(entities.volumes[0] if entities.volumes else None),
            unit=(entities.units[0] if entities.units else None),
            reader=_qa_reader(), client=service.fuseki,
        )
        if matches:
            rows = [dict(
                word=h.word, meaning_vi=h.meaning_vi, ipa=h.ipa,
                grade=str(h.grade), volume=str(h.volume),
                unit_number=str(h.unit), unit_title=h.title,
                page=str(h.page), block=h.block, graph=h.graph,
                kind=h.kind, label=h.label,
                source_type="verified_source_block",
                evidence_kind="pdf_wordlist_visual_source" if h.provenance
                              else "published_wordlist_source",
            ) for h in matches]
            # Preserve BOTH source identities: the published Unit headword
            # and the same-book visually reviewed Glossary cells. The latter
            # proves IPA/meaning without borrowing from an unrelated book.
            for h in matches:
                proof=h.glossary_proof
                if not proof:
                    continue
                for field in ("headword","pronunciation","meaning"):
                    block_id=proof.get(field)
                    if block_id:
                        rows.append(dict(
                            word=h.word,meaning_vi=h.meaning_vi,ipa=h.ipa,
                            grade=str(h.grade),volume=str(h.volume),
                            unit_number=str(h.unit),unit_title=h.title,
                            page=str(proof["page"]),block=block_id,graph=h.graph,
                            kind="glossary_"+field+"_image_reviewed",
                            label=proof["raw_fields"][field],
                            source_type="verified_source_block",
                            evidence_kind="pdf_visual_checked_not_teacher_gold",
                        ))
            # Present both pronunciation and Vietnamese meaning for a
            # source-verified phrase, matching single-word glossary replies.
            answer = "\n".join(phrase_answer_lines(term,matches,ask_ipa=True))
            return QAResult(
                question=question, intent=intent, entities=entities,
                planned=None, sparql_query=None, rows=rows,
                answer_text=answer, error=None,
                graphs=sorted({h.graph for h in matches}), context=service.context,
            )
    # Reuse exactly the image/PDF/SourceBlock evidence gate of the full
    # Unit Wordlist when legacy OCR row reconstruction misses a headword.
    # No individual vocabulary word, Unit or grade is hardcoded.
    from .source_lexical_unified_v1 import answer_reviewed_word
    reviewed = answer_reviewed_word(
        service, question, term=term, intent=intent, entities=entities,
    )
    if reviewed is not None:
        return reviewed
    idx = service._graph_index()
    grade_filter, volume_filter = set(entities.grades), set(entities.volumes)
    scope_graphs = [
        g for g in idx.dataset_graphs
        if idx.dataset_books.get(g)
        and (not grade_filter or idx.dataset_books[g][0].grade in grade_filter)
        and (not volume_filter or idx.dataset_books[g][0].volume in volume_filter)
    ]
    # The already-validated QA GraphIndex is the authoritative book scope.
    # Avoid re-hashing every PDF through build_collections() on each chat turn.
    found = []
    for graph in scope_graphs:
        sha = graph.removeprefix(SOURCE_GRAPH_PREFIX)
        if not re.fullmatch(r"[0-9a-f]{64}", sha) or graph != SOURCE_GRAPH_PREFIX + sha:
            raise RuntimeError("Invalid source graph identity in QA index")
        ds_id = "ds-" + sha[:16]
        dataset_path = resolve_dataset_path(ds_id)
        stat = dataset_path.stat()
        data = _load_physical_dataset_cached(
            str(dataset_path.resolve()), sha, stat.st_mtime_ns, stat.st_size,
        )
        book = idx.dataset_books[graph][0]
        found.extend(glossary_rows_for_term(
            data, term, grade=book.grade, volume=book.volume,
        ))
    # Limit is explicit; never pretend a truncated bibliography is complete.
    truncated = len(found) > 90
    candidates = found[:90]
    rows: list[dict[str, str]] = []
    bindings = []
    sparql = None
    if candidates:
        verified, sparql, raw = _validated_rows(service, candidates)
        bindings = raw.get("results", {}).get("bindings", [])
        if len(verified) != len(candidates):
            # SHACL readback discrepancy must not turn into a silently
            # partially fabricated answer.
            raise RuntimeError(
                f"Glossary source/RDF readback mismatch: {len(verified)}/{len(candidates)} rows"
            )
    else:
        verified = []
    if not verified:
        # Legacy OCR geometry may miss a term even though a source-pinned
        # published Wordlist entry exists in the very same Fuseki Dataset.
        # Query ALL registered books in one SPARQL request; verify every
        # result against the original physical SourceBlock before display.
        from .source_lexical_unified_v1 import answer_published_word
        published = answer_published_word(
            service, question, term=term, intent=intent, entities=entities,
        )
        if published is not None:
            return published
        note = (
            f"Không tìm thấy mục từ “{term}” với đủ bằng chứng hàng Wordlist/Glossary "
            f"trong {len(scope_graphs)} tập sách thuộc phạm vi yêu cầu. "
            "Điều này không có nghĩa từ không xuất hiện trong bài học; "
            "cần kiểm tra Wordlist, OCR và Mapping. Không tự tạo nghĩa hoặc phiên âm."
        )
        return QAResult(
            question=question, intent=intent, entities=entities,
            planned=None, sparql_query=sparql, rows=[],
            answer_text=note, error="glossary_entry_not_verified", graphs=scope_graphs,
            context=service.context,
        )

    # Deliberately short user-facing answer; full raw OCR provenance and SPARQL
    # remain available through structured rows and sparql_query.
    # The IPA must come from the same Wordlist row and an SHA+block-bound
    # source-image correction overlay (if present). Never synthesize IPA.
    lines = [f"Từ “{term}” — nghĩa và cách đọc theo bảng từ vựng Global Success."]
    want_ipa = intent.intent in ("GET_WORD_ENTRY", "GET_WORD_PRONUNCIATION", "GET_WORD_MEANING")
    from .unit_wordlist_fuseki_reader_v1 import fetch_word_entries
    from src.kb.fuseki_client import FusekiError
    requested_unit=(int(entities.units[0]) if len(entities.units)==1 else None)
    published_by_book={}
    matched_sources=0
    for row in sorted(verified, key=lambda r: (r.grade, r.volume, r.page, r.word)):
        if requested_unit is not None and row.unit_text:
            annotated=re.search(r"(?i)\b(?:unit|u)\s*(\d{1,2})\b",row.unit_text)
            if annotated and int(annotated.group(1)) != requested_unit:
                continue
        source_key=(row.graph_uri,row.grade,row.volume)
        if source_key not in published_by_book:
            try:
                published_by_book[source_key]=fetch_word_entries(
                    source_graph=row.graph_uri, grade=row.grade,
                    volume=row.volume, unit=requested_unit, word=term)
            except (FusekiError,OSError,ValueError,TypeError):
                published_by_book[source_key]=[]
        # Never mix Wordlist rows from adjacent Units or a different book.
        choices=[x for x in published_by_book[source_key]
                 if int(x['source']['page'])==int(row.page)
                 and normalize_headword(x['word'])==normalize_headword(row.word)]
        headword_blocks={b for role,b,_ in row.parts if role=='headword'}
        if headword_blocks:
            narrowed=[x for x in choices if x['source']['block'] in headword_blocks]
            if narrowed:choices=narrowed
        if requested_unit is not None and not choices:
            # Printed book Glossary may live at page 79 while the RDF item
            # is anchored to an earlier Unit teaching-page SourceBlock.
            # Reuse the unique exact-word, exact-Unit assertion, never an
            # adjacent Unit or a cross-book pronunciation.
            unit_entries=published_by_book[source_key]
            if len(unit_entries)==1:
                choices=unit_entries
            else:
                continue
        canonical=choices[0] if len(choices)==1 else None
        if canonical:
            matched_sources+=1
            meaning=canonical.get('meaning_vi')
            ipa=canonical.get('ipa')
            ipa_fix=ipa
            meaning_fix=meaning
        else:
            # The legacy OCR text may prove the occurrence, but it does not
            # establish a dependable dictionary IPA or verified translation.
            meaning_fix,_,_= _visually_checked_overrides(row)
            meaning=meaning_fix or row.meaning_ocr
            ipa=None
            ipa_fix=None
        shown_page=(canonical['source']['page'] if canonical else row.page)
        heading = f"• Lớp {row.grade}, tập {row.volume}, trang PDF {shown_page}"
        if row.unit_text:
            heading += f" ({row.unit_text})"
        lines.append(heading + ":")
        # Even a pronunciation request can carry the brief, source-backed gloss,
        # but must NEVER omit the requested IPA.
        if meaning:
            lines.append(f"  Nghĩa tiếng Việt: {meaning}")
        else:
            lines.append("  Nghĩa tiếng Việt: chưa nhận dạng đủ từ PDF.")
        if want_ipa:
            if ipa_fix:
                lines.append(f"  Phiên âm IPA: {ipa_fix}")
            elif ipa:
                lines.append(f"  Phiên âm IPA: {ipa}")
            else:
                lines.append("  Phiên âm IPA: chưa có dữ liệu được xác minh trong kho tri thức.")
        # Only surface grammatical constructions attached to an exact source
        # row as structured evidence. No POS or structure is inferred.
        for field, block_id, note in row.parts:
            if field in ("grammar_structure", "grammar_note", "structure") and note:
                lines.append(f"  Chú thích cấu trúc: {note}")
        for field, block_id, text in row.parts:
            rows.append({
                "kind": f"glossary_{field}", "label": text,
                "block": block_id, "grade": str(row.grade),
                "volume": str(row.volume), "page": str(row.page),
                "pdf": row.pdf, "graph": row.graph_uri,
            })
        if meaning_fix:
            meaning_block = next((bid for field, bid, _ in row.parts
                                  if field == 'meaning'), None)
            if not meaning_block and row.visual_meaning:
                meaning_block = next((bid for field,bid,_ in row.parts if field=='headword'),None)
            if meaning_block:
                rows.append({
                    'kind': 'glossary_meaning_source_linked',
                    'label': meaning_fix,
                    'block': meaning_block, 'grade': str(row.grade),
                    'volume': str(row.volume), 'page': str(row.page),
                    'pdf': row.pdf, 'graph': row.graph_uri,
                })
        # Corrections are not in RDF because original OCR remains immutable.
        # Expose corrected reading separately, linked to the original block.
        if ipa_fix and want_ipa:
            ipa_block = next((block_id for field,block_id,_ in row.parts
                              if field=="pronunciation"), None)
            if not ipa_block and row.visual_ipa:
                ipa_block = next((bid for field,bid,_ in row.parts if field=="headword"),None)
            if ipa_block:
                rows.append({
                    "kind":"glossary_pronunciation_source_linked",
                    "label":ipa_fix,
                    "block":ipa_block,"grade":str(row.grade),
                    "volume":str(row.volume),"page":str(row.page),
                    "pdf":row.pdf,"graph":row.graph_uri,
                })

    if requested_unit is not None and matched_sources==0:
        lines=[f"Từ {term} chưa có mục Wordlist được xác nhận cho Unit {requested_unit} "
               "trong sách đã chọn; không sử dụng phiên âm OCR chưa kiểm tra."]
    from .lexical_intent_v3 import _USAGE_REQUEST
    if (intent.intent == "GET_WORD_USAGE" or
            (intent.intent == "GET_WORD_ENTRY" and _USAGE_REQUEST.search(question))):
        # Only provide examples when the user explicitly asks for usage.
        # Genuine communication examples, not an invented dialogue. The
        # second SPARQL query is executed against these verified graphs.
        query = _examples_sparql(term, sorted({row.graph_uri for row in verified}))
        payload = service.fuseki.query(query)
        all_examples = service._bindings_to_rows(
            payload.get("results", {}).get("bindings", [])
        )
        pattern = re.compile(r"(?<![a-z])" + re.escape(term) + r"(?![a-z])", re.I)
        translated = _source_example_translations()
        examples = []
        for sample in all_examples:
            text = sample.get("label", "")
            if not pattern.search(text) or len(text) < 5 or len(text) > 240:
                continue
            sha = sample.get("g", "").removeprefix(SOURCE_GRAPH_PREFIX)
            translated_vi = translated.get((sha, sample.get("blockId", ""), text))
            # Without a per-SourceBlock translation, do not pass English
            # learning examples off as complete bilingual teaching content.
            if not translated_vi:
                continue
            examples.append((sample, translated_vi))
            if len(examples) >= 3:
                break
        if examples:
            lines.append("Ví dụ giao tiếp trong sách và bản dịch tham khảo:")
            book_lookup = {
                row.graph_uri: (row.grade, row.volume)
                for row in verified
            }
            for ex, translation in examples:
                grade, volume = book_lookup[ex["g"]]
                lines.append(
                    f"  - {ex['label']} — {translation} "
                    f"(lớp {grade}, tập {volume}, trang PDF {ex['pageNum']})."
                )
                rows.append({
                    "kind": "usage_example", "label": ex["label"],
                    "block": ex["blockId"],
                    "grade": str(grade), "volume": str(volume),
                    "page": ex["pageNum"], "graph": ex["g"],
                })
            lines.append(
                "Câu tiếng Anh có dẫn nguồn từ sách; bản dịch tiếng Việt "
                "là diễn giải bổ trợ, không phải dữ liệu gốc của sách."
            )
        else:
            lines.append(
                "Chưa có ví dụ giao tiếp kèm bản dịch tiếng Việt "
                "được đối chiếu theo SourceBlock; không tự tạo câu để lấp chỗ trống."
            )
    if truncated:
        lines.append("⚠ Kết quả vượt giới hạn 90 mục từ; cần phân trang để xác minh đầy đủ.")
    return QAResult(
        question=question, intent=intent, entities=entities, planned=None,
        sparql_query=sparql, rows=rows, answer_text="\n".join(lines),
        error=None,
        raw_bindings=bindings,
        graphs=sorted({row.graph_uri for row in verified}),
        context=service.context,
    )
