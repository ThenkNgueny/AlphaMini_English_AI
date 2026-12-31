"""Source-bound part-of-speech annotations; never invent a printed label."""
import json,re
from functools import lru_cache
from pathlib import Path
from .coursework_content_enrichment_v1 import _source_pdf_ok

PATH=Path(__file__).resolve().parents[2]/"data/reviewed/wordlist_pos_review_v1.json"
NAMES={"n":"danh từ","v":"động từ","adj":"tính từ","adi":"tính từ",
       "adv":"trạng từ","prep":"giới từ","pre":"giới từ","pron":"đại từ","det":"từ hạn định",
       "conj":"liên từ","con":"liên từ","interj":"thán từ","phr v":"cụm động từ",
       "phrasal v":"cụm động từ","np":"cụm danh từ","vp":"cụm động từ"}
UNKNOWN="từ loại chưa đọc rõ từ nguồn"
@lru_cache(maxsize=2)
def _reviews(stamp):
    data=json.loads(PATH.read_text("utf8"))
    return {r["block"]:r for r in data.get("records",[]) if data.get("schema")==1}

def pos_labels(refs):
    found={}
    reviewed=_reviews(PATH.stat().st_mtime_ns) if PATH.is_file() else {}
    def add(word,pos):found.setdefault(str(word).strip().casefold(),set()).add(pos)
    for r in refs:
        if not isinstance(r,dict):continue
        label=str(r.get("label") or r.get("display_label") or "")
        m=re.fullmatch(r"(.{1,80}?)\s*\(([A-Za-z, /.-]+)\)\.?",label)
        if m:
            tags=[t.strip().casefold().rstrip(".") for t in re.split(r"[,/]",m[2])]
            if tags and all(t in NAMES for t in tags):add(m[1],", ".join(dict.fromkeys(NAMES[t] for t in tags)))
        row=reviewed.get(r.get("block"))
        if row and row["origin"] in {"MODEL_VISUAL_PDF_POS_NOT_HUMAN_GOLD","MODEL_EDUCATIONAL_POS_SUPPLEMENT_NOT_PRINTED"}:
            sha=row["source_sha256"]
            if (r.get("graph")=="urn:alphamini:kb-v3:source:"+sha and str(r.get("page"))==str(row["page"])
                and label==row["raw_label"] and _source_pdf_ok(sha)):
                add(row["word"],row["pos"])
    return {word:next(iter(values)) for word,values in found.items() if len(values)==1}

def annotate_wordlist(text,refs):
    labels=pos_labels(refs)
    def annotate(m):
        word=m[1]
        pos=labels.get(word.casefold())
        return f"- **{word}**"+(f" ({pos})" if pos else "")
    return re.sub(r"(?m)^- \*\*([^*]+)\*\*",annotate,text)

def refresh_old_unknown(answer,evidence):
    # Saved answers remain intact. Old projected Wordlist placeholders may
    # be replaced only with evidence from the same saved answer.
    refs=[]
    for ev in evidence or []:
        raw=ev.get("raw") if isinstance(ev,dict) else None
        if not isinstance(raw,dict):continue
        if raw.get("source_type")=="kb_canonical_source_block":
            nested=raw.get("unit_vocab_row")
            if isinstance(nested,dict):refs.append(nested)
            elif len(raw.get("source_block_ids") or [])==1:
                refs.append(dict(graph=raw.get("source_graph"),page=raw.get("pdf_page"),block=raw["source_block_ids"][0],label=raw.get("excerpt")))
        else:refs.append(raw)
    labels=pos_labels(refs)
    def replace(m):
        pos=labels.get(m[1].casefold())
        return f"- **{m[1]}**"+(f" ({pos})" if pos else "")
    return re.sub(r"(?m)^- \*\*([^*]+)\*\* \(từ loại chưa đọc rõ từ nguồn\)",replace,answer)
