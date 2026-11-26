"""Phase 14 — canonical self-healing, KB link generation, generic shapes.

Ba nhóm regression:

1. **Canonical self-healing** — một trang từng FAILED nhưng sau đó có
   blocks thật không được phép mâu thuẫn với chính nó, và việc đó
   không được làm hỏng các lần ingest sau của *cùng* nguồn.
2. **KB link generation** — graph phải tự sinh link cha → con, và
   link đó phải hợp lệ theo SHACL.
3. **Generic shapes** — shape không được hard-code catalogue của bộ
   sách (enum lớp, enum tập, enum 7 mã PDF); một quyển mới phải
   publish được mà không cần sửa shape.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.ingestion.storage import (
    CanonicalIntegrityError,
    _reconcile_page_records,
    _validate_merged_payload,
)
from src.mapping.link_builder import build_inverse_links, link_statistics
from src.ontology.loader import ONTOLOGY_NS, load_ontology, load_shapes


# ----------------------------------------------------------------------
# 1. Canonical self-healing
# ----------------------------------------------------------------------


def _page(number: int, *, status: str = "SUCCESS", blocks: int = 2) -> dict:
    return {
        "page_number": number,
        "status": status,
        "block_ids": [f"b{number}-{i}" for i in range(blocks)],
        "warnings": [],
    }


def _block(number: int, index: int) -> dict:
    return {
        "block_id": f"b{number}-{index}",
        "page_number": number,
        "raw_text": "text",
        "provenance": {
            "source_sha256": "a" * 64,
            "page_number": number,
        },
    }


class TestReconcilePageRecords:
    def test_failed_page_with_blocks_is_recovered(self):
        """Trang FAILED nhưng có blocks → phải trở lại SUCCESS.

        Blocks là bằng chứng vật lý rằng lần trích xuất đã thành
        công; giữ ``status=FAILED`` tạo ra một canonical tự mâu
        thuẫn.
        """
        pages = [_page(1, status="FAILED", blocks=0)]
        blocks = {1: ["b1-0", "b1-1"]}
        out = _reconcile_page_records(pages, blocks)
        assert out[0]["status"] == "SUCCESS"
        assert out[0]["block_ids"] == ["b1-0", "b1-1"]
        assert any(
            str(w).startswith("PAGE_RECOVERED_FROM_BLOCKS")
            for w in out[0]["warnings"]
        )

    def test_failed_page_without_blocks_stays_failed(self):
        """Trang FAILED và không có blocks → vẫn FAILED (đúng thực tế)."""
        out = _reconcile_page_records([_page(1, status="FAILED", blocks=0)], {})
        assert out[0]["status"] == "FAILED"
        assert out[0]["block_ids"] == []

    def test_blank_successful_page_stays_successful(self):
        """Trang scan trắng (0 blocks) vẫn là một trang đã xử lý."""
        out = _reconcile_page_records([_page(1, status="SUCCESS", blocks=0)], {})
        assert out[0]["status"] == "SUCCESS"

    def test_reconcile_is_idempotent(self):
        pages = [_page(1, status="FAILED", blocks=0)]
        once = _reconcile_page_records(pages, {1: ["b1-0", "b1-1"]})
        twice = _reconcile_page_records(once, {1: ["b1-0", "b1-1"]})
        assert once[0]["status"] == twice[0]["status"]
        assert once[0]["block_ids"] == twice[0]["block_ids"]


class TestValidateMergedPayload:
    def test_contradiction_is_rejected(self):
        """Trang FAILED mà có blocks → payload merge bị từ chối."""
        merged = {
            "pages": [_page(1, status="FAILED", blocks=0)],
            "blocks": [_block(1, 0)],
        }
        with pytest.raises(CanonicalIntegrityError):
            _validate_merged_payload(merged, "a" * 64)

    def test_block_ids_must_match_the_block_array(self):
        merged = {
            "pages": [_page(1, status="SUCCESS", blocks=1)],
            "blocks": [_block(1, 0), _block(1, 1)],
        }
        with pytest.raises(CanonicalIntegrityError):
            _validate_merged_payload(merged, "a" * 64)

    def test_consistent_payload_passes(self):
        merged = {
            "pages": [_page(1, status="SUCCESS", blocks=2)],
            "blocks": [_block(1, 0), _block(1, 1)],
        }
        _validate_merged_payload(merged, "a" * 64)  # must not raise

    def test_orphan_block_is_rejected(self):
        merged = {
            "pages": [_page(1, status="SUCCESS", blocks=0)],
            "blocks": [_block(9, 0)],
        }
        with pytest.raises(CanonicalIntegrityError):
            _validate_merged_payload(merged, "a" * 64)


# ----------------------------------------------------------------------
# 2. KB link generation
# ----------------------------------------------------------------------


def _mini_graph():
    from rdflib import Graph, Literal, URIRef
    from rdflib.namespace import RDF

    g = Graph()
    unit = URIRef("https://alphamini.edu.vn/resource/GS-UNIT-1")
    lesson = URIRef("https://alphamini.edu.vn/resource/GS-LESSON-1")
    vocab = URIRef("https://alphamini.edu.vn/resource/GS-VOCAB-cat")
    page = URIRef("urn:alphamini:source:abc:page:0001")
    block = URIRef("urn:alphamini:source:abc:block:b1")

    g.add((unit, RDF.type, URIRef(ONTOLOGY_NS + "Unit")))
    g.add((lesson, RDF.type, URIRef(ONTOLOGY_NS + "Lesson")))
    g.add((vocab, RDF.type, URIRef(ONTOLOGY_NS + "VocabularyItem")))
    g.add((page, RDF.type, URIRef(ONTOLOGY_NS + "SourcePage")))
    g.add((block, RDF.type, URIRef(ONTOLOGY_NS + "SourceBlock")))

    g.add((lesson, URIRef(ONTOLOGY_NS + "partOfUnit"), unit))
    g.add((vocab, URIRef(ONTOLOGY_NS + "relatedTo"), lesson))
    g.add((vocab, URIRef(ONTOLOGY_NS + "sourcePage"), page))
    g.add((vocab, URIRef(ONTOLOGY_NS + "sourceBlock"), block))
    g.add((vocab, URIRef(ONTOLOGY_NS + "labelEn"), Literal("cat")))
    return g


class TestInverseLinkBuilder:
    def test_parent_child_links_are_generated(self):
        g = _mini_graph()
        links = build_inverse_links(g, ontology=load_ontology(), shapes=load_shapes())
        from rdflib import URIRef

        unit = URIRef("https://alphamini.edu.vn/resource/GS-UNIT-1")
        lesson = URIRef("https://alphamini.edu.vn/resource/GS-LESSON-1")
        vocab = URIRef("https://alphamini.edu.vn/resource/GS-VOCAB-cat")
        page = URIRef("urn:alphamini:source:abc:page:0001")
        block = URIRef("urn:alphamini:source:abc:block:b1")

        assert (unit, URIRef(ONTOLOGY_NS + "hasLesson"), lesson) in links
        assert (lesson, URIRef(ONTOLOGY_NS + "hasVocabulary"), vocab) in links
        assert (vocab, URIRef(ONTOLOGY_NS + "appearsOnPage"), page) in links
        assert (vocab, URIRef(ONTOLOGY_NS + "derivedFromBlock"), block) in links

    def test_no_dangling_link_is_created(self):
        """Một đích không tồn tại trong graph → không sinh link."""
        from rdflib import Graph, Literal, URIRef
        from rdflib.namespace import RDF

        g = Graph()
        lesson = URIRef("https://alphamini.edu.vn/resource/GS-LESSON-9")
        g.add((lesson, RDF.type, URIRef(ONTOLOGY_NS + "Lesson")))
        g.add((lesson, URIRef(ONTOLOGY_NS + "labelEn"), Literal("L9")))
        # points at a Unit that does not exist in the graph
        g.add(
            (
                lesson,
                URIRef(ONTOLOGY_NS + "partOfUnit"),
                URIRef("https://alphamini.edu.vn/resource/GS-UNIT-404"),
            )
        )
        links = build_inverse_links(g, ontology=load_ontology(), shapes=load_shapes())
        assert len(links) == 0, "a link to a missing node must not be emitted"

    def test_statistics_are_reported(self):
        g = _mini_graph()
        links = build_inverse_links(g, ontology=load_ontology(), shapes=load_shapes())
        stats = link_statistics(g, links)
        assert stats["total"] == len(links)
        assert stats["by_predicate"]

    def test_generated_links_add_no_new_violation(self):
        """Link sinh ra không được làm hỏng SHACL.

        Đối chiếu trước / sau: link builder chỉ được *thêm* link, và
        mỗi link phải trỏ tới một node có thật trong graph — nếu không
        ràng buộc ``sh:class`` của shape sẽ báo vi phạm.
        """
        from pyshacl import validate
        from rdflib import URIRef
        from rdflib.namespace import RDF

        SH = "http://www.w3.org/ns/shacl#"

        def _violations(graph):
            _conforms, report, _text = validate(
                graph,
                shacl_graph=load_shapes(),
                ont_graph=load_ontology(),
                inference="none",
                meta_shacl=False,
                debug=False,
                serialize_report_graph=False,
            )
            return {
                (
                    str(report.value(r, URIRef(SH + "focusNode"))),
                    str(report.value(r, URIRef(SH + "resultPath"))),
                )
                for r in report.subjects(RDF.type, URIRef(SH + "ValidationResult"))
            }

        g = _mini_graph()
        before = _violations(g)
        links = build_inverse_links(g, ontology=load_ontology(), shapes=load_shapes())
        after = _violations(g)

        assert links, "the fixture must produce links"
        assert after == before, (
            "the generated links introduced new SHACL violations: "
            f"{sorted(after - before)}"
        )


# ----------------------------------------------------------------------
# 3. Generic shapes (không hard-code catalogue của bộ sách)
# ----------------------------------------------------------------------


def _shape_constraint(shapes, path_suffix: str, constraint: str):
    from rdflib import URIRef
    from rdflib.namespace import RDF

    SH = "http://www.w3.org/ns/shacl#"
    for shape in set(shapes.subjects(RDF.type, URIRef(SH + "NodeShape"))):
        for prop in shapes.objects(shape, URIRef(SH + "property")):
            path = shapes.value(prop, URIRef(SH + "path"))
            if path is None or not str(path).endswith(path_suffix):
                continue
            value = shapes.value(prop, URIRef(SH + constraint))
            if value is not None:
                return value
    return None


class TestShapesAreNotCatalogueBound:
    def test_source_pdf_uses_a_pattern_not_an_enumeration(self):
        shapes = load_shapes()
        assert _shape_constraint(shapes, "sourcePdf", "in") is None, (
            "ex:sourcePdf must not enumerate the volumes of the series — "
            "a new book would be rejected by the shape"
        )
        pattern = _shape_constraint(shapes, "sourcePdf", "pattern")
        assert pattern is not None, "ex:sourcePdf must declare a pattern"

    def test_grade_number_is_not_enumerated(self):
        shapes = load_shapes()
        assert _shape_constraint(shapes, "gradeNumber", "in") is None, (
            "the number of grades is a property of the catalogue, not of "
            "the shape"
        )

    def test_book_number_is_not_enumerated(self):
        shapes = load_shapes()
        assert _shape_constraint(shapes, "bookNumber", "in") is None

    def test_unit_number_is_not_bounded_by_a_fixed_maximum(self):
        shapes = load_shapes()
        assert _shape_constraint(shapes, "unitNumber", "maxInclusive") is None, (
            "how many units a book has must not be limited by the shape"
        )

    def test_a_new_volume_satisfies_the_source_pdf_pattern(self):
        """Một quyển mới (lớp 6, tập 3) phải hợp lệ với shape."""
        import re

        shapes = load_shapes()
        pattern = str(_shape_constraint(shapes, "sourcePdf", "pattern"))
        for label in ("TiengAnh2GS-T1", "TiengAnh6GS-T3", "TiengAnh10GS"):
            assert re.fullmatch(pattern, label), (
                f"{label} does not satisfy the ex:sourcePdf pattern"
            )
        for bad in ("OtherGS", "TiengAnhGS", "random"):
            assert not re.fullmatch(pattern, bad), (
                f"{bad} must not satisfy the ex:sourcePdf pattern"
            )


class TestCatalogueIsComplete:
    def test_every_grade_has_a_book(self):
        """Mọi lớp trong catalogue đều có ít nhất một tập."""
        from rdflib import URIRef

        onto = load_ontology()
        for grade in range(1, 6):
            g = URIRef(f"https://alphamini.edu.vn/resource/GS-G{grade}")
            books = list(onto.objects(g, URIRef(ONTOLOGY_NS + "hasBook")))
            assert books, f"Grade {grade} has no Book in the catalogue"

    def test_series_links_to_every_grade(self):
        from rdflib import URIRef

        onto = load_ontology()
        series = URIRef("https://alphamini.edu.vn/resource/GlobalSuccess")
        grades = list(onto.objects(series, URIRef(ONTOLOGY_NS + "hasGrade")))
        assert len(grades) >= 5, (
            "the series must link to its grades — the top of the "
            "hierarchy was a dead end"
        )

    def test_every_book_links_back_to_its_grade(self):
        from rdflib import URIRef
        from rdflib.namespace import RDF

        onto = load_ontology()
        for book in set(onto.subjects(RDF.type, URIRef(ONTOLOGY_NS + "Book"))):
            grades = list(onto.objects(book, URIRef(ONTOLOGY_NS + "partOfGrade")))
            assert len(grades) == 1, (
                f"{book} must belong to exactly one grade"
            )
