"""Regression tests for source-bound Grade 6-12 Unit section mapping."""
from types import SimpleNamespace

from rdflib import Graph, Literal, RDF, URIRef
from rdflib.namespace import SH

from src.mapping.upper_grade_unit_sections_v3 import (
    EX, RES, build_upper_grade_unit_section_graph, detect_upper_grade_section_label,
)


SHA = "a" * 64


def _source():
    src = Graph()
    page1 = RES["TEST-SOURCE-PAGE-1"]
    page2 = RES["TEST-SOURCE-PAGE-2"]
    page3 = RES["TEST-SOURCE-PAGE-3"]
    unit = RES["GS-G6-B1-U01"]
    src.add((unit, RDF.type, EX.Unit))
    src.add((unit, EX.unitNumber, Literal(1)))
    src.add((unit, EX.sourcePage, page1))
    for page in (page1, page2, page3):
        src.add((page, RDF.type, EX.SourcePage))

    names = [
        (1, "Unit 1"), (1, "Getting Started"), (1, "A Closer Look 1"),
        (2, "Skills 1"), (2, "Looking Back"),
        (3, "Review 1"), (3, "Skills 2"),
    ]
    pages = {}
    ids = {}
    for index, (page_number, label) in enumerate(names, 1):
        block_id = f"d{index:012d}-p000{page_number}-b{index:04d}"
        uri = RES[f"SOURCEBLOCK-{index}"]
        src.add((uri, RDF.type, EX.SourceBlock))
        ids[block_id] = uri
        block = {
            "block_id": block_id, "normalized_text": label,
            "layout": {"reading_order": index},
        }
        pages.setdefault(page_number, []).append(block)
    dataset = {
        "pages": [
            {"page_number": number, "blocks": blocks}
            for number, blocks in sorted(pages.items())
        ]
    }
    prov = SimpleNamespace(
        page_uri_by_number={1: page1, 2: page2, 3: page3},
        block_uri_by_id=ids,
    )
    return src, unit, dataset, prov


def test_secondary_school_section_names_are_strict():
    assert detect_upper_grade_section_label(" A Closer Look 2 ") == "closer_look_2"
    assert detect_upper_grade_section_label("Communication and Culture / CLIL") == "communication_culture_clil"
    assert detect_upper_grade_section_label("Skills 1") == "skills_1"
    assert detect_upper_grade_section_label("ACLOSERLOOK1") == "closer_look_1"
    assert detect_upper_grade_section_label("GETTINGSTARTED") == "getting_started"
    assert detect_upper_grade_section_label("LOOKINGBACK") == "looking_back"
    assert detect_upper_grade_section_label("SKILLS1") == "skills_1"
    assert detect_upper_grade_section_label("Put ACloserLook1 in a sentence.") is None
    assert detect_upper_grade_section_label("Reading comprehension exercise") is None
    assert detect_upper_grade_section_label("Unit 7") is None
    assert detect_upper_grade_section_label("The word communication is important.") is None


def test_actual_source_blocks_map_to_verified_unit_owl_class():
    source, unit, dataset, provenance = _source()
    output, report = build_upper_grade_unit_section_graph(
        dataset, source, provenance, grade=6, source_sha256=SHA,
    )
    sections = list(output.subjects(RDF.type, EX.UnitSection))
    assert len(sections) == 4
    assert report["mapped_sections"] == 4
    assert report["unresolved_sections"] == 0
    assert report["excluded_review_labels"] == 1
    assert set(report["kinds"]) == {
        "getting_started", "closer_look_1", "skills_1", "looking_back",
    }
    assert all((section, EX.partOfUnit, unit) in output for section in sections)
    assert all(list(output.objects(section, EX.sourceBlock)) for section in sections)
    assert all(list(output.objects(section, EX.sourcePage)) for section in sections)
    assert all((unit, EX.hasUnitSection, section) in output for section in sections)
    from rdflib.namespace import OWL
    assert not list(output.triples((None, OWL.sameAs, None)))


def test_unverified_unit_heading_cannot_create_mapping():
    source, unit, dataset, provenance = _source()
    source.remove((unit, EX.sourcePage, RES["TEST-SOURCE-PAGE-1"]))
    output, report = build_upper_grade_unit_section_graph(
        dataset, source, provenance, grade=8, source_sha256=SHA,
    )
    assert not len(output)
    assert report["unit_heading_conflicts"] == 1
    assert report["unresolved_sections"] == 4
    assert report["excluded_review_labels"] == 1


def test_old_grades_not_restructured_and_missing_sha_fails_closed():
    source, _, dataset, provenance = _source()
    result, report = build_upper_grade_unit_section_graph(
        dataset, source, provenance, grade=4, source_sha256=SHA,
    )
    assert len(result) == 0 and report["mapped_sections"] == 0
    import pytest
    with pytest.raises(ValueError):
        build_upper_grade_unit_section_graph(
            dataset, source, provenance, grade=12, source_sha256="invalid",
        )


from rdflib.namespace import XSD

def test_realistic_index_number_and_split_chapter_heading_map_with_source_proof():
    """No hardcoded book names: numbered TOC + scanned chapter banner."""
    from types import SimpleNamespace
    sha = "c" * 64
    source = Graph()
    records = []
    pages = {n: RES[f"TEST-SPLIT-PAGE-{n}"] for n in range(1, 5)}
    uri_by_id = {}
    page_specs = {
        1: ["CONTENTS", "UNIT1:MY NEW SCHOOL", "UNIT2:MY HOUSE",
            "UNIT3:OUR FRIENDS", "UNIT4:SPORTS"],
        2: ["Unit", "MYNEWSCHOOL", "THIS UNITINCLUDES:",
            "GETTING STARTED", "Pronunciation"],
        3: ["ACLOSERLOOK1", "SKILLS1", "LOOKINGBACK", "PROJECT",
            "Unit1-MyNewSchool2"],
        4: ["REVIEW1", "SKILLS2"],
    }
    for number in range(1, 5):
        source.add((pages[number], RDF.type, EX.SourcePage))
        blocks = []
        for n, text in enumerate(page_specs[number], 1):
            block_id = f"d{sha[:24]}-p{number:04d}-b{n:04d}"
            block_uri = RES[f"TEST-SPLIT-BLOCK-{number}-{n}"]
            uri_by_id[block_id] = block_uri
            source.add((block_uri, RDF.type, EX.SourceBlock))
            source.add((block_uri, EX.partOfPage, pages[number]))
            blocks.append({
                "block_id": block_id,
                "normalized_text": text,
                "layout": {"reading_order": n},
            })
        records.append({"page_number": number, "blocks": blocks})
    for number in range(1, 5):
        unit = RES[f"TEST-SPLIT-UNIT-{number}"]
        source.add((unit, RDF.type, EX.Unit))
        source.add((unit, EX.unitNumber, Literal(number)))
        source.add((unit, EX.sourcePage, pages[1]))
    prov = SimpleNamespace(page_uri_by_number=pages,
                           block_uri_by_id=uri_by_id)
    graph, report = build_upper_grade_unit_section_graph(
        {"pages": records}, source, prov, grade=6, source_sha256=sha,
    )
    assert report["confirmed_unit_starts"] == 1
    assert report["index_only_unit_numbers"] == [2, 3, 4]
    assert report["mapped_sections"] >= 5
    first = RES["TEST-SPLIT-UNIT-1"]
    assert (first, EX.sourcePage, pages[2]) in graph
    assert (first, EX.unitContentStatus,
            Literal("VERIFIED_CHAPTER", datatype=XSD.string)) in graph
    assert len(list(graph.objects(first, EX.unitTitleSourceBlock))) == 1
    assert len(list(graph.objects(first, EX.unitIndexSourceBlock))) == 1
    for number in (2, 3, 4):
        indexed = RES[f"TEST-SPLIT-UNIT-{number}"]
        assert (indexed, EX.unitContentStatus,
                Literal("INDEX_ONLY", datatype=XSD.string)) in graph
        assert not list(graph.objects(indexed, EX.hasUnitSection))
    assert report["unresolved_sections"] == 0
    assert report["excluded_review_labels"] == 1  # Review is not a lesson.

def test_unit_section_owl_and_shacl_schema_are_declared():
    ontology = Graph().parse("ontology/education.ttl", format="turtle")
    shapes = Graph().parse("ontology/education_shapes.ttl", format="turtle")
    assert (EX.UnitSection, RDF.type, URIRef("http://www.w3.org/2002/07/owl#Class")) in ontology
    assert (EX.hasUnitSection, URIRef("http://www.w3.org/2000/01/rdf-schema#domain"), EX.Unit) in ontology
    shape = next(shapes.subjects(SH.targetClass, EX.UnitSection), None)
    assert shape is not None
    assert set(shapes.objects(shape, SH.property))
    assert any((p, SH.path, EX.sourceBlock) in shapes for p in shapes.objects(shape, SH.property))
