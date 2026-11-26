"""Natural, evidence-bounded Vietnamese speech for UBTECH Alpha Mini.

The robot consumes ONLY speech_text, never citation IDs, page locations,
HTML/Markdown, source hashes or system/debug warnings. Unit narration is
assembled from the already retrieved, book-scoped Unit facts, not an
unrestricted LLM. UI still receives source provenance and structured parts.
"""
from __future__ import annotations

import re

# Only explicit curricular title/subtitle translations. Unrecognized values
# stay in the printed textbook language rather than being hallucinated.
_TOPIC_VI = {
    "family life": "đời sống gia đình",
    "my new school": "ngôi trường mới",
    "local community": "cộng đồng địa phương",
    "hello": "chào hỏi",
    "hobbies": "sở thích",
    "life in the countryside": "cuộc sống ở nông thôn",
    "a long and healthy life": "cuộc sống lâu dài và khỏe mạnh",
    "life stories we admire": "những câu chuyện cuộc đời đáng ngưỡng mộ",
    "in the school playground": "sân chơi ở trường",
    "at my birthday party": "bữa tiệc sinh nhật của em",
    "all about me": "giới thiệu bản thân",
    "my friends": "bạn bè",
}
_VOCAB_VI = {
    "words and phrases related to family life": "các từ và cụm từ về đời sống gia đình",
    "school things and activities": "đồ dùng và các hoạt động ở trường",
    "verb (play, do, have, study) + noun": "cách kết hợp các động từ chỉ hoạt động với danh từ",
    "community helpers": "những người làm công việc phục vụ cộng đồng",
    "traditional handicrafts": "các nghề thủ công truyền thống",
    "health and fitness": "sức khỏe và thể chất",
}
_GRAMMAR_VI = {
    "present simple vs. present continuous": "cách phân biệt thì hiện tại đơn với thì hiện tại tiếp diễn",
    "present simple": "thì hiện tại đơn",
    "present continuous": "thì hiện tại tiếp diễn",
    "past simple vs. present perfect": "cách phân biệt thì quá khứ đơn với thì hiện tại hoàn thành",
    "past simple vs. past continuous": "cách phân biệt thì quá khứ đơn với thì quá khứ tiếp diễn",
    "adverbs of frequency": "trạng từ chỉ tần suất",
    "comparative forms of adverbs": "các dạng so sánh hơn của trạng từ",
    "question words before to-infinitives": "từ để hỏi đứng trước động từ nguyên mẫu có to",
}
_SUBTITLE_VI = {
    "benefits of doing housework": "lợi ích của việc trẻ em làm việc nhà",
    "why should / shouldn’t children do housework": "việc trẻ em có nên làm việc nhà hay không",
    "family support": "sự hỗ trợ giữa các thành viên trong gia đình",
    "writing about family routines": "những hoạt động thường ngày trong gia đình",
    "a special day": "một ngày đặc biệt",
    "your dream school": "ngôi trường mơ ước",
    "a healthy lifestyle": "lối sống lành mạnh",
    "food and health": "thực phẩm và sức khỏe",
    "how to live a long and healthy life": "cách sống lâu và khỏe mạnh",
    "national heroes of viet nam": "những anh hùng dân tộc Việt Nam",
    "the father of mickey mouse": "người sáng tạo ra nhân vật Mickey Mouse",
    "a biography of walt disney": "tiểu sử Walt Disney",
    "happy family day": "Ngày gia đình hạnh phúc",
    "visual stories": "câu chuyện bằng hình ảnh",
    "healthy habits posters": "áp phích về thói quen lành mạnh",
    "hobby poster": "áp phích về sở thích",
    "my favourite village": "ngôi làng yêu thích của em",
    "what to change in our community": "những thay đổi trong cộng đồng",
}

_CITATION_RE = re.compile(r"\s*\[(?:S\d+|unclear)\]", re.I)
_MARKDOWN_RE = re.compile(r"(?:\*\*|__|^\s*#+\s*)", re.M)
_WEB_RE = re.compile(r"https?://\S+", re.I)


def _clean(value: object) -> str:
    text = str(value or "")
    text = _CITATION_RE.sub("", text)
    text = _MARKDOWN_RE.sub("", text)
    text = _WEB_RE.sub("", text)
    text = text.replace("_", " ").replace("·", ", ").replace("–", ", ")
    return " ".join(text.split()).strip(" ,;.!?")


def _translate(value: str, translations: dict[str, str]) -> str:
    word = _clean(value)
    return translations.get(word.casefold(), word)


def _and(items: list[str]) -> str:
    items = [x.strip(" ,;") for x in items if x.strip(" ,;")]
    if len(items) == 0:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " và " + items[-1]


def _focus(values: list[str], translations: dict[str, str], limit: int = 2) -> str:
    return _and([_translate(item,translations) for item in values[:limit]])


def _vocab(values: list[str]) -> str:
    terms=[]
    for text in values[:2]:
        lowered=_clean(text).casefold()
        if lowered in _VOCAB_VI:
            terms.append(_VOCAB_VI[lowered])
            continue
        prefix=re.match(r"(?i)^words and phrases related to\s+(.+)$",_clean(text))
        if prefix:
            subject=_translate(prefix.group(1),_TOPIC_VI)
            terms.append(f"các từ và cụm từ liên quan đến {subject}")
        else:
            terms.append(f"chủ điểm { _clean(text) }")
    return _and(terms)


def _grammar(values: list[str]) -> str:
    return _focus(values,_GRAMMAR_VI,limit=2)


def _skill_clause(part: dict) -> str:
    # Every skill is sourced from an actual named page in the selected Unit.
    name=part.get("part","")
    verbs={
        "Reading":"đọc về", "Speaking":"thảo luận về",
        "Listening":"nghe về", "Writing":"luyện viết về",
    }
    verb=verbs.get(name)
    if not verb:
        return ""
    subtitle=_clean(part.get("subtitle") or "")
    if not subtitle:
        return {
            "Reading":"luyện đọc hiểu", "Speaking":"luyện nói",
            "Listening":"luyện nghe", "Writing":"luyện viết",
        }[name]
    subject=_translate(subtitle,_SUBTITLE_VI)
    if verb=="luyện viết về" and subject.startswith("viết về "):
        subject=subject[8:]
    return f"{verb} {subject}"


def unit_speech(overview: dict) -> str:
    """A cohesive short narration using only approved scoped metadata/pages."""
    title=_clean(overview.get("topic"))
    grade=overview.get("grade")
    number=overview.get("unit_number")
    volume=overview.get("volume")
    if not title or not grade or not number:
        return "Tôi chưa có đủ thông tin về sách và bài học để trả lời chính xác."

    where=f"Unit {number} của sách Tiếng Anh lớp {grade}"
    if volume:
        where+=f", tập {volume}"
    intro=f"{where} có chủ đề {title}"
    vi=_TOPIC_VI.get(title.casefold())
    if vi and vi.casefold()!=title.casefold():
        intro+=f", nghĩa là {vi}"
    sentences=[intro+"."]
    focus=overview.get("language_focus") or {}
    parts=overview.get("parts") or []

    # Grades 1–5 provide lesson examples rather than a formal syllabus.
    if grade<=5:
        examples=overview.get("lesson_examples") or overview.get("word_examples") or []
        if examples:
            # Filter blanks/placeholder dialogue so a TTS never reads underscores.
            speakable=[_clean(x) for x in examples
                       if x and "_" not in str(x) and "[unclear]" not in str(x)]
            if speakable:
                if grade<=2:
                    sentences.append(
                        "Các em làm quen với một số từ ngữ như "+_and(speakable[:3])+"."
                    )
                else:
                    sentences.append(
                        "Các em luyện các mẫu câu xuất hiện trong bài, chẳng hạn "
                        +_and(speakable[:2])+"."
                    )
        if parts:
            sentences.append(
                "Bài học gồm ba tiết. Qua các hoạt động nghe, nhắc lại, "
                "tập nói và thực hành với bạn, các em từng bước sử dụng "
                "từ ngữ và mẫu câu gắn với chủ đề này."
            )
            if any(p.get("activities") and any(
                    "chant" in a.casefold() or "sing" in a.casefold()
                    for a in p["activities"]) for p in parts):
                sentences.append("Bài còn có hoạt động hát hoặc đọc theo nhịp để ghi nhớ kiến thức.")
        if not parts and not examples:
            sentences.append("Hiện kho dữ liệu chỉ xác định được tên chủ đề, chưa đủ căn cứ để mô tả chi tiết từng tiết học.")
    else:
        if focus.get("vocabulary"):
            sentences.append("Về từ vựng, các em học "+_vocab(focus["vocabulary"])+".")
        if focus.get("grammar"):
            sentences.append("Về ngữ pháp, bài học giới thiệu "+_grammar(focus["grammar"])+".")
        if focus.get("pronunciation"):
            # IPA glyphs are valid evidence but not meaningful as raw TTS input.
            sentences.append("Các em cũng được luyện phát âm theo nội dung trong sách.")
        skills=[_skill_clause(p) for p in parts
                if p.get("part") in {"Reading","Speaking","Listening","Writing"}]
        skills=[x for x in skills if x]
        if skills:
            sentences.append("Về các kỹ năng, các em sẽ "+_and(skills)+".")
        elif focus.get("skills"):
            # For Grades 6–9 the official Skills 1/2 sections do not each
            # carry a subject subtitle; speak only their evidenced scope.
            sentences.append(
                "Bài học còn rèn luyện kỹ năng đọc, nói, nghe và viết "
                "qua các hoạt động liên quan đến chủ đề này."
            )
        if any(p.get("part") in {"Communication","Communication and Culture / CLIL"}
               for p in parts):
            sentences.append(
                "Ngoài ra, bài có phần giao tiếp"
                +(" và tìm hiểu văn hóa"
                  if any(p.get("part")=="Communication and Culture / CLIL" for p in parts)
                  else "")
                +", giúp các em thực hành sử dụng tiếng Anh."
            )
        projects=[p for p in parts if p.get("part")=="Project"]
        if projects:
            project=projects[0]
            if project.get("subtitle"):
                if any(p.get("part")=="Looking Back" for p in parts):
                    sentences.append("Sau phần ôn tập cuối bài, các em vận dụng kiến thức "
                                     "thông qua dự án "+_translate(project["subtitle"],_SUBTITLE_VI)+".")
                else:
                    sentences.append("Cuối Unit, các em vận dụng kiến thức thông qua dự án "
                                     +_translate(project["subtitle"],_SUBTITLE_VI)+".")
            else:
                sentences.append(
                    "Cuối Unit, các em ôn tập kiến thức và thực hiện một dự án vận dụng."
                )
        elif parts and any(p.get("part")=="Looking Back" for p in parts):
            sentences.append("Cuối Unit có phần ôn tập để củng cố nội dung đã học.")
        if not focus and not parts:
            sentences.append("Kho dữ liệu hiện chưa đủ chi tiết để giới thiệu các phần học.")
    return " ".join(sentences)


def normalize_speech(value: str) -> str:
    """No citations, markdown, URLs or line-list syntax in speech output."""
    text=str(value or "")
    text=_CITATION_RE.sub("",text)
    text=_MARKDOWN_RE.sub("",text)
    text=_WEB_RE.sub("",text)
    items=[]
    for raw in text.splitlines():
        raw=re.sub(r"^\s*(?:[-•*]|\d+[.)])\s+","",raw).strip()
        if not raw:
            continue
        # Keep URLs and technical citation tokens out; don't alter IPA or
        # numerals when the question explicitly asks for pronunciation.
        raw=re.sub(r"\s+"," ",raw)
        items.append(raw)
    return " ".join(items).strip()


def speech_for_result(result: dict) -> str:
    """Centralized API-ready content; never invent on no-evidence answers."""
    if result.get("intent") == "unit_overview" and result.get("status") == "answered":
        overview=result.get("unit_overview") or {}
        if overview:
            return unit_speech(overview)
    if result.get("status") != "answered":
        return normalize_speech(result.get("answer") or "Tôi chưa tìm thấy đủ thông tin để trả lời.")
    if result.get("intent") == "audio_playback" and result.get("playback"):
        # The playback URL and stream are *not* spoken; leave actual file
        # playback to the robot's media/audio controller.
        p=result["playback"]
        grade=p.get("grade")
        track=p.get("track_number")
        place=p.get("section") or ("Unit "+str(p["unit_number"])
                                    if p.get("unit_number") else "bài nghe")
        if grade and track is not None:
            return (f"Đã tìm thấy bài nghe Track {track} của {place}, "
                    f"sách Tiếng Anh lớp {grade}. Em hãy nghe nhé.")
    return normalize_speech(result.get("answer") or "")


def add_speech_text(result: dict) -> dict:
    """Return a shallow copy; preserve answer, evidence, status and playback."""
    return {**result, "speech_text": speech_for_result(result)}
