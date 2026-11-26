"""Full staging smoke tests: Grade 6 and 12 source PDF → Dataset → OWL/SHACL.

Synthetic fixtures live exclusively in tmp_path. They are not real textbooks
and are never registered or published to production Fuseki.
"""
import hashlib
import json

import pymupdf
import pytest
from rdflib import Graph, RDF
from rdflib.namespace import OWL

from src.kb.incremental_v3 import build_source_rdf
from src.mapping.upper_grade_unit_sections_v3 import EX


@pytest.mark.parametrize("grade", [6, 12])
def test_full_staging_source_build_with_verified_unit_sections(tmp_path, grade):
    pdf = tmp_path / "synthetic.pdf"
    doc = pymupdf.open()
    for text in ("Unit 1: My New School", "Skills 1"):
        doc.new_page().insert_text((65, 65), text)
    doc.save(pdf)
    doc.close()

    source_sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
    dataset_id = "ds-" + source_sha[:16]
    dataset_dir = tmp_path / dataset_id
    dataset_dir.mkdir()
    original = f"Tieng-Anh-{grade}-Global-Success-Tap-1.pdf"
    lines = [
        ["Unit 1: My New School", "Getting Started", "A Closer Look 1",
         "This is my school."],
        ["Skills 1", "We play with friends.", "Looking Back",
         "Review 1", "Skills 2"],
    ]
    pages, counter = [], 0
    for page_number, texts in enumerate(lines, 1):
        blocks = []
        for i, text in enumerate(texts, 1):
            counter += 1
            block_id = f"d{source_sha[:24]}-p{page_number:04d}-b{i:04d}"
            blocks.append({
                "block_id": block_id,
                "type": "TextBlock",
                "source_page": page_number,
                "page_number": page_number,
                "document_id": source_sha,
                "source_filename": original,
                "normalized_text": text,
                "raw_text": text,
                "text": text,
                "cleaned_text": text,
                "content_type": "heading" if i <= 3 else "example_sentence",
                "quality": {"confidence": 0.99},
                "layout": {"reading_order": i},
                "provenance": {
                    "source_sha256": source_sha,
                    "page_number": page_number,
                },
            })
        pages.append({
            "page_number": page_number,
            "block_count": len(blocks),
            "blocks": blocks,
        })
    data = {
        "dataset_id": dataset_id, "source_sha256": source_sha,
        "source_filename": original, "total_pages": 2,
        "total_blocks": counter, "pages": pages,
    }
    (dataset_dir / "dataset.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8"
    )
    (dataset_dir / "metadata.json").write_text(json.dumps({
        "dataset_id": dataset_id, "source_sha256": source_sha,
        "total_pages": 2, "processed_pages": [1, 2],
    }), encoding="utf-8")

    output_root = tmp_path / "staging"
    result = build_source_rdf(dataset_dir, output_root=output_root)
    assert result["shacl_conforms"] is True
    assert result["published_to_production"] is False
    assert result["complete_source"] is True
    assert result["upper_grade_unit_sections"]["mapped_sections"] >= 3

    graph_file = output_root / source_sha / "source.ttl"
    rdf = Graph().parse(graph_file, format="turtle")
    units = set(rdf.subjects(RDF.type, EX.Unit))
    sections = set(rdf.subjects(RDF.type, EX.UnitSection))
    assert len(units) == 1
    assert len(sections) >= 3
    for section in sections:
        assert len(list(rdf.objects(section, EX.partOfUnit))) == 1
        assert len(list(rdf.objects(section, EX.sourcePage))) == 1
        assert len(list(rdf.objects(section, EX.sourceBlock))) == 1
    assert not list(rdf.triples((None, OWL.sameAs, None)))
