"""Full staging semantic FK validation uses real named source graphs."""
import hashlib
import json
from pathlib import Path

import pytest
from rdflib import Graph, Literal, RDF, URIRef

from src.kb.incremental_v3 import file_sha256
from src.kb.reviewed_staging_validation_v3 import (
    candidate_reviewed_graph, EX, RES, REVIEWED_URI, SOURCE_URI_PREFIX,
)
from src.mapping.reviewed_word_senses_v3 import build_reviewed_word_senses


def _fixtures(root:Path):
    sha="a"*64
    eid=hashlib.sha256((sha+"|source-b1|0").encode("utf-8")).hexdigest()[:32]
    source_block=URIRef("urn:source-b1")
    evidence=RES[f"GS-LEXICAL-EVIDENCE-{eid}"]
    form=RES["GS-LEXICAL-FORM-test"]
    lexical=Graph()
    lexical.add((evidence,RDF.type,EX.LexicalEvidence))
    lexical.add((evidence,EX.sourceBlock,source_block))
    lexical.add((evidence,EX.inSourceDataset,RES[f"GS-SOURCE-DATASET-{sha}"]))
    lexical.add((evidence,EX.evidenceOfLexicalForm,form))
    lexical.add((form,EX.normalizedLexicalForm,Literal("book")))
    approved={eid:{
        "evidence_id":eid,"source_sha256":sha,
        "block_id":"source-b1","form_index":"0","normalized_form":"book",
        "pos":"noun","sense_id":"book-for-reading",
    }}
    reviewed,stats=build_reviewed_word_senses(approved,lexical)
    sources={}
    dataset_root=root/"datasets"
    dataset_root.mkdir()
    for number in range(8):
        candidate_sha=chr(ord("a")+number)*64
        folder=dataset_root/("ds-"+candidate_sha[:16])
        folder.mkdir()
        (folder/"dataset.json").write_text(json.dumps({
            "source_sha256":candidate_sha,
        }),encoding="utf-8")
        graph=Graph()
        if candidate_sha==sha:
            graph.add((source_block,RDF.type,EX.SourceBlock))
        sources[SOURCE_URI_PREFIX+candidate_sha]=graph
    semantic=root/"semantic"
    semantic.mkdir()
    lexical.serialize(destination=semantic/"lexical_forms.ttl",format="turtle")
    reviewed.serialize(destination=semantic/"reviewed_senses.ttl",format="turtle")
    reviews=root/"review.csv"
    reviews.write_text("review,source\nAPPROVED,book\n",encoding="utf-8")
    report=root/"semantic_acceptance.json"
    report.write_text(json.dumps({
        "all_source_occurrences_reviewed":True,
        "unresolved_senses":0,"critical_false_merges":0,
        "evidence_fk_validated":True,
        "shacl_conforms":True,
        "semantic_builder_sha256":__import__("src.kb.review_fingerprints_v3",fromlist=["sense_build_sha256"]).sense_build_sha256(),
        "status":"SOURCE_REVIEWED_LOCAL_ONLY",
        "annotations_sha256":file_sha256(reviews),
        "rdf_sha256":file_sha256(semantic/"reviewed_senses.ttl"),
        "lexical_rdf_sha256":file_sha256(semantic/"lexical_forms.ttl"),
        "dataset_revisions":{
            folder.name:file_sha256(folder/"dataset.json")
            for folder in dataset_root.iterdir()
        },
        "dataset_sha_inventory":sorted(
            json.loads((folder/"dataset.json").read_text())["source_sha256"]
            for folder in dataset_root.iterdir()
        ),
        "rdf_triples":len(reviewed),"word_occurrences":stats["word_occurrences"],
    }),encoding="utf-8")
    return dict(semantic_root=semantic,report_path=report,
                reviews_path=reviews,dataset_root=dataset_root,
                sources=sources,lexical=lexical)


def test_reviewed_semantic_graph_stages_only_with_8_source_fks(tmp_path):
    params=_fixtures(tmp_path)
    uri,graph=candidate_reviewed_graph(**params)
    assert uri==REVIEWED_URI
    assert len(list(graph.subjects(RDF.type,EX.WordOccurrence)))==1
    params["reviews_path"].write_text("review,source\nPENDING,book\n",encoding="utf-8")
    assert candidate_reviewed_graph(**params) is None


def test_staging_rejects_wrong_physical_sourceblock(tmp_path):
    params=_fixtures(tmp_path)
    known=next(graph for name,graph in params["sources"].items()
               if name==SOURCE_URI_PREFIX+"a"*64)
    known.remove((URIRef("urn:source-b1"),RDF.type,EX.SourceBlock))
    with pytest.raises(ValueError,match="not in its actual PDF graph"):
        candidate_reviewed_graph(**params)
