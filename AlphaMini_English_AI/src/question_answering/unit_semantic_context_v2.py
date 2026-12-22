"""Semantic main-context synthesis for every verified Global Success Unit.

A typed, source-grounded deterministic synopsis is always available.
An optional small local Qwen model may PROPOSE concise Vietnamese wording,
but can cite only pre-existing evidence IDs and recognized communication
function IDs. These candidate descriptions are NOT official course goals.

No LLM SPARQL, synthetic book sentences, PDF or RDF modifications.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

CONTEXT_SCHEMA = "main-context-v6"
_VIETNAMESE = re.compile(r"[ăâđêôơưáàảãạéèẻẽẹíìỉĩịóòỏõọúùủũụýỳỷỹỵ]", re.I)
_SENTENCE_WORDS = re.compile(r"[a-z]+(?:['’][a-z]+)?", re.I)


def _uniq_proofs(items, max_items=10):
    proofs, seen = [], set()
    for obj in items:
        for proof in obj.get("evidence", []):
            key = (proof.get("graph"), proof.get("block"), proof.get("page"))
            if key in seen or not all(key):
                continue
            seen.add(key)
            proofs.append(dict(graph=key[0], block=key[1], page=key[2]))
            if len(proofs) >= max_items:
                return proofs
    return proofs


# Content vocabulary, not Unit names, is what differentiates learning contexts.
# These are English grammatical stopwords, never grade/Unit-specific answers.
_STOP = set("""
the this that these those there here they them their her his your my our
you she he it we i am is are was were be been to from for of with in at
on by about do does did can could would should will yes no not have has
had like likes want wants would what which who how where when why many
some any a an and or but as if then than because very more all one
two three four five six seven eight nine ten study subject lesson unit
look listen read write ask answer point circle complete repeat talk
let lets go say says going canteen today tomorrow yesterday just now
""".split())


def _content_concepts(profile: dict) -> list[dict]:
    """Observed content tokens from SourceBlocks, never guessed translations.

    Prefer explicit vocabulary SourceBlocks. When OCR has no vocabulary block,
    use bounded nominal phrases from verbatim sentence patterns as candidates.
    Every concept retains its original SourceBlock + physical PDF page.
    """
    counts = {}
    for item in profile.get("vocabulary", []):
        word = item.get("word", "").strip()
        low = word.casefold()
        if not 3 <= len(word) <= 32 or low in _STOP:
            continue
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z'’ -]*", word):
            continue
        entry = counts.setdefault(low, {
            "text": word, "evidence": [], "score": 0,
            "status": "observed_in_vocabulary_block",
        })
        entry["score"] += 5
        entry["evidence"].extend(item["evidence"][:2])
    patterns = (
        r"\b(?:a|an|any|some|many|two|three|four|five|six|seven|eight|nine|ten)\s+([A-Za-z][A-Za-z'-]{2,25})\b",
        r"\b(?:have|has|like|likes|prefer|prefers|study|studies|want|wants|"
        r"choose|chooses|enjoy|enjoys|visit|visits)\s+(?:a|an|the|my|your|"
        r"our|any|some)?\s*([A-Za-z][A-Za-z'-]{2,25})\b",
    )
    for item in profile.get("language_examples", [])[:25]:
        for pattern in patterns:
            for term in re.findall(pattern, item["text"], re.I):
                low = term.casefold().strip("'-")
                if (low in _STOP or len(low) < 3
                        or low.endswith("ly")
                        or low in {"don't", "doesn't", "won't"}):
                    continue
                entry = counts.setdefault(low, {
                    "text": term, "evidence": [], "score": 0,
                    "status": "observed_in_source_sentence",
                })
                entry["score"] += 1
                entry["evidence"].extend(item["evidence"][:1])
    concepts = sorted(counts.values(), key=lambda x: (
        -x["score"], x["text"].casefold()))
    for x in concepts:
        x["evidence"] = _uniq_proofs([x], 5)
        x.pop("score", None)
    return concepts[:12]


def _lesson_focus(profile: dict) -> list[dict]:
    """Evidence-linked micro-outline per Lesson, grouped by source page."""
    chapters = sorted(profile.get("lessons", []),
                      key=lambda item: (item["start_page"], item["number"]))
    if not chapters:
        return []
    ends = [x["start_page"] for x in chapters[1:]]
    ends.append(profile["pdf_pages"]["exclusive_end"])
    examples = profile.get("language_examples", [])
    goals = profile.get("learning_objectives", [])
    result = []
    for lesson, end in zip(chapters, ends):
        first = lesson["start_page"]
        lesson_goals = []
        for goal in goals:
            evidence = [e for e in goal["evidence"]
                        if first <= e["page"] < end]
            if evidence:
                lesson_goals.append({
                    "code": goal["code"],
                    "description_vi": goal["description_vi"],
                    "evidence": evidence[:4],
                    "status": "inferred_from_source_sentence",
                })
        snippets = [e for e in examples
                    if any(first <= src["page"] < end
                           for src in e["evidence"])]
        points = [g["description_vi"].rstrip(".") for g in lesson_goals[:3]]
        # A missing pattern is an explicit evidence gap, not a guessed lesson.
        overview = ("Luyện " + "; ".join(points) + "." if points else
                    "Chưa xác định được mục tiêu giao tiếp từ câu nguồn.")
        evidence = _uniq_proofs(lesson_goals + snippets[:3])
        result.append({
            "lesson": lesson["number"],
            "page_start": first,
            "page_end": end - 1,
            "overview_vi": overview,
            "examples": snippets[:3],
            "objectives": lesson_goals,
            "evidence": evidence or lesson["evidence"],
            "status": "inferred_from_source_sentences"
            if points else "insufficient_text_evidence",
        })
    return result


def _default_main_context(profile: dict) -> dict:
    """Derive semantic focus only from genuine textbook evidence.

    Higher-grade books print a Unit syllabus. Using random example question
    patterns ("Do you have...") to infer a unit teaches possession can be
    factually misleading for Grade10 Family Life or Grade12 life stories.
    """
    if 6 <= int(profile.get("grade") or 0) <= 12:
        from .unit_topic_translator_v1 import translate_topic_title
        outline = profile.get("printed_learning_outline") or {}
        fields = outline.get("fields") or []
        translation = translate_topic_title(profile["title"])
        topic = translation.get("text") if translation else None
        topic_label = topic or profile["title"]
        documented = [
            f["label_vi"] for f in fields
            if f.get("label_vi") and f.get("evidence")
        ]
        documented = list(dict.fromkeys(documented))
        if documented:
            summary = (
                f"Bài học về chủ đề “{topic_label}”. Trong mục giới thiệu "
                f"bài học của sách (trang PDF {outline['source_page']}), "
                f"các phần được ghi nhận gồm: {', '.join(documented[:12])}. "
                "Những phần này được đọc trực tiếp từ đề mục PDF; "
                "chưa suy diễn các mục tiêu giảng dạy chi tiết."
            )
        else:
            summary = (
                f"Bài học mang tên “{topic_label}”; chưa trích xuất đủ "
                "mục giới thiệu học liệu từ trang đầu của Unit để xác minh "
                "những kỹ năng và cấu trúc ngữ pháp cụ thể."
            )
        proofs = [proof for field in fields
                  for proof in field.get("evidence", [])]
        if not proofs:
            proofs = (profile.get("topic") or {}).get("evidence", [])
        return {
            "schema": CONTEXT_SCHEMA,
            "topic_en": profile["title"],
            "topic_vi": topic,
            "topic_translation_status": (
                translation.get("status") if translation
                else "source_title_only_no_translation"),
            "summary_vi": summary,
            "focus": [], "evidence": proofs[:12],
            "key_concepts": [], "lesson_contexts": [],
            "printed_syllabus": fields,
            "status": ("verified_printed_unit_syllabus" if documented
                       else "insufficient_printed_syllabus_evidence"),
            "confidence": "source_heading_only",
            "review_status": "ocr_and_educator_review_required",
            "model_attempted": False,
        }
    objectives = profile.get("learning_objectives", [])
    main_goals = objectives[:4]
    focus = [{
        "function_code": g["code"],
        "text_vi": g["description_vi"].rstrip("."),
        "status": "inferred_from_source_sentence",
        "evidence": g["evidence"][:8],
    } for g in main_goals]
    concepts = _content_concepts(profile)
    # An OCR block marked "vocabulary" can be an isolated fragment (e.g.
    # missing spaces), and its mere occurrence is NOT a teaching objective.
    # Derive the overview from source-linked communicative functions instead,
    # never from a naked list of OCR keywords.
    situation = "Qua các mẫu câu có nguồn trong bài, "
    if focus:
        focus_phrase = "; ".join(p["text_vi"].lower() for p in focus[:3])
        summary = situation + "học sinh luyện " + focus_phrase + "."
    else:
        summary = (situation + "nhưng nguồn văn bản hiện có chưa đủ để "
                   "kết luận mục tiêu giao tiếp cụ thể.")

    examples = profile.get("language_examples", [])
    evidence = _uniq_proofs(main_goals + examples[:3])
    # A compositional general-purpose lexicon translates the TITLE, not the
    # learning objectives. It is never passed off as a publisher translation.
    from .unit_topic_translator_v1 import translate_topic_title
    title_translation = translate_topic_title(profile["title"])
    return {
        "schema": CONTEXT_SCHEMA,
        "topic_en": profile["title"],
        "topic_vi": title_translation["text"] if title_translation else None,
        "topic_translation_status": (
            title_translation["status"] if title_translation
            else "source_title_only_no_translation"
        ),
        "summary_vi": summary,
        "focus": focus,
        "evidence": evidence,
        "key_concepts": concepts,
        "lesson_contexts": _lesson_focus(profile),
        "status": "source_pattern_inference",
        "confidence": "limited" if len(focus) < 2 else "moderate",
        "review_status": "needs_educator_review",
        "model_attempted": False,
    }


def attach_default_context(profile: dict) -> dict:
    profile["main_context"] = _default_main_context(profile)
    return profile


def _example_candidates(profile: dict) -> list[dict]:
    """Up to twelve verbatim sentences, distributed over observed Lessons."""
    examples = profile.get("language_examples", [])
    lessons = profile.get("lessons", [])
    if not lessons:
        return examples[:12]
    picks = []
    seen = set()
    sorted_lessons = sorted(lessons, key=lambda item: item["start_page"])
    for pos, lesson in enumerate(sorted_lessons):
        end = (sorted_lessons[pos + 1]["start_page"]
               if pos + 1 < len(sorted_lessons) else
               profile["pdf_pages"]["exclusive_end"])
        per_lesson = 0
        for item in examples:
            if (item["text"] in seen or not
                    any(lesson["start_page"] <= r["page"] < end
                        for r in item["evidence"])):
                continue
            picks.append(item)
            seen.add(item["text"])
            per_lesson += 1
            if per_lesson == 4:
                break
    for item in examples:
        if len(picks) >= 12:
            break
        if item["text"] not in seen:
            picks.append(item)
            seen.add(item["text"])
    return picks[:12]


def _local_endpoint() -> str:
    from src.llm.manager import endpoint
    return endpoint()


def _runtime_model():
    from src.llm.manager import model_for
    return model_for("qa")


def _model_proposal(profile: dict, candidates: list[dict]) -> dict:
    if len(candidates) < 2:
        raise ValueError("Insufficient source examples for semantic proposal")
    objectives = [g["code"] for g in profile["learning_objectives"]]
    vocab = [x["text"] for x in profile["main_context"].get("key_concepts", [])[:10]]
    source = {
        "title": profile["title"],
        "grade": profile["grade"], "volume": profile["volume"],
        "allowed_focus_codes": objectives,
        "vocabulary_from_pdf": vocab,
        "source_examples": [
            {"id": i+1, "sentence": e["text"]}
            for i, e in enumerate(candidates)
        ],
    }
    system = (
        "Bạn là công cụ gợi ý giải thích nội dung học trong sách tiếng Anh "
        "tiểu học. Chỉ dùng DỮ LIỆU NGUỒN trong JSON bên dưới, không suy đoán "
        "những kỹ năng, ngữ pháp, hoạt động hay từ vựng không có chứng cứ. "
        "Trả về DUY NHẤT JSON object với đúng 4 trường: "
        "topic_vi (CỤM DANH TỪ 2-8 từ tiếng Việt DỊCH SÁT tên bài, ví dụ "
        "một chủ đề/sự vật; KHÔNG bắt đầu bằng 'học sinh', 'chủ đề', "
        "'câu hỏi', 'cách', 'luyện'; KHÔNG chứa từ Unit hay tiếng Anh), "
        "summary_vi (1-2 câu tiếng Việt trình bày cụ thể học sinh được học "
        "NỘI DUNG GÌ của chủ đề đó, hỏi/trả lời hoặc kể điều gì; phải nói "
        "về ít nhất một đối tượng/ví dụ có trong source_examples hoặc "
        "vocabulary_from_pdf; KHÔNG lặp lại tên bài hay dùng lời chung chung), "
        "evidence_ids (mảng số id câu nguồn hỗ trợ tóm tắt, tối thiểu 2), "
        "focus_codes (chỉ chọn mã có trong allowed_focus_codes). "
        "Nếu không chắc, hãy để chuỗi trống và mảng trống. "
        "Không tạo câu tiếng Anh mới hoặc nguồn mới."
    )
    body = {
        "model": _runtime_model(),
        "stream": False, "think": False, "format": "json",
        "options": {"temperature": 0, "num_ctx": 2560, "num_predict": 256},
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": json.dumps(
                         source, ensure_ascii=False)}],
    }
    from src.llm import cloud_provider
    if cloud_provider.is_active():
        schema={"type":"object","additionalProperties":False,
                "properties":{"topic_vi":{"type":"string"},"summary_vi":{"type":"string"},
                              "evidence_ids":{"type":"array","items":{"type":"integer"},"maxItems":12},
                              "focus_codes":{"type":"array","items":{"type":"string"},"maxItems":12}},
                "required":["topic_vi","summary_vi","evidence_ids","focus_codes"]}
        return cloud_provider.generate_json(body["messages"],schema,task="unit_language",timeout=12,tokens=350)
    request = Request(_local_endpoint(),
                      data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                      headers={"Content-Type": "application/json"},
                      method="POST")
    timeout = max(3., min(20., float(os.getenv("ALPHAMINI_UNIT_CONTEXT_TIMEOUT", "12"))))
    with urlopen(request, timeout=timeout) as response:
        raw = response.read(16000)
    message = json.loads(raw)["message"]["content"]
    proposal = json.loads(message)
    if not isinstance(proposal, dict):
        raise ValueError("Semantic model did not return an object")
    return proposal


def _verify_proposal(profile: dict, candidates: list[dict], proposal: dict) -> dict:
    """Check typed slots and evidence membership. Does not claim entailment."""
    if set(proposal) != {"topic_vi", "summary_vi", "evidence_ids", "focus_codes"}:
        raise ValueError("Unexpected semantic model fields")
    title = profile["title"]
    topic, summary = proposal["topic_vi"], proposal["summary_vi"]
    ids, codes = proposal["evidence_ids"], proposal["focus_codes"]
    if (not isinstance(topic, str) or not isinstance(summary, str)
            or not 5 <= len(topic.strip()) <= 60
            or not 50 <= len(summary.strip()) <= 450
            or not _VIETNAMESE.search(topic)
            or not _VIETNAMESE.search(summary)
            or "unit" in topic.casefold()
            or any(x in topic.casefold() for x in (
                "nội dung", "học sinh", "chủ đề", "bài học",
                "nguồn", "câu hỏi", "tiếng anh", "được học", "giải thích",
                "trong bài", "của chủ đề",
            ))
            or re.match(r"(?i)^(?:cách|luyện|hỏi|nói)\b", topic.strip())
            or topic.casefold().strip() == title.casefold().strip()):
        raise ValueError("Main topic or description not meaningful Vietnamese")
    if (not isinstance(ids, list) or not 2 <= len(ids) <= 12
            or not all(type(x) is int and 1 <= x <= len(candidates) for x in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("Invalid source citation IDs")
    allowed = {g["code"] for g in profile["learning_objectives"]}
    if (not isinstance(codes, list) or not codes
            or len(codes) != len(set(codes))
            or not all(isinstance(x, str) and x in allowed for x in codes)):
        raise ValueError("Unsupported communication goal proposed")
    # Evidence IDs can only resolve to already retrieved verbatim sentences.
    supporting = [candidates[i-1] for i in ids]
    proofs = _uniq_proofs(supporting)
    if len(proofs) < 2:
        raise ValueError("Too few independent SourceBlocks supporting the description")
    # Keep the deterministic Focus findings; model may choose which are central,
    # but may not invent an educational goal or change source descriptions.
    objective_by_code = {g["function_code"]:g
                         for g in profile["main_context"]["focus"]}
    selected = [objective_by_code[x] for x in codes if x in objective_by_code]
    if not selected:
        raise ValueError("No verified goal found")
    return {
        "schema": CONTEXT_SCHEMA,
        "topic_en": title,
        # Prefer a reproducible compositional translation of the PDF title
        # over an unverified Qwen word choice. Model-proposed wording still
        # needs teacher review, regardless of the cited blocks.
        "topic_vi": (profile["main_context"].get("topic_vi") or topic.strip()),
        "topic_translation_status": profile["main_context"].get(
            "topic_translation_status", "model_translation_candidate"
        ),
        "summary_vi": summary.strip(),
        "focus": selected,
        "evidence": proofs,
        "key_concepts": profile["main_context"].get("key_concepts", []),
        "source_sentences": [{"text": c["text"],
                              "evidence": c["evidence"]} for c in supporting],
        "lesson_contexts": profile["main_context"]["lesson_contexts"],
        "status": "model_candidate_with_verified_references",
        "confidence": "requires_semantic_review",
        "review_status": "needs_educator_review",
        "model_attempted": True,
    }


def enrich_main_context(profile: dict, *, use_model: bool = True,
                        cache_root: Path | None = None) -> dict:
    """Reuse semantic wording only when same version and SourceBlock content hash.

    A failing/missing model is NOT fatal: deterministic supported goals remain.
    """
    if 6 <= int(profile.get("grade") or 0) <= 12:
        return profile  # Printed syllabus is more authoritative than Qwen.
    source_hash = profile["content_sha256"]
    graph = profile["source_graph"].rsplit(":", 1)[-1]
    if cache_root is None:
        cache_root = Path(os.environ.get(
            "ALPHAMINI_UNIT_PROFILE_DIR", "data/working/unit_profiles_v1",
        ))
    cache = cache_root / graph / f"unit-{int(profile['unit']):02d}.json"
    if cache.is_file():
        try:
            previous = json.loads(cache.read_text(encoding="utf-8"))
            ctx = previous.get("main_context", {})
            if (previous.get("content_sha256") == source_hash
                    and ctx.get("schema") == CONTEXT_SCHEMA
                    and (not use_model or ctx.get("model_attempted"))):
                profile["main_context"] = ctx
                return profile
        except (ValueError, OSError, TypeError, KeyError):
            pass
    if not use_model:
        return profile
    profile["main_context"]["model_attempted"] = True
    candidates = _example_candidates(profile)
    try:
        proposal = _model_proposal(profile, candidates)
        profile["main_context"] = _verify_proposal(
            profile, candidates, proposal)
    except (ValueError, KeyError, TypeError, OSError, TimeoutError,
            json.JSONDecodeError):
        # Diagnostic status is explicit; no invented context is published.
        profile["main_context"]["status"] = "source_pattern_inference_model_unavailable"
    return profile
