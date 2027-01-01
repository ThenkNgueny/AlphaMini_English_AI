"""Teacher-selected, source-registered learning scope for Alpha Mini.

Grade restrictions are enforced by the existing Core grade_scope. An optional
Unit restriction is enforced again at the Robot boundary, using only explicit
original KB/RAG evidence metadata. In an ambiguous case, do not let the robot
show, say or replay unverified out-of-unit facts.
"""
from __future__ import annotations

import json
import re

_UNIT_IN_QUESTION = re.compile(r"(?i)\b(?:unit|bài\s*học)\s*(\d{1,2})\b")
_UNIT_IN_ANSWER = re.compile(r"(?i)\bunit\s*(\d{1,2})\b")
_SCOPE_NOTICE = "Mình chỉ được học và trả lời trong {scope}. Phần kiến thức em hỏi đang nằm ngoài bài học được chọn. Hãy nhờ giáo viên đổi bài học nhé."


def registered_units(grade: int) -> list[dict]:
    """Prefer registered PDF profiles; when absent, use pinned listening Unit identities only."""
    if type(grade) is not int or not 1 <= grade <= 12:
        raise ValueError("Khối lớp phải từ 1 đến 12")
    from src.rag.kb_adapter import KBDataReader
    reader = KBDataReader()
    rows: list[dict] = []
    for volume in (1, 2):
        try:
            book = reader.registered_source(grade, volume)
        except (ValueError, FileNotFoundError):
            continue  # Missing Dataset or absent volume; no PDF evidence is inferred.
        root = reader.profiles_root / book.source_sha256
        for path in sorted(root.glob("unit-[0-9][0-9].json")):
            try:
                unit = json.loads(path.read_text(encoding="utf-8"))
                number = unit.get("unit")
                if (type(number) is not int or not 1 <= number <= 30
                        or unit.get("grade") != grade
                        or unit.get("volume") != volume
                        or unit.get("source_graph") != "urn:alphamini:kb-v3:source:" + book.source_sha256):
                    continue
                rows.append({
                    "grade": grade, "volume": volume, "unit": number,
                    "title": str(unit.get("title") or "").strip()[:110],
                })
            except (OSError, ValueError, TypeError, KeyError):
                continue
    if not rows:
        # The local listening catalog independently authenticates Unit identity.
        # It is NOT a PDF profile and must never supply invented page ranges,
        # lesson titles, or RAG evidence.
        from src.audio_transcripts.library import catalog, verified_transcript
        from src.audio_transcripts.listening_tools import volume_for
        seen = set()
        for track in catalog():
            number = track.get("section_number")
            if (track.get("grade") != grade or track.get("section_kind") != "unit"
                    or type(number) is not int or not 1 <= number <= 30 or number in seen):
                continue
            try:
                verified_transcript(track)
            except (OSError, ValueError, KeyError):
                continue
            seen.add(number)
            rows.append({"grade": grade, "volume": volume_for(track), "unit": number,
                         "title": "Kho nghe", "source": "verified_listening_catalog",
                         "pdf_profile_available": False})
    return sorted(rows, key=lambda item: (item["unit"], item["volume"] or 0))


def scope_name(scope: dict) -> str:
    if scope.get("library_source"):
        return "nguồn tài liệu đã chọn"
    if scope.get("all_grades"):
        return "tất cả các lớp (1–12)"
    grade, unit = scope.get("grade_scope"), scope.get("unit_scope")
    return f"lớp {grade}" + (f", Unit {unit}" if unit is not None else "")


def explicitly_other_unit(question: str, unit: int) -> bool:
    requested = [int(value) for value in _UNIT_IN_QUESTION.findall(question or "")]
    return bool(requested and any(value != unit for value in requested))


def _unit_pdf_ranges(grade: int, unit: int) -> tuple[tuple[str, int, int, int], ...]:
    """Identify textbook pages from the registered immutable Unit profile."""
    from src.rag.kb_adapter import KBDataReader
    reader = KBDataReader()
    allowed = []
    for volume in (1, 2):
        try:
            book = reader.registered_source(grade,volume)
        except (ValueError, FileNotFoundError):
            continue
        path = reader.profiles_root / book.source_sha256 / f"unit-{unit:02d}.json"
        if not path.is_file():
            continue
        try:
            profile = json.loads(path.read_text(encoding="utf-8"))
            pages = profile["pdf_pages"]
            if (profile["unit"] != unit or profile["grade"] != grade
                or profile["volume"] != volume
                or profile["source_graph"] != "urn:alphamini:kb-v3:source:" + book.source_sha256):
                continue
            start,end = int(pages["start"]),int(pages["exclusive_end"])
            if 1 <= start < end:
                allowed.append((profile["source_graph"],volume,start,end))
        except (OSError,ValueError,TypeError,KeyError):
            continue
    return tuple(allowed)


def evidence_matches_unit(result: dict, unit: int, *, grade: int | None = None) -> bool:
    """All citations must establish the selected Unit; ambiguous ones block.

    Explicit Unit tags are checked directly. Untagged RAG/KB citations need
    a matching registered source graph AND a page inside the Unit PDF span.
    Unit Wordlist entries may be on a shared early glossary page, but must
    then carry their explicit unit_number; they cannot infer Unit from grade.
    """
    evidences = result.get("evidence") or []
    if not isinstance(evidences, list) or not evidences:
        return False
    allowed = _unit_pdf_ranges(grade,unit) if grade is not None else ()
    found = False
    for evidence in evidences:
        if not isinstance(evidence, dict):
            return False
        raw = evidence.get("raw") or evidence
        if not isinstance(raw, dict):
            return False
        current = raw.get("unit_number", raw.get("unit"))
        if current is None:
            current = evidence.get("unit_number", evidence.get("unit"))
        source_grade = raw.get("grade", evidence.get("grade"))
        if grade is not None and source_grade is not None and str(source_grade) != str(grade):
            return False
        if current is not None:
            if isinstance(current,bool) or not re.fullmatch(r"\d{1,2}",str(current)):
                return False
            if int(current) != unit:
                return False
            found = True
            continue
        # Unknown Unit cannot be waved through because a different citation
        # happens to cite the right Unit.
        if grade is None:
            continue
        graph = str(raw.get("graph") or raw.get("source_graph")
                    or evidence.get("graph") or evidence.get("source_graph") or "")
        page = raw.get("page",raw.get("pdf_page"))
        if page is None:
            page = evidence.get("page",evidence.get("pdf_page"))
        vol = raw.get("volume",evidence.get("volume"))
        if (not re.fullmatch(r"\d+",str(page))
            or not re.fullmatch(r"\d+",str(vol))):
            return False
        if not any(graph==g and int(vol)==v and start<=int(page)<end
                   for g,v,start,end in allowed):
            return False
        found = True
    if not found:
        return False
    answer_units = {int(value) for value in _UNIT_IN_ANSWER.findall(
        str(result.get("answer_text") or ""))}
    return not any(other != unit for other in answer_units)


def scope_refusal(scope: dict) -> str:
    return _SCOPE_NOTICE.format(scope=scope_name(scope))
