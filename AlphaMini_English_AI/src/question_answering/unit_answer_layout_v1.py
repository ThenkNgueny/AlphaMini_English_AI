"""Shared educational answer layout helpers.

Presentation only: no Unit-specific facts, no cross-book lookups.  A source page
is moved to the end of its section only when already present in grounded data.
"""
from __future__ import annotations

from collections import defaultdict
import re

_PDF_REF = re.compile(r"\s*\((?:trang\s+)?PDF\s+(\d+)(?:\s*[–-]\s*(\d+))?\)", re.I)


class SectionSources:
    """Collect pages by educational facet and show them after that section."""

    def __init__(self):
        self._pages: dict[str, set[int]] = defaultdict(set)

    def add(self, facet: str, *pages: object) -> None:
        for page in pages:
            try:
                num = int(page)
            except (ValueError, TypeError):
                continue
            if 1 <= num <= 10000:
                self._pages[facet].add(num)

    def footer(self) -> str:
        if not self._pages:
            return "**Dẫn chứng PDF:** Chưa xác minh được trang nguồn."
        bits = []
        for facet, pages in self._pages.items():
            if pages:
                bits.append(f"{facet}: trang " + ", ".join(map(str, sorted(pages))))
        return "**Dẫn chứng PDF:** " + "; ".join(bits) + "."


def verified_example_set(examples: list[dict], *, limit: int = 3) -> list[dict]:
    """Return distinct source-anchored English examples in source ranking order."""
    chosen = []
    seen = set()
    for item in examples:
        raw = str(item.get("text") or "").strip()
        ev = item.get("evidence") or []
        if (not raw or len(raw) > 220 or not re.search(r"[A-Za-z]", raw)
                or not ev or not isinstance(ev[0], dict) or not ev[0].get("page")):
            continue
        key = re.sub(r"\s+", " ", raw).casefold()
        if key in seen:
            continue
        seen.add(key)
        chosen.append(item)
        if len(chosen) == limit:
            break
    return chosen


def detailed_unit_section_sources(text: str) -> str:
    """Reflow inline PDF refs to the end of each section for a detailed single-Unit answer.

    Only recognized parenthesized PDF references are moved. No page numbers are
    inferred and unrecognized citation formats stay exactly as in the source.
    """
    if not text:
        return text
    chunks = []
    current = []
    sources = SectionSources()

    def finish():
        if not current:
            return
        segment = "\n".join(current).rstrip()
        if sources._pages:
            segment += "\n" + sources.footer()
        chunks.append(segment)

    for line in text.splitlines():
        is_section = bool(re.match(r"^\*\*[^*\n]{3,100}:\*\*", line))
        if is_section and current:
            finish()
            current = []
            sources = SectionSources()
        if _PDF_REF.search(line):
            def remove(match):
                sources.add("Nội dung", match.group(1), match.group(2))
                return ""
            line = _PDF_REF.sub(remove, line).rstrip()
        current.append(line)
    finish()
    return "\n".join(chunks)
