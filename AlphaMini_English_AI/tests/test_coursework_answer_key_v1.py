import json
from pathlib import Path
from src.question_answering.coursework_answer_key_v1 import answer_key,KEY_PATH
from src.question_answering.coursework_index_v1 import book_index
from src.question_answering.coursework_layout_v2 import extract_review_tasks

def test_all_curated_answers_have_exact_source_and_scope():
    records=json.loads(KEY_PATH.read_text(encoding="utf8"))["keys"]
    assert len(records)==461
    total=0
    for graph in {k["graph"] for k in records}:
        indexed=book_index(graph)
        rows={(r["page"],r["block"]):r for r in indexed["items"]}
        for k in records:
            if k["graph"]!=graph:continue
            row=rows[(k["page"],k["block"])]
            key=answer_key(row)
            assert key and key["official"] is False and key["evidence"] and key["answers"]==k["answers"]
            assert all(e["graph"]==row["graph"] and e["page"]==row["page"] and e["grade"]==row["grade"] and e["volume"]==row["volume"] for e in key["evidence"])
            total+=len(key["answers"])
    assert total==1993

def test_no_cross_scope_or_unsupported_answer():
    k=json.loads(KEY_PATH.read_text(encoding="utf8"))["keys"][0]
    row=next(r for r in book_index(k["graph"])["items"] if r["block"]==k["block"])
    assert answer_key(row)
    for patch in ({"grade":12},{"volume":9},{"unit":999},{"block":"unknown"},{"page":999},{"section":"unknown"},{"graph":"urn:bad"}):
        assert answer_key(dict(row,**patch)) is None
    assert answer_key({"graph":k["graph"],"page":k["page"]}) is None

def test_structured_review_identity_uses_instruction_block():
    keys=json.loads(KEY_PATH.read_text(encoding="utf8"))["keys"]
    sample=next(k for k in keys if k["section"]=="review")
    item=next(r for r in book_index(sample["graph"])["items"] if r["block"]==sample["block"])
    structured=dict(item);structured.pop("block")
    assert answer_key(structured)==answer_key(item)


def test_real_grade4_pdf35_answer_and_stale_proof(monkeypatch):
    from src.rag.kb_adapter import KBDataReader
    from src.question_answering import coursework_answer_key_v1 as module
    book=KBDataReader().registered_source(4,1)
    graph="urn:alphamini:kb-v3:source:"+book.source_sha256
    row=next(r for r in book_index(graph)["items"] if r["page"]==35 and r["label"].casefold()=="read and circle.")
    expected=["b. Britain","a. March","a. chips","b. lemonade"]
    result=module.answer_key(row)
    assert [x["answer"] for x in result["answers"]]==expected
    proof=module._source(row)
    monkeypatch.setattr(module,"_source",lambda r:dict(proof,**{row["block"]:"changed text"}))
    assert module.answer_key(row) is None

def test_all_reference_blocks_exactly_validated():
    records=json.loads(KEY_PATH.read_text(encoding="utf8"))["keys"]
    refs=[k for k in records if k.get("reference_resolved")]
    assert len(refs)==5
    for k in refs:
        row=next(r for r in book_index(k["graph"])["items"] if r["block"]==k["block"])
        result=answer_key(row)
        assert result["reference_resolved"] is True
        assert result["reference_blocks"]
        assert all(e in result["evidence"] for e in result["reference_blocks"])

def test_wordsearch_visual_grid_coordinates_and_overlay_guard(monkeypatch):
    from src.question_answering import coursework_answer_key_v1 as module
    from src.question_answering import coursework_content_enrichment_v1 as overlay
    records=json.loads(KEY_PATH.read_text(encoding="utf8"))["keys"]
    grids=[k for k in records if k.get("visual_source")]
    assert len(grids)==5
    for k in grids:
        row=next(r for r in book_index(k["graph"])["items"] if r["block"]==k["block"])
        raw_result=answer_key(row)
        assert raw_result["visual_source"]["grid"]
        assert len(raw_result["answers"])==8
        for a in raw_result["answers"]:
            assert module._grid_matches(raw_result["visual_source"]["grid"],a["word"])=={tuple(p) for p in a["positions"]}
        enriched=overlay.enrich_content(row)
        assert answer_key(enriched)==raw_result
    sun=next(k for k in grids if k["grade"]==1 and k["page"]==56)
    assert len(next(a["positions"] for a in sun["answers"] if a["word"]=="sun"))==2
    real=overlay.enrich_content
    monkeypatch.setattr(overlay,"enrich_content",lambda r:dict(real(r), content_page_render_sha256="0"*64))
    assert answer_key(row) is None

def test_catalog_classifications_and_continuations():
    from collections import Counter
    from src.question_answering.coursework_answer_key_v1 import CLASSIFICATION_PATH,classify_text_answer
    d=json.loads(CLASSIFICATION_PATH.read_text(encoding="utf8"))
    assert len(d["records"])==116
    counts=Counter()
    for item in d["records"]:
        row=next(r for r in book_index(item["graph"])["items"] if r["block"]==item["block"])
        result=classify_text_answer(row)
        assert result and result["status"]==item["status"]
        assert result["instruction_evidence"] and all(b["page"]==row["page"] for b in result["instruction_evidence"])
        assert classify_text_answer(dict(row,volume=999)) is None
        counts[result["status"]]+=1
    assert counts["open_written_response"]==54
    assert counts["open_nonunique_text"]==3
    records=json.loads(KEY_PATH.read_text(encoding="utf8"))["keys"]
    cont=[k for k in records if k.get("continuation_blocks")]
    assert len(cont)==9
    for k in cont:
        row=next(r for r in book_index(k["graph"])["items"] if r["block"]==k["block"])
        result=answer_key(row)
        assert result["status"]=="source_derived"
        assert result["continuation_blocks"] and all(b in result["evidence"] for b in result["continuation_blocks"])
        assert [a["number"] for a in result["answers"]]==list(range(1,len(result["answers"])+1))

def test_recovered_visual_text_and_alias_integrity(monkeypatch):
    from src.question_answering import coursework_content_enrichment_v1 as overlay
    records=json.loads(KEY_PATH.read_text(encoding="utf8"))["keys"]
    layouts=[k for k in records if k.get("visual_layout")]
    assert len(layouts)==16
    for k in layouts:
        row=next(r for r in book_index(k["graph"])["items"] if r["block"]==k["block"])
        result=answer_key(row)
        assert result and result["visual_layout"]
        if k.get("source_alias_of"):
            assert result["source_alias_of"]==k["source_alias_of"]
    names=next(k for k in layouts if k["grade"]==3 and k["page"]==25)
    row=next(r for r in book_index(names["graph"])["items"] if r["block"]==names["block"])
    assert {a["word"] for a in answer_key(row)["answers"]}=={"Mary","Lucy","Mai","Bill","Linh","Nam"}
    real=overlay.enrich_content
    monkeypatch.setattr(overlay,"enrich_content",lambda r:dict(real(r),content_page_render_sha256="0"*64))
    assert answer_key(row) is None
