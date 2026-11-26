"""OCR chapter-header counterexamples from Global Success G6..G12 scans.

Source TOC evidence and printed chapter-title text must match exactly after
OCR spacing normalization. No subject matter is inferred or hardcoded.
"""
from types import SimpleNamespace

import pytest
from rdflib import Graph,RDF

from src.mapping.upper_grade_unit_sections_v3 import (
    EX,RES,_toc_title_evidence,_real_chapter_title,
    build_upper_grade_unit_section_graph,
)

def _fixture(number_label, chapter_titles, *, grade=12, with_marker=True):
    sha="b"*64
    toc=[
        "CONTENTS", "UNIT 8: WILDLIFE CONSERVATION",
        "UNIT 9: CAREER PATHS",number_label,
    ]
    data={"pages":[]}
    source=Graph(); ids={}; pages={}
    for pgnum, texts in [(2,toc),(128,chapter_titles+(
            ["This unit includes:", "LANGUAGE", "GETTINGSTARTED"]
            if with_marker else ["Vocabulary"]))]:
        pg=RES[f"TEST-PAGE-{pgnum}"];pages[pgnum]=pg
        source.add((pg,RDF.type,EX.SourcePage))
        blocks=[]
        for idx,text in enumerate(texts,1):
            block_id=f"d{sha[:24]}-p{pgnum:04d}-b{idx:04d}"
            block=RES[f"TEST-B-{pgnum}-{idx}"]
            ids[block_id]=block
            source.add((block,RDF.type,EX.SourceBlock))
            source.add((block,EX.partOfPage,pg))
            blocks.append({"block_id":block_id,"normalized_text":text,
                           "layout":{"reading_order":idx}})
        data["pages"].append({"page_number":pgnum,"blocks":blocks})
    unit=RES["GS-G12-B1-U10"]
    source.add((unit,RDF.type,EX.Unit))
    source.add((unit,EX.unitNumber,pytest.importorskip("rdflib").Literal(10)))
    source.add((unit,EX.sourcePage,pages[2]))
    prov=SimpleNamespace(page_uri_by_number=pages,block_uri_by_id=ids)
    return data,source,unit,prov,sha


def test_ocr_digit_o_as_zero_and_split_unit_10_title():
    data,source,unit,prov,sha=_fixture(
        "UNIT1O:LIFELONGLEARNING",["Unit","10","Lifelong learning"])
    toc=_toc_title_evidence(data,source,prov)
    assert "lifelonglearning" in toc
    assert toc["lifelonglearning"][0]==10
    matching=_real_chapter_title(data["pages"][1]["blocks"],toc)
    assert matching is not None and matching[0]==10
    rdf,report=build_upper_grade_unit_section_graph(
        data,source,prov,grade=12,source_sha256=sha)
    assert report["confirmed_unit_starts"]==1
    assert [str(x) for x in rdf.objects(unit,EX.unitVerifiedTitle)]==[
        "LIFELONGLEARNING"]
    assert (unit,EX.sourcePage,prov.page_uri_by_number[128]) in rdf


def test_chapter_without_ocr_unit_artwork_can_be_proved_by_title_and_index():
    data,source,unit,prov,sha=_fixture(
        "UNIT1O:ECOTOURISM",["Ecotourism"])
    rdf,report=build_upper_grade_unit_section_graph(
        data,source,prov,grade=10,source_sha256=sha)
    assert report["confirmed_unit_starts"]==1
    assert (unit,EX.sourcePage,prov.page_uri_by_number[128]) in rdf


@pytest.mark.parametrize("header,marked",[
    (["A different chapter"],True),
    (["Lifelong learning"],False),
])
def test_no_source_title_or_no_unit_includes_marker_refuses_to_guess(header,marked):
    data,source,unit,prov,sha=_fixture(
        "UNIT1O:LIFELONGLEARNING",header,with_marker=marked)
    rdf,report=build_upper_grade_unit_section_graph(
        data,source,prov,grade=12,source_sha256=sha)
    assert report["confirmed_unit_starts"]==0
    assert not list(rdf.objects(unit,EX.unitTitleSourceBlock))


def test_contents_source_is_not_bookmap_column_contents():
    data,source,unit,prov,sha=_fixture(
        "UNIT1O:ECOTOURISM",["Ecotourism"])
    data["pages"][0]["blocks"][0]["normalized_text"]="BOOK MAP"
    toc=_toc_title_evidence(data,source,prov)
    assert toc=={}
