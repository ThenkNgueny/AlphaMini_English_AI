"""Q&A read path for the 12 curated tense paradigms in Fuseki.

Only intercepts standalone requests for tense FORMULAS. Questions about a
specific Global Success Unit/grade remain on the verified PDF source path.
All responses identify their non-textbook, AI-reviewed provenance.
"""
from __future__ import annotations

import re
import unicodedata

from src.kb.fuseki_client import FusekiClient
from src.kb.tense_knowledge_v1 import FAMILIES, GROUPS, load_curated, query_tense


# Four aspect-based learning families. Each contains Present, Past and Future.
TENSE_FAMILY_NAMES = {
    "simple": ("Nhóm thì đơn", "Simple"),
    "continuous": ("Nhóm thì tiếp diễn", "Continuous"),
    "perfect": ("Nhóm thì hoàn thành", "Perfect"),
    "perfect-continuous": ("Nhóm thì hoàn thành tiếp diễn", "Perfect Continuous"),
}


def grouped_tense_slugs(catalog: dict) -> list[str]:
    """One deterministic 4 x 3 reading order, without changing stored formulas."""
    lookup = {row["slug"]: row for row in catalog["entries"]}
    expected = [f"{period}-{family}" for family in FAMILIES for period in GROUPS]
    if set(lookup) != set(expected):
        raise ValueError("Curated tense grouping is incomplete")
    return expected


def _ascii(value: str) -> str:
    value=unicodedata.normalize("NFKD",str(value).casefold()).replace("đ","d")
    return re.sub(r"\s+"," ","".join(c for c in value if not unicodedata.combining(c))).strip()


def requested_tense_slugs(question: str, *,
    grade: int | None=None, volume: int | None=None,
    unit_number: int | None=None, selected_graph: str | None=None,
) -> list[str] | None:
    """Resolve all 12, a family of 3, or any named tense in VI/EN.

    A student may just say "thì hiện tại đơn" or "Past Perfect"; requiring
    the literal phrase "công thức" used to make those natural queries fail.
    Stay outside an explicitly selected PDF/grade/Unit to prevent invented
    textbook citations.
    """
    if selected_graph is not None or any(
        x is not None for x in (grade, volume, unit_number)
    ):
        return None
    folded = _ascii(question)
    if len(folded) > 350 or len(folded) < 5:
        return None
    if re.search(r"\b(?:unit\s*\d+|lop\s*\d+|trang\s*\d+)\b", folded):
        return None
    catalog = load_curated()
    if re.search(
        r"\b(?:12 thi|twelve tenses|all 12 tenses|4 nhom thi|bon nhom thi)\b",
        folded,
    ):
        return grouped_tense_slugs(catalog)

    # "Công thức nhóm thì đơn" -> all 3 Simple paradigms.
    family_query = re.search(
        r"\bnhom thi (hoan thanh tiep dien|hoan thanh|tiep dien|don)\b",
        folded,
    )
    if family_query:
        family = {
            "don": "simple",
            "tiep dien": "continuous",
            "hoan thanh": "perfect",
            "hoan thanh tiep dien": "perfect-continuous",
        }[family_query.group(1)]
        return [f"{period}-{family}" for period in GROUPS]

    matches = []
    for row in catalog["entries"]:
        en, vi = _ascii(row["label_en"]), _ascii(row["label_vi"])
        if (re.search(r"(?<![a-z])" + re.escape(en) + r"(?![a-z])", folded)
                or re.search(r"(?<![a-z])" + re.escape(vi) + r"(?![a-z])", folded)):
            matches.append(row["slug"])
    if not matches:
        return None

    # Never guess a single intent from a two-tense comparison question.
    if len(matches) > 1:
        longest = max(matches, key=len)
        matches = [longest] if all(item in longest for item in matches) else []
    if not matches:
        return None

    # A plain name or "thì ..." is a legitimate standalone study request.
    # Other wordy prompts need a learning or explanation cue so an incidental
    # mention of a tense does not hijack unrelated requests.
    exact_labels = {
        _ascii(row["label_en"]) for row in catalog["entries"]
    } | {_ascii(row["label_vi"]) for row in catalog["entries"]}
    study_cue = re.search(
        r"\b(?:thi|tense|cong thuc|cau truc|cach dung|la gi|giai thich|"
        r"trinh bay|hoc|huong dan|tom tat|vi du|cho minh|cho toi|tim hieu|"
        r"noi ve|can biet|liet ke)\b",
        folded,
    )
    if not study_cue and folded not in exact_labels:
        return None
    return matches


def render_curated_tense_answer(question: str, *,
    client: FusekiClient | None=None, grade=None, volume=None,
    unit_number=None, selected_graph=None
) -> str | None:
    slugs=requested_tense_slugs(
        question,grade=grade,volume=volume,unit_number=unit_number,
        selected_graph=selected_graph,
    )
    if not slugs:return None
    client=client or FusekiClient(timeout=12,max_attempts=1)
    catalog=load_curated()
    info={item["slug"]:item for item in catalog["entries"]}
    heading = (
        "**Công thức các thì tiếng Anh — kiến thức tham khảo đã chuẩn hóa**"
        if len(slugs) > 1 else
        f"**Công thức thì {info[slugs[0]]['label_vi']} "
        f"({info[slugs[0]]['label_en']}) — tham khảo đã chuẩn hóa**"
    )
    lines=[heading,""]
    current_family = None
    for index, slug in enumerate(slugs, 1):
        row = info[slug]
        family = slug.split("-", 1)[1]
        if len(slugs) > 1 and family != current_family:
            vi, en = TENSE_FAMILY_NAMES[family]
            # A heading and one blank row separate four logical learning groups.
            if current_family is not None:
                lines.append("")
            lines.append(f"**{vi} ({en})**")
            lines.append("")
        current_family = family
        fetched=query_tense(client,slug)
        if fetched is None:return None
        lines.append(f"**{row['label_vi']} ({row['label_en']})**")
        for variant in ("lexical-verb","to-be"):
            forms=fetched["forms"].get(variant)
            if not forms:continue
            lines.append("**Động từ thường:**" if variant=="lexical-verb"
                         else "**Động từ to be:**")
            lines.extend((
                "**Khẳng định:** "+forms["affirmative"],
                "**Phủ định:** "+forms["negative"],
                "**Nghi vấn:** "+forms["interrogative"],
            ))
        lines.append("**Lưu ý:** "+row["note"])
        lines.append("")
    lines.append("**Cách hiểu công thức:** S là chủ ngữ; V là động từ nguyên mẫu; "
                 "V2 là quá khứ; V3 là quá khứ phân từ; V-ed là động từ có quy tắc; "
                 "V-ing là động từ thêm -ing.")
    lines.append("**Xuất xứ:** 12 công thức do người dùng cung cấp và được "
                 "chuẩn hóa để học tập. Không phải công thức trích nguyên văn "
                 "Global Success; chưa được giáo viên kiểm duyệt.")
    return "\n".join(lines)
