"""Fail-closed Unit restriction for Core KB/RAG and Robot Chat.

Source evidence is always checked against registered PDF SHA, graph, volume,
Unit and physical SourceBlock. The Unit constraint is not an LLM instruction.
"""
from __future__ import annotations

import re
import json
from functools import lru_cache
from dataclasses import replace

from src.robot.learning_scope import evidence_matches_unit, _unit_pdf_ranges


@lru_cache(maxsize=128)
def _registered_unit_wordlist_anchors(
    grade: int, volume: int, unit: int, source_graph: str,
) -> frozenset[tuple[int, str]]:
    """Allow source citations outside Unit pages ONLY for the exact RDF Wordlist.

    Some Global Success Wordlists are physically printed in an appendix.
    An arbitrary page with a forged Unit tag must never pass as that Unit.
    """
    try:
        from src.rag.kb_adapter import KBDataReader
        from src.question_answering.unit_wordlist_fuseki_reader_v1 import fetch_unit_words
        reader=KBDataReader()
        book=reader.registered_source(grade, volume)
        expected="urn:alphamini:kb-v3:source:"+book.source_sha256
        if expected!=source_graph:
            return frozenset()
        path=reader.profiles_root / book.source_sha256 / f"unit-{unit:02d}.json"
        profile=json.loads(path.read_text(encoding="utf8"))
        if (profile.get("source_graph")!=source_graph
            or profile.get("grade")!=grade
            or profile.get("volume")!=volume
            or profile.get("unit")!=unit):
            return frozenset()
        return frozenset(
            (int(source["page"]),str(source["block"]))
            for term in fetch_unit_words(profile)
            for source in [term.get("source") or {}]
            if source.get("graph")==source_graph
            and source.get("page") and source.get("block")
        )
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        return frozenset()


_GLOSSARY_FIELD = re.compile(
    r"(?:glossary_(headword|pronunciation|meaning)_image_reviewed"
    r"|verified_samebook_glossary_(headword|pronunciation|meaning))\Z"
)


def _verified_glossary_cells(word: str, *, grade: int, volume: int,
                             unit: int, graph: str, reader) -> frozenset:
    """Rebuild exact same-book glossary proof from the published Unit word.

    A caller-supplied Unit number and a physical page do not prove membership.
    Resolve the source-bound Wordlist entry and its independently cross-checked
    glossary row; return only actual headword, IPA and meaning cell identities.
    """
    from src.question_answering.source_wordlist_phrase_v1 import find_source_wordlist_entry
    try:
        hits = find_source_wordlist_entry(
            word, grade=grade, volume=volume, unit=unit, selected_graph=graph,
            reader=reader,
        )
        return frozenset(
            (int(proof["page"]), str(proof[field]), field,
             str(proof["raw_fields"][field])[:720])
            for hit in hits
            if hit.graph == graph and hit.unit == unit
            for proof in [hit.glossary_proof or {}]
            for field in ("headword", "pronunciation", "meaning")
            if proof.get(field)
        )
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        return frozenset()


def _reviewed_wordlist_supplement(raw: dict, *, grade: int, volume: int,
                                  unit: int, graph: str, page: int,
                                  blocks: list[str], reader) -> bool:
    """Trust a nonpublished appendix headword only if same-PDF image proof exists.

    This is read-only model-reviewed presentation data, not teacher Gold or
    permission to publish an RDF assertion. The citation must identify the
    exact word and SourceBlock of a SHA-verified original PDF image review.
    """
    linked = raw.get("unit_vocab_row")
    if linked is None and raw.get("source_type") == "exact_unit_learning_block":
        linked = raw
    if (not isinstance(linked, dict) or len(blocks) != 1
            or linked.get("source_type") != "exact_unit_learning_block"
            or linked.get("source_blocks") != blocks
            or linked.get("block") != blocks[0]
            or str(linked.get("page")) != str(page)
            or linked.get("graph") != graph
            or str(linked.get("grade")) != str(grade)
            or str(linked.get("volume")) != str(volume)
            or str(linked.get("unit_number")) != str(unit)
            or str(raw.get("excerpt") or raw.get("label")) != str(linked.get("label"))):
        return False
    word = str(linked.get("word") or "").strip()
    if not word:
        return False
    try:
        from src.question_answering.unit_glossary_image_review_v1 import image_reviewed_unit_wordlist
        from src.question_answering.unit_wordlist_fuseki_reader_v1 import fetch_unit_words
        source = reader.registered_source(grade, volume)
        if graph != "urn:alphamini:kb-v3:source:" + source.source_sha256:
            return False
        path = reader.profiles_root / source.source_sha256 / f"unit-{unit:02d}.json"
        profile = json.loads(path.read_text(encoding="utf8"))
        if (profile.get("source_graph") != graph or profile.get("grade") != grade
                or profile.get("volume") != volume or profile.get("unit") != unit):
            return False
        reviewed = image_reviewed_unit_wordlist(profile, reader, fetch_unit_words(profile))
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return any(
        str(item.get("word") or "").casefold() == word.casefold()
        and (item.get("source") or {}).get("graph") == graph
        and (item.get("source") or {}).get("page") == page
        and (item.get("source") or {}).get("block") == blocks[0]
        for item in reviewed
    )
def valid_unit_evidence(evidence: list[dict], *, grade: int, unit: int) -> bool:
    if not evidence or not _unit_pdf_ranges(grade, unit):
        return False
    allowed = _unit_pdf_ranges(grade, unit)
    from src.rag.kb_adapter import KBDataReader
    reader = KBDataReader()
    physical_cache: dict[int, tuple[str, dict[int, set[str]]]] = {}
    glossary_cache: dict[tuple[int, str, str], frozenset] = {}
    def physical_book(volume: int):
        if volume not in physical_cache:
            book = reader.registered_source(grade, volume)
            pages = {
                int(page["page_number"]): {
                    str(block.get("block_id")) for block in page.get("blocks", ())
                    if block.get("block_id")
                }
                for page in reader._dataset(book).get("pages", ())
            }
            physical_cache[volume] = (
                "urn:alphamini:kb-v3:source:" + book.source_sha256, pages
            )
        return physical_cache[volume]
    for card in evidence:
        if not isinstance(card, dict):
            return False
        raw = card.get("raw") or card
        if not isinstance(raw, dict):
            return False
        graph = raw.get("graph") or raw.get("source_graph")
        volume = raw.get("volume")
        page = raw.get("page") if raw.get("page") is not None else raw.get("pdf_page")
        blocks = raw.get("source_block_ids") or (
            [raw["block"]] if raw.get("block") else []
        )
        if (not graph or str(volume) not in ("1", "2")
            or not re.fullmatch(r"\d+", str(page))
            or not isinstance(blocks, list)
            or not blocks
            or not all(isinstance(block, str) and block for block in blocks)
            or not any(graph == g and int(volume) == v for g, v, _, _ in allowed)):
            return False
        try:
            registered_graph, physical_pages = physical_book(int(volume))
            if (graph != registered_graph
                    or not set(blocks).issubset(physical_pages.get(int(page), set()))):
                return False
            unit_page = any(
                graph==g and int(volume)==v and start<=int(page)<end
                for g,v,start,end in allowed
            )
            if not unit_page:
                # An explicit unit_number is insufficient to bless an unrelated
                # PDF page. Only the registered Unit's printed RDF Wordlist
                # may live outside the normal contiguous page range.
                appendix = _registered_unit_wordlist_anchors(
                    grade, int(volume), unit, graph
                )
                if (not all((int(page),block) in appendix for block in blocks)
                        and not _reviewed_wordlist_supplement(
                            raw, grade=grade, volume=int(volume), unit=unit,
                            graph=graph, page=int(page), blocks=blocks, reader=reader)):
                    role = str(raw.get("kind") or raw.get("evidence_role") or "")
                    matched = _GLOSSARY_FIELD.fullmatch(role)
                    word = raw.get("word")
                    if (not matched or not isinstance(word, str) or not word
                            or len(blocks) != 1
                            or str(raw.get("unit_number", raw.get("unit"))) != str(unit)):
                        return False
                    field = matched.group(1) or matched.group(2)
                    label = raw.get("label") or raw.get("excerpt")
                    if not isinstance(label, str) or not label:
                        return False
                    gkey = (int(volume), graph, word)
                    if gkey not in glossary_cache:
                        glossary_cache[gkey] = _verified_glossary_cells(
                            word, grade=grade, volume=int(volume), unit=unit,
                            graph=graph, reader=reader,
                        )
                    if (int(page), blocks[0], field, label[:720]) not in glossary_cache[gkey]:
                        return False
        except (OSError, ValueError, KeyError, TypeError):
            return False
    return evidence_matches_unit({"evidence": evidence}, unit, grade=grade)


def guard_rag_result(result, *, grade: int, unit: int):
    """Never let any out-of-Unit citation or its generated prose reach composer."""
    if result is None or result.status != "answered":
        return result
    from src.rag.kb_adapter import validate_rag_citations
    try:
        validate_rag_citations(result.sources)
        if valid_unit_evidence(result.sources, grade=grade, unit=unit):
            return result
    except (ValueError, KeyError, OSError, TypeError):
        pass
    return replace(
        result,
        status="insufficient_evidence",
        sources=[],
        retrieved_chunks=[],
        answer=f"RAG chưa có dẫn chứng được xác minh trong lớp {grade}, Unit {unit}.",
        speech_text="",
        retrieval_trace={**(result.retrieval_trace or {}),
                         "route": "unit_source_guard",
                         "scope_validation": "fail_closed"},
    )


def valid_composed_evidence(evidence: list[dict], answer: str, *,
                            grade: int, unit: int) -> bool:
    return valid_unit_evidence(evidence, grade=grade, unit=unit) and evidence_matches_unit(
        {"evidence": evidence, "answer_text": answer}, unit, grade=grade
    )
