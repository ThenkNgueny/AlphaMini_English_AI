"""Unit Understanding Engine v1: source-grounded educational profile per Unit.

Stages: verified Unit/PDF section -> trusted SourceBlocks -> explicit lesson,
vocabulary and activity facts -> evidence-linked communication functions ->
persisted, reproducible JSON profile -> concise Vietnamese answer.

No free-form LLM facts. Every observed item and every inferred goal carries at
least one source SHA graph + SourceBlock ID + PDF page. The profile is DERIVED
working data; it never overwrites source PDF, Fuseki RDF or canonical datasets.
"""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any

from .source_sentence_fallback_v3 import verified_sentence_spans
from .source_sentence_quality_v3 import sentence_quality_score

VERSION = "unit-understanding-v1"
_GRAPH = re.compile(r"urn:alphamini:kb-v3:source:([a-f0-9]{64})\Z")
_BLOCK = re.compile(r"d[0-9a-z-]{10,100}\Z")
_WORD = re.compile(r"[A-Za-z][A-Za-z'’\-]*(?: [A-Za-z][A-Za-z'’\-]*){0,2}\Z")
_LESSON = re.compile(r"(?:lesson|bài)\s*([1-3])\b", re.I)
_WORD_TOKENS = re.compile(r"[a-z]+(?:['’][a-z]+)?", re.I)
_ANY_ENGLISH = re.compile(r"[A-Za-z]")
_ACTIVITY = re.compile(
    r"\b(?:listen|look|point|say|talk|read|write|ask|answer|"
    r"complete|match|circle|chant|sing|play|project)\b", re.I
)
_SKIP_EXAMPLE = re.compile(
    r"^(?:listen|look|read|write|point|ask|answer|match|circle|"
    r"complete|fill\s+in|copy|tick|work\s+with|let['’]?s (?:sing|chant|play|talk))\b", re.I,
)
# Function ID -> textbook language function (not Unit- or vocabulary-specific).
# Each inference must be backed by the exact example sentence and Block ID.
_FUNCTIONS = (
    # Language functions are reusable across all books; no grade/Unit titles.
    # A date/week question has stronger pedagogical evidence than one
    # incidental "I like ..." sentence anywhere in the Unit.
    ("ask_weekday", r"^what day (?:is|was) it\b",
     "Hỏi và trả lời về thứ trong tuần."),
    ("ask_weekly_activity",
     r"^what (?:do|does) (?:you|we|they|he|she|\w+) do (?:on|at)\b",
     "Hỏi về hoạt động vào các ngày trong tuần hoặc cuối tuần."),
    ("tell_weekly_activity",
     r"^(?:on [a-z]+days?, )?(?:i|we|they|he|she)\b.*\b(?:on [a-z]+days?|at the weekend)\b",
     "Nói về hoạt động thường làm vào các ngày hoặc cuối tuần."),
    ("ask_quantity", r"^how many\b",
     "Hỏi và trả lời về số lượng."),
    ("ask_possession", r"^(?:do|does)\s+\w+\s+have\b",
     "Hỏi người khác có đồ vật hoặc con vật hay không."),
    ("tell_possession", r"^(?:i|we|they|he|she)\s+(?:have|has)\b",
     "Nói về những gì một người có."),
    ("ask_identity", r"^(?:who|what)\s+(?:is|are)\b",
     "Hỏi về người hoặc sự vật."),
    ("ask_place", r"^where\b",
     "Hỏi về địa điểm."),
    ("ask_time", r"^(?:when|what time)\b",
     "Hỏi về thời gian."),
    ("ask_reason", r"^why\b",
     "Hỏi về lý do."),
    ("ask_preference", r"^(?:do|does)\s+\w+\s+like\b",
     "Hỏi về sở thích."),
    ("tell_preference", r"^(?:i|we|they|he|she)\s+like\b",
     "Nói về sở thích."),
    ("ask_ability", r"^(?:can|could)\b",
     "Hỏi về khả năng."),
    ("ask_wishes", r"^what\s+would\b",
     "Hỏi về mong muốn hoặc dự định."),
    ("ask_age", r"^how old\b",
     "Hỏi về tuổi."),
)
_COMPILED = [(key, re.compile(pattern, re.I), text)
             for key, pattern, text in _FUNCTIONS]


def _source(row: dict) -> dict:
    return {
        "graph": str(row["graph"]),
        "block": str(row["block"]),
        "page": int(row["page"]),
    }


def _clean_rows(chosen: dict, rows: list[dict]) -> list[dict]:
    graph = str(chosen["graph"])
    if not _GRAPH.fullmatch(graph):
        raise ValueError("Unit must be read from a physical SHA-256 source graph")
    start, stop = int(chosen["first"]), int(chosen["stop"])
    verified = []
    seen = set()
    for row in rows:
        if row.get("graph") != graph or not _BLOCK.fullmatch(str(row.get("block", ""))):
            continue
        try:
            page = int(row.get("page", -1))
        except (TypeError, ValueError):
            continue
        if not start <= page < stop:
            continue
        label = str(row.get("label", "")).strip()
        if not 1 <= len(label) <= 800:
            continue
        key = (row["block"], page)
        if key in seen:
            continue
        seen.add(key)
        verified.append({
            "graph": graph, "block": str(row["block"]),
            "page": page, "label": label,
            "kind": str(row.get("kind", "")).strip(),
        })
    verified.sort(key=lambda r: (r["page"], r["block"]))
    return verified


def _signature(text: str) -> str:
    words = " ".join(_WORD_TOKENS.findall(text.lower().replace("’", "'")))
    for key, pattern, _ in _COMPILED:
        if pattern.search(words):
            return key
    return " ".join(words.split()[:4])


# Grade6-12 textbooks print a genuine "This unit includes" syllabus
# on each chapter opener. This is better evidence of teaching aims than
# inferring "ask about animals" from a random illustrative question.
_UPPER_OUTLINE = {
    "vocabulary": ("vocabulary", "từ vựng"),
    "pronunciation": ("pronunciation", "phát âm"),
    "grammar": ("grammar", "ngữ pháp"),
    "skills": ("skills", "kỹ năng"),
    "language": ("language", "kiến thức ngôn ngữ"),
    "reading": ("reading", "đọc"),
    "speaking": ("speaking", "nói"),
    "listening": ("listening", "nghe"),
    "writing": ("writing", "viết"),
    "everydayenglish": ("everyday_english", "giao tiếp hằng ngày"),
    "project": ("project", "dự án"),
    "gettingstarted": ("getting_started", "khởi động"),
    "communicationandcultureclil": ("communication_culture_clil",
                                    "giao tiếp và văn hóa"),
}
_OUTLINE_LABEL_RE = re.compile(r"[^a-z0-9]", re.I)


def _printed_learning_outline(chosen: dict, source: list[dict]) -> dict:
    """Extract only literal printed chapter fields, with physical provenance.

    Front page text comes from RDF SourceBlocks already proven to belong to
    this physical Unit. No LLM objectives, no unreviewed grammar meaning.
    """
    if not 6 <= int(chosen.get("grade") or 0) <= 12:
        return {}
    start = int(chosen["first"])
    chapter = [row for row in source if row["page"] == start]
    marker = next((i for i,r in enumerate(chapter[:26])
                   if _OUTLINE_LABEL_RE.sub("",r["label"].casefold())
                   == "thisunitincludes"), None)
    if marker is None:
        return {}
    selected = {}
    for row in chapter[marker+1:]:
        text=row["label"].strip()
        folded = _OUTLINE_LABEL_RE.sub("",text.casefold())
        category = _UPPER_OUTLINE.get(folded)
        if category is None:
            # Printed skill label may include its reading/listening task
            # immediately after the heading, e.g. "Reading: Reading for".
            first = re.match(r"^(reading|speaking|listening|writing):",text,re.I)
            if first:
                category = _UPPER_OUTLINE.get(first.group(1).casefold())
        if category is None:
            continue
        code,label_vi=category
        selected.setdefault(code,{
            "label_en":text[:90],
            "label_vi":label_vi,
            "evidence":[_source(row)],
            "source_type":"printed_unit_syllabus_heading",
        })
    return {
        "status":"verified_printed_unit_syllabus",
        "source_page":start,
        "fields":list(selected.values()),
        "source_graph":chosen["graph"],
        "grade":int(chosen["grade"]),
        "volume":int(chosen["volume"]),
        "unit_number":int(chosen["number"]),
    }


def build_unit_profile(chosen: dict, rows: list[dict]) -> dict:
    """Pure, reproducible semantic analysis over already validated source rows."""
    source = _clean_rows(chosen, rows)
    if not source:
        raise ValueError("No verified source blocks within this Unit")
    fingerprint = hashlib.sha256(
        json.dumps(source, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    examples = []
    signatures = set()
    functions = {}
    vocabulary = []
    activities = []
    lessons = []
    seen_vocab = set()
    seen_activity = set()
    active_lesson = None
    all_examples = []
    example_keys = set()
    for row in source:
        label = row["label"]
        kind = row["kind"]
        provenance = _source(row)
        heading = _LESSON.fullmatch(label)
        if heading and kind == "heading":
            active_lesson = int(heading.group(1))
            if active_lesson not in {item["number"] for item in lessons}:
                lessons.append({
                    "number": active_lesson, "start_page": row["page"],
                    "evidence": [provenance],
                })

        if kind == "vocabulary" and _WORD.fullmatch(label):
            key = label.casefold()
            if key not in seen_vocab and key not in ("unit", "lesson"):
                vocabulary.append({"word": label, "evidence": [provenance],
                                   "status": "source_observed"})
                seen_vocab.add(key)

        if kind in ("instruction", "heading", "other") and (
                _ACTIVITY.search(label) and len(label) <= 95
                and not re.match(r"^\s*(?:unit|lesson)\b", label, re.I)):
            key = label.casefold()
            if key not in seen_activity:
                skills = []
                for skill, pattern in (
                    ("listening", r"\blisten\b"),
                    ("speaking", r"\b(?:say|talk|ask|answer)\b"),
                    ("reading", r"\bread\b"),
                    ("writing", r"\bwrite\b"),
                ):
                    if re.search(pattern, label, re.I):
                        skills.append(skill)
                activities.append({"instruction": label, "skills": skills,
                                   "evidence": [provenance]})
                seen_activity.add(key)

        if kind not in ("example_sentence", "sentence_pattern", "dialogue",
                        "instruction", "other", "vocabulary"):
            continue
        for sentence in verified_sentence_spans(label, _ANY_ENGLISH):
            if (sentence_quality_score(sentence) is None
                    or _SKIP_EXAMPLE.search(sentence)
                    or re.search(r"[_□…]|\\.{2,}", sentence)
                    or len(sentence) > 160):
                continue
            normalized = sentence.casefold()
            if normalized in example_keys:
                continue
            example_keys.add(normalized)
            example = {"text": sentence, "evidence": [provenance],
                       "status": "source_verbatim"}
            all_examples.append(example)
            for code, pattern, description in _COMPILED:
                if pattern.search(
                        " ".join(_WORD_TOKENS.findall(sentence.lower()))):
                    found = functions.setdefault(code, {
                        "code": code, "description_vi": description,
                        "status": "inferred_from_source_sentence",
                        "evidence": [],
                    })
                    if provenance not in found["evidence"]:
                        found["evidence"].append(provenance)
    # Representative examples: one high-information sentence per observed
    # communication function, followed by diverse additional examples.
    # Short generic replies and incomplete OCR templates do not displace it.
    def example_rank(item: dict) -> tuple[int, int, int]:
        sentence = item["text"]
        return (int(sentence.rstrip().endswith("?")),
                min(len(_WORD_TOKENS.findall(sentence)), 16),
                -item["evidence"][0]["page"])

    for code in functions:
        matches = [e for e in all_examples if _signature(e["text"]) == code]
        if matches:
            selected = max(matches, key=example_rank)
            if selected not in examples:
                examples.append(selected)
                signatures.add(code)
    for example in sorted(all_examples, key=example_rank, reverse=True):
        sig = _signature(example["text"])
        if sig not in signatures:
            examples.append(example)
            signatures.add(sig)
    examples += [e for e in all_examples if e not in examples]
    goal_list = list(functions.values())
    # One claim per grounded language function. An input that happens to
    # mention a Unit title is never itself teaching evidence.
    max_page = max(x["page"] for x in source)
    profile = {
        "schema_version": VERSION,
        "id": f"{chosen['graph']}#unit-{int(chosen['number'])}",
        "unit": int(chosen["number"]),
        "grade": int(chosen["grade"]),
        "volume": int(chosen["volume"]),
        "title": str(chosen["title"]),
        "topic": {"text": str(chosen["title"]),
                  "status": "source_title_only",
                  "evidence": [{
                      "graph": str(chosen["graph"]),
                      "block": str(chosen.get("header_block", "")),
                      "page": int(chosen["first"]),
                  }] if _BLOCK.fullmatch(str(chosen.get("header_block", ""))) else []},
        "pdf_pages": {"start": int(chosen["first"]), "last_with_text": max_page,
                      "exclusive_end": int(chosen["stop"])},
        "source_graph": chosen["graph"],
        "printed_learning_outline": _printed_learning_outline(chosen, source),
        "content_sha256": fingerprint,
        "source_block_count": len(source),
        "lessons": lessons,
        "vocabulary": vocabulary[:60],
        "language_examples": examples[:20],
        "learning_objectives": (
            [] if 6 <= int(chosen["grade"]) <= 12 else goal_list[:16]
        ),
        "learning_activities": activities[:40],
        "coverage": {
            "text_only": True,
            "lesson_count": len(lessons),
            "observed_vocabulary_count": len(vocabulary),
            "verbatim_sentence_count": len(all_examples),
            "objective_count": len(goal_list),
            "status": "source_grounded_draft",
            "warning": "Mục tiêu suy ra từ mẫu câu; hình ảnh/OCR chưa được thẩm định.",
        },
    }
    from .unit_semantic_context_v2 import attach_default_context
    return attach_default_context(profile)


def persist_unit_profile(profile: dict, root: Path | None = None) -> tuple[Path, bool]:
    """Atomic upsert. The SHA graph, Unit number and content hash fix identity."""
    matched = _GRAPH.fullmatch(str(profile.get("source_graph", "")))
    if matched is None:
        raise ValueError("Invalid source graph ID")
    number = int(profile["unit"])
    if not 1 <= number <= 30:
        raise ValueError("Invalid Unit number")
    if root is None:
        root = Path(os.environ.get(
            "ALPHAMINI_UNIT_PROFILE_DIR", "data/working/unit_profiles_v1",
        ))
    dest = root / matched.group(1) / f"unit-{number:02d}.json"
    rendered = json.dumps(profile, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    # Idempotent writes: repeated queries do not duplicate profiles or alter
    # mtime unless the source content/analysis output actually changes.
    if dest.is_file() and dest.read_text(encoding="utf-8") == rendered:
        return dest, False
    dest.parent.mkdir(parents=True, exist_ok=True)
    temporary = dest.with_name(dest.name + ".tmp")
    try:
        temporary.write_text(rendered, encoding="utf-8")
        temporary.replace(dest)
    finally:
        temporary.unlink(missing_ok=True)
    return dest, True


def _select_evidence(profile: dict, max_rows: int = 12) -> list[dict]:
    ordered = []
    seen = set()
    context = profile.get("main_context") or {}
    for section, label_key, kind in (
        ("source_sentences", "text", "main_context_sentence"),
        ("language_examples", "text", "unit_sentence"),
        ("learning_activities", "instruction", "unit_activity"),
    ):
        items = context.get(section, []) if section == "source_sentences" else profile[section]
        for item in items:
            for origin in item["evidence"]:
                key = (origin["graph"], origin["block"])
                if key in seen:
                    continue
                seen.add(key)
                ordered.append({
                    "graph": origin["graph"], "block": origin["block"],
                    "page": str(origin["page"]),
                    "grade": str(profile["grade"]),
                    "volume": str(profile["volume"]),
                    "unit_number": str(profile["unit"]),
                    "unit_title": profile["title"],
                    "kind": kind, "label": item[label_key],
                    "display_label": item[label_key],
                    "source_type": "verified_source_block",
                })
                if len(ordered) >= max_rows:
                    return ordered
    return ordered



# Reusable explanations of basic lexical items, NEVER of a particular
# grade/Unit. Only include terms actually evidenced in the source profile.
_LEXICAL_TOPIC_HINTS = {
    "reduce": "giảm sử dụng", "reuse": "tái sử dụng", "recycle": "tái chế",
    "rubbish": "rác thải", "plastic bottle": "chai nhựa",
    "water pollution": "ô nhiễm nước", "endangered species": "các loài có nguy cơ tuyệt chủng",
    "environment": "môi trường", "pollution": "ô nhiễm",
    "exchange": "trao đổi", "reusable": "có thể tái sử dụng",
}


def _clean_teaching_word(value: str) -> str | None:
    """Conservative display filter; never silently correct OCR in the KB."""
    word = " ".join(str(value or "").split()).strip(" .,;:!?–—")
    # Real PDF Wordlists contain three-word phrasal verbs (e.g. cut down on).
    # Accept only the narrow particle/preposition pattern; arbitrary OCR text
    # remains excluded from the learner-facing list.
    parts = word.split()
    valid_three_part_phrasal = (
        len(parts) == 3 and bool(re.fullmatch(
            r"[A-Za-z]+ [A-Za-z]+ (?:on|in|at|up|off|out|to|for|with|from|over)",
            word, re.I,
        ))
    )
    if not 3 <= len(word) <= 35 or (len(parts) > 2 and not valid_three_part_phrasal):
        return None
    if not re.fullmatch(r"[A-Za-z][A-Za-z -]+", word):
        return None
    if re.search(r"(?i)\b(?:for[a-z]{5,}|lessof|(?:use|used)lessof|canplant|forshopping)\b", word):
        return None
    if word.isupper() and len(word) <= 4:
        return None
    if word.lower() in {"something", "the", "and", "for", "of", "her", "his"}:
        return None
    return word


def _unit_example_sentences(profile: dict, *, maximum: int = 3,
                            vocabulary: list[str] | None = None) -> list[str]:
    """Choose complete, relevant source sentences in this SAME physical Unit."""
    from .source_sentence_quality_v3 import sentence_quality_score

    page = profile.get("pdf_pages") or {}
    first = int(page.get("start") or 0)
    stop = int(page.get("exclusive_end") or 0)
    source_graph = profile.get("source_graph")
    wanted = [word.casefold() for word in (vocabulary or [])]
    # Chapter vocabulary phrases still help rank relevant sentence examples,
    # even if they are not independently verified as Wordlist headwords.
    for row in profile.get("vocabulary") or []:
        candidate = _clean_teaching_word(str(row.get("word") or ""))
        if candidate:
            final_token = candidate.casefold().split()[-1]
            if len(final_token) >= 4 and final_token not in wanted:
                wanted.append(final_token)
    candidates = []
    seen = set()
    for example in profile.get("language_examples") or []:
        text = " ".join(str(example.get("text") or "").split())
        evidences = example.get("evidence") or []
        if (not evidences or not any(e.get("graph") == source_graph and
                first <= int(e.get("page", -1)) < stop for e in evidences)):
            continue
        if (not 11 <= len(text) <= 150 or sentence_quality_score(text) is None
                or re.search(r"(?i)\b\w*(?:dowith|theirold|insteadof|lessof)\w*\b", text)
                or text.casefold() in seen):
            continue
        seen.add(text.casefold())
        value = text.casefold()
        anchors = sum(bool(re.search(r"(?<![a-z])"+re.escape(word)+r"(?![a-z])", value))
                      for word in wanted)
        # Prefer lexical coverage; then readable environmental actions and
        # structurally informative sentences, not isolated yes/no replies.
        score = (min(anchors, 2)*6 + int(" if " in f" {value} ")*2
                 + min(len(text.split()), 12)/8 + int(text.endswith(".")))
        candidates.append((score, len(candidates), text))
    ranked = sorted(candidates, key=lambda c: (-c[0], c[1]))
    return [x[2] for x in ranked[:maximum]]


def render_unit_profile_compact(profile: dict, *, use_model: bool = False) -> tuple[str, list[dict]]:
    """Learner-facing Unit focus, scoped Wordlist words and cited examples.

    Source grounding/Unit boundaries are checked BEFORE Ollama is called.
    The local model can translate or suggest IPA for locked source items only.
    It cannot create vocabulary, example sentences, Unit titles or evidence.
    """
    from .unit_lexical_facets_v1 import unit_vocabulary_candidates, unit_wordlist_terms

    title = str(profile.get("title") or "").strip()
    grade, volume, unit = (int(profile[k]) for k in ("grade", "volume", "unit"))
    pages = profile.get("pdf_pages") or {}
    ctx = profile.get("main_context") or {}
    lines = [f"**Unit {unit} – {title}** (Lớp {grade}, tập {volume})"]

    printed = unit_wordlist_terms(profile, maximum=100)
    recovered = [item for item in printed if item.get("geometry_recovered")]
    # Show all reconstructed printed rows, not an incidental sentence shortlist.
    complete_table = bool(printed)
    words = [item for item in (printed if complete_table else unit_vocabulary_candidates(profile, maximum=12))
             if item.get("source_status") == "pdf_image_checked" or item.get("bookmap_page") is not None or _clean_teaching_word(item.get("word", ""))]
    # OCR fragments can be mislabelled VocabularyItem (e.g. two joined
    # words) even when absent from every complete source example and the
    # verified Wordlist. Do not teach isolated fragments as headwords.
    source_examples = [
        str(x.get("text") or "") for x in profile.get("language_examples") or []
        if x.get("evidence")
    ]
    def supported_in_sentences(word: str) -> bool:
        pattern = r"(?<![A-Za-z])" + re.escape(word) + r"(?![A-Za-z])"
        return any(re.search(pattern, sentence, re.I) for sentence in source_examples)
    selected = [
        x for x in words if (
            x.get("wordlist_page") is not None or x.get("bookmap_page") is not None or not source_examples
            or supported_in_sentences(x["word"])
        )
    ][:100 if complete_table else 9]
    examples = _unit_example_sentences(profile, vocabulary=[x["word"] for x in selected])
    from .unit_source_glossary_v2 import book_wordlist_meanings
    from .unit_topic_translator_v1 import WORDS as GENERAL_VI_LEXICON
    # Same PDF SHA, real Wordlist row; MAY be unrelated to Unit's printed
    # Wordlist heading, so only use it to annotate a word already evidenced
    # inside this exact Unit, never to add or select a new headword.
    book_glosses = book_wordlist_meanings(profile, selected)
    from .unit_approved_meanings_v1 import approved_unit_word_meanings
    # Production-reviewed meanings take precedence over every model/OCR hint.
    reviewed_glosses = approved_unit_word_meanings(profile, selected)
    from .unit_enrichment_overlay_v4 import source_bound_machine_meanings
    # 170 Units share the same machine-proposal overlay, keyed to the original
    # SHA, exact unit fingerprint, source block and Wordlist row.
    machine_glosses = source_bound_machine_meanings(profile, selected, book_glosses)
    # Optional LLM translation used to be disconnected from this renderer:
    # use_model was accepted but never invoked. The user-controlled Ollama
    # switch now activates the existing, source-locked translator ONLY for
    # actual selected Unit words and verbatim SourceBlock sentences. Never
    # use its suggestions as printed textbook/teacher-Gold evidence.
    language_ai = {"words": {}, "sentences": {}}
    if use_model and (selected or examples):
        from .unit_language_auto_v3 import unit_language_annotations
        language_ai = unit_language_annotations(
            profile, selected[:9], examples[:3], use_model=True
        )
    topic_vi = str(ctx.get("topic_vi") or "").strip()
    if topic_vi:
        lines.append(f"**Chủ đề:** {topic_vi}.")

    # Only take a summary when it contains real educational content rather
    # than a PDF index and source-audit disclaimers.
    summary = str(ctx.get("summary_vi") or "").strip()
    noisy = any(x in summary.casefold() for x in (
        "trong mục giới thiệu bài học", "các phần được ghi nhận gồm",
        "chưa suy diễn", "chưa xác minh", "chưa phải mục tiêu",
        "nguồn văn bản", "nguồn hiện có", "chưa đủ", "chưa có",
        "chưa chứng minh", "không đủ căn cứ", "chưa thể kết luận",
    ))
    if summary and not noisy and summary.casefold() != title.casefold():
        lines.append(f"**Trọng tâm bài học (nguồn ngữ cảnh):** {summary}")
    else:
        # Only the printed syllabus describes the current book. Never infer
        # Unit topics from a hardcoded word cluster or a single example term.
        printed = profile.get("printed_learning_outline") or {}
        headings = [str(row.get("label_vi") or "").strip()
                    for row in printed.get("fields") or []
                    if row.get("evidence")
                    and row.get("source_type") == "printed_unit_syllabus_heading"
                    and str(row.get("label_vi") or "").strip()]
        if headings:
            lines.append("**Các phần học theo sách:** "
                         + ", ".join(dict.fromkeys(headings)) + ".")
    # Primary-grade communicative objectives can be explicitly grounded by
    # verified sentence patterns; upper-grade objectives remain unset unless
    # supported by a separate typed source check.
    goals = []
    for obj in profile.get("learning_objectives") or []:
        statement = str(obj.get("description_vi") or "").strip()
        statement = statement.rstrip(" .;")
        if statement and obj.get("evidence") and statement not in goals:
            goals.append(statement)
        if len(goals) >= 3:
            break
    if goals:
        lines.append("**Nội dung giao tiếp:** " + "; ".join(goals) + ".")

    from .unit_student_presentation_v5 import (
        source_image_word_meanings, is_name_in_source, meaningful_gloss,
        choose_student_gloss, compositional_sentence_translation,
    )
    # Reader answers are not audit/debug reports. Audit status and machine
    # provenance remain in the JSON ledgers; no unreviewed OCR or ungrounded
    # model draft is asserted as a reliable Vietnamese teaching translation.
    visual_glosses = source_image_word_meanings(profile, selected, book_glosses)
    from .unit_lexical_corroboration_v5 import source_correlated_model_meanings
    model_source_glosses = source_correlated_model_meanings(
        profile, selected, book_glosses
    )
    from .unit_ocr_repair_overlay_v6 import repaired_word_meanings
    repaired_glosses = repaired_word_meanings(profile, selected, book_glosses)
    from .unit_contextual_lexicon_v7 import contextual_source_meanings
    contextual_glosses = contextual_source_meanings(profile, selected, book_glosses)
    from .unit_selected_gloss_final_v8 import selected_source_bound_glosses
    selected_model_glosses = selected_source_bound_glosses(
        profile, selected, book_glosses
    )
    learner_lexicon = {
        key: safe for key, value in GENERAL_VI_LEXICON.items()
        if (safe := meaningful_gloss(value))
    }
    if selected:
        listed = []
        for item in selected:
            word = item["word"]
            key = word.casefold()
            book = book_glosses.get(key) or {}
            reviewed = reviewed_glosses.get(key) or {}
            visual = visual_glosses.get(key) or {}
            machine = machine_glosses.get(key) or {}
            # An unreviewed Wordlist OCR transcription can be missing letters
            # or accents while still looking like Vietnamese. Never display it
            # solely because a model returned it with a high confidence score.
            reliable_book = (book.get("meaning_vi")
                             if book.get("status") not in
                             ("unreviewed_wordlist_ocr", None) else None)
            curated = (item.get("meaning_vi")
                       or _LEXICAL_TOPIC_HINTS.get(key)
                       or reliable_book)
            meaning = choose_student_gloss(
                reviewed=(item.get("meaning_vi") if item.get("source_status") == "pdf_image_checked" else None) or reviewed.get("meaning_vi"),
                visual=visual.get("meaning_vi"),
                curated=curated,
                machine_visual=machine.get("meaning_vi"),
                model_source=((model_source_glosses.get(key) or {}).get("meaning_vi")
                              or (repaired_glosses.get(key) or {}).get("meaning_vi")
                              or (contextual_glosses.get(key) or {}).get("meaning_vi")
                              or (selected_model_glosses.get(key) or {}).get("meaning_vi")
                              or (language_ai.get("words", {}).get(key) or {}).get("meaning_vi")),
                dictionary=GENERAL_VI_LEXICON.get(key),
            )
            # A capitalised character name in an exercise is not a vocabulary
            # word and must never receive an invented dictionary definition.
            if item.get("bookmap_page") is None and is_name_in_source(profile, word) and not (
                reviewed or visual or book or item.get("meaning_vi")
            ):
                continue
            # Keep source-backed English headwords even when no trustworthy
            # Vietnamese meaning exists; do not print damaged OCR as a fact.
            if meaning:
                learner_lexicon[key] = meaning
            if item.get("source_status") == "pdf_image_checked" and item.get("meaning_vi"):
                meaning = item["meaning_vi"]
            source_display=word if item.get("source_status") == "pdf_image_checked" else ((selected_model_glosses.get(key) or {}).get("display_word") or word)
            phrase = f"**{source_display}**"
            if item.get("ipa"):
                phrase += f" — {item['ipa']}"
            elif item.get("wordlist_page") is not None or item.get("bookmap_page") is not None:
                phrase += " — IPA: chưa đối chiếu PDF"
            if meaning:
                phrase += f" — {meaning}"
            elif item.get("wordlist_page") is not None or item.get("bookmap_page") is not None:
                phrase += " — Nghĩa: chưa đối chiếu PDF"
            if (meaning and meaning == (language_ai.get("words", {}).get(key) or {}).get("meaning_vi")
                    and not (reviewed.get("meaning_vi") or visual.get("meaning_vi")
                             or item.get("source_status") == "pdf_image_checked")):
                phrase += " *(dịch gợi ý từ LLM, chưa nghiệm thu từ PDF)*"
            listed.append(phrase)
        if listed:
            lines.append(("**Từ vựng trong Unit (Book map OCR):**\n" if any(x.get("bookmap_page") for x in selected) else "**Từ vựng trong Unit (Wordlist nhận diện được):**\n" if complete_table else "**Từ vựng tiêu biểu trong Unit:**\n") +
                         "\n".join("- " + phrase for phrase in listed))

    if selected:
        lines.append("Danh sách trên không phải toàn bộ từ xuất hiện trong bài đọc, hội thoại hoặc bài tập. Có thể hỏi riêng một từ có xuất hiện trong Unit này không.")
    if examples:
        from .unit_language_validation_v1 import (
            accepted_sentence_translation, checked_unit_translations,
        )
        checked = checked_unit_translations(profile)
        sentences = []
        for sentence in examples:
            verified = accepted_sentence_translation(
                sentence, checked.get(sentence), book_lexicon=book_glosses,
            )
            composed = compositional_sentence_translation(
                sentence, learner_lexicon,
            )
            from .unit_translation_roundtrip_v2 import verified_model_sentence_translation
            model_translation = verified_model_sentence_translation(
                sentence, language_ai.get("sentences", {}).get(sentence),
                book_lexicon=book_glosses,
            )
            text = f"- {sentence}"
            if verified or composed:
                text += f"\n  - Dịch: {verified or composed}"
            elif model_translation:
                text += f"\n  - Dịch gợi ý từ LLM (chưa nghiệm thu): {model_translation}"
            sentences.append(text)
        lines.append("**Mẫu câu trong Unit:**\n" + "\n".join(sentences))

    used_skills: set[str] = set()
    for item in profile.get("learning_activities") or []:
        if item.get("evidence"):
            used_skills.update(str(x).lower() for x in item.get("skills") or [])
    skill_names = {"listening": "nghe", "reading": "đọc",
                   "speaking": "nói", "writing": "viết"}
    activities = [value for name, value in skill_names.items() if name in used_skills]
    if activities:
        lines.append("**Kỹ năng thực hành:** " + ", ".join(activities) + ".")

    first, last = pages.get("start"), pages.get("last_with_text")
    if first is not None:
        span = str(first) if last is None or int(last) == int(first) else f"{first}–{last}"
        wordlist_pages = sorted({int(x["wordlist_page"]) for x in selected
                                 if x.get("wordlist_page") is not None
                                 and not (int(first) <= int(x["wordlist_page"]) <= int(last or first))})
        extra = ("; Wordlist trang " + ", ".join(map(str, wordlist_pages))
                 if wordlist_pages else "")
        lines.append(f"*Nguồn: trang PDF {span}{extra}.*")
    # The chat UI uses white-space: pre-wrap; double newline produces a large
    # empty row between every section. Keep one meaningful line break instead.
    return "\n".join(lines), _select_evidence(profile)


def render_unit_profile(profile: dict) -> tuple[str, list[dict]]:
    """Teacher-facing answer; separate source facts from educational inference."""
    unit = profile["unit"]
    pg = profile["pdf_pages"]
    ctx = profile.get("main_context") or {}
    topic = ctx.get("topic_vi")
    source_pages = sorted(set(
        x["page"] for x in ctx.get("evidence", []) if x.get("page") is not None
    ))
    source_label = (
        "trang PDF " + ", ".join(map(str, source_pages[:6]))
        if source_pages else "chưa đủ chứng cứ"
    )
    lines = [
        f"**Unit {unit} – {profile['title']}** "
        f"(Lớp {profile['grade']}, tập {profile['volume']}; "
        f"trang PDF {pg['start']}–{pg['last_with_text']}).",
        "**Chủ đề chính của Unit:** " +
        (f"**{topic}** (diễn giải tên bài tiếng Anh "
         f"“{profile['title']}”; bản dịch cần rà soát)." if topic
         else f"**{profile['title']}** (tên bài gốc trong sách; "
              "chưa có diễn giải tiếng Việt đã kiểm chứng)."),
        "**Nội dung chính của Unit:** " +
        str(ctx.get("summary_vi") or "Chưa xác minh được nội dung chính "
            "từ văn bản PDF.") + f" (Chứng cứ: {source_label}).",
    ]
    concepts = ctx.get("key_concepts", [])
    if concepts:
        # Terms are retained exactly as extracted from source; no invented
        # translation or dictionary meaning is assigned to an OCR fragment.
        lines.append("**Khái niệm/từ ngữ tiêu biểu được ghi trong bài:** " +
                     ", ".join(
                         f"{c['text']} (trang {c['evidence'][0]['page']})"
                         for c in concepts[:8] if c.get("evidence")
                     ) + ".")
    lesson_contexts = ctx.get("lesson_contexts", [])
    if lesson_contexts:
        lines.append("**Nội dung theo từng Lesson (suy ra từ mẫu câu nguồn):**")
        for lesson in lesson_contexts[:3]:
            lines.append(
                f"- Lesson {lesson['lesson']} (trang PDF {lesson['page_start']}–"
                f"{lesson['page_end']}): {lesson['overview_vi']}"
            )
    if ctx.get("status") == "model_candidate_with_verified_references":
        lines.append(
            "*Phần diễn giải chủ đề và nội dung chính do Qwen3 gợi ý "
            "dựa trên trích đoạn có nguồn; cần người dạy kiểm tra ngữ nghĩa. "
            "Không phải mục tiêu giảng dạy chính thức của sách.*"
        )
    elif ctx.get("status") == "source_pattern_inference_model_unavailable":
        lines.append(
            "*Tóm tắt tạm thời từ các mẫu câu có nguồn vì chưa nhận được "
            "diễn giải ngữ nghĩa hợp lệ từ mô hình.*"
        )
    printed = profile.get("printed_learning_outline") or {}
    if printed.get("fields"):
        lines.append("**Các mục học được in trực tiếp trong sách:**")
        for item in printed["fields"][:12]:
            origin=item["evidence"][0]
            lines.append(
                f"- {item['label_vi']} ({item['label_en']}) "
                f"— trang PDF {origin['page']}."
            )
    if profile["learning_objectives"]:
        lines.append("**Trọng tâm giao tiếp (suy ra từ mẫu câu nguồn):**")
        for obj in profile["learning_objectives"][:7]:
            refs = ", ".join(str(p) for p in sorted({
                e["page"] for e in obj["evidence"]
            })[:3])
            lines.append(f"- {obj['description_vi']} (trang PDF {refs}).")
    elif not 6 <= int(profile["grade"]) <= 12:
        lines.append("**Mục tiêu giao tiếp:** Chưa đủ câu nguồn để xác định.")
    if profile["vocabulary"]:
        words = profile["vocabulary"][:12]
        lines.append("**Từ vựng được nhận diện trực tiếp trong bài:** "
                     + ", ".join(f"{w['word']} (trang {w['evidence'][0]['page']})"
                                 for w in words) + ".")
    else:
        lines.append("**Từ vựng:** Chưa xác minh được danh sách từ vựng từ "
                     "các SourceBlock văn bản của bài.")
    if profile["language_examples"]:
        lines.append("**Mẫu câu/đoạn giao tiếp trong bài:**")
        for i, e in enumerate(profile["language_examples"][:5], 1):
            lines.append(
                f"{i}. **{e['text']}** — trang PDF {e['evidence'][0]['page']}."
            )
    if profile["lessons"]:
        lines.append("**Cấu trúc bài:** " + ", ".join(
            f"Lesson {x['number']} (trang {x['start_page']})"
            for x in profile["lessons"][:3]) + ".")
    if profile["learning_activities"]:
        lines.append("**Hoạt động học được ghi trong PDF:**")
        for act in profile["learning_activities"][:5]:
            lines.append(f"- {act['instruction']} — trang PDF "
                         f"{act['evidence'][0]['page']}.")
    lines.append("**Mức kiểm chứng:** Hồ sơ dẫn nguồn; mục tiêu là suy luận "
                 "từ câu mẫu, chưa phải mục tiêu chính thức của nhà xuất bản. "
                 "Chưa phân tích hình ảnh; các đoạn OCR thiếu có thể làm "
                 "sót kiến thức của Unit.")
    return "\n\n".join(lines[:3]) + "\n" + "\n".join(lines[3:]), _select_evidence(profile)
