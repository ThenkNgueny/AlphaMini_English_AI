"""Real Corpus candidate v3 RDF/SHACL: Grade, Review and reviewed Word Sense."""
from pathlib import Path
import json

from rdflib import Graph, RDF, URIRef
from rdflib.namespace import SH

from src.ingestion.grade_collections import build_collections
from src.kb.grade_collection_graph import build_grade_collection_graph
from src.kb.pipeline import run_pipeline
from src.mapping.review_mapping_v3 import build_review_graph
from src.mapping.word_sense_v3 import build_reviewed_word_sense_graph
from src.ontology.shacl_validator import validate_graph
from tests.test_reviewed_dataset_linker import reviewed_pair

ROOT=Path(__file__).resolve().parents[1]
EX="https://alphamini.edu.vn/ontology#"


def _pipeline_page(dsid,page):
    folder=ROOT/"data/datasets"/dsid
    d=json.loads((folder/"dataset.json").read_text(encoding="utf-8"))
    pg=next(p for p in d["pages"] if p["page_number"]==page)
    r=run_pipeline(pg["blocks"],pdf_filename=d["source_filename"],
                   total_pages=d.get("total_pages"),dry_run=True,run_shacl=True)
    return d,pg,r


def test_v3_grade_catalogue_validates_and_lists_eight_physical_sources():
    cat=build_collections(ROOT/"TaiLieu",ROOT/"data/datasets")
    graph=build_grade_collection_graph(cat)
    shapes=Graph().parse(ROOT/"ontology/education_shapes.ttl",format="turtle")
    assert validate_graph(graph,shapes_graph=shapes).conforms
    rows=list(graph.query(
        f"PREFIX ex: <{EX}> SELECT ?collection ?dataset "
        "WHERE { ?collection a ex:GradeDatasetCollection; ex:hasVolumeDataset ?dataset. "
        "?dataset a ex:SourceDataset. }"))
    # Preserve the eight historical PDFs while recognizing eight additional
    # official Grade 6-12 PDF sources in the same curriculum catalogue.
    official=[child for grade in cat["collections"]
              for child in grade["children"]]
    assert len(rows)==len(official)==16
    assert len({r[1] for r in rows})==len(official)
    assert len({r[0] for r in rows})==len(cat["collections"])==12


def test_review4_is_standalone_and_five_exercises_preserve_source_blocks():
    d,pg,base=_pipeline_page("ds-8181c9225c20091d",70)
    prov=base["provenance"]
    review=build_review_graph(
        pg["blocks"],source_sha256=d["source_sha256"],
        book_uri="https://alphamini.edu.vn/resource/GS-G3-B2",
        page_uri=str(prov.page_uri_by_number[70]),
        block_uri_by_id=prov.block_uri_by_id,
    )
    reviews=set(review.subjects(RDF.type,URIRef(EX+"Review")))
    tasks=set(review.subjects(RDF.type,URIRef(EX+"ReviewTask")))
    assert len(reviews)==1
    assert len(tasks)>=5
    assert not list(review.triples((None,URIRef(EX+"partOfUnit"),None)))
    for task in tasks:
        assert any(review.objects(task,URIRef(EX+"sourceBlock")))
        assert any(review.objects(task,URIRef(EX+"partOfReview")))
    combined=base["graph"]+review
    sh=Graph().parse(ROOT/"ontology/education_shapes.ttl",format="turtle")
    result=validate_graph(combined,shapes_graph=sh)
    assert result.conforms,result.violations_text[:1500]


def test_source_backed_football_word_sense_shared_across_grades():
    old,new=reviewed_pair()
    graph=build_reviewed_word_sense_graph([
        (old[0],[old[1]],old[2]),(new[0],[new[1]],new[2])
    ])
    terms=list(graph.subjects(RDF.type,URIRef(EX+"WordSense")))
    occurrences=list(graph.subjects(RDF.type,URIRef(EX+"WordOccurrence")))
    assert len(set(terms))==1
    assert len(set(occurrences))==2
    sense=terms[0]
    assert set(graph.objects(sense,URIRef(EX+"hasOccurrence")))==set(occurrences)


def test_review_and_sense_grades_owl_candidate_fails_closed_on_invalid_source_claim():
    import pytest
    from dataclasses import replace
    old,new=reviewed_pair()
    forged=replace(new[1],source_block_uri="urn:fake:source")
    with pytest.raises(ValueError):
        build_reviewed_word_sense_graph([
            (old[0],[old[1]],old[2]),(new[0],[forged],new[2])
        ])
