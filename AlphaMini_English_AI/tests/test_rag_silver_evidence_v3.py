from scripts.rag_silver_evidence_v3 import verified_rag_rows,GRAPH,VERIFICATION,TYPE
import json

def fake_source(tmp_path):
    sha="a"*64
    did="ds-"+sha[:16]
    path=tmp_path/"data/collections/official_sources.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"sources":[{"source_sha256":sha,"dataset_id":did,"grade":1,"volume":1}]}))
    src=tmp_path/"data/datasets"/did/"dataset.json"
    src.parent.mkdir(parents=True)
    src.write_text(json.dumps({"source_sha256":sha,"dataset_id":did,
             "pages":[{"page_number":6,"blocks":[{"block_id":"b1"}]}]}))
    return {"source":"rag_kb_source","source_sha256":sha,"document_id":did,
         "source_graph":GRAPH+sha,"source_type":TYPE,
         "verification_status":VERIFICATION,"grade":1,"volume":1,
         "unit_number":1,"unit_title":"Unit one",
         "pdf_page":6,"source_block_ids":["b1"]}

def test_rag_only_empty_kb_rows_still_yields_verified_evidence(tmp_path):
    raw=fake_source(tmp_path)
    resp={"rows":[],"evidence":[{"raw":raw}]}
    rows,meta=verified_rag_rows(resp,root=tmp_path)
    assert len(rows)==1 and rows[0]["block"]=="b1"
    assert meta["verified_rag_anchor_count"]==1
    assert resp["rows"]==[]

def test_rejects_fabricated_block_without_affecting_real_evidence(tmp_path):
    raw=fake_source(tmp_path)
    malicious={**raw,"source_block_ids":["b1","bogus"]}
    rows,meta=verified_rag_rows({"evidence":[{"raw":malicious}]},root=tmp_path)
    assert not rows and meta["rejected_rag_citations"][0]["reason"]=="BLOCK_NOT_PRESENT_ON_PAGE"

def test_rejects_invented_graph_and_source(tmp_path):
    raw=fake_source(tmp_path)
    rows,_=verified_rag_rows({"evidence":[{"raw":{**raw,"source_graph":"wrong"}}]},root=tmp_path)
    assert not rows
    rows,_=verified_rag_rows({"evidence":[{"raw":{**raw,"source_sha256":"b"*64}}]},root=tmp_path)
    assert not rows

def test_no_double_count_same_citation(tmp_path):
    raw=fake_source(tmp_path)
    rows,_=verified_rag_rows({"evidence":[{"raw":raw},{"raw":raw}]},root=tmp_path)
    assert len(rows)==1

def test_kb_evidence_cannot_masquerade_as_rag(tmp_path):
    raw=fake_source(tmp_path)
    rows,_=verified_rag_rows({"evidence":[{"raw":{**raw,"source":"kb_source"}}]},root=tmp_path)
    assert not rows
