"""Recover Unit vocabulary from the printed Book map, not alphabetical ordering."""
from __future__ import annotations
import re
from .source_glossary_v3 import normalize_headword, _visually_checked_overrides

def _cells(page):
    cells=[]
    for b in page.get("blocks",[]):
        bb=b.get("bbox") or []
        if len(bb)<8: continue
        t=str(b.get("normalized_text") or "").strip()
        if t: cells.append((min(bb[::2]),min(bb[1::2]),max(bb[::2]),max(bb[1::2]),t,b["block_id"]))
    return cells

def bookmap_terms(profile,dataset,rows):
    """Extract printed list phrases with map evidence, then exact glossary joins.
    Unknown fields remain unknown. The map is OCR evidence, not image approval.
    """
    unit=int(profile["unit"])
    for page in sorted(dataset.get("pages",[]),key=lambda p:int(p["page_number"])):
        n=int(page["page_number"])
        if n>=int((profile.get("pdf_pages") or {}).get("start") or 0):break
        cells=_cells(page)
        header=next((c for c in cells if c[4].casefold()=="vocabulary"),None)
        structures=next((c for c in cells if c[4].casefold()=="structures"),None)
        if not header or not structures:continue
        distance=header[0]-structures[0]
        if distance<=0:continue
        nxt=next((c for c in cells if c[4].casefold() in {"phonics","stress","intonation"} and c[0]>header[0]),None)
        # Body cells are left aligned, while the heading is centered.
        # Cluster start coordinates to avoid the adjacent sentence column.
        xs=sorted(c[0] for c in cells if c[1]>header[3] and header[0]-distance*.45<=c[0]<=header[0]+distance*.12)
        clusters=[]
        for x in xs:
            if clusters and x-clusters[-1][-1]<=max(4,distance*.045):clusters[-1].append(x)
            else:clusters.append([x])
        if not clusters:continue
        from statistics import median
        cluster=max(clusters,key=len)
        center=median(cluster)
        left=center-distance*.10
        right=center+distance*.13
        markers=[]
        for c in cells:
            if c[0]>=structures[0] or c[1]<=header[1]:continue
            m=re.match(r"^Unit\s*(\d{1,2})(?:\b|\s)",c[4],re.I)
            if m:markers.append((int(m.group(1)),c))
            elif re.match(r"^(?:Review\s*\d|Wordlist|Glossary|Book map)\b",c[4],re.I):markers.append((None,c))
        markers.sort(key=lambda x:x[1][1])
        for i,(num,mark) in enumerate(markers):
            if num!=unit:continue
            end=markers[i+1][1][1] if i+1<len(markers) else max(c[3] for c in cells)
            lane=sorted([c for c in cells if left<=c[0]<right and mark[3]<c[1]<end
                and not re.match(r"^(?:Page\s*\d|Book map|Wordlist|Vocabulary|Review\b)",c[4],re.I)],key=lambda c:c[1])
            if not lane:continue
            # A vertical gap separates lesson lists. A wrapped phrase stays intact.
            glossary_names={normalize_headword(r.word).casefold() for r in rows}
            chunks=[]; group=[]
            for c in lane:
                if group:
                    previous=group[-1]
                    gap=c[1]-previous[3]
                    tail=previous[4].rsplit(",",1)[-1].strip().casefold()
                    boundary=(not previous[4].rstrip().endswith((",", "(")) and
                              tail in glossary_names and "," in c[4])
                    if gap>max(6,(previous[3]-previous[1])*.4) or boundary:
                        chunks.append(group);group=[]
                group.append(c)
            if group:chunks.append(group)
            terms=[]
            for group in chunks:
                text=" ".join(c[4] for c in group)
                # Parenthetical names are examples, not headwords.
                text=re.sub(r"\(\s*Names?\s*:.*?(?:\)|$)","",text,flags=re.I)
                # Retain parenthetical list contents as printed (including alternatives).
                text=text.replace("("," , ").replace(")"," , ")
                for raw in text.split(","):
                    word=" ".join(raw.strip(" .;:").split())
                    if not re.fullmatch(r"[A-Za-z][A-Za-z'’ -]{0,69}",word):continue
                    if re.match(r"^(?:names?\b|numbers?\b|letters?\b)",word,re.I):continue
                    terms.append((word.casefold(),group))
            out=[];seen=set()
            for name,group in terms:
                if name in seen:continue
                seen.add(name)
                exact=[r for r in rows if normalize_headword(r.word).casefold()==name]
                verified=[]
                for r in exact:
                    meaning,ipa,checked=_visually_checked_overrides(r)
                    if checked:verified.append((r,meaning,ipa))
                row=None; meaning=ipa=None; checked=False
                if verified and len({(m,i) for _,m,i in verified})==1:
                    row,meaning,ipa=verified[0];checked=True
                elif len(exact)==1:row=exact[0]
                bid=next((bid for kind,bid,_ in row.parts if kind=="headword"),None) if row else None
                # Membership is anchored on the map, lexical fields on the glossary.
                source={"graph":profile["source_graph"],"page":n,"block":group[0][5]}
                item={"word":name,"meaning_vi":meaning,"ipa":ipa,
                      "source":source,"source_block_ids":[c[5] for c in group],
                      "source_status":"pdf_image_checked" if checked else "printed_bookmap_ocr",
                      "membership_status":"printed_bookmap_ocr","bookmap_page":n,
                      "bookmap_blocks":[mark[5]]+[c[5] for c in group],
                      "wordlist_page":row.page if row and bid else None,
                      "wordlist_meaning_ocr":row.meaning_ocr if row else None,
                      "wordlist_ipa_ocr":row.ipa_ocr if row else None}
                if row and bid:
                    item["glossary_source"]={"page":row.page,"block":bid,"graph":profile["source_graph"]}
                    item["glossary_blocks"]=[part[1] for part in row.parts]
                out.append(item)
            return out
    return []
