"""Context guards for OCR headings in a curriculum textbook.

Read-only interpretation of existing source text/geometry:
- A book map has actual table COLUMN labels; a random exercise grid
  cannot suppress an entire page of lessons.
- Wordlist spans multiple pages and contains headwords like 'story' and
  IPA /'sto:ri/. These are vocabulary, NOT Section headings.
- A small 'Unit 8' callout inside an already-open Lesson page is not a
  new Unit banner.
No source block is removed; only false structural heading events are
suppressed. SourceBlock RDF still carries the full text and provenance.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Iterable

_INDEX_COLUMNS={"phonics","vocabulary","structures","competences","sentence patterns"}
_PAGE_REF=re.compile(r"^page\s+\d{1,3}$",re.IGNORECASE)
_UNIT_REF=re.compile(r"^unit\s+\d{1,2}(?:\b|\s)",re.IGNORECASE)
_LESSON_REF=re.compile(r"^lesson\s*[1-3]\b",re.IGNORECASE)


def _text(block:dict)->str:
    return str(block.get("normalized_text") or block.get("raw_text") or "").strip()


def _by_page(blocks:Iterable[dict])->dict[int,list[dict]]:
    result=defaultdict(list)
    for b in blocks:
        result[int(b.get("page_number") or 0)].append(b)
    return dict(result)


def book_map_pages(blocks:Iterable[dict])->set[int]:
    """Require concrete index columns + Unit/Page refs, not geometry alone."""
    pages=set()
    for page,items in _by_page(blocks).items():
        strings=[_text(b).casefold() for b in items]
        named_columns={s for s in strings if s in _INDEX_COLUMNS}
        unit_column="unit" in strings
        page_column="page" in strings
        unit_rows=sum(bool(_UNIT_REF.match(s)) for s in strings)
        page_rows=sum(bool(_PAGE_REF.match(s)) for s in strings)
        if (
            (unit_column and page_column and bool(named_columns))
            or (unit_rows>=2 and page_rows>=2 and len(named_columns)>=2)
        ):
            pages.add(page)
    return pages


def wordlist_zone_pages(blocks:Iterable[dict])->set[int]:
    """Start only from a real Wordlist banner and strong vocabulary evidence."""
    pages=_by_page(blocks)
    covered=set()
    active=False
    for page in sorted(pages):
        items=sorted(pages[page],key=lambda b:int((b.get("layout") or {}).get("reading_order") or 0))
        first=[_text(b).casefold().strip(" :") for b in items[:5]]
        vocab=sum(b.get("content_type")=="vocabulary" for b in items)
        starter="wordlist" in first and vocab>=5
        # A genuinely new Unit banner at the top of a page closes a
        # previous wordlist. Do not rely on late OCR text inside drawings.
        new_unit=any(_UNIT_REF.match(_text(b)) and
                     float(((b.get("layout") or {}).get("bbox") or [0,999])[1]) <
                     .40*float((b.get("layout") or {}).get("page_height") or 1)
                     for b in items[:10])
        if new_unit and not starter:
            active=False
        if starter:
            active=True
        if active:
            covered.add(page)
    return covered


def false_unit_inside_lesson(block:dict,page_blocks:list[dict])->bool:
    """Reject mid-page numbered 'Unit' inside a current Lesson illustration."""
    if not _UNIT_REF.match(_text(block)):
        return False
    layout=block.get("layout") or {}
    bbox=layout.get("bbox") or []
    height=float(layout.get("page_height") or 0)
    if len(bbox)<2 or height<=0:
        return False
    # A real same-page Unit banner, represented as separate OCR blocks
    # "UNIT" + "8", followed by "LESSON 1", is authoritative. Repeated
    # "Unit 8: ..." text inside its dialogue bubbles is a caption,
    # not a new Unit opening. Require matching number + earlier Lesson.
    current_number=int(_UNIT_REF.match(_text(block)).group(0).split()[1])
    earlier=[other for other in page_blocks
             if int((other.get("layout") or {}).get("reading_order") or 0)
                < int(layout.get("reading_order") or 0)]
    starts=[i for i,other in enumerate(earlier)
            if _text(other).casefold()=="unit"
            and i+1<len(earlier)
            and _text(earlier[i+1]).isdigit()
            and int(_text(earlier[i+1]))==current_number]
    if starts and any(_LESSON_REF.match(_text(other)) for other in earlier):
        return True
    if float(bbox[1])/height<0.55:
        return False
    return any(_LESSON_REF.match(_text(other)) and
               int((other.get("layout") or {}).get("reading_order") or 0) <
               int(layout.get("reading_order") or 0)
               for other in page_blocks)
