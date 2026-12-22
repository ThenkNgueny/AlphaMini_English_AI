"""Recover dense, two-column printed glossary tables from immutable OCR cells.

No textbook-specific page/word/Unit constants. Follow contiguous table geometry
from a printed glossary heading, keeping Unit markers in column reading order.
The output is source observations, not verified IPA or Vietnamese translations.
"""
from __future__ import annotations
import re
from statistics import median

_HEADING = re.compile(r"^(?:\d{1,3}\s+)?(?:glossary|word\s*list)(?:\s+\d{1,3})?$", re.I)
_UNIT = re.compile(r"^unit\s*(\d{1,2})$", re.I)
_POS = re.compile(r"\s*\((?:n|v|adj|adi|ad|adv|np|vp|prep|pron|det|conj|pl|phr v)\)", re.I)
_EN = re.compile(r"[A-Za-z][A-Za-z -]{0,70}$")

def _cells(page):
    result=[]
    for b in page.get("blocks",[]):
        text=str(b.get("normalized_text") or "").strip()
        bb=b.get("bbox") or []
        if not text or len(bb)<8 or not b.get("block_id"):
            continue
        result.append((min(bb[::2]),min(bb[1::2]),max(bb[::2]),max(bb[1::2]),text,b["block_id"]))
    return result

def _columns(cells):
    # POS-marked English cells give robust headword column anchors.
    marked=sorted(c[0] for c in cells if _POS.search(c[4]) and
                  (_EN.fullmatch(c[4].split("(")[0].strip()) or _POS.fullmatch(c[4])))
    if len(marked)<10:
        return None
    width=max(c[2] for c in cells)
    groups=[]
    for x in marked:
        if not groups or x-groups[-1][-1]>width*.035:
            groups.append([])
        groups[-1].append(x)
    strong=[g for g in groups if len(g)>=4]
    if len(strong)!=2:
        return None
    anchors=[median(g) for g in strong]
    spacing=anchors[1]-anchors[0]
    if spacing<width*.30 or spacing>width*.60:
        return None
    if sum(c[4].startswith("/") for c in cells)<5:
        return None
    return anchors,spacing

def table_rows(dataset):
    """List (unit, page, word, raw IPA, raw gloss, source cells) from table geometry."""
    active=False; current=None; output=[]
    for page in sorted(dataset.get("pages",[]),key=lambda p:int(p["page_number"])):
        cells=_cells(page)
        marker=any(_HEADING.fullmatch(c[4]) for c in cells)
        if marker:
            active=True
        if not active:
            continue
        layout=_columns(cells)
        if layout is None:
            # Stop at the first non-table continuation. Do not jump into lessons.
            if not marker:
                active=False;current=None
            continue
        anchors,spacing=layout
        for anchor in anchors:
            height=median(c[3]-c[1] for c in cells if c[3]>c[1])
            tolerance=max(5,spacing*.06)
            head=sorted([c for c in cells if abs(c[0]-anchor)<=tolerance and
                         (_UNIT.fullmatch(c[4]) or _POS.search(c[4]) or
                          _EN.fullmatch(c[4].split("/")[0].strip())) and
                         not _HEADING.fullmatch(c[4])],key=lambda c:c[1])
            entries=[]
            i=0
            while i<len(head):
                c=head[i];i+=1
                unit=_UNIT.fullmatch(c[4])
                if unit:
                    entries.append(("unit",c,int(unit.group(1)),[c]));continue
                if _POS.fullmatch(c[4]):
                    continue
                raw=c[4]
                name=_POS.split(raw,1)[0].split("/",1)[0].strip()
                parts=[c]
                # A long term may wrap to a second headword cell, including
                # a standalone part-of-speech marker.
                if not _POS.search(raw) and i<len(head):
                    nxt=head[i]
                    if not _UNIT.fullmatch(nxt[4]) and _POS.search(nxt[4]) and nxt[1]-c[3]<=height*.65:
                        extra=_POS.split(nxt[4],1)[0].strip()
                        if extra:
                            name+=" "+extra
                        parts.append(nxt);i+=1
                tagged=any(_POS.search(p[4]) for p in parts)
                embedded="/" in raw
                # OCR can damage POS; admit an untagged head only with same-row
                # IPA and gloss in the proper two remaining columns.
                same_ipa=[p for p in cells if anchor+spacing*.23<=p[0]<anchor+spacing*.63
                          and abs(p[1]-c[1])<=height*.55 and p[4].startswith("/")]
                same_gloss=[p for p in cells if anchor+spacing*.63<=p[0]<anchor+spacing*.99
                            and abs(p[1]-c[1])<=height*.55 and re.search("[A-Za-zÀ-ỹ]",p[4])]
                if not _EN.fullmatch(name) or not (tagged or embedded or (same_ipa and same_gloss)):
                    continue
                entries.append(("word",c,name,parts))
            for idx,(kind,c,value,parts) in enumerate(entries):
                if kind=="unit":
                    current=value;continue
                if current is None:
                    continue
                end=entries[idx+1][1][1]-height*.2 if idx+1<len(entries) else c[1]+height*3.5
                def lane(low,high):
                    return sorted([p for p in cells if anchor+spacing*low<=p[0]<anchor+spacing*high
                             and c[1]-height*.55<=p[1]<end and not _UNIT.fullmatch(p[4])],
                             key=lambda p:p[1])
                ipas=lane(.23,.63); gloss=lane(.63,.99)
                # A slash in a merged headword cell is raw OCR, not a trusted IPA.
                embedded_ipa=re.search(r"/[^/]+/",c[4])
                ipa=" ".join(p[4] for p in ipas) if ipas else (embedded_ipa.group(0) if embedded_ipa else None)
                meaning=" ".join(p[4] for p in gloss) or None
                evidence=[("headword",p[5],p[4]) for p in parts]
                evidence += [("pronunciation",p[5],p[4]) for p in ipas]
                evidence += [("meaning",p[5],p[4]) for p in gloss]
                output.append(dict(unit=current,page=int(page["page_number"]),word=value.casefold(),
                    raw_word=c[4],block=c[5],ipa_ocr=ipa,meaning_ocr=meaning,parts=evidence))
    return output
