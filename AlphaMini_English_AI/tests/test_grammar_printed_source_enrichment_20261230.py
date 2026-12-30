"""Corpus-wide physical source and runtime coverage of grammar enrichment."""
from __future__ import annotations

from collections import Counter
import copy
import json
import pytest
from pathlib import Path

from src.question_answering import source_grammar_printed_enrichment_v1 as overlay
from src.question_answering.source_grammar_structured_reader_v1 import get_unit_grammar, render_verified_structured_grammar
from src.question_answering.source_unit_core_learning_v4 import _verified_pages
from src.rag.kb_adapter import KBDataReader

ROOT=Path(__file__).resolve().parents[1]


def profile_for(record):
    return json.loads((ROOT/"data/working/unit_profiles_v1"/record["source_sha256"]/f"unit-{record['unit']:02}.json").read_text(encoding="utf8"))


def test_enrichment_corpus_and_teaching_coverage():
    data=[json.loads(line) for line in overlay.INDEX.read_text(encoding="utf8").splitlines() if line.strip()]
    reader=KBDataReader()
    counts=Counter()
    with_content=0
    with_grammar_section=0
    baseline=0
    assert len(data)==170
    for r in data:
        p=profile_for(r)
        result=overlay.read_verified_enrichment(p,reader)
        assert result is not None,r["unit_id"]
        records, anchors=result
        assert len(records)==len(r["records"])
        assert len(anchors)==len(r["grammar_section_anchors"])
        counts.update(kind for kind,_,_ in records)
        with_content+=bool(records)
        with_grammar_section+=bool(anchors)
        base=get_unit_grammar(r["grade"],r["volume"],r["unit"])
        assert base["gold_approved"] is False
        assert base["grammar_items"]
        baseline+=len(base["grammar_items"])
        if r["grade"]>=6:
            assert anchors
            assert all(item["definition"] and item["formula"] and item["usage"] and item["example"]
                       for item in base["grammar_items"])
        else:
            assert all(item["example"] and item["topic_source_evidence"] for item in base["grammar_items"])
    assert baseline==447
    assert with_grammar_section==78
    assert with_content>=63
    assert counts["PRINTED_COMMUNICATION_PATTERN"]>=111
    assert counts["PRINTED_GRAMMAR_EXAMPLE"]>=12
    assert counts["PRINTED_GRAMMAR_RULE"]>=4


def test_runtime_grade6_u7_printed_continuation_and_grade8_u2():
    for g,v,u,pages,expected in (
        (6,2,7,{"11","12"},["Each question word is used for a specific piece of information.","I like watching cartoons, but my brother likes watching sports."]),
        (8,1,2,{"22"},["For most adverbs (often with two or more syllables), we make comparative forms by adding more."]),
    ):
        base=get_unit_grammar(g,v,u)
        p=profile_for(base)
        reader=KBDataReader()
        source_rows=[{"graph":base["source_graph"],"page":str(item["pdf_page"]),
                      "block":item["source_block"],"label":item["source_text"],
                      "grade":str(g),"volume":str(v),"unit_number":str(u),
                      "source_type":"verified_source_block"} for item in base["source_evidence"]]
        text, rows=render_verified_structured_grammar(p,_verified_pages(p,source_rows,reader),f"Ngữ pháp Unit {u} lớp {g} tập {v}")
        assert all(fragment in text for fragment in expected)
        assert "Cách dùng" in text and "Cấu trúc" in text
        assert pages <= {r["page"] for r in rows}
        assert all(r["graph"]==base["source_graph"] for r in rows)
        assert overlay.render_supplement(p,f"explain specific grammar in unit {u} grade {g} only")[0]==[]
        assert overlay.render_supplement(p,f"explain the grammar in unit {u} grade {g}")[0]
        assert overlay.render_supplement(p,f"giai thich ngu phap unit {u} lop {g}")[0]


def test_tampered_proof_and_wrong_scope_fail_closed(monkeypatch):
    stat=overlay.INDEX.stat()
    index=overlay._index(stat.st_mtime_ns,stat.st_size)
    key="gs-g08-v1-u02"
    p=profile_for(index[key])
    altered=copy.deepcopy(index)
    altered[key]["records"][0]["display_text"]="This rule was fabricated."
    monkeypatch.setattr(overlay,"_index",lambda *_:altered)
    assert overlay.read_verified_enrichment(p) is None
    p["source_graph"]="urn:alphamini:kb-v3:source:"+"A"*64
    assert overlay.read_verified_enrichment(p) is None


@pytest.mark.parametrize("grade,unit,question,expected",[
    (8,2,"Explain the grammar in Unit 2 Grade 8","For most adverbs"),
    (4,16,"Giải thích chi tiết ngữ pháp Unit 16 lớp 4","What was the weather like yesterday?"),
])
def test_robot_simulator_receives_real_printed_grammar(tmp_path,monkeypatch,grade,unit,question,expected):
    from fastapi.testclient import TestClient
    from src.robot import education_client
    from src.web import routes_robot,db
    from src.web.app import app
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"robot.sqlite")
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    monkeypatch.setattr(routes_robot.s,"_education_busy",lambda _id:False)
    session=education_client.Session(require_lesson_scope=True)
    monkeypatch.setattr(routes_robot.s,"_education_session",lambda _id:session)
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as client:
        response=client.post("/api/robot/education/configure",json={
            "robot_id":"web","grade_scope":grade,"unit_scope":unit,
            "kb_enabled":True,"rag_enabled":False,"ollama_enabled":False})
        assert response.status_code==200,response.text
        reply=client.post("/api/robot/education/chat",json={
            "robot_id":"web","question":question,"speak":False})
        assert reply.status_code==200,reply.text
        result=reply.json()
        assert expected in result["answer_text"],result["answer_text"]
        if grade==4:
            assert "Giải thích để luyện tập" in result["answer_text"]
            assert "Từ vựng cần học" not in result["answer_text"]
        else:
            assert "22" in result["answer_text"]

def test_primary_92_source_grounded_explanations_and_representative_examples():
    from src.question_answering.source_primary_pedagogy_v1 import INDEX,verify_primary_pedagogy,render_primary_pedagogy
    records=[json.loads(l) for l in INDEX.read_text(encoding="utf8").splitlines()]
    assert len(records)==92 and len({r["unit_id"] for r in records})==92
    reader=KBDataReader()
    all_refs=0
    for record in records:
        p=profile_for(record)
        notes=verify_primary_pedagogy(p,reader)
        assert notes and record["gold_approved"] is False
        assert all(e and use and refs for e,use,formula,refs in notes)
        refs=[row for *_,proofs in notes for row in proofs]
        assert all(row.get("representative_example") for row in refs),record["unit_id"]
        all_refs+=len(refs)
    assert all_refs==204
    record=next(r for r in records if (r["grade"],r["volume"],r["unit"])==(4,2,16))
    p=profile_for(record)
    lines,proofs,examples=render_primary_pedagogy(p,"giai thich ngu phap unit 16 lop 4")
    assert any("thời tiết" in line for line in lines)
    assert {e for e,_ in examples}=={"What is the weather like today?","What was the weather like yesterday?"}
    assert all(row["graph"]==record["source_graph"] for row in proofs)
    assert render_primary_pedagogy(p,"giai thich chi tiet ngu phap day du unit 16 lop 4")[0]
    assert render_primary_pedagogy(p,"explain the grammar in detail in unit 16 grade 4")[0]
    assert render_primary_pedagogy(p,"chi mau cau unit 16 lop 4")[0]==[]

def test_secondary_78_all_132_topic_guidance_and_source_proofs():
    from src.question_answering.source_secondary_pedagogy_v1 import INDEX,verify_secondary_pedagogy,render_secondary_pedagogy
    records=[json.loads(l) for l in INDEX.read_text(encoding="utf8").splitlines()]
    assert len(records)==78 and len({r["unit_id"] for r in records})==78
    reader=KBDataReader()
    total=refs=0
    for record in records:
        p=profile_for(record)
        notes=verify_secondary_pedagogy(p,reader)
        assert notes and record["gold_approved"] is False
        base=get_unit_grammar(record["grade"],record["volume"],record["unit"])
        assert {obj["topic_title"] for obj,_ in notes}=={obj["title_vi"] for obj in base["grammar_items"]}
        assert all(obj["explanation_vi"] and obj["usage_vi"] and obj["common_mistake_vi"] and obj["example_authored"] for obj,_ in notes)
        refs+=sum(len(evidence) for _,evidence in notes)
        total+=len(notes)
    assert total==132 and refs==320
    record=next(r for r in records if (r["grade"],r["volume"],r["unit"])==(6,2,7))
    p=profile_for(record)
    lines,proofs=render_secondary_pedagogy(p,"giai thich ngu phap unit 7 lop 6")
    assert sum("Lỗi thường gặp" in line for line in lines)==2
    focused,focus_proofs=render_secondary_pedagogy(p,"cau ghep la gi",topic_title="Câu ghép (Compound sentences)")
    assert sum("Lỗi thường gặp" in line for line in focused)==1
    assert not any("Wh-questions" in line for line in focused)
    assert all(row["graph"]==record["source_graph"] for row in focus_proofs)
