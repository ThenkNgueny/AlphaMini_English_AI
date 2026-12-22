"""Student-facing projection of a verified Unit Wordlist.

The authoritative RDF/SourceBlock rows and their verification statuses are
unchanged. Omit only *absent* fields and internal OCR/editorial caveats in the
lesson answer; never guess a gloss or IPA.
"""
from __future__ import annotations

import re


def visible_unit_wordlist(source_text: str) -> str:
    lines=[]
    count=0
    for original in str(source_text or "").splitlines():
        line=original.strip()
        if line.startswith("**Từ vựng trong Wordlist") or line.startswith("**Các từ nhận diện trong bài"):
            lines.append(line)
            continue
        if line.startswith("**Ghi chú về nghĩa:**"):
            lines.append(line)
            continue
        if not line.startswith("- **"):
            continue
        line=re.sub(
            r"\s+[—–]\s+IPA: chưa có nguồn đối chiếu(?=\s+[—–]|$)",
            "",line,
        )
        line=re.sub(
            r"\s+[—–]\s+Nghĩa: (?:OCR chưa đối chiếu|chưa có nguồn đối chiếu)(?=\s+[—–]|$)",
            "",line,
        )
        lines.append(line)
        count+=1
    return "\n".join(lines) if count else ""
