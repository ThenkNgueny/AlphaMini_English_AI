"""Evidence-locked, optional Vietnamese Unit topic explanations.

This is a read-only *presentation* layer over the one registered KB source.
No source PDF, OCR Dataset, Canonical, RDF triples or E5 vectors are changed.
No fixed book title, unit or page is encoded in this module: source-image
review files are keyed by exact source SHA and verified against live Fuseki
SourceBlock rows returned by answer_unit_by_title.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from .unit_student_fallback_v1 import render_unit_student_fallback as _student_facing_unit_fallback

_ROOT = Path(__file__).resolve().parents[2]
_SHA = re.compile(r"[0-9a-f]{64}\Z")


def _fold(text: str) -> str:
    value = unicodedata.normalize(
        "NFKD", str(text).casefold().replace("đ", "d")
    )
    return " ".join(
        "".join(c for c in value if not unicodedata.combining(c)).split()
    )


def requests_detail(question: str) -> bool:
    """Keep full wordlist/grammar/sentence output when explicitly requested."""
    query = _fold(question)
    return bool(re.search(
        r"\b(?:tu vung|phien am|phat am|ipa|ngu phap|mau cau|vi du|"
        r"danh sach|liet ke|tat ca|toan bo|day du|chi tiet|bai tap|"
        r"vocabulary|grammar|example sentences|full list|all words)\b",
        query,
    ))


def reviewed_unit_topic_brief(
    profile: dict,
    source_rows: list[dict],
    *,
    review_dir: Path | None = None,
) -> tuple[str, list[dict]] | None:
    """Return only a fully source-bound pedagogical summary or None.

    The caller already queried named RDF source graphs and verified Unit
    matching. Bind every reviewed anchor again to the exact RDF read-back.
    A partial/tampered review never replaces the original answer.
    """
    graph = str(profile.get("source_graph") or "")
    sha = graph.removeprefix("urn:alphamini:kb-v3:source:")
    if not _SHA.fullmatch(sha) or graph != "urn:alphamini:kb-v3:source:" + sha:
        return None
    folder = review_dir or _ROOT / "data/reviewed/unit_topic_briefs"
    # One immutable PDF can contain MANY Units. The legacy SHA-only path
    # accidentally allowed a synopsis for at most one Unit per book.
    try:
        unit_for_path = int(profile["unit"])
    except (ValueError, TypeError, KeyError):
        return None
    path = folder / sha / f"unit-{unit_for_path:02d}.json"
    if not path.is_file():
        path = folder / f"{sha}.json"  # backward-compatible Unit 4 review
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        grade, volume, unit = [int(profile[k]) for k in ("grade", "volume", "unit")]
        first = int(profile["pdf_pages"]["start"])
        if not (
            data.get("schema") == "unit-topic-brief-source-review-v1"
            and data.get("review_level")
            == "MODEL_VISUAL_TRANSCRIPTION_FROM_SHA_VERIFIED_PDF_NOT_TEACHER_GOLD"
            and data.get("source_sha256") == sha
            and (data.get("grade"), data.get("volume"), data.get("unit"))
            == (grade, volume, unit)
            and data.get("source_title") == profile.get("title")
            and data.get("start_pdf_page") == first
        ):
            return None
        anchors = data.get("source_anchors") or []
        if not 2 <= len(anchors) <= 30:
            return None
        by_block = {
            (int(r["page"]), r["block"]): r
            for r in source_rows
            if r.get("graph") == graph
            and r.get("source_type") == "verified_source_block"
        }
        used = []
        for anchor in anchors:
            page, block, raw = (
                int(anchor["page"]), str(anchor["block"]), str(anchor["text"])
            )
            matched = by_block.get((page, block))
            if (
                not matched or matched.get("label") != raw
                or matched.get("unit_number") != str(unit)
                or matched.get("grade") != str(grade)
                or matched.get("volume") != str(volume)
            ):
                return None
            used.append(matched)
        summary = str(data.get("summary_vi") or "").strip()
        title_vi = str(data.get("title_vi") or "").strip()
        items = data.get("learning_points_vi") or []
        if (
            not 25 <= len(summary) <= 700
            or not 5 <= len(title_vi) <= 150
            or not 1 <= len(items) <= 6
            or not all(isinstance(x, str) and 25 <= len(x.strip()) <= 500 for x in items)
        ):
            return None
        lines = [
            f"**Unit {unit} – {profile['title']}** (Lớp {grade}, tập {volume})",
            f"**Chủ đề (diễn giải tiếng Việt):** {title_vi}.",
            f"**Bài học nói về gì?** {summary}",
            "**Học sinh tìm hiểu và luyện tập:**",
        ]
        lines += [f"- {x.strip()}" for x in items]
        pages = sorted({int(r["page"]) for r in used})
        lines.append("**Nguồn sách:** trang PDF " + ", ".join(map(str, pages)) + ".")
        lines.append(
            "*Tóm tắt tiếng Việt từ ảnh PDF và các SourceBlock đối chiếu; "
            "không phải nguyên văn sách hay bản Gold do giáo viên chứng nhận.*"
        )
        return "\n".join(lines), used
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None

def source_outline_unit_topic_brief(
    profile: dict, source_rows: list[dict],
) -> tuple[str, list[dict]] | None:
    """Generic overview from THIS Unit's actual opening-page SourceBlocks.

    Used when no image-reviewed teaching synopsis exists for a Unit.
    The wording is conservative: it does not claim any OCR text is a
    validated Vietnamese translation or invent a curriculum objective.
    """
    from .unit_topic_translator_v1 import translate_topic_title

    graph = str(profile.get("source_graph") or "")
    sha = graph.removeprefix("urn:alphamini:kb-v3:source:")
    if not _SHA.fullmatch(sha) or graph != "urn:alphamini:kb-v3:source:" + sha:
        return None
    try:
        g, v, u = (int(profile[k]) for k in ("grade", "volume", "unit"))
        first = int(profile["pdf_pages"]["start"])
    except (ValueError, KeyError, TypeError):
        return None
    rows = sorted(
        [
            row for row in source_rows
            if row.get("source_type") == "verified_source_block"
            and row.get("graph") == graph
            and str(row.get("grade")) == str(g)
            and str(row.get("volume")) == str(v)
            and str(row.get("unit_number")) == str(u)
            and int(row.get("page", 0)) == first
            and row.get("block") and str(row.get("label") or "").strip()
        ],
        key=lambda item: item["block"],
    )
    # Source-comparable presentation only: physical PDF layout may join
    # neighboring blocks without changing any archived OCR SourceBlock.
    from .source_block_stitch_v1 import (
        verified_display_rows, joined_source_phrase, _needs_continuation,
        clean_ocr_presentation,
    )
    rows = verified_display_rows(profile, rows)
    title = str(profile.get("title") or "").strip()
    if len(title) < 3:
        return None

    # OCR frequently joins heading spaces or splits a title into TWO
    # SourceBlocks separated by the printed "Unit" badge (Grade 8).
    # Require the entire source title after concatenating at most 4 adjacent
    # opening-page blocks; never accept token overlap or fuzzy guesses.
    def tight(value: str) -> str:
        return "".join(ch for ch in _fold(value) if ch.isalnum())

    title_key = tight(title)
    anchor_rows = []
    opener = rows[:18]
    for i in range(min(14, len(opener))):
        for j in range(i + 1, min(i + 5, len(opener) + 1)):
            # OCR may insert a short, extraneous page-badge fragment between
            # segments of a real two-line title. Ignore only fragments that
            # are NOT part of the complete registered heading.
            span = [
                r for r in opener[i:j]
                if tight(r["label"]) not in {"unit", str(u)}
                and tight(r["label"])
                and tight(r["label"]) in title_key
            ]
            if span and tight("".join(r["label"] for r in span)) == title_key:
                anchor_rows = span
                break
        if anchor_rows:
            break
    if not anchor_rows:
        return None

    # OCR block order interleaves the left syllabus panel with the right
    # GETTING STARTED section. The lesson theme belongs to the RIGHT-hand
    # opening, not to 'This unit includes' (which may list pronunciation).
    # Require a separate nearby multiword heading after GETTING STARTED;
    # if uncertain, only quote the source Unit title.
    theme = None
    excluded = {
        "skills", "language", "vocabulary", "pronunciation", "grammar",
        "communication and", "culture", "project", "listen and read",
        "this unit includes",
    }
    for i, r in enumerate(rows[:35]):
        if _fold(r["label"]).replace(" ", "").startswith("gettingstarted"):
            for candidate in rows[i + 1:i + 11]:
                word = str(candidate["label"]).strip()
                folded = _fold(word)
                # Require a complete printable heading, not speaker dialogue,
                # lower-case OCR continuation or a severed prepositional phrase.
                if (7 <= len(word) <= 90 and len(word.split()) >= 2
                        and word[0].isupper()
                        and ":" not in word
                        and not word.endswith((".", "?", "!", ":"))
                        and _fold(word.split()[-1]) not in {
                            "a", "an", "and", "of", "in", "at", "for", "to",
                            "the", "with", "from", "or", "about"}
                        and not any(folded.startswith(prefix) for prefix in excluded)
                        and not re.match(r"^(reading|writing|speaking|listening)\b",
                                         word, re.I)
                        and not re.search(r"(?i)\b(?:listen|read|complete|work in pairs)\b",
                                          word)):
                    theme = candidate
                    break
            break
    # Read the actual "THIS UNIT INCLUDES" syllabus for every registered book.
    # Never confuse Pronunciation/Grammar with the subject of the Unit.
    # The printed syllabus has precedence over a dialogue opener.
    section_headers = {
        "vocabulary", "skills", "pronunciation", "language", "grammar",
        "listening", "writing", "speaking", "reading", "gettingstarted",
        "getting started", "thisunitincludes", "unit",
    }
    for i, row in enumerate(rows[:26]):
        if not _fold(row["label"]).replace(" ", "").startswith("thisunitincludes"):
            continue
        for candidate in rows[i+1:i+11]:
            value = str(candidate["label"]).strip().lstrip(".: ").strip()
            folded = _fold(value).replace(" ", "")
            if folded in section_headers:
                if folded in {"language", "grammar", "pronunciation"}:
                    break
                continue
            if (5 <= len(value) <= 90 and not re.search(r"[:?!]$", value)
                    and not re.match(r"(?i)^(reading|writing|speaking|listening|talking|sounds)\b", value)
                    and not re.match(r"(?i)^(listen|read|work|complete|look|match|choose|check)\b", value)
                    and not re.search(r"(?i)\b(syllables?|stress pattern|present simple)\b", value)):
                theme = candidate
                break
        break

    # General instructional expressions are part of the source syllabus,
    # not a title-specific human summary or a list of dictionary words.
    curriculum_rows = []
    seen_text = set()
    for candidate in rows[:75]:
        value = clean_ocr_presentation(candidate.get("display") or candidate["label"])
        key = _fold(value)
        if (len(value) < 18 or len(value) > 170 or key in seen_text
                or value.endswith("?")):
            continue
        if not re.match(r"(?i)^(?:reading|speaking|listening|writing|talking)\b", value):
            continue
        if not re.search(r"(?i)\b(?:about|on|to|for|of|in)\b", value):
            continue
        if re.search(r"(?i)\b(?:pair|groups|exercise|page|questions below)\b", value):
            continue
        merged, proofs = joined_source_phrase(candidate, rows)
        # The display must not end in a connective, suggesting lost text.
        if _needs_continuation(merged):
            continue
        seen_text.add(key)
        curriculum_rows.append((merged, proofs))
        if len(curriculum_rows) >= 4:
            break
    # Prefer dictionary-backed language composition only; never generate
    # a Vietnamese assertion from an unknown English title.
    # Use an existing source-evidenced semantic profile when available.
    # Source-derived primary-grade learning goals are in Vietnamese already;
    # neither a title whitelist nor a Unit-specific synopsis is required.
    all_source = {
        (int(row["page"]), str(row["block"])): row for row in source_rows
        if row.get("graph") == graph
        and row.get("source_type") == "verified_source_block"
        and str(row.get("unit_number")) == str(u)
        and str(row.get("grade")) == str(g)
        and str(row.get("volume")) == str(v)
    }
    def bound_evidence(proofs):
        return [
            all_source[(int(e["page"]), str(e["block"]))]
            for e in proofs or []
            if e.get("graph") == graph
            and (int(e.get("page") or -1), str(e.get("block") or "")) in all_source
        ]

    context = profile.get("main_context") or {}
    context_proofs = bound_evidence(context.get("evidence"))
    translated = translate_topic_title(title)
    title_vi = str((context.get("topic_vi") if context_proofs else "")
                   or (translated or {}).get("text") or "").strip()
    source = list(anchor_rows)
    display_theme = None
    if theme is not None:
        display_theme, theme_proofs = joined_source_phrase(theme, rows)
        if _needs_continuation(display_theme):
            display_theme = None
        else:
            source.extend(theme_proofs)
    for _text, proofs in curriculum_rows:
        source.extend(proofs)
    lines = [
        f"**Unit {u} – {title}** (Lớp {g}, tập {v})",
        ("**Chủ đề bài học:** " + title_vi + " (diễn giải từ tiêu đề sách)."
         if title_vi else
         f"**Chủ đề bài học theo sách:** “{title}”."),
    ]
    if display_theme:
        en = display_theme
        # The opener may be a *situation* rather than the main syllabus.
        # Never promote an introductory dialogue into a full teaching objective.
        lines.append(
            "**Bài học nói về gì?** Chủ đề được xác định từ tên Unit "
            "trong PDF. Phần mở đầu của bài có nội dung "
            f"**“{en}”** (trang PDF {first}). "
            "Đây là chủ đề hoặc tình huống dẫn nhập được sách ghi nhận, "
            "không tự động coi là toàn bộ mục tiêu học tập."
        )
    else:
        lines.append(
            "**Bài học nói về gì?** Chủ đề được xác định từ tiêu đề Unit "
            "trong PDF; chưa có mô tả tiếng Việt chuyên sâu đã được rà soát."
        )
    if curriculum_rows:
        lines.append("**Các hoạt động học tập được ghi trong PDF:**")
        lines.extend(
            "- “" + text + "” "
            + "(trang PDF " + str(proofs[0]["page"])
            + "; bản ghép hiển thị từ " + str(len(proofs))
            + " SourceBlock, không sửa nguồn OCR)"
            for text, proofs in curriculum_rows
        )

    # Primary-grade profiles may have verified source-based communicative
    # inference even when the book does not print a 'This unit includes' box.
    objectives = []
    for goal in profile.get("learning_objectives") or []:
        statement = str(goal.get("description_vi") or "").strip()
        proof = bound_evidence(goal.get("evidence"))
        if statement and proof and statement not in objectives:
            objectives.append(statement)
            source.extend(proof[:2])
        if len(objectives) >= 3:
            break
    if objectives:
        lines.append("**Giao tiếp được suy ra từ câu mẫu có nguồn:** "
                     + "; ".join(objectives) + ".")
        lines.append("*Đây là diễn giải của hệ thống từ câu nguồn, không phải "
                     "mục tiêu Gold được nhà xuất bản phê duyệt.*")
    elif g <= 5:
        # A missing learning objective is NOT a reason to invent one.
        # Offer actual source example sentences rather than a generic apology.
        examples = []
        for item in profile.get("language_examples") or []:
            sentence = str(item.get("text") or "").strip()
            proof = bound_evidence(item.get("evidence"))
            if sentence and proof and sentence not in examples:
                examples.append(sentence)
                source.append(proof[0])
            if len(examples) >= 2:
                break
        if examples:
            lines.append("**Câu mẫu xuất hiện trong bài:** "
                         + "; ".join("“" + x + "”" for x in examples) + ".")
            lines.append("*Nguồn cho phép xác nhận câu mẫu, chưa đủ để "
                         "khẳng định một mục tiêu giao tiếp cụ thể.*")
    names = []
    for key, label in (("reading", "đọc"), ("speaking", "nói"),
                       ("listening", "nghe"), ("writing", "viết"),
                       ("pronunciation", "phát âm"),
                       ("vocabulary", "từ vựng"),
                       ("grammar", "ngữ pháp")):
        hit = next(
            (r for r in rows if re.match(r"^" + key + r"\b", str(r["label"]), re.I)),
            None,
        )
        if hit is not None:
            names.append(label)
            source.append(hit)
    if names:
        lines.append(
            "**Các kỹ năng và kiến thức được sách giới thiệu:** "
            + ", ".join(names) + "."
        )
    pages = sorted({int(r["page"]) for r in source})
    lines.append(
        "**Nguồn:** PDF trang " + ", ".join(map(str, pages)) + "."
    )
    lines.append(
        "*Bản diễn giải giới hạn ở tiêu đề, nội dung mở đầu và các mục học "
        "trên trang nguồn; không phải mục tiêu giáo dục Gold đã duyệt.*"
    )
    # Presentation enrichment (_bbox, display, normalized spacing) must
    # never be confused with the immutable source evidence returned to KB or
    # RAG. Return the ORIGINAL, exactly source-matched row dictionaries.
    original_rows={
        (int(item["page"]), str(item["block"])): item
        for item in source_rows
        if item.get("source_type")=="verified_source_block"
        and item.get("graph")==graph
        and str(item.get("unit_number"))==str(u)
        and str(item.get("grade"))==str(g)
        and str(item.get("volume"))==str(v)
    }
    selected={}
    for item in source:
        identity=(int(item["page"]), str(item["block"]))
        if identity in original_rows:
            selected[identity]=original_rows[identity]
    return "\n".join(lines), list(selected.values())


def unit_topic_overview(
    profile: dict, source_rows: list[dict],
) -> tuple[str, list[dict]] | None:
    """Unified review-first resolver, with conservative cross-Unit fallback."""
    return (
        reviewed_unit_topic_brief(profile, source_rows)
        or _student_facing_unit_fallback(profile, source_rows)
        or source_outline_unit_topic_brief(profile, source_rows)
    )

