"""Read source-verified structured grammar knowledge without trusting fabricated citations.

The derived teaching notes are educational (not teacher Gold). Every reference is
checked against the already-loaded physical SourceBlock index for this Unit.
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re
import unicodedata

ROOT = Path(__file__).resolve().parents[2]
INDEX = ROOT / "data/derived/grammar_knowledge_structured_v1.jsonl"


@lru_cache(maxsize=2)
def _read_index(mtime_ns: int) -> dict[str, dict]:
    if not INDEX.is_file():
        return {}
    rows = [json.loads(line) for line in INDEX.read_text("utf8").splitlines() if line.strip()]
    if len(rows) != 170 or len({row["unit_id"] for row in rows}) != 170:
        return {}
    return {row["unit_id"]: row for row in rows}


def _fold(text: str) -> str:
    normal = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return re.sub(r"\s+", " ", "".join(c for c in normal if unicodedata.category(c) != "Mn")).strip()


def get_unit_grammar(grade: int, volume: int, unit: int) -> dict | None:
    if not INDEX.is_file():
        return None
    key = f"gs-g{int(grade):02d}-v{int(volume)}-u{int(unit):02d}"
    return _read_index(INDEX.stat().st_mtime_ns).get(key)


def render_verified_structured_grammar(profile: dict, pages: dict, question: str = ""):
    """Return (student-facing text, verified rows) or None on any untrusted join.

    The existing source reader is fallback if the structured index is absent
    or does not have enough physical proof.
    """
    grade, volume, unit = (int(profile[k]) for k in ("grade", "volume", "unit"))
    data = get_unit_grammar(grade, volume, unit)
    if not data or not data.get("grammar_items"):
        return None
    if (data["source_graph"] != profile["source_graph"]
            or data["source_sha256"] != profile["source_graph"].rsplit(":", 1)[-1]
            or any(int(data["pdf_page_range"].get(k) or 0)
                   != int(profile["pdf_pages"].get(k) or 0)
                   for k in ("start", "exclusive_end"))
            or data["gold_approved"] is not False):
        return None
    actual = {}
    for entries in pages.values():
        for _, row in entries:
            actual[(int(row["page"]), str(row["block"]))] = row
    proofs = []
    source_blocks = None
    for ref in data.get("source_evidence") or []:
        key = (int(ref["pdf_page"]), str(ref["source_block"]))
        source = actual.get(key)
        if source is None:
            # OCR SourceBlocks can have valid SHA/page/ID/text but no bounding
            # rectangle. The older renderer discards them in _verified_pages;
            # recover ONLY after checking the original registered Dataset.
            if source_blocks is None:
                from src.rag.kb_adapter import KBDataReader
                reader = KBDataReader()
                book = reader.registered_source(grade, volume)
                if book.source_sha256 != data["source_sha256"]:
                    return None
                source_blocks = {
                    (int(page["page_number"]), str(b["block_id"])): b
                    for page in reader._dataset(book)["pages"]
                    for b in page.get("blocks", []) if b.get("block_id")
                }
            original = source_blocks.get(key)
            if (not original or original.get("normalized_text") != ref["source_text"]):
                return None
            source = {
                "graph": data["source_graph"], "page": str(key[0]),
                "block": key[1], "label": ref["source_text"],
                "grade": str(grade), "volume": str(volume),
                "unit_number": str(unit), "source_type": "verified_source_block",
                "kind": original.get("content_type"),
            }
        if (source.get("graph") != data["source_graph"]
                or str(source.get("label")) != ref["source_text"]):
            return None
        proofs.append(source)
    if not proofs:
        return None
    text = ["**Ngữ pháp và công thức:**"]
    # Preserve all headings on a broad Unit question. A specific question
    # matches title/definition only, never selects a neighbouring Unit.
    question_folded = _fold(question)
    topics = data["grammar_items"]
    if question_folded:
        matched = [item for item in topics
                   if len(_fold(item["title_vi"])) >= 8
                   and _fold(item["title_vi"]) in question_folded]
        if matched:
            topics = matched
    # Cite only physical headings/examples supporting the topics actually
    # presented, not every unrelated proof in the same Unit.
    topic_proofs = {}
    for item in topics:
        links = item.get("topic_source_evidence") or []
        if not links:
            return None
        for link in links:
            key = (int(link["pdf_page"]), str(link["source_block"]))
            source = next((row for row in proofs
                           if int(row["page"]) == key[0]
                           and str(row["block"]) == key[1]
                           and row["label"] == link["source_text"]), None)
            if source is None:
                return None
            topic_proofs[key] = source
    learning_lines, learning_proofs, representative = [], [], []
    if grade <= 5 and topics is data["grammar_items"]:
        from .source_primary_pedagogy_v1 import render_primary_pedagogy
        learning_lines, learning_proofs, representative = render_primary_pedagogy(profile, question_folded)
    if grade <= 5:
        text.append("- **Mẫu câu giao tiếp trong sách:**")
        if representative:
            topic_proofs={}
            for sample,page in representative[:6]:
                text.append(f"- **PDF trang {page}:** {sample}")
        else:
            for item in topics:
                text.append(f"- **{item['title_vi']} (PDF trang "
                            f"{item['example_pdf_page']}):** {item['example']}")
    else:
        for item in topics:
            text.extend([
                f"- **{item['title_vi']} — Khái niệm:** {item['definition']}",
                f"  - **Cấu trúc:** {item['formula']}",
                f"  - **Cách dùng:** {item['usage']}",
                ("  - **Ví dụ trong PDF:** " if item["example_provenance"]
                 == "SOURCE_TEXT_WITH_DERIVED_FORMULA"
                 else "  - **Ví dụ tự đặt:** ") + item["example"],
            ])
        text.append("- **Nguồn chủ điểm:** Theo sách; công thức minh họa, ví dụ tự đặt được ghi riêng.")
        if topics is data["grammar_items"]:
            from .source_secondary_pedagogy_v1 import render_secondary_pedagogy
            learning_lines, learning_proofs=render_secondary_pedagogy(profile,question_folded)
    text.extend(learning_lines)
    for row in learning_proofs:
        topic_proofs[(int(row["page"]), str(row["block"]))] = row
    if topics is data["grammar_items"] and not representative:
        from .source_grammar_printed_enrichment_v1 import render_supplement
        extra_lines, extra_proofs = render_supplement(profile, question_folded)
        text.extend(extra_lines)
        for row in extra_proofs:
            topic_proofs[(int(row["page"]), str(row["block"]))] = row
    return "\n".join(text), list(topic_proofs.values())
