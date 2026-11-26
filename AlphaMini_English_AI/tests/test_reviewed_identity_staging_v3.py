"""Staging identity review must have exact eight-PDF provenance closure."""
import json

import pytest
from rdflib import Graph, RDF, URIRef

from src.kb.compile_identity_reviews_v3 import compile_identity_reviews
from src.kb.reviewed_identity_staging_v3 import candidate_identity_resolution
from src.mapping.reviewed_word_senses_v3 import EX
from tests.test_identity_review_compiler_v3 import setup


def prepare(tmp_path,monkeypatch):
    reviewer,folder,rdf_root=setup(tmp_path,monkeypatch)
    source_graphs={}
    from src.kb.compile_identity_reviews_v3 import REVIEWED_IDENTITIES_URI
    for i in range(8):
        sha=chr(ord("a")+i)*64
        source_file=folder.parent/("ds-"+sha[:16])/"dataset.json"
        source_dir=source_file.parent
        source_dir.mkdir(exist_ok=True)
        source_file.write_text(json.dumps({"source_sha256":sha}),encoding="utf-8")
        rdf=rdf_root/sha
        rdf.mkdir(exist_ok=True)
        if not (rdf/"identity_collisions.json").exists():
            (rdf/"identity_collisions.json").write_text("{}",encoding="utf-8")
        source=Graph()
        if i==0:
            source.parse(rdf/"source.ttl",format="turtle")
        source_graphs["urn:alphamini:kb-v3:source:"+sha]=source
    semantic=tmp_path/"semantic"
    report=tmp_path/"report.json"
    compile_identity_reviews(
        csv_path=reviewer,rdf_root=rdf_root,dataset_root=folder.parent,
        out_ttl=semantic/"reviewed_identities.ttl",
        report_path=report,
    )
    params=dict(
        source_graphs=source_graphs,dataset_root=folder.parent,rdf_root=rdf_root,
        reviewed_ttl=semantic/"reviewed_identities.ttl",
        report_path=report,review_csv=reviewer,
    )
    return params


def test_staged_identity_decision_has_real_8_book_block_refs(tmp_path,monkeypatch):
    params=prepare(tmp_path,monkeypatch)
    result=candidate_identity_resolution(**params)
    assert result is not None
    assert result[0]=="urn:alphamini:kb-v3:reviewed-identity-resolutions"
    assert len(set(result[1].subjects(RDF.type,EX.ReviewedIdentityResolution)))==1


def test_staged_identity_decision_rejects_sourceblock_tampering(tmp_path,monkeypatch):
    params=prepare(tmp_path,monkeypatch)
    parent=params["source_graphs"]["urn:alphamini:kb-v3:source:"+"a"*64]
    parent.remove((URIRef("urn:sourceblock:block-a"),RDF.type,EX.SourceBlock))
    with pytest.raises(ValueError,match="missing SourceBlock"):
        candidate_identity_resolution(**params)
