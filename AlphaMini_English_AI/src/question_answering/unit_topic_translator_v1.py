"""Generic bilingual vocabulary composer for textbook unit-title topics.

This is a small reusable English/Vietnamese lexical layer, NOT a map keyed by
grade, Unit number, full title, or source PDF page. Its glosses are explanatory
translations (require editorial review), NOT publisher-certified citations.
Only translate a title when ALL its lexical tokens are recognized; unknown
titles remain in the source language rather than being guessed.
"""
from __future__ import annotations

import re
import unicodedata

WORDS = {
    "better": "tốt đẹp hơn", "community": "cộng đồng",
    "music": "âm nhạc", "life": "cuộc sống",
    "local": "địa phương", "leisure": "giải trí",
    "school": "trường học", "playground": "sân chơi",
    "dining": "ăn", "room": "phòng", "rooms": "phòng",
    "street": "đường phố", "market": "chợ", "bedroom": "phòng ngủ",
    "fish": "cá", "chip": "khoai chiên", "chips": "khoai chiên",
    "shop": "cửa hàng", "classroom": "lớp học", "garden": "vườn",
    "park": "công viên", "zoo": "sở thú", "bus": "xe buýt",
    "stop": "trạm dừng", "lake": "hồ", "canteen": "nhà ăn",
    "toy": "đồ chơi", "toys": "đồ chơi", "football": "bóng đá",
    "match": "trận đấu", "home": "nhà", "homes": "ngôi nhà",
    "birthday": "sinh nhật", "party": "bữa tiệc",
    "backyard": "sân sau", "seaside": "bờ biển",
    "countryside": "nông thôn", "farm": "nông trại",
    "kitchen": "nhà bếp", "village": "ngôi làng",
    "grocery": "tạp hóa", "store": "cửa hàng",
    "café": "quán cà phê", "cafe": "quán cà phê",
    "maths": "toán học", "class": "lớp học", "clothes": "quần áo",
    "campsite": "khu cắm trại", "hello": "lời chào",
    "names": "tên gọi", "name": "tên gọi", "friends": "bạn bè",
    "friend": "bạn bè", "bodies": "cơ thể", "body": "cơ thể",
    "hobbies": "sở thích", "hobby": "sở thích", "things": "đồ dùng",
    "thing": "đồ vật", "instructions": "hướng dẫn",
    "colours": "màu sắc", "colors": "màu sắc",
    "break": "giải lao", "time": "thời gian",
    "activities": "hoạt động", "activity": "hoạt động",
    "family": "gia đình", "jobs": "nghề nghiệp", "job": "nghề nghiệp",
    "house": "ngôi nhà", "table": "bàn", "pets": "thú cưng",
    "pet": "thú cưng", "playing": "vui chơi", "doing": "thực hiện",
    "outdoor": "ngoài trời", "daily": "hằng ngày",
    "routines": "thói quen", "routine": "thói quen", "week": "tuần",
    "can": "có thể", "we": "chúng em", "do": "làm",
    "facilities": "cơ sở vật chất", "facility": "cơ sở vật chất",
    "timetables": "thời khóa biểu", "timetable": "thời khóa biểu",
    "favourite": "yêu thích", "favorite": "yêu thích",
    "subjects": "môn học", "subject": "môn học",
    "sports": "thể thao", "sport": "thể thao", "day": "ngày",
    "days": "ngày", "summer": "mùa hè", "holidays": "kỳ nghỉ",
    "holiday": "kỳ nghỉ", "appearance": "ngoại hình",
    "weekends": "cuối tuần", "weekend": "cuối tuần",
    "weather": "thời tiết", "city": "thành phố",
    "shopping": "mua sắm", "centre": "trung tâm",
    "center": "trung tâm", "animal": "động vật", "world": "thế giới",
    "camp": "trại", "all": "tất cả", "about": "về",
    "me": "bản thân em", "foreign": "nước ngoài", "free": "rảnh",
    "future": "tương lai", "special": "đặc biệt",
    "tet": "Tết", "health": "sức khỏe", "healthy": "sức khỏe",
    "staying": "giữ gìn", "seasons": "mùa", "season": "mùa",
    "stories": "câu chuyện", "story": "câu chuyện",
    "children": "trẻ em", "child": "trẻ em",
    "means": "phương tiện", "transport": "giao thông",
    "places": "địa điểm", "place": "địa điểm",
    "interest": "tham quan", 
    "trip": "chuyến đi",
}
_STOP = {"the", "a", "an"}
_ADP = {"at": "ở", "in": "trong", "on": "ở"}
_POSSESSIVES = {"my": "của em", "our": "của chúng em", "family's": "của gia đình"}
# Generic adjectives: word-order composition, not Unit title lookup.
_ADJECTIVES = {
    "better", "favourite", "favorite", "future", "foreign", "daily", "outdoor",
    "local",
    "special", "summer", "free", "healthy", "shopping", "school",
    "dining", "birthday", "grocery", "street", "maths", "animal",
}
COLLOCATIONS = {
    ("break", "time"): "giờ ra chơi",
    ("school", "things"): "đồ dùng học tập",
    ("free", "time"): "thời gian rảnh",
    ("school", "rooms"): "các phòng trong trường",
    ("family", "time"): "thời gian bên gia đình",
    ("summer", "camp"): "trại hè",
    ("staying", "healthy"): "giữ gìn sức khỏe",
    ("birthday", "party"): "tiệc sinh nhật",
    ("maths", "class"): "lớp toán",
    ("dining", "room"): "phòng ăn",
    ("dining", "table"): "bàn ăn",
    ("football", "match"): "trận bóng đá",
    ("bus", "stop"): "trạm xe buýt",
    ("shopping", "centre"): "trung tâm mua sắm",
    ("grocery", "store"): "cửa hàng tạp hóa",
    ("means", "of", "transport"): "phương tiện giao thông",
    ("places", "of", "interest"): "địa điểm tham quan",
}
_WORD = re.compile(r"[\wÀ-ỹ]+(?:['’][\wÀ-ỹ]+)?", re.U)


def _compose(tokens: list[str]) -> str:
    tokens = [t for t in tokens if t not in _STOP]
    if not tokens:
        return ""
    if tuple(tokens) in COLLOCATIONS:
        return COLLOCATIONS[tuple(tokens)]
    if len(tokens) >= 4 and tokens[1:3] == ["we", "can"]:
        head = "điều" if tokens[0] == "things" else WORDS[tokens[0]]
        return "những " + head + " chúng em có thể " + _compose(tokens[3:])
    # Coordinates of whole noun phrases ("Time and daily routines").
    if "and" in tokens:
        pos = tokens.index("and")
        if pos > 0 and pos < len(tokens)-1:
            # "fish and chip shop" is an enumeration modifying a final head.
            if len(tokens[pos+1:]) > 1 and tokens[-1] in (
                    "shop", "store", "room", "centre", "center"):
                head = WORDS[tokens[-1]]
                return head + " " + " và ".join(
                    _compose(x) for x in (tokens[:pos], tokens[pos+1:-1]))
            return _compose(tokens[:pos]) + " và " + _compose(tokens[pos+1:])
    # Prepositions accepted by the outer validator (e.g. "in" in a
    # nested title) are not necessarily stand-alone noun translations.
    # If a subphrase cannot be composed, return no candidate rather than
    # crash with KeyError or present an invented partial translation.
    if any(word not in WORDS for word in tokens):
        return ""
    if len(tokens) == 1:
        return WORDS[tokens[0]]
    for length in (3, 2):
        if len(tokens) > length and tuple(tokens[:length]) in COLLOCATIONS:
            part = COLLOCATIONS[tuple(tokens[:length])].replace("thời gian rảnh", "lúc rảnh")
            return _compose(tokens[length:]) + " " + part
    # English [modifier, noun] is normally Vietnamese [noun, modifier].
    # For three-token [a,b,noun] chains, the rightmost noun is the head.
    if tokens[0] in _ADJECTIVES or len(tokens) >= 2:
        last = tokens[-1]
        prefix = tokens[:-1]
        if len(tokens) > 2 and tuple(tokens[-2:]) in COLLOCATIONS:
            return COLLOCATIONS[tuple(tokens[-2:])] + " " + " ".join(WORDS[x] for x in prefix[:-1])
        if "school" in prefix and last in {"activities", "playground", "facilities", "rooms"}:
            quality = [WORDS[t] for t in prefix if t != "school"]
            return WORDS[last] + (" " + " ".join(quality) if quality else "") + " ở trường học"
        if last in {"can", "do", "we", "me"} or tokens[0] in {
                "all", "staying", "playing"}:
            return " ".join(WORDS[x] for x in tokens)
        return WORDS[last] + " " + " ".join(WORDS[x] for x in prefix)
    return " ".join(WORDS[x] for x in tokens)


def translate_topic_title(title: str) -> dict | None:
    """Translate a composed *noun phrase* when every word is covered.

    This is a candidate translation grounded in the original English title,
    not a claim that the Vietnamese label was printed in the textbook.
    """
    raw = unicodedata.normalize("NFC", str(title or "")).strip()
    tokens = [x.casefold() for x in _WORD.findall(raw.replace("’", "'"))]
    if not tokens:
        return None
    if any(token not in WORDS and token not in _STOP
           and token not in _ADP and token not in _POSSESSIVES
           and token not in {"and", "of", "for"} for token in tokens):
        return None
    prefix = []
    while tokens and tokens[0] in _ADP:
        prefix.append(_ADP[tokens.pop(0)])
    possessive = []
    remaining = []
    for token in tokens:
        if token in _POSSESSIVES:
            possessive.append(_POSSESSIVES[token])
        else:
            remaining.append(token)
    # A purpose-led heading "For a/an [adjective] [noun]" translates to
    # "Vì một ..."; do not treat "for" as an English noun.
    purpose_prefix = ""
    if len(remaining) >= 3 and remaining[0] == "for" and remaining[1] in {"a", "an"}:
        purpose_prefix = "Vì một "
        remaining = remaining[2:]
    # "of" and "for" connect noun complements; preserve rather than erase.
    connective = None
    for marker in ("of", "for"):
        if marker in remaining:
            pos = remaining.index(marker)
            if 0 < pos < len(remaining)-1:
                connective = (
                    _compose(remaining[:pos]), marker, _compose(remaining[pos+1:])
                )
                break
    if connective:
        left, marker, right = connective
        expression = left + (" của " if marker == "of" else " cho ") + right
    else:
        expression = _compose(remaining)
    if possessive:
        if "của em" in possessive and "của gia đình" in possessive:
            expression += " của gia đình em"
        else:
            expression += " " + " ".join(dict.fromkeys(possessive))
    if prefix:
        expression = " ".join(prefix + [expression])
    expression = re.sub(r"\s+", " ", purpose_prefix + expression).strip()
    if not expression:
        return None
    return {
        "text": expression[:1].upper() + expression[1:],
        "status": "generic_lexicon_composition_needs_review",
        "source_english_title": raw,
    }
