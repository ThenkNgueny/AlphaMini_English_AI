"""QA snapshot integrity: changing Mapping invalidates old Fuseki QA evidence."""
import json
from pathlib import Path

import pytest

from scripts.qa_gold_acceptance_v3 import source_rdf_revisions
from src.kb.incremental_v3 import file_sha256


def test_source_graph_accepts_only_current_rdf_and_builder(tmp_path,monkeypatch):
    import scripts.qa_gold_acceptance_v3 as qa
    sha="a"*64
    folder=tmp_path/"ds-test"
    folder.mkdir()
    (folder/"dataset.json").write_text('{"test":1}',encoding="utf-8")
    root=tmp_path/"graphs"
    location=root/sha
    location.mkdir(parents=True)
    (location/"source.ttl").write_text("<urn:a> <urn:b> <urn:c> .\n",encoding="utf-8")
    shapes=tmp_path/"shapes.ttl"
    shapes.write_text("<urn:shape> <urn:s> <urn:x> .\n",encoding="utf-8")
    monkeypatch.setattr(qa,"mapping_build_sha256",lambda:"mapped-v1")
    state={
       "source_sha256":sha,
       "dataset_sha256":file_sha256(folder/"dataset.json"),
       "mapping_builder_sha256":"mapped-v1",
       "shapes_sha256":file_sha256(shapes),
       "rdf_sha256":file_sha256(location/"source.ttl"),
       "shacl_conforms":True,"complete_source":True,"rdf_triples":1,
    }
    (location/"state.json").write_text(json.dumps(state),encoding="utf-8")
    sources={sha:(2,1,folder)}
    result=source_rdf_revisions(sources,root=root,shapes=shapes)
    assert result[sha]["mapping_builder_sha256"]=="mapped-v1"
    monkeypatch.setattr(qa,"mapping_build_sha256",lambda:"mapped-v2")
    with pytest.raises(ValueError,match="Stale"):
        source_rdf_revisions(sources,root=root,shapes=shapes)


def test_stale_json_or_shape_change_rejected(tmp_path,monkeypatch):
    import scripts.qa_gold_acceptance_v3 as qa
    sha="b"*64
    folder=tmp_path/"ds-test"
    folder.mkdir()
    (folder/"dataset.json").write_text('{"n":0}',encoding="utf-8")
    r=tmp_path/"graphs"/sha
    r.mkdir(parents=True)
    (r/"source.ttl").write_text("<urn:x> <urn:y> <urn:z> .",encoding="utf-8")
    shape=tmp_path/"shapes.ttl"
    shape.write_text("before",encoding="utf-8")
    monkeypatch.setattr(qa,"mapping_build_sha256",lambda:"m")
    (r/"state.json").write_text(json.dumps({
        "source_sha256":sha,
        "dataset_sha256":file_sha256(folder/"dataset.json"),
        "mapping_builder_sha256":"m","shapes_sha256":file_sha256(shape),
        "rdf_sha256":file_sha256(r/"source.ttl"),
        "shacl_conforms":True,"complete_source":True,"rdf_triples":1,
    }),encoding="utf-8")
    sources={sha:(1,1,folder)}
    assert source_rdf_revisions(sources,root=tmp_path/"graphs",shapes=shape)
    shape.write_text("after",encoding="utf-8")
    with pytest.raises(ValueError,match="Stale"):
        source_rdf_revisions(sources,root=tmp_path/"graphs",shapes=shape)
