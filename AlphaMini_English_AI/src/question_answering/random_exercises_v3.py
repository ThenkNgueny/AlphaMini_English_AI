"""Source-grounded random exercise sampling across grade collections.

This is a generic retrieval *operator* (sample) over RDF evidence, not hardcoded
questions/answers. In particular, OWL Exercise can denote OCR choices like '1.'
and must not be presented as a whole exercise. Prefer complete printed task
instructions, with exact SourceBlock readback and source-page citations.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import secrets

from .entity_linker import EntityLinkingResult, link_entities
from .intent_classifier import IntentDecision
from .semantic_facets_v3 import fold
from .service import QAResult, QAService
from .source_coursework_v3 import _read_query
from .source_exercise_v3 import _exercise_blocks_query
from .source_typed_listing_v3 import _SOURCE_GRAPH_RE

_TASK_START = re.compile(
    r"^(?:let['’]s|read|write|listen|look|find|trace|point|say|ask|answer|"
    r"match|tick|circle|complete|fill|draw|colour|color|choose|talk|count|"
    r"order|put|play|number)\b", re.I,
)
# A source task has an explicit instruction verb; a numbered answer option is
# NOT itself a valid self-standing task. Never manufacture text that is absent.
_BAD_OCR = re.compile(r"^\s*(?:[a-z]?\s*[.)]?\s*\d+\s*[.)]?|\([0-9]+\)|\d+[.)]\s*[a-z]?)\s*$", re.I)
_ENDS_NUMBER = re.compile(r"[!?.,;:]\s*\d+$")
_DISCOVERY_VERBS = frozenset(("read", "write", "find", "trace", "match",
                               "tick", "circle", "complete", "fill", "draw",
                               "colour", "color", "choose", "answer", "count"))
_TRANSLATE = {
    "look": "Quan sát", "read": "Đọc", "write": "Viết", "listen": "Nghe",
    "find": "Tìm", "trace": "Tô theo nét", "point": "Chỉ", "say": "Nói",
    "ask": "Hỏi", "answer": "Trả lời", "match": "Nối", "tick": "Đánh dấu",
    "circle": "Khoanh tròn", "complete": "Hoàn thành", "fill": "Điền",
    "draw": "Vẽ", "colour": "Tô màu", "color": "Tô màu",
    "choose": "Chọn", "talk": "Trò chuyện", "count": "Đếm",
    "repeat": "Nhắc lại", "number": "Đánh số", "play": "Chơi",
    "sing": "Hát", "chant": "Đọc theo nhịp", "check": "Kiểm tra",
}


@dataclass(frozen=True)
class SampleRequest:
    grades: tuple[int, ...]
    count: int


def parse_sample_request(question: str) -> SampleRequest | None:
    """Recognise the general SAMPLE/EXERCISE operation, not a fixture sentence."""
    normalized = fold(question)
    if not any(word in " " + normalized + " " for word in (
        " ngau nhien ", " bat ky ", " random ", " randomly ", " tuy chon "
    )):
        return None
    if not any(word in " " + normalized + " " for word in (
        " bai tap ", " bai luyen ", " thuc hanh ", " exercises ",
        " exercise ", " practice ", " hoat dong "
    )):
        return None
    explicit = link_entities(question).grades
    range_match = re.search(r"\b(?:lop|khoi|grade)\s*((?:1[0-2]|[1-9]))\s*(?:den|toi|through|to|-)\s*(?:lop|khoi|grade)?\s*((?:1[0-2]|[1-9]))\b", normalized)
    five_classes = bool(re.search(r"\b(?:5\s*(?:lop|khoi)|(?:lop|khoi)\s*1\s*(?:den|toi|-)\s*5)\b", normalized))
    if range_match:
        low, high = map(int, range_match.groups())
        if low > high:
            return None
        grades = tuple(range(low, high + 1))
    elif five_classes:
        grades = (1, 2, 3, 4, 5)
    elif explicit:
        grades = tuple(sorted(set(explicit)))
    else:
        # An unscoped random request samples from the published school grades.
        grades = (1, 2, 3, 4, 5)
    # Count is the number of requested exercises, not grade/Unit numbers.
    amounts = re.search(r"\b(\d{1,2})\s*(?:bai\s*tap|bai\s*luyen|exercise|practice|hoat\s*dong)\b", normalized)
    count = int(amounts.group(1)) if amounts else len(grades)
    if "moi lop" in normalized and not amounts:
        count = len(grades)
    if not 1 <= count <= 15:
        return None
    return SampleRequest(grades, count)


def _clean_instruction(value: str) -> str | None:
    s = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(s) < 10 or len(s) > 160 or _BAD_OCR.fullmatch(s):
        return None
    if not _TASK_START.match(s) or not re.search(r"[.!?]$", s):
        return None
    if _ENDS_NUMBER.search(s) or re.search(r"\b(?:let['’]s|and|the|to)\s*[.!?]$", s, re.I):
        return None
    if not re.search(r"[a-zA-Z]{3,}", s):
        return None
    return s


def _instruction_type(s: str) -> str:
    start = re.match(r"^(?:let['’]s\s+)?([a-z]+)", s, re.I)
    return start.group(1).lower() if start else ""


def _translation(s: str) -> str:
    # Pure command glossary, not a fabricated translation of task content.
    core = re.sub(r"^let['’]s\s+", "", s, flags=re.I).rstrip(".!?")
    if not re.fullmatch(r"[A-Za-z,\s]+", core):
        return ""
    verbs = [part.strip().lower() for part in re.split(r"\s*(?:,|\band\b)\s*", core, flags=re.I)]
    if not 1 <= len(verbs) <= 4:
        return ""
    if verbs and verbs[-1] == "tick true or false":
        verbs[-1] = "tick"
        suffix = " Đúng hoặc Sai"
    else:
        suffix = ""
    if not all(verb in _TRANSLATE for verb in verbs):
        return ""
    return " và ".join(_TRANSLATE[verb].lower() if i else _TRANSLATE[verb]
                        for i, verb in enumerate(verbs)) + suffix


# A self-contained exercise needs the actual task material after the
# direction, not merely the imperative "Read and match".
_SECTION_BOUNDARY = re.compile(
    r"^(?:unit\s*\d+|lesson\s*\d+|review\s*\d+|"
    r"extension activities|fun time\s*\d*|project|track)$", re.I,
)
_STOP_AT = 27
# Early-grade books contain picture/audio-only directions; allow bounded
# exploration of their real page evidence before declaring a missing task.
_MAX_PAGES_PER_GRADE = 105
_MAX_USABLE_PER_GRADE = 12
_MAX_CONTENT_LINES = 9
_MAX_CONTENT_CHARS = 800
_NB = re.compile(r"^\d{1,2}\s*[.)]\s*\S+")
_TERMINAL = re.compile(r'[.!?]["”\']?$')
_AUDIO_IMAGE = re.compile(
    r"\b(?:listen|look|draw|trace|point|colour|color|picture|sing)\b",
    re.I,
)


def _clean_exercise_line(value: str, kind: str) -> str | None:
    """Keep actual printed sentences/options and remove OCR index garbage."""
    s = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(s) < 12 or len(s) > 230 or not re.search(r"[A-Za-z]{3}", s):
        return None
    if _BAD_OCR.fullmatch(s) or _SECTION_BOUNDARY.match(s):
        return None
    # OCR continuation fragments ("on the table.", "does she ...?")
    # are not standalone questions unless labelled as an answer option.
    if (s[0].islower() and not re.match(r"^[a-e][.)]\s", s, re.I)
            and not _NB.match(s)):
        return None
    if re.fullmatch(r"(?i)(?:chapter|unit|lesson|page)\s*\d+.*", s):
        return None
    if kind == "instruction" or _clean_instruction(s):
        return None
    # A line ending at an unfinished preposition/article is an OCR fragment.
    if re.search(r"\b(?:a|an|and|the|is|are|to|of|at|in|for|can|would)\s*$", s, re.I):
        return None
    # Only complete English sentence/questions or explicitly numbered/options.
    marked_choice = bool("/" in s and len(s.split()) >= 3)
    numbered_short_option = bool(_NB.match(s) and
                                  len(s) <= 33 and len(s.split()) <= 5)
    if not (_TERMINAL.search(s) or numbered_short_option or marked_choice or
            re.search(r"_{2,}|\(\d\)", s)):
        return None
    if len(re.findall(r"[A-Za-z]{2,}", s)) < 3:
        return None
    return s


def _complete_activity(source: dict[str, str],
                       blocks: list[dict[str, str]]) -> dict[str, object] | None:
    """Validate the instruction and gather only contiguous, sourced task data.

    Nearby source blocks are ordered by SourceBlock ID. They are not a verified
    semantic answer-key relation, so content is marked OCR_UNREVIEWED.
    Stop at the next printed instruction or lesson/section boundary.
    """
    exact = [i for i, b in enumerate(blocks)
             if b.get("blockId") == source.get("blockId")
             and b.get("g") == source.get("src")
             and b.get("label", "").strip() == source.get("text", "").strip()
             and b.get("sourceKind", "").lower() in
             {"instruction", "heading", "dialogue", "other"}]
    if len(exact) != 1:
        return None
    start = exact[0]
    seen: set[str] = set()
    content: list[str] = []
    content_ids: list[str] = []
    for peer in blocks[start + 1:start + _STOP_AT + 1]:
        text = re.sub(r"\s+", " ", peer.get("label", "")).strip()
        kind = peer.get("sourceKind", "").strip().lower()
        if kind == "instruction" or _SECTION_BOUNDARY.fullmatch(text) or _clean_instruction(text):
            break
        valid = _clean_exercise_line(text, kind)
        if valid and valid.casefold() not in seen:
            seen.add(valid.casefold())
            content.append(valid)
            content_ids.append(peer.get("blockId", ""))
        if len(content) >= _MAX_CONTENT_LINES or sum(map(len, content)) >= _MAX_CONTENT_CHARS:
            break
    # A direction without textual question/options/passage is not an exercise.
    # For G1/G2 listening/speaking, two full sourced example lines suffice,
    # but their completion still depends on the image/audio source.
    joined = " ".join(content)
    if len(joined) < 47 or len(content) < 2:
        return None
    has_task = any(_NB.match(x) or "?" in x or "/" in x or "_" in x
                   for x in content)
    is_speaking = _instruction_type(source["text"]) in ("talk", "say", "repeat", "sing")
    if (not has_task and not is_speaking and
            not re.search(r"\b(?:repeat|chant|sing)\b",
                          source["text"], re.I) and len(content) < 3):
        return None
    direction = source["text"]
    preferred = bool(re.search(
        r"\b(?:read|write|complete|match|choose|answer|circle|fill)\b",
        direction, re.I,
    ))
    needs_media = bool(_AUDIO_IMAGE.search(direction))
    numbered = sum(1 for x in content if _NB.match(x))
    questions = sum(1 for x in content if "?" in x)
    multiple_choice = sum(1 for x in content if
                          re.match(r"^[a-e][.)]\s", x, re.I) or "/" in x)
    score = (
        (5 if preferred else 0)
        + (8 if has_task else 0)
        + (2 * min(numbered, 4))
        + (2 * min(questions, 3))
        + (2 * min(multiple_choice, 3))
        + min(len(content), 6)
        - (7 if needs_media else 0)
    )
    return {
        "instruction": direction,
        "content": content,
        "content_blocks": content_ids,
        "needs_media": needs_media,
        "score": score,
        "has_question_or_options": has_task,
    }



def _selected_exercises_query(items: list[dict[str, object]]) -> str | None:
    """One executable read-only SPARQL query for the pages we actually used."""
    if not items:
        return None
    pairs: list[str] = []
    for item in items:
        graph = str(item["graph"])
        page = int(item["page"])
        if not _SOURCE_GRAPH_RE.fullmatch(graph) or not 1 <= page <= 10000:
            raise ValueError("Invalid sourced exercise page")
        pair = f"(<{graph}> {page})"
        if pair not in pairs:
            pairs.append(pair)
    return (
        "PREFIX ex: <https://alphamini.edu.vn/ontology#>\n"
        "SELECT ?g ?pageNum ?blockId ?label ?sourceKind ?pdf WHERE {\n"
        "  VALUES (?g ?pageNum) { " + " ".join(pairs) + " }\n"
        "  GRAPH ?g {\n"
        "    ?page a ex:SourcePage ; ex:pageNumber ?pageNum .\n"
        "    OPTIONAL { ?page ex:pdfFilename ?pdf }\n"
        "    ?block a ex:SourceBlock ; ex:partOfPage ?page ;\n"
        "           ex:sourceBlockId ?blockId ; ex:labelEn ?label ;\n"
        "           ex:sourceContentType ?sourceKind .\n"
        "  }\n"
        "} ORDER BY ?g ?pageNum ?blockId LIMIT 500"
    )


def answer_random_exercises(service: QAService, question: str,
                            request: SampleRequest) -> QAResult:
    """Randomly select real evidence-bearing exercise spans, not source IDs."""
    from .coursework_answer_v1 import answer_indexed
    idx=service._graph_index()
    intent=IntentDecision("SAMPLE_EXERCISES",.95,"structured_source_sampling",action="sample",content_type="exercise")
    entities=link_entities(question)
    entities.grades=list(request.grades);entities.requested_count=request.count
    selected=sorted(g for g in idx.dataset_graphs if _SOURCE_GRAPH_RE.fullmatch(g)
        and any(b.grade in request.grades and (not entities.volumes or b.volume in entities.volumes) for b in idx.dataset_books.get(g,[])))
    return answer_indexed(service,question,entities,intent,selected)
