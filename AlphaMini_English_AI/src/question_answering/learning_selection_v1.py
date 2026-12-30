"""Intent for selecting a registered lesson through conversation.

A scope change is an explicit action. An ordinary question about another
grade/Unit must not silently unlock the current source filter.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

from src.robot.spoken_numbers import normalize_education_numbers


def _fold(value: str) -> str:
    text = unicodedata.normalize("NFD", value.lower().replace("đ", "d"))
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn")


def _normalize(value: str) -> str:
    text = _fold(value)
    text = re.sub(r"(?<=[a-z])(?=\d)", " ", text)
    text = re.sub(r"[,.!?;:]+", " ", text)
    text = re.sub(r"\b(?:lop|khoi|grade|class)\b", "lớp", text)
    text = re.sub(r"\b(?:bai(?: hoc)?|unit|lesson)\b", "unit", text)
    text = re.sub(r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b",
                  lambda m: str(("one two three four five six seven eight nine ten eleven twelve".split()).index(m[0])+1), text)
    text = normalize_education_numbers(text)[0]
    return " ".join(_fold(text).split())


# Grammar handles a family of requests rather than matching the screenshot.
# Full-match prevents "học lớp 2 có từ gì?" from being treated as permission
# to change a scope, or a greeting from swallowing a mixed factual request.
_PREFIX = (
    r"(?:(?:xin )?chao(?: (?:ban|alphamini|mini|robot|bro))? )?"
    r"(?:(?:cho|giup) (?:em|minh|tui|toi|con) |hay |"
    r"(?:em|minh|tui|toi|con|to|tao|i) (?:(?:muon|can|se|xin|would like to|want to) )?)?"
    r"(?:(?:bat dau |tiep tuc )?(?:hoc|study|learn)(?: (?:tieng anh|chuong trinh|tu vung|ngu phap|mau cau|unit))?"
    r"(?: cua| cho)? |(?:chon|doi|chuyen|switch)(?: (?:hoc|sang|qua|to))? )?"
)
_SUFFIX = r"(?: (?:di|nhe|nha|a|voi|duoc khong|giup minh|giup tui))?"
_GRADE = r"(?:lop)\s+(?:so\s+)?(?P<grade>\d{1,3})"
_UNIT = r"(?:unit)\s+(?:so|thu)?\s*(?P<unit>\d{1,3})"
_GRADE_FIRST = re.compile(_PREFIX + _GRADE + r"(?: (?:hoc |chon )?" + _UNIT + r")?" + _SUFFIX)
_UNIT_FIRST = re.compile(_PREFIX + _UNIT + r"(?: (?:cua |cho |trong )?" + _GRADE + r")?" + _SUFFIX)
_PROMPT = re.compile(
    r"(?:(?:em|minh|tui|toi|con) (?:muon|can) |cho (?:em|minh|tui|toi) |hay )?"
    r"(?:hoc|chon|bat dau hoc) (?:(?:1|mot) )?(?:unit|unit hoc) (?:cu the|bat ky|nao do)"
    + _SUFFIX
)


# A request to study the whole curriculum is a source-scope command, not
# a question about Grade 12. Match the entire normalized sentence so
# "What does Grade 12 teach?" never silently changes the current scope.
_ALL_GRADE_SELECTION = re.compile(
    r"(?:(?:toi|minh|tui|em|con) (?:muon|can|xin) |cho (?:em|minh|tui|toi|con) )?"
    r"(?:(?:bat dau|tiep tuc) )?"
    r"(?:hoc|chon|chuyen(?: sang)?|doi(?: sang)?|mo|learn|study|switch(?: to)?) "
    r"(?:(?:tieng anh|chuong trinh) )?"
    r"(?:"
    r"(?:full|toan bo|tat ca(?: cac)?|ca) (?:12|muoi hai|cac) lop"
    r"|(?:full|tat ca|toan bo) (?:cac )?lop"
    r"|(?:tu )?lop 1 (?:den|toi) lop 12"
    r")"
    r"(?: (?:di|nhe|nha|a|voi|duoc khong|giup minh|giup tui))?",
    re.I,
)


@dataclass(frozen=True)
class Selection:
    grade: int | None = None
    unit: int | None = None
    prompt: bool = False
    all_grades: bool = False


def parse_selection(question: str) -> Selection | None:
    if not isinstance(question, str) or len(question) > 170:
        return None
    text = _normalize(question).replace("’", "'")
    text = re.sub(r"^(?:okay|ok|alright|yes) ", "", text)
    text = re.sub(r"^(?:let's|lets|can we|could we|shall we|may we) ", "", text)
    text = re.sub(r" (?:only|exclusively)$", "", text)
    text = re.sub(r"(lop \d+) (unit \d+)",r"\1 \2",text)
    if re.fullmatch(
        r"(?:(?:please|can you|could you|i (?:would like|want|need) to) )?"
        r"(?:study|learn|choose|select|switch to|change to|study in|learn in) "
        r"(?:all (?:12 )?(?:lop|grades|classes)|(?:lop|grades|classes) 1 (?:to|through) (?:lop )?12)"
        r"(?: please)?", text
    ) or _ALL_GRADE_SELECTION.fullmatch(text):
        return Selection(all_grades=True)
    if _PROMPT.fullmatch(text):
        return Selection(prompt=True)
    explicit_en=re.fullmatch(
        r"(?:(?:please|can you|could you|i (?:would like|want|need) to) )?"
        r"(?:choose|select|switch to|change to|study|learn|study in|learn in) "
        r"(?:lop (?P<grade>\d{1,2})(?: (?:unit|and unit) (?P<unit>\d{1,2}))?|"
        r"unit (?P<only_unit>\d{1,2})(?: (?:in|of|for) lop (?P<unit_grade>\d{1,2}))?)"
        r"(?: please)?",text
    )
    if explicit_en:
        grade=explicit_en["grade"] or explicit_en["unit_grade"]
        unit=explicit_en["unit"] or explicit_en["only_unit"]
        return Selection(int(grade) if grade else None,int(unit) if unit else None)
    for rule in (_GRADE_FIRST, _UNIT_FIRST):
        match = rule.fullmatch(text)
        if match:
            g, u = match["grade"], match["unit"]
            return Selection(int(g) if g is not None else None, int(u) if u is not None else None)
    return None



def grade_reply(question: str, current: int, pending: int | None = None) -> str | None:
    """Parse a grade choice without allowing free-text affirmation to switch grades."""
    if not isinstance(question,str) or len(question)>170:
        return None
    text=_normalize(question).replace("’", "'")
    # Interpret bilingual confirmations before ordinary lexical/list routing.
    # Only explicit retention of CURRENT scope is permitted; affirmations
    # without a named target stay ambiguous and must never open another grade.
    decline_prefix=r"(?:(?:no|no thanks|no thank you|actually|please) )?"
    preference=r"(?:(?:i(?:'d| would) (?:like|prefer) to|i (?:want|prefer|need) to|let's|lets) )?"
    stay=r"(?:continue(?: studying| learning| with| in)?|stay(?: in| with)?|remain(?: in| with)?|keep(?: studying| learning| to| in| with)?|stick with)"
    if re.fullmatch(
        decline_prefix+preference+stay+r" (?:(?:the |my )?(?:current|same) lop|lop "+str(current)+r")(?: please| thanks)?",text
    ):
        return "retain"
    en_decline=re.fullmatch(
        r"(?:(?:no|no thanks|no thank you) ?|(?:(?:no|please) )?(?:(?:i|we) )?"
        r"(?:don't|do not|dont|not|no need to|wouldn't|would not) "
        r"(?:(?:want|need) to )?(?:switch|change|move)(?: (?:to|into) lop(?: (?P<target>\d{1,2}))?)?"
        r"(?: please| thanks)?)",text,
    )
    if en_decline:
        target=en_decline["target"]
        return "retain" if pending is not None and (not target or int(target)==pending) else "negative"
    if re.fullmatch(
        r"(?:yes|yeah|yep|okay|ok|sure|alright|go on|continue|carry on|"
        r"(?:yes|yeah|okay|ok|sure) (?:go on|continue|carry on|keep going)|keep going)(?: please)?",text
    ):
        return "ambiguous"
    if re.fullmatch(
        r"(?:(?:khong|da|vang|u) )?(?:(?:em|minh|toi|tui|con) (?:muon )?)?"
        r"(?:hoc tiep|tiep tuc hoc|o lai|giu nguyen|giu) (?:o )?lop "
        r"(?:"+str(current)+r"|hien tai|nay)"+_SUFFIX,text
    ):
        return "retain"
    decline=re.fullmatch(
        r"(?:khong(?: (?:nhe|nha|a|cam on))?|(?:em |minh |toi |tui )?khong "
        r"(?:can |muon )?(?:doi|chuyen)(?: (?:sang |qua )?lop(?: (?P<target>\d{1,2}))?)?"+_SUFFIX+r")",
        text,
    )
    if decline:
        target=decline["target"]
        if pending is not None and (not target or int(target)==pending):
            return "retain"
        return "negative"
    if re.fullmatch(
        r"(?:(?:u|um|o|vang|da|ok(?:ay)?|duoc(?: roi)?|dong y|dung roi)"
        r"(?: (?:noi tiep|tiep tuc|hoc tiep|lam)(?: di)?)?|"
        r"(?:noi tiep|tiep tuc|hoc tiep)(?: di| nhe| nha)?)",text
    ):
        return "ambiguous"
    return None

def lesson_followup(question: str, grade: int | None, unit: int | None) -> str | None:
    """Resolve a short activity request only after an actual lesson is locked."""
    if grade is None or unit is None or len(question) > 90:
        return None
    topic = _normalize(question)
    where = f"Unit {unit} lớp {grade}"
    if re.fullmatch(r"(?:(?:hoc|lay|liet ke|cho em|minh muon hoc) )?tu vung(?: (?:di|nhe|unit nay|cua unit nay))?", topic):
        return f"Lấy từ vựng {where}"
    if re.fullmatch(r"(?:(?:hoc|lay|cho em|minh muon hoc) )?(?:ngu phap|mau cau)(?: (?:di|nhe|unit nay|cua unit nay))?", topic):
        return f"Ngữ pháp {where} là gì?"
    if re.fullmatch(r"(?:unit (?:nay|do) hoc gi|hoc gi|bat dau bai hoc|bat dau unit)", topic):
        return f"Nội dung {where} là gì?"
    return None
