"""Source-attested textbook grammar teaching rules, never uncited generic formulas.

The core RDF currently stores grammar *topics* and occasional raw text rows,
not a complete 12-tense formula catalog. For non-defining relative clauses,
reconstruct the four printed rules only when all required same-unit, verified
SourceBlocks are present. The displayed schematic is a labelled generalization
of the cited examples, NOT a verbatim formula allegedly printed by the book.
"""
from __future__ import annotations

import re

def _letters(text: str) -> str:
    return "".join(re.findall(r"[a-z]+", str(text).casefold()))


def source_nondefining_relative_explanation(
    section: dict | None, pages: dict
) -> tuple[list[str], list[dict]]:
    if not section or "nondefiningrelativeclauses" not in _letters(
        " ".join(str(x) for x in section.get("fragments") or [])
    ):
        return [], []
    for page, entries in sorted(pages.items()):
        # The printed "Remember!" grammar column must be proven from the
        # original PDF layout, not from a distant exercise or unrelated Unit.
        left = [(box, row) for box, row in entries
                if box[0] < 600 and str(row.get("label") or "").strip()]
        if not left:
            continue
        left_text = " ".join(str(row["label"]) for _, row in left)
        compact = _letters(left_text)
        needed = (
            "grammar",
            "nondefiningrelativeclauses",
            "remember",
            "weusenondefiningrelativeclausestoaddextrainformation",
            "ifweremovethenondefiningrelativeclausethesentencestillmakessense",
            "weusecommaswithnondefiningrelativeclauses",
            "relativepronounscannotbeomittedinnondefiningrelativeclauses",
            "exampleearthwhichisthethirdplanetfromthesun",
            "dependsmuchonthesunforitsenergy",
        )
        # "(s)" in "comma(s)" becomes "commas" when letters are stripped.
        if not all(term in compact for term in needed):
            continue
        pronouns = ("who", "which", "whose")
        whole = " ".join(str(row.get("label") or "") for _, row in entries)
        if not all(re.search(r"\b" + term + r"\b", whole, re.I)
                   for term in pronouns):
            continue
        exact_example = (
            "Earth, which is the third planet from the Sun, "
            "depends much on the Sun for its energy."
        )
        lines = [
            f"- **Điểm ngữ pháp — trang PDF {page}:** "
            "Mệnh đề quan hệ không xác định (Non-defining relative clauses).",
            "- **Cấu trúc khái quát từ ví dụ:** "
            "Danh từ / tên riêng, who / which + mệnh đề bổ sung, "
            "+ phần còn lại (nếu có); với whose: "
            "Danh từ / tên riêng, whose + danh từ + mệnh đề bổ sung, "
            "+ phần còn lại (nếu có).",
            "- **Cách dùng:** Bổ sung thông tin không thiết yếu; khi bỏ "
            "mệnh đề quan hệ, câu chính vẫn có nghĩa.",
            "- **Quy tắc:** Dùng dấu phẩy để ngăn cách mệnh đề không xác định; "
            "không được lược bỏ đại từ quan hệ.",
            "- **Ví dụ in trong sách:** " + exact_example,
            "- **Bỏ mệnh đề bổ sung:** "
            "Earth depends much on the Sun for its energy.",
            "- **Nguồn và mức độ kiểm chứng:** Quy tắc và hai câu ví dụ "
            f"được đối chiếu từ trang PDF {page}; dòng 'cấu trúc khái quát' "
            "được rút ra từ ví dụ, không phải công thức in nguyên văn.",
        ]
        # Evidence only from the current registered graph / Unit / page;
        # use the verified page rows (the calling Core already checked exact
        # block identifiers, hashes and labels against the physical dataset).
        source_rows = [
            row for box, row in entries
            if (box[0] < 600 and
                re.search(
                    r"(?i)(Grammar|Non-defining|Remember|We use|"
                    r"add extra information|Example:\s*Earth|from the Sun|"
                    r"for its energy|If we remove|clause, the sentence|"
                    r"relative clauses|Relative pronouns|cannot be omitted|"
                    r"Sun for its energy)",
                    str(row.get("label") or "")
                ))
            or (box[0] >= 600 and
                re.search(r"(?i)\b(who|which|whose)\b",
                          str(row.get("label") or "")))
        ]
        return lines, source_rows
    return [], []
