import json
from copy import deepcopy
from pathlib import Path
from src.question_answering.coursework_content_enrichment_v1 import (
    enrich_content,is_section_heading,anchor,PATH,VISUAL,
)
from src.question_answering.coursework_index_v1 import book_index
import pytest

def test_section_headings_are_not_exercises():
    for text in ("Reading","LISTENING","LOOKINGBACK","Looking Back","A Closer Look 1","Skills 2"):
        assert is_section_heading({"label":text})
    for text in ("Read and match.","Listen and circle.","Write the answers.","Let's play.","Look back at the text."):
        assert not is_section_heading({"label":text})

def test_enrichment_preserves_complete_rows_and_wrong_graph():
    row={"label":"Read and match.","graph":"unknown","content_lines":["original"],"missing":[]}
    assert enrich_content(row)==row
    assert enrich_content({"graph":"bad","missing":["task_content"],"label":"test"})=={"graph":"bad","missing":["task_content"],"label":"test"}

@pytest.fixture(scope="module")
def real_rows():
    if not PATH.is_file():pytest.skip("Local source-bound visual overlay not installed")
    records=json.loads(PATH.read_text(encoding="utf8"))["records"]
    by={}
    for r in records.values():
        if r["graph"] not in by:
            try:by[r["graph"]]=book_index(r["graph"])["items"]
            except OSError:pytest.skip("Local registered datasets not installed")
    raw={anchor(r):r for items in by.values() for r in items}
    return records,by,raw

def test_all_visual_records_read_back_and_keep_scope(real_rows):
    records,by,raw=real_rows
    seen=0
    for key,record in records.items():
        r=raw[key]; before=deepcopy(r);calls=[]
        def proof(g,b,t,p):
            calls.append((g,b,t,p));return True
        out=enrich_content(r,proof,peers=by[r["graph"]])
        assert out["content_provenance"]==VISUAL,(key,r["label"],r["missing"])
        assert "task_content" not in out["missing"]
        assert set(r["missing"])-({"task_content","layout_unverified"} if record.get("grid_only_verified") else {"task_content","ocr_spacing","ocr_instruction"} if record.get("open_prompt_verified") else {"task_content"})<=set(out["missing"])
        assert out["answer_key_verified"] is False
        assert r==before
        assert all(out[k]==r[k] for k in ("graph","grade","volume","unit","section","page","block"))
        assert calls and all(g==r["graph"] and p==r["page"] and t.strip() for g,b,t,p in calls)
        assert set(b for g,b,t,p in calls)=={b["block"] for b in [*out["instruction_blocks"],*out["content_blocks"]]}
        assert (out["content_lines"] or out.get("open_prompt_verified")) and out["original_label"]==r["label"]
        seen+=1
    assert seen>=30

def test_recovery_rejects_bad_source_readback_and_cross_scope(real_rows):
    records,by,raw=real_rows
    r=raw[next(iter(records))]
    assert enrich_content(r,lambda *_:False,peers=[])==r
    wrong=dict(r,grade=99)
    assert enrich_content(wrong,lambda *_:True,peers=[])==wrong

def test_visual_blanks_writing_scope_and_audio_flags(real_rows):
    records,by,raw=real_rows
    outputs=[enrich_content(raw[k],peers=by[r["graph"]]) for k,r in records.items()]
    matched=[r for r in outputs if r["grade"]==6 and r["page"]==58 and "Write a / an" in r["label"]]
    assert len(matched)==1 and len(matched[0]["content_lines"])==5
    assert all("___" in line for line in matched[0]["content_lines"])
    audio=[r for r in outputs if r["label"].startswith("Listen")]
    assert audio and all("audio" in r["missing"] for r in audio)
    writing=[r for r in outputs if r["grade"]==5 and r["page"]==24]
    assert len(writing)==1
    assert all("class party" not in x for x in writing[0]["content_lines"])

def test_actual_now_i_can_not_an_exercise(real_rows):
    from src.question_answering.coursework_content_enrichment_v1 import is_learning_outcome
    records,by,raw=real_rows
    items=next(rows for rows in by.values() if rows and rows[0]["grade"]==8)
    matches=[r for r in items if r["page"]==60 and "read about a local festival" in r.get("label","")]
    assert len(matches)==1 and is_learning_outcome(matches[0])
    assert not is_learning_outcome(matches[0],lambda *_:False)
    assert not is_learning_outcome(dict(matches[0],page=61))
    for r in items:
        if r["page"]==60 and r.get("label","").startswith("Work in"):
            assert not is_learning_outcome(r)

def test_second_batch_is_self_contained_text_only(real_rows):
    from src.question_answering.coursework_enrichment_v1 import text_candidate_row
    records,by,raw=real_rows
    added=[(k,v) for k,v in records.items() if v.get("text_only_batch")=="20261230"]
    assert len(added)==13
    excluded={"audio","image","possible_image","referenced_context","partner","task_content"}
    for key,record in added:
        row=raw[key]
        result=text_candidate_row(row)
        assert result and result["content_provenance"]==VISUAL,(key,row["label"])
        assert not set(result["missing"])&excluded
        assert result["answer_key_verified"] is False
        assert result["content_lines"]==record["visual_lines"]
        assert set(b["block"] for b in result["content_blocks"])==set(b["block"] for b in record["content_blocks"])
    row=next(raw[k] for k,v in added if v["grade"]==3 and v["page"]==67)
    result=text_candidate_row(row)
    assert "school bag" in " ".join(result["content_lines"])
    assert not any("Project" in line for line in result["content_lines"])

def test_five_grid_overrides_require_original_body_and_source_proof(real_rows):
    from src.question_answering.coursework_enrichment_v1 import text_candidate_row
    records,by,raw=real_rows
    grids=[(k,v) for k,v in records.items() if v.get("grid_only_verified")]
    assert len(grids)==5
    for key,record in grids:
        row=raw[key]
        result=text_candidate_row(row)
        assert result and result["grid_only_verified"]
        assert result["content_lines"]==record["visual_lines"]
        assert result["original_content_blocks"]==row["content_blocks"]
        assert result["original_content_lines"]==row["content_lines"]
        assert "layout_unverified" not in result["missing"]
        assert result["answer_key_verified"] is False
        assert enrich_content(row,lambda *_:False)==row
        corrupt=deepcopy(row)
        corrupt["content_blocks"][0]["text"]+=" altered"
        assert enrich_content(corrupt)==corrupt
        wrong=dict(row,page=row["page"]+1)
        assert enrich_content(wrong)==wrong

def test_text_scope_audit_records_all_85_source_bound_rows():
    from src.question_answering.coursework_content_enrichment_v1 import ROOT
    p=ROOT/"data/reviewed/coursework_text_scope_adjudication_20261230.json"
    if not p.is_file():pytest.skip("Local source reviewed classification absent")
    d=json.loads(p.read_text(encoding="utf8"))
    assert len(d["records"])==87
    assert d["counts"]=={"RECOVERED_TEXT_LAYOUT":13,"NOT_INDEPENDENT_EXERCISE_VISUAL_REVIEW":24,
                       "EXCLUDED_IMAGE_DEPENDENT":14,"EXCLUDED_OPEN_PARTNER_OR_PROJECT":27,
                       "REQUIRES_ADDITIONAL_SOURCE_CONTEXT":7,"RECOVERED_OPEN_WRITTEN_PROMPT":2}
    assert all(r["anchor"]==k and r["human_gold"] is False and r["runtime_suppression"] is False and r["instruction_blocks"][0]["block"]==k for k,r in d["records"].items())

def test_two_open_writing_prompts_have_no_synthetic_content(real_rows):
    records,by,raw=real_rows
    selected=[(k,v) for k,v in records.items() if v.get("open_prompt_verified")]
    assert len(selected)==2
    for k,record in selected:
        row=raw[k]
        out=enrich_content(row,lambda *_:True)
        assert out["open_prompt_verified"] is True
        assert out["label"]==record["visual_label"]
        assert out["answer_key_verified"] is False and not out["missing"]
        assert enrich_content(row,lambda *_:False)==row
        altered=deepcopy(row);altered["instruction_blocks"][0]["text"]+=" altered"
        assert enrich_content(altered)==altered
        if out["grade"]==8:
            assert len(out["content_lines"])==4 and out["content_blocks"]
        else:
            assert out["grade"]==10 and out["content_lines"]==[] and out["content_blocks"]==[]
