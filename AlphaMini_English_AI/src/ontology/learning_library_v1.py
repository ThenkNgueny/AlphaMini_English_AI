"""Reviewed, isolated source library. Never writes production Fuseki.

Activation is an explicit operator decision bound to an immutable candidate
manifest and the current Dataset. A release contains all processed nonempty
source blocks and an offline E5/FTS index. Learned classes remain isolated.
"""
from __future__ import annotations
from pathlib import Path
from contextlib import closing
from datetime import datetime, timezone
import json, re, os, sqlite3, tempfile, threading, uuid, math
from rdflib import Graph, Literal, URIRef, RDF
from rdflib.namespace import XSD, OWL
from .learning_v1 import ROOT, OUT, LEARN, _sha, _json, _norm
from .learning_catalog_v1 import detail, _SHA, _RUN
from src.kb.identity_keys_v3 import validate_disk_dataset
from src.rag.e5_embedder import E5SmallEmbedder
from src.rag.hybrid_fts import _fts_query

LIB=ROOT/"data/ontology_library"
DATA=ROOT/"data/datasets"
LOCK=threading.RLock()
FILES={"ontology.ttl","shapes.ttl","source.ttl","vectors.jsonl","lexical.sqlite"}
MAX_BLOCKS=30000
MAX_TEXT=20000
def _utc():return datetime.now(timezone.utc).isoformat()
def _load(p):return json.loads(p.read_text("utf8"))
def _atomic(p,value):
    p.parent.mkdir(parents=True,exist_ok=True)
    temp=p.with_name("."+p.name+"."+uuid.uuid4().hex+".tmp")
    try:
        _json(temp,value);os.replace(temp,p)
    finally:temp.unlink(missing_ok=True)
def _check_sha(sha):
    if not isinstance(sha,str) or not _SHA.fullmatch(sha):raise ValueError("Định danh nguồn không hợp lệ.")
def _folder(sha,run,root):
    _check_sha(sha)
    if not isinstance(run,str) or not _RUN.fullmatch(run):raise ValueError("Định danh phiên bản không hợp lệ.")
    base=Path(root).resolve()
    p=(base/sha/run).resolve()
    if not p.is_relative_to(base):raise ValueError("Đường dẫn vượt phạm vi kho.")
    return p
def _block_uri(sha,bid):
    return URIRef("urn:alphamini:learning:"+sha+":block:"+bid)

def _source(sha,datasets):
    _check_sha(sha)
    p=Path(datasets)/("ds-"+sha[:16])
    keys=validate_disk_dataset(p)
    if keys.sha256!=sha:raise ValueError("SHA Dataset không khớp.")
    file=p/"dataset.json";h=_sha(file);data=_load(file)
    if _sha(file)!=h:raise ValueError("Dataset vừa thay đổi.")
    blocks={}
    for page in data["pages"]:
        for b in page["blocks"]:
            text=str(b.get("normalized_text") or "").strip()
            if not text:continue
            bid=b["block_id"]
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,160}",bid) or len(text)>MAX_TEXT:
                raise ValueError("SourceBlock vượt giới hạn định danh hoặc độ dài.")
            blocks[bid]={"block":bid,"page":page["page_number"],"text":text,
                         "content_type":str(b.get("content_type") or "other"),
                         "needs_review":bool(b.get("needs_review"))}
    if not blocks or len(blocks)>MAX_BLOCKS:raise ValueError("Số SourceBlock rỗng hoặc vượt giới hạn.")
    return file,h,data,blocks,keys

def _verify_evidence(g,sha,blocks):
    for node in g.subjects(RDF.type,LEARN.CandidateSourceBlock):
        def one(p):
            values=list(g.objects(node,p))
            if len(values)!=1:raise ValueError("SourceBlock thiếu hoặc trùng thuộc tính.")
            return str(values[0])
        bid=one(LEARN.blockId);b=blocks.get(bid)
        if not b or node!=_block_uri(sha,bid) or one(LEARN.sourceSha256)!=sha or one(LEARN.pdfPage)!=str(b["page"]) or one(LEARN.sourceText)!=b["text"]:
            raise ValueError("Bằng chứng RDF không khớp Dataset hiện hành.")
    for node in g.subjects(RDF.type,LEARN.CandidateOccurrence):
        refs=list(g.objects(node,LEARN.hasSourceEvidence))
        if not refs or any((r,RDF.type,LEARN.CandidateSourceBlock) not in g for r in refs):
            raise ValueError("Occurrence thiếu nguồn RDF.")

def activate(sha,run,reviewer,*,acknowledged,manifest_sha256,root=LIB,candidates=OUT,datasets=DATA):
    """Build an isolated release; explicit review is not a production approval."""
    if acknowledged is not True or not isinstance(reviewer,str) or not 2<=len(reviewer.strip())<=100:
        raise ValueError("Cần tên người duyệt và xác nhận đã đối chiếu nguồn/schema.")
    with LOCK:
        c=_folder(sha,run,candidates)
        before=_sha(c/"manifest.json")
        if before!=manifest_sha256:raise ValueError("Bản ứng viên đã thay đổi; mở lại để duyệt.")
        d=detail(sha,run,root=candidates,datasets_root=datasets)
        if not d["dataset_current"] or not d["base_current"] or d["status"]!="CANDIDATE_REVIEW_REQUIRED" or not d["shacl_conforms"] or not d["reasoner_checks"].get("candidate",{}).get("pass"):
            raise ValueError("Ứng viên chưa đạt kiểm định độc lập hoặc đã cũ.")
        file,digest,data,blocks,keys=_source(sha,datasets)
        manifest=_load(c/"manifest.json")
        if digest!=manifest["dataset_sha256"]:raise ValueError("Dataset đã thay đổi.")
        t=Graph().parse(c/"ontology_extension.ttl",format="turtle")
        s=Graph().parse(c/"extension_shapes.ttl",format="turtle")
        a=Graph().parse(c/"source.ttl",format="turtle")
        if list(t.objects(None,OWL.imports)):raise ValueError("Không cho phép OWL imports.")
        _verify_evidence(a,sha,blocks)
        for bid,b in blocks.items():
            node=_block_uri(sha,bid);a.add((node,RDF.type,LEARN.CandidateSourceBlock))
            for p,v,dt in [(LEARN.blockId,bid,XSD.string),(LEARN.sourceSha256,sha,XSD.string),
                           (LEARN.pdfPage,b["page"],XSD.integer),(LEARN.sourceText,b["text"],XSD.string)]:
                a.add((node,p,Literal(v,datatype=dt)))
        _verify_evidence(a,sha,blocks)
        from pyshacl import validate
        conforms,_,rep=validate(a,shacl_graph=s,ont_graph=t,meta_shacl=True,inference="none",do_owl_imports=False)
        if not conforms:raise ValueError("SHACL dữ liệu mở rộng không đạt: "+str(rep)[:500])
        # Candidate reasoner already checked every learned axiom + occurrence.
        # Added nodes assert only the checked source class and typed literals;
        # no learned relations or new logical axioms are added by activation.
        # Run the full isolated release through HermiT as well.
        from .learning_validation_v1 import hermit_check
        logic=hermit_check(t+a,t+a)
        if not logic.get("checks",{}).get("candidate",{}).get("pass"):
            raise ValueError("HermiT bản phát hành độc lập không đạt.")
        model=E5SmallEmbedder(ROOT/"data/models/semantic-e5")
        rid=uuid.uuid4().hex
        parent=Path(root)/sha;parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent,prefix=".build-") as tmp:
            p=Path(tmp)
            for name,g in [("ontology.ttl",t),("shapes.ttl",s),("source.ttl",a)]:
                g.serialize(destination=str(p/name),format="turtle")
            with (p/"vectors.jsonl").open("w",encoding="utf8") as vf, closing(sqlite3.connect(p/"lexical.sqlite")) as conn:
                conn.execute("CREATE VIRTUAL TABLE text_index USING fts5(block UNINDEXED, content)")
                rows=list(blocks.values())
                for start in range(0,len(rows),32):
                    batch=rows[start:start+32]
                    # Split long blocks into overlapping text windows rather than
                    # silently embedding only the first 1100 characters.
                    windows=[]
                    for b in batch:
                        text=b["text"]
                        windows.extend((b["block"],i,text[pos:pos+900]) for i,pos in enumerate(range(0,len(text),750)))
                        conn.execute("INSERT INTO text_index VALUES (?,?)",(b["block"],text))
                    for offset in range(0,len(windows),32):
                        part=windows[offset:offset+32]
                        vectors=model.embed([w[2] for w in part])
                        if len(vectors)!=len(part) or any(len(v)!=384 or not all(math.isfinite(x) for x in v) for v in vectors):
                            raise ValueError("Vector không hợp lệ.")
                        for (bid,i,_),v in zip(part,vectors):
                            vf.write(json.dumps({"block":bid,"window":i,"vector":v},separators=(",",":"))+"\n")
                conn.commit()
            if _sha(file)!=digest or _sha(c/"manifest.json")!=before:
                raise ValueError("Nguồn thay đổi trong lúc xây dựng.")
            # Recheck candidate artifact hashes before switching the pointer.
            detail(sha,run,root=candidates,datasets_root=datasets)
            release={"source_sha256":sha,"release_id":rid,"candidate_run":run,"candidate_manifest_sha256":before,
                     "dataset_sha256":digest,"filename":str(data.get("source_filename") or keys.dataset_id),
                     "reviewer":reviewer.strip(),"reviewed_at":_utc(),"operator_acknowledged":True,
                     "processed_pages":sorted(keys.seen_pages),"total_pages":keys.total_pages,"blocks":len(blocks),
                     "model_signature":model.model_signature,"model":model.model_id,"shacl_conforms":True,
                     "hermit":logic["checks"]["candidate"],"production_published":False,
                     "files":{n:_sha(p/n) for n in sorted(FILES)}}
            _json(p/"manifest.json",release)
            p.rename(parent/rid)
        _atomic(parent/"active.json",{"release_id":rid,"manifest_sha256":_sha(parent/rid/"manifest.json")})
        return release

def _active(sha,root,datasets):
    _check_sha(sha)
    parent=Path(root)/sha
    pointer=_load(parent/"active.json")
    p=_folder(sha,pointer["release_id"],root)
    if _sha(p/"manifest.json")!=pointer["manifest_sha256"]:raise ValueError("Manifest bản phát hành đã thay đổi.")
    m=_load(p/"manifest.json")
    if m.get("source_sha256")!=sha or m.get("release_id")!=pointer["release_id"] or m.get("production_published") is not False or not m.get("operator_acknowledged") or not m.get("hermit",{}).get("pass") or m.get("shacl_conforms") is not True:
        raise ValueError("Bản phát hành không hợp lệ.")
    if set(m.get("files",{}))!=FILES:raise ValueError("Thiếu artifact.")
    for n,h in m["files"].items():
        f=(p/n).resolve()
        if f.parent!=p or _sha(f)!=h:raise ValueError("Artifact bị thay đổi: "+n)
    file=Path(datasets)/("ds-"+sha[:16])/"dataset.json"
    if _sha(file)!=m["dataset_sha256"]:raise ValueError("Dataset đã thay đổi; cần học/duyệt lại.")
    return p,m

def active_release_id(sha, *, root=LIB, datasets=DATA):
    """Check the active release integrity without running retrieval."""
    _, manifest = _active(sha, root, datasets)
    return manifest["release_id"]


def list_active(*,root=LIB,datasets=DATA):
    result=[]
    for p in Path(root).glob("*/active.json"):
        if not _SHA.fullmatch(p.parent.name):continue
        try:
            _,m=_active(p.parent.name,root,datasets)
            from .source_domains_v1 import domain_for
            result.append({**{k:m[k] for k in ("source_sha256","release_id","filename","blocks","processed_pages","total_pages")},
                           "domain_name":domain_for(p.parent.name,datasets_root=datasets)})
        except (OSError,ValueError,KeyError,TypeError):continue
    return sorted(result,key=lambda x:x["filename"].casefold())

def deactivate(sha,release_id,*,root=LIB,datasets=DATA):
    with LOCK:
        _check_sha(sha)
        p=Path(root)/sha/"active.json"
        ptr=_load(p)
        if ptr.get("release_id")!=release_id:raise ValueError("Phiên bản đang hoạt động đã thay đổi.")
        p.unlink()
        return {"source_sha256":sha,"deactivated":True,"release_id":release_id}

def ask(sha,question,*,kb=True,rag=True,root=LIB,datasets=DATA):
    if not isinstance(question,str) or not 1<=len(question.strip())<=3000:raise ValueError("Câu hỏi không hợp lệ.")
    if not kb and not rag:raise ValueError("Bật ít nhất KB hoặc RAG.")
    p,m=_active(sha,root,datasets)
    file,digest,_,blocks,_=_source(sha,datasets)
    if digest!=m["dataset_sha256"]:raise ValueError("Dataset thay đổi.")
    quoted=re.findall(r'["“]([^"”]{1,120})["”]',question)
    exact=[_norm(t) for t in quoted if _norm(t)]
    tokens=list(dict.fromkeys(re.findall(r'"([^"]+)"',_fts_query(question))))[:7]
    def match(text,terms):
        normalized=" "+_norm(text)+" "
        return sum((" "+_norm(t)+" ") in normalized for t in terms)
    def allowed(b):
        return not exact or match(b["text"],exact)==len(exact)
    k_rank=[];r_rank=[];query=None
    if kb:
        graph=Graph().parse(p/"source.ttl",format="turtle")
        _verify_evidence(graph,sha,blocks)
        query="""PREFIX learn: <https://alphamini.edu.vn/ontology/learning/v1#>
SELECT ?id ?page ?text ?label WHERE {
 ?b a learn:CandidateSourceBlock ; learn:blockId ?id ; learn:pdfPage ?page ; learn:sourceText ?text .
 OPTIONAL { ?o learn:hasSourceEvidence ?b ; learn:observedLabel ?label . }
}"""
        ranked={}
        for row in graph.query(query):
            bid=str(row.id);b=blocks.get(bid)
            if not b or not allowed(b):continue
            score=match(b["text"],exact or tokens)+2*match(str(row.label or ""),exact or tokens)
            if score:ranked[bid]=max(ranked.get(bid,0),score)
        k_rank=sorted(ranked,key=lambda i:(-ranked[i],blocks[i]["page"],i))[:35]
    if rag:
        model=E5SmallEmbedder(ROOT/"data/models/semantic-e5")
        if model.model_signature!=m["model_signature"]:raise ValueError("Model E5 đã thay đổi; cần xây dựng lại kho.")
        q=model.embed_query([question])[0];dense={}
        with (p/"vectors.jsonl").open(encoding="utf8") as f:
            for line in f:
                item=json.loads(line);bid=item["block"]
                if bid not in blocks or len(item["vector"])!=384:raise ValueError("Vector không khớp nguồn.")
                if allowed(blocks[bid]):
                    score=sum(a*b for a,b in zip(q,item["vector"]))
                    dense[bid]=max(dense.get(bid,-1),score)
        lex=[]
        expr=_fts_query(question)
        if expr:
            with closing(sqlite3.connect((p/"lexical.sqlite").as_uri()+"?mode=ro",uri=True)) as con:
                lex=[bid for bid, in con.execute("SELECT block FROM text_index WHERE text_index MATCH ? ORDER BY bm25(text_index) LIMIT 100",(expr,)) if bid in blocks and allowed(blocks[bid])]
        # Dense threshold is heuristic, not a semantic answer confidence.
        ranks={}
        for ids in (sorted((b for b in dense if dense[b]>=.72),key=lambda b:-dense[b])[:35],lex[:35]):
            for i,b in enumerate(ids,1):ranks[b]=ranks.get(b,0)+1/(50+i)
        r_rank=sorted(ranks,key=lambda b:-ranks[b])
    scores={}
    for ids in (k_rank,r_rank):
        for i,b in enumerate(ids,1):scores[b]=scores.get(b,0)+1/(50+i)
    result=[]
    for bid in sorted(scores,key=lambda b:(-scores[b],blocks[b]["page"],b))[:5]:
        result.append({**blocks[bid],"source_sha256":sha,"release_id":m["release_id"],
                       "kb_match":bid in k_rank,"rag_match":bid in r_rank})
    if _sha(file)!=digest:raise ValueError("Dataset thay đổi trong lúc truy xuất.")
    # Fail if the selected release has been replaced or disabled during retrieval.
    _,current=_active(sha,root,datasets)
    if current["release_id"]!=m["release_id"]:raise ValueError("Kho vừa thay đổi; vui lòng hỏi lại.")
    from .source_domains_v1 import domain_for
    return {"domain_name":domain_for(sha,datasets_root=datasets),"filename":m["filename"],"source_sha256":sha,"release_id":m["release_id"],
            "rows":result,"sparql_query":query,"kb_count":len(k_rank),"rag_count":len(r_rank),
            "processed_pages":m["processed_pages"],"total_pages":m["total_pages"]}
