"""Source-scoped exercise-to-TXT links. Never infer from page or sequence alone."""
from collections import defaultdict
from functools import lru_cache
import json
import re
from src.audio_transcripts.library import CATALOG, catalog, verified_transcript
from src.audio_transcripts.verified_catalog import PROVENANCE, provenance, by_id
from src.data_source import source_dataset_path
from .coursework_index_v1 import cells, book_index, GRAPH

def _compact(s):
    return re.sub(r"[^a-z0-9]", "", str(s).casefold())

def _scope(item, proof):
    if any(item.get(k)!=proof.get(k) for k in ("grade","volume")):
        return False
    if item.get("graph")!=proof.get("source_graph") or item.get("page")!=proof.get("pdf_page"):
        return False
    kind=proof.get("section_kind"); num=proof.get("section_number")
    if kind=="unit":
        return item.get("section")=="unit" and item.get("unit")==num
    if kind=="review":
        return item.get("section") in ("review","selfcheck") and item.get("section_id")==f"{item['section']}-{num}"
    return False

def _audio_instruction(row):
    label=_compact(row.get("label",""))
    return "audio" in row.get("missing",[]) and label not in ("listening","listeningpractice","pronunciation","audio")

def _anchored(row, marker, cellmap):
    """A printed label immediately adjacent to the instruction, not a page hint."""
    blocks=[cellmap.get(b["block"]) for b in row.get("instruction_blocks",[])]
    if not blocks: blocks=[cellmap.get(row.get("block"))]
    for head in (c for c in blocks if c is not None):
        h=max(1, head.bottom-head.y)
        if abs(marker.y-head.y)<=.45*h and head.x<=marker.x and -.25*(head.right-head.x)<=marker.x-head.right<=3*h:
            return True
    return False

def _match(entry, proof, page, rows):
    if any(entry.get(k)!=proof.get(k) for k in ("grade","section_kind","section_number","track_number")):
        return None
    if not proof.get("source_graph") or proof.get("source_sha256")!=proof["source_graph"].rsplit(":",1)[-1]:
        return None
    cellmap={c.id:c for c in cells(page)}
    marker=cellmap.get(proof.get("source_block_id"))
    if marker is None:return None
    candidates=[r for r in rows if _scope(r,proof) and _audio_instruction(r)]
    kind=proof.get("status")
    if kind=="PDF_TRACK_AND_SECTION_ANCHORED":
        num=cellmap.get(proof.get("source_number_block_id"))
        printed=_compact(marker.text)
        if printed!=f"track{entry['track_number']}" and not (printed=="track" and num is not None and _compact(num.text)==str(entry["track_number"])):
            return None
        matched=[r for r in candidates if _anchored(r,marker,cellmap)]
        basis="printed_track_adjacent_instruction"
    elif kind=="PDF_ACTIVITY_TEXT_ALIGNED_TRACK_UNVERIFIED":
        matched=[r for r in candidates if marker.id==r["block"] or marker.id in {b["block"] for b in r.get("instruction_blocks",[])}]
        if not matched:
            owners=[r for r in rows if marker.id in {b["block"] for b in r.get("content_blocks",[])}]
            if len(owners)==1 and owners[0] in candidates and len(_compact(marker.text))>=32:
                matched=owners
        basis="distinctive_activity_text_exact_block"
    else:return None
    if len(matched)!=1:return None
    r=matched[0]
    return {"graph":r["graph"],"grade":r["grade"],"volume":r["volume"],"page":r["page"],"section_id":r["section_id"],"exercise_block":r["block"],"exercise_number":r.get("number"),"track_id":entry["id"],"track_number":entry["track_number"],"transcript_sha256":entry["sha256"],"source_block_id":marker.id,"source_number_block_id":proof.get("source_number_block_id"),"basis":basis,"printed_track_verified":kind=="PDF_TRACK_AND_SECTION_ANCHORED","transcript_content_verified":False}


def build_links(dataset, rows, entries):
    by_page=defaultdict(list)
    for row in rows:by_page[row["page"]].append(row)
    pages={int(p["page_number"]):p for p in dataset["pages"]}
    links=defaultdict(list)
    for entry,proof in entries:
        if proof.get("source_sha256")!=dataset.get("source_sha256"):continue
        page=pages.get(proof.get("pdf_page"))
        if page is None:continue
        link=_match(entry,proof,page,by_page[proof["pdf_page"]])
        if link:links[link["exercise_block"]].append(link)
    return {block:values[0] for block,values in links.items() if len(values)==1}

@lru_cache(maxsize=20)
def _load(graph, dataset_stamp, catalog_stamp, provenance_stamp, index_stamp):
    ds=json.loads(source_dataset_path(graph.rsplit(":",1)[-1]).read_text(encoding="utf8"))
    entries=[]
    for entry in catalog():
        proof=provenance(entry)
        if proof.get("source_graph")==graph:entries.append((entry,proof))
    rows=book_index(graph)["items"]
    existing=build_links(ds,rows,entries)
    if rows:
        candidates=[(e,provenance(e)) for e in catalog() if e["grade"]==rows[0]["grade"]]
        existing.update(recover_explicit_links(ds,rows,candidates,existing,_unique_scopes_for_graph(graph,rows)))
    return existing

def links_for_book(graph):
    if not re.fullmatch(GRAPH+r"[0-9a-f]{64}",graph):raise ValueError("untrusted graph")
    path=source_dataset_path(graph.rsplit(":",1)[-1])
    from pathlib import Path
    base=Path(__file__).resolve().parents[2]/"data/working/unit_profiles_v1"/graph.rsplit(":",1)[-1]
    stamps=tuple((p.name,p.stat().st_mtime_ns) for p in sorted(base.glob("unit-*.json")))
    return _load(graph,path.stat().st_mtime_ns,CATALOG.stat().st_mtime_ns,PROVENANCE.stat().st_mtime_ns,stamps)

def audio_link_for_item(item):
    """Return a uniquely scoped immutable source reference; validate TXT hash."""
    block=item.get("block") or next((b["block"] for b in item.get("instruction_blocks",[])),None)
    value=links_for_book(item["graph"]).get(block)
    if not value or any(value[k]!=item.get(k) for k in ("graph","grade","volume","page","section_id")):
        return None
    entry=by_id(value["track_id"])
    if not entry or entry["sha256"]!=value["transcript_sha256"]:return None
    try:verified_transcript(entry)
    except (OSError,ValueError,UnicodeDecodeError):return None
    return dict(value)

def enrich_audio(row):
    """Safe enrichment; does not modify missing flags or imply transcript accuracy."""
    try:link=audio_link_for_item(row)
    except (OSError,ValueError,KeyError,TypeError):link=None
    return dict(row,audio_links=[link] if link else [])

def _explicit_printed_markers(page):
    """An OCR Track icon with explicit number, never a bare trailing numeral."""
    cs=cells(page)
    for marker in cs:
        text=marker.text.strip()
        m=re.fullmatch(r"track\s*0*(\d{1,3})",text,re.I)
        if m:
            yield int(m[1]),marker,marker
            continue
        if text.casefold()!="track": continue
        h=max(1,marker.bottom-marker.y);w=max(1,marker.right-marker.x)
        possible=[]
        for num in cs:
            if not re.fullmatch(r"0*\d{1,3}",num.text.strip()):continue
            # Printed number stacked inside the icon, often overlaps label
            # OCR bounding box by a few pixels. Require center + horizontal
            # overlap; no number just somewhere on the task page.
            if not marker.y+.1*h<=num.y<=marker.bottom+1.0*h:continue
            if abs((num.x+num.right-marker.x-marker.right)/2)>.5*w:continue
            if min(num.right,marker.right)-max(num.x,marker.x)<=0:continue
            possible.append(num)
        if len(possible)==1:
            yield int(possible[0].text.strip()),marker,possible[0]

def _scope_key(row):
    kind=row.get("section")
    if kind=="unit":return "unit",row.get("unit")
    if kind in ("review","selfcheck"):
        m=re.fullmatch(r"(?:review|selfcheck)-(\d+)",row.get("section_id",""))
        if m:return "review",int(m[1])
    return None

def recover_explicit_links(dataset, rows, candidates, existing, unique_scopes):
    """Secondary pass using explicit icon geometry for previously unverified TXT."""
    used_track={r["track_id"] for r in existing.values()}
    by_key=defaultdict(list)
    key_counts=defaultdict(int)
    for entry,_ in candidates:
        key_counts[(entry["grade"],entry["section_kind"],entry["section_number"],entry["track_number"])]+=1
    for entry,proof in candidates:
        if proof.get("status")!="UNVERIFIED_PDF_TRACK" or entry["id"] in used_track:continue
        if proof.get("section_correction"):continue
        by_key[(entry["grade"],entry["section_kind"],entry["section_number"],entry["track_number"])].append(entry)
    pgs=defaultdict(list)
    for row in rows:
        if _audio_instruction(row) and _scope_key(row) in unique_scopes:
            pgs[row["page"]].append(row)
    found=defaultdict(list)
    for page in dataset["pages"]:
        pg=int(page["page_number"])
        if pg not in pgs:continue
        cellmap={c.id:c for c in cells(page)}
        for n,marker,num in _explicit_printed_markers(page):
            matching=[r for r in pgs[pg] if _anchored(r,marker,cellmap)]
            if len(matching)!=1:continue
            r=matching[0];kind,ordinal=_scope_key(r)
            if r["block"] in existing:continue
            match=by_key[(r["grade"],kind,ordinal,n)]
            if len(match)!=1 or key_counts[(r["grade"],kind,ordinal,n)]!=1:continue
            e=match[0]
            if not 1<=n<=299:continue
            try:verified_transcript(e)
            except (OSError,ValueError,UnicodeDecodeError):continue
            found[r["block"]].append({"graph":r["graph"],"grade":r["grade"],"volume":r["volume"],"page":r["page"],
                "section_id":r["section_id"],"exercise_block":r["block"],"exercise_number":r.get("number"),
                "track_id":e["id"],"track_number":n,"transcript_sha256":e["sha256"],"source_block_id":marker.id,
                "source_number_block_id":num.id,"basis":"printed_track_icon_geometry_recovered",
                "printed_track_verified":True,"transcript_content_verified":False})
    track_counts=defaultdict(int)
    for refs in found.values():
        for ref in refs:track_counts[ref["track_id"]]+=1
    return {block:refs[0] for block,refs in found.items() if len(refs)==1 and track_counts[refs[0]["track_id"]]==1}

def _unique_scopes_for_graph(graph, rows):
    if not rows:return set()
    from src.ingestion.grade_collections import runtime_collections
    grade=rows[0]["grade"]
    owners=defaultdict(set)
    for group in runtime_collections()["collections"]:
        if group["grade"]!=grade:continue
        for child in group["children"]:
            if child.get("status")!="COMPLETE":continue
            other=GRAPH+child["source_sha256"]
            for r in rows if other==graph else book_index(other)["items"]:
                k=_scope_key(r)
                if k:owners[k].add(other)
    return {key for key,graphs in owners.items() if graphs=={graph}}
