"""Source-checked KB Glossary evidence for native RAG vocabulary questions.

This is a typed KB retrieval adapter, not a second PDF ingest or a free-form
dictionary. Only per-SHA image-compared Wordlist data may supply a meaning/IPA.
Original SourceBlock IDs and printed Glossary page are retained.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.question_answering.unit_lexical_facets_v1 import unit_wordlist_terms


def checked_glossary_answer(
    *, source: Any, unit: int, title: str | None,
    intent: str, term: str | None, top_k: int,
    profiles_root: Path,
) -> dict[str, Any] | None:
    if intent not in {"vocabulary", "unit_vocabulary"}:
        return None
    file = profiles_root / source.source_sha256 / f"unit-{unit:02d}.json"
    if not file.is_file():
        return None
    try:
        profile = json.loads(file.read_text(encoding="utf8"))
    except (ValueError, OSError):
        return None
    graph = "urn:alphamini:kb-v3:source:" + source.source_sha256
    if (profile.get("source_graph") != graph
            or profile.get("grade") != source.grade
            or profile.get("volume") != source.volume
            or profile.get("unit") != unit):
        return None
    requested = " ".join((term or "").casefold().split()) or None
    if intent == "vocabulary" and not requested:
        return None

    found: list[dict] = []
    # top_k is for approximate retrieval, not a full Unit Wordlist request.
    candidates = unit_wordlist_terms(profile, maximum=10000)
    if requested:
        candidates = [row for row in candidates if str(row.get("word") or "").strip().casefold() == requested]
    pending_review = 0
    for row in candidates:
        word = str(row.get("word") or "").strip()
        if not word or (requested and word.casefold() != requested):
            continue
        # OCR-only IPA/meaning is never promoted into a factual answer.
        if (row.get("source_status") != "pdf_image_checked"
                or not row.get("meaning_vi")):
            pending_review += 1
            continue
        provenance = row.get("source") or {}
        blocks = row.get("source_block_ids") or []
        page = row.get("wordlist_page")
        if (provenance.get("graph") != graph or not blocks or
                provenance.get("block") not in blocks or
                not isinstance(page, int) or not 1 <= page <= 20000):
            pending_review += 1
            continue
        validated = {
            "citation": f"S{len(found)+1}",
            "source_type": "kb_canonical_source_block",
            "verification_status": "kb_canonical_text_not_teacher_approved",
            "evidence_role": "glossary_image_checked_not_teacher_approved",
            "source_graph": graph,
            "source_sha256": source.source_sha256,
            "source_block_ids": blocks,
            "document_id": source.dataset_id,
            "grade": source.grade, "volume": source.volume,
            "unit_number": unit, "unit_title": title,
            "pdf_page": page, "printed_page": None,
            "english": word,
            "vietnamese": str(row["meaning_vi"]),
            "ipa": row.get("ipa"),
            "lexical_verification": "pdf_image_checked",
            "excerpt": (word + " — " + str(row["meaning_vi"])
                        + (" — " + str(row["ipa"]) if row.get("ipa") else "")),
            "content": (word + " — " + str(row["meaning_vi"])
                        + (" — " + str(row["ipa"]) if row.get("ipa") else "")),
        }
        found.append(validated)
        if intent == "vocabulary":
            break
    if not found:
        return None

    lines = [
        f"**Từ vựng Unit {unit}" + (f" – {title}" if title else "") +
        f"** (Lớp {source.grade}, tập {source.volume})"
    ]
    for item in found:
        line = f"- **{item['english']}** — {item['vietnamese']}"
        if item["ipa"]:
            line += f" — {item['ipa']}"
        else:
            line += " — *(IPA chưa đối chiếu)*"
        line += f" *(Glossary PDF {item['pdf_page']})* [{item['citation']}]"
        lines.append(line)
    if intent == "unit_vocabulary":
        lines.append(
            f"*Đã đối chiếu nghĩa của {len(found)}/{len(candidates)} "
            "mục Wordlist được nhận diện cho Unit này.*"
        )
        if pending_review:
            lines.append(
                f"*Còn {pending_review} mục cần đối chiếu thủ công; "
                "chưa sử dụng nghĩa hoặc IPA từ OCR chưa duyệt.*"
            )
    lines.append(
        "*Nghĩa và các IPA hiển thị đã đối chiếu ảnh sách; "
        "chưa thay thế việc nghiệm thu của giáo viên.*"
    )
    missing_ipa = sum(not item.get("ipa") for item in found)
    warnings = ["glossary_image_checked_not_independent_teacher_approved"]
    if intent == "unit_vocabulary" and pending_review:
        warnings.append("unit_wordlist_pending_image_review")
    if missing_ipa:
        warnings.append("wordlist_ipa_not_fully_checked")
    return {
        "status": "answered",
        "answer": "\n".join(lines),
        "sources": found,
        "warnings": warnings,
        "coverage": {
            "unit_wordlist_candidates": len(candidates),
            "meaning_image_checked": len(found),
            "ipa_image_checked": len(found) - missing_ipa,
            "pending_image_review": pending_review,
            "complete": pending_review == 0 and missing_ipa == 0,
        },
        "answer_mode": "kb_typed_glossary",
    }
