"""List exactly which records change when the glossary zone opens.

Opening the vocabulary zone on a glossary page types more records as
``vocabulary`` — but a glossary prints **three** columns: the English
headword, its phonetic transcription and the Vietnamese gloss.  Typing
all of them as ``vocabulary`` would publish the Vietnamese gloss as an
English headword.

This script prints the before/after classification of every record that
changes, so the fix can be designed to recover the headwords without
publishing the glosses.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.content_taxonomy import assign_regions  # noqa: E402
from src.structure.heading_detector import detect_headings  # noqa: E402

#: a phonetic transcription: /'æp1/ , /bæg/
RE_PHONETIC = re.compile(r"^[/\[].*[/\]]$")
#: the unit marker of a glossary row: "U3", "U13", "∪6"
RE_UNIT_MARKER = re.compile(r"^[Uu∪]\s*\d{1,2}$")


def main() -> int:
    dataset = ROOT / "data" / "datasets" / "ds-16c56ba97ee9c2a2" / "dataset.json"
    doc = json.loads(dataset.read_text(encoding="utf-8"))

    current_index: dict[str, str] = {}
    fixed_index: dict[str, str] = {}
    for page in doc.get("pages", []):
        blocks = list(page.get("blocks", []))
        for ev in detect_headings(blocks):
            if not ev.block_id:
                continue
            current_index.setdefault(ev.block_id, ev.classification)
            fixed = ev.classification
            up = ev.raw_text.strip().upper()
            if up == "GLOSSARY":
                fixed = "glossary"
            elif up == "WORDLIST":
                fixed = "wordlist"
            fixed_index.setdefault(ev.block_id, fixed)

    changed_rows = []
    for page in doc.get("pages", []):
        blocks = list(page.get("blocks", []))
        if not blocks:
            continue
        cur = {c["block_id"]: c for c in assign_regions(blocks, heading_index=current_index)}
        fix = {c["block_id"]: c for c in assign_regions(blocks, heading_index=fixed_index)}
        for b in blocks:
            bid = b.get("block_id")
            a, c = cur[bid].get("content_type"), fix[bid].get("content_type")
            if a != c:
                changed_rows.append(
                    (page.get("page_number"), b.get("reading_order"), (b.get("normalized_text") or ""), a, c)
                )

    print(f"=== records whose classification changes: {len(changed_rows)}")
    print()
    kinds = {"phonetic": 0, "unit_marker": 0, "headword": 0}
    for pg, ro, text, a, c in changed_rows:
        t = text.strip()
        if RE_PHONETIC.match(t):
            kind = "phonetic"
        elif RE_UNIT_MARKER.match(t):
            kind = "unit_marker"
        else:
            kind = "headword"
        kinds[kind] += 1
        print(f"  p{pg:3} ro={ro:3} {t!r:30} {a} -> {c}   ({kind})")
    print()
    print("=== summary ===")
    print("  ", kinds)
    print()
    print("=== how many of the 'headword' ones carry a Vietnamese gloss? ===")
    vi = re.compile(r"[àáảãạăâêôơưđÀÁẢÃẠĂÂÊÔƠƯĐ]")
    vi_count = 0
    for pg, ro, text, a, c in changed_rows:
        t = text.strip()
        if RE_PHONETIC.match(t) or RE_UNIT_MARKER.match(t):
            continue
        if vi.search(t):
            vi_count += 1
    print(f"    {vi_count} of {kinds['headword']} 'headword' rows carry Vietnamese")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
