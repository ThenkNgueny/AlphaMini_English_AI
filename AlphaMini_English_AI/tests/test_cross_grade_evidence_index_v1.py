"""Regression: all twelve Global Success grades linked by source-proof, no guessed senses."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from rdflib import Graph, RDF
from rdflib.namespace import OWL

from src.mapping.cross_grade_evidence_v1 import (
    EX, RES, ROOT, URI, text_key, valid_shared_surface,
    printed_title_keywords,
)
from src.question_answering.cross_grade_query_v1 import parse_cross_grade_request
from src.ontology.shacl_validator import validate_graph


@pytest.fixture(scope="module")
def validated():
    graph = Graph().parse(ROOT/"cross_grade_links.ttl",format="turtle")
    report = json.loads((ROOT/"state.json").read_text("utf8"))
    from src.ontology.loader import read_cross_grade_fragment
    shapes = Graph().parse(
        data=read_cross_grade_fragment(
            "ontology/education_shapes.ttl", "CROSS_GRADE_SHACL"),
        format="turtle")
    assert validate_graph(graph,shapes_graph=shapes).conforms
    assert len(graph) == report["triple_count"]
    return graph, report


def test_printed_title_keyword_scope_and_narrow_chat_parser():
    assert "school" in printed_title_keywords("Our school facilities")
    assert "family" in printed_title_keywords("My family")
    assert "our" not in printed_title_keywords("Our school facilities")
    assert printed_title_keywords("MYNEWSCHOOL") == ("mynewschool",)
    assert (parse_cross_grade_request(
        "Các Unit lớp 1-12 nào dạy cùng chủ đề?").kind
        == "SHARED_PRINTED_TITLE_KEYWORDS")
    assert parse_cross_grade_request("Liệt kê Unit lớp 4") is None
    assert parse_cross_grade_request("Unit 10 lớp 12 dạy về cái gì?") is None


def test_rejects_instruction_fragments_mislabeled_by_ocr():
    assert not valid_shared_surface(
        "SentencePattern","2 complete the sentences using the correct forms in 1")
    assert not valid_shared_surface("SentencePattern","3 let's talk")
    assert not valid_shared_surface("GrammarPoint","there are twwo extra headlines")
    assert not valid_shared_surface("GrammarPoint","b: yes, i did")
    assert valid_shared_surface("GrammarPoint","Grammar Articles")
    assert valid_shared_surface("SentencePattern","What is your name?")


def test_all_official_curriculum_sources_and_no_fake_unit(validated):
    g, r = validated
    corpus=RES["GS-CROSS-GRADE-EVIDENCE-INDEX-V1"]
    assert len(set(g.objects(corpus,EX.indexIncludesGrade))) == 12
    assert len(set(g.objects(corpus,EX.indexIncludesBook))) == 16
    assert len(set(g.objects(corpus,EX.indexIncludesUnit))) == 170
    assert r["counts"]["source_pages"] == 1624
    assert r["counts"]["source_blocks"] == 89088
    assert r["counts"]["unit_sections"] == 1429
    assert r["counts"]["legacy_rdf_unit_start_repairs_with_pdf_proof"] == 1
    assert r["counts"]["unit_pages"] > 1100
    assert len(list(g.triples((None, EX.indexHasSourceBlock,None)))) == 89088
    for n in range(1,12):
        assert (RES[f"GS-G{n}"],EX.nextCurriculumGrade,
                RES[f"GS-G{n+1}"]) in g


def test_cross_book_learning_order_is_not_prerequisite(validated):
    g,_=validated
    for n in (3,4,5,6):
        assert (RES[f"GS-G{n}-B1"],EX.nextPublishedBook,
                RES[f"GS-G{n}-B2"]) in g
    assert not list(g.triples((None,OWL.sameAs,None)))
    assert not list(g.triples((None,EX.hasPrerequisite,None)))


def test_exact_unit_title_forms_and_typed_content_do_not_merge_semantics(validated):
    g,r=validated
    titles=list(g.subjects(RDF.type,EX.PrintedUnitTitleForm))
    assert len(titles)>=150
    assert r["counts"]["shared_title_forms_across_grades"] >= 1
    assert r["counts"]["shared_printed_title_keywords_across_grades"] >= 1
    assert r["counts"]["shared_content_surfaces"] >= 1
    for token in g.subjects(RDF.type,EX.PrintedTitleKeywordForm):
        assert len(list(g.objects(token,EX.normalizedTitleKeyword)))==1
        assert list(g.objects(token,EX.titleKeywordInUnit))
    scoped=list(g.subjects(RDF.type,EX.CrossGradeTypedContentOccurrence))
    assert len(scoped)==r["counts"]["typed_content_links"]
    for item in scoped:
        assert len(list(g.objects(item,EX.evidenceOfTypedSourceEntity)))==1
        assert len(list(g.objects(item,EX.indexContentInUnit)))==1
        assert len(list(g.objects(item,EX.evidenceSourcePage)))==1
    # Source-scope evidence only; never attach a reused historical lexical/
    # grammar entity URI directly to Units from different physical PDFs.
    for s,_,_ in g.triples((None,EX.indexContentInUnit,None)):
        assert (s,RDF.type,EX.CrossGradeTypedContentOccurrence) in g or (
            s,RDF.type,EX.CrossGradeContentEvidence) in g
    for surface in g.subjects(RDF.type,EX.CrossGradeContentSurface):
        entries=list(g.objects(surface,EX.hasVerbatimSourceEvidence))
        assert len(entries)>=2
        source_graphs={str(next(g.objects(e,EX.indexSourceGraph))) for e in entries}
        assert len(source_graphs)>=2
        for e in entries:
            assert (e,RDF.type,EX.CrossGradeContentEvidence) in g
            assert len(list(g.objects(e,EX.evidenceSourceBlock)))==1
            assert len(list(g.objects(e,EX.evidenceSourcePage)))==1


def test_lexical_evidence_is_assigned_only_with_source_unit_range(validated):
    g,r=validated
    n=len(list(g.triples((None,EX.indexLexicalEvidenceInUnit,None))))
    assert n==r["counts"]["lexical_unit_evidences"]
    assert (n+r["counts"]["lexical_evidence_outside_unit"])==8076
    assert r["counts"]["lexical_forms_in_multiple_grades"]>0
    for evidence,_,unit in g.triples((None,EX.indexLexicalEvidenceInUnit,None)):
        assert (RES["GS-CROSS-GRADE-EVIDENCE-INDEX-V1"],
                EX.indexIncludesUnit,unit) in g


def test_grade_four_primary_legacy_wrong_start_isolated_with_pdf_evidence(validated):
    g,_=validated
    # Correct printed source page for G4 Unit8 is PDF58; old source RDF
    # mistakenly linked a Review page PDF76, which must never be adopted.
    for u in g.objects(RES["GS-CROSS-GRADE-EVIDENCE-INDEX-V1"],
                       EX.indexIncludesUnit):
        if (u,EX.indexInGrade,RES["GS-G4"]) not in g:
            continue
        if (u,EX.indexInBook,RES["GS-G4-B1"]) not in g:
            continue
        title=next(g.objects(u,EX.indexObservedUnitTitle),"")
        if text_key(str(title)) != "myfavouritesubjects":
            continue
        start=next(g.objects(u,EX.indexUnitStartPage))
        assert str(start).endswith(":page:0058")
        assert (start,EX.indexInUnit,u) in g
        return
    pytest.fail("Grade4 Unit8 is missing from linked curriculum")
