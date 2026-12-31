from copy import deepcopy
from src.question_answering.coursework_audio_link_v1 import build_links, enrich_audio,links_for_book
from src.question_answering.coursework_index_v1 import book_index
from src.question_answering.coursework_layout_v2 import extract_review_tasks
from src.rag.kb_adapter import KBDataReader
from src.audio_transcripts.verified_catalog import open_track

SHA="a"*64
GRAPH="urn:alphamini:kb-v3:source:"+SHA

def block(name, text, x,y,w,h):
    return dict(block_id=name,normalized_text=text,bbox=[x,y,x+w,y,x+w,y+h,x,y+h])

def fixture():
    pg={"page_number":10,"blocks":[
        block("exercise-a","Listen and check.",10,20,120,20),
        block("track","Track",140,20,30,10),
        block("track-number","7",150,32,8,8),
        block("exercise-b","Listen and repeat.",10,100,120,20),
    ]}
    entry=dict(grade=3,section_kind="unit",section_number=2,track_number=7,id="test",sha256="b"*64)
    proof=dict(entry,volume=1,source_sha256=SHA,source_graph=GRAPH,pdf_page=10,
        status="PDF_TRACK_AND_SECTION_ANCHORED",source_block_id="track",source_number_block_id="track-number")
    def row(name):
        return dict(graph=GRAPH,grade=3,volume=1,page=10,section="unit",section_id="unit-2",unit=2,
            number=1,label="Listen and check.",missing=["audio"],block=name,
            content_blocks=[],instruction_blocks=[{"block":name}])
    return {"source_sha256":SHA,"pages":[pg]},[row("exercise-a"),row("exercise-b")],[(entry,proof)]

def test_printed_exact_scoping():
    ds,rows,entries=fixture()
    index=build_links(ds,rows,entries)
    assert list(index)==["exercise-a"]
    assert index["exercise-a"]["printed_track_verified"] is True
    assert index["exercise-a"]["transcript_content_verified"] is False
    assert len(build_links(ds,[dict(rows[0],grade=4),rows[1]],entries))==0
    assert not build_links(ds,[dict(rows[0],unit=3),rows[1]],entries)
    assert not build_links(ds,[dict(rows[0],volume=2),rows[1]],entries)
    assert not build_links(ds,[dict(rows[0],graph=GRAPH+"1"),rows[1]],entries)
    assert not build_links(ds,[dict(rows[0],page=11),rows[1]],entries)

def test_mismatched_track_and_ambiguous_owner_are_not_linked():
    ds,rows,entries=fixture();e,p=entries[0]
    assert not build_links(ds,rows,[(e,dict(p,track_number=8))])
    assert not build_links(ds,rows,[(e,dict(p,source_number_block_id="nope"))])
    assert not build_links(ds,rows+[deepcopy(rows[0])],entries)
    assert not build_links(ds,rows,entries+entries)
    assert not build_links(ds,rows,[(e,dict(p,status="UNVERIFIED_PDF_TRACK"))])

def test_activity_anchor_not_number_verification():
    ds,rows,entries=fixture();e,p=entries[0]
    p=dict(p,status="PDF_ACTIVITY_TEXT_ALIGNED_TRACK_UNVERIFIED",source_block_id="exercise-a")
    link=build_links(ds,rows,[(e,p)])["exercise-a"]
    assert link["basis"]=="distinctive_activity_text_exact_block"
    assert not link["printed_track_verified"]

def test_actual_review_structure_and_txt():
    r=KBDataReader();s=r.registered_source(1,1)
    graph="urn:alphamini:kb-v3:source:"+s.source_sha256
    idx=book_index(graph)
    sections=[x for x in idx["sections"] if x["number"]==1 and x["kind"] in ("review","selfcheck")]
    structured=extract_review_tasks(sections,readback=lambda *x:True)
    result=[]
    for row in structured:
        row["section_id"]=next(x["id"] for x in sections if x["graph"]==row["graph"] and x["block"]==row["section_anchor"])
        result.extend(enrich_audio(row)["audio_links"])
    assert {x["track_number"] for x in result}=={24,25}
    for link in result:
        track=open_track(link["track_id"])
        assert track["grade"]==1 and track["section_kind"]=="review" and track["section_number"]==1
        assert track["transcript_sha256"]==link["transcript_sha256"] and track["transcript"]

def test_recover_explicit_icon_only(monkeypatch):
    import src.question_answering.coursework_audio_link_v1 as mod
    monkeypatch.setattr(mod,"verified_transcript",lambda e:"hash-checked fixture")
    ds,rows,entries=fixture();e,p=entries[0]
    p=dict(p,status="UNVERIFIED_PDF_TRACK")
    recovered=mod.recover_explicit_links(ds,rows,[(e,p)],{}, {("unit",2)})
    assert list(recovered)==["exercise-a"]
    assert recovered["exercise-a"]["basis"]=="printed_track_icon_geometry_recovered"
    assert not recovered["exercise-a"]["transcript_content_verified"]
    assert not mod.recover_explicit_links(ds,rows,[(e,p)],{}, {("unit",1)})
    assert not mod.recover_explicit_links(ds,rows,[(e,p),(dict(e,id="another"),dict(p,status="PDF_TRACK_AND_SECTION_ANCHORED"))],{}, {("unit",2)})
    assert not mod.recover_explicit_links(ds,rows,[(e,dict(p,status="AMBIGUOUS_PDF_TRACK"))],{}, {("unit",2)})
    # Extra digit in same icon must not be resolved arbitrarily.
    ds["pages"][0]["blocks"].append(block("other-number","8",150,31,8,8))
    assert not mod.recover_explicit_links(ds,rows,[(e,p)],{}, {("unit",2)})

def test_recover_real_grade5_track39():
    r=KBDataReader();s=r.registered_source(5,1)
    graph="urn:alphamini:kb-v3:source:"+s.source_sha256
    row=next(x for x in book_index(graph)["items"] if x["page"]==32 and x["unit"]==4 and x["number"]==2)
    links=enrich_audio(row)["audio_links"]
    assert len(links)==1
    assert links[0]["track_number"]==39
    assert links[0]["basis"]=="printed_track_icon_geometry_recovered"
    assert open_track(links[0]["track_id"])["transcript_sha256"]==links[0]["transcript_sha256"]
