"""Global Success uploads use one existing Fuseki primary KB with approval gates."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from src.web.new_grade_ingest_v3 import (
    ingest_global_success_into_primary,
    is_global_success_source,
    is_new_grade_global_success,
)


def _physical_source(tmp_path, grade, volume):
    filename = f"Tieng-Anh-{grade}-Global-Success-Tap-{volume}.pdf"
    path = tmp_path / filename
    path.write_bytes(b"%PDF-1.4\n%safe-local-fixture\n")
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    folder = tmp_path / ("ds-" + sha[:16])
    folder.mkdir()
    (folder / "dataset.json").write_text(
        json.dumps({"source_sha256":sha,"dataset_id":folder.name}),
        encoding="utf8",
    )
    return filename, path, folder, sha


def test_grade6_and_legacy_baseline_routing_are_single_primary():
    assert is_new_grade_global_success("Tieng-Anh-6-Global-Success-Tap-1.pdf")
    assert is_new_grade_global_success("Tiếng Anh 6 Global Success Tập 2.pdf")
    assert not is_new_grade_global_success("Tieng-Anh-5-Global-Success-Tap-2.pdf")
    assert not is_new_grade_global_success("English 6 Different Publisher.pdf")
    for grade in (1,2,3,4,5,6):
        assert is_global_success_source(
            f"Tieng-Anh-{grade}-Global-Success-Tap-1.pdf"
        )
    assert not is_global_success_source("English Grade 3 Book.pdf")


def _mock_success(monkeypatch, sha):
    import src.web.new_grade_ingest_v3 as workflow
    import src.ingestion.grade_collections as sources
    import src.kb.incremental_v3 as rdf
    import src.mapping.refresh_lexical_v3 as lexical
    import scripts.sync_v3_primary as primary
    from scripts.sync_v3_isolated import SOURCE_URI_PREFIX

    events=[]
    monkeypatch.setattr(workflow,"require_production_publish_approval",
                        lambda _client:events.append("approved"))
    monkeypatch.setattr(rdf,"build_source_rdf",lambda *_a, **_k:{
        "dataset_sha256":"b"*64,"rdf_triples":22,"shacl_conforms":True
    })
    monkeypatch.setattr(lexical,"refresh_lexical_graph",
                        lambda:{"cache_hit":False})
    monkeypatch.setattr(primary,"sync_primary",lambda *,execute:{
        "dataset":"AlphaminiEnglishAi","status":"COMPLETE_EXACT_VERIFIED",
        "verified_unchanged_graphs":[],
        "results":[{"uri":SOURCE_URI_PREFIX+sha,
                    "status":"EXACT_VERIFIED","triples":22}]
    })
    return events


def test_grade6_writes_only_primary_after_source_shacl_and_user_approval(
    monkeypatch,tmp_path,
):
    import src.web.new_grade_ingest_v3 as workflow
    filename,path,folder,sha=_physical_source(tmp_path,6,1)
    stages=[]
    events=_mock_success(monkeypatch,sha)
    monkeypatch.setattr(workflow,"register_uploaded_source",
                        lambda *_a,**_k:{
                            "sha256":sha,"dataset_id":folder.name
                        })
    result=ingest_global_success_into_primary(
        original_filename=filename,stored_pdf=path,dataset_dir=folder,
        on_progress=lambda stage,msg:stages.append(stage),
    )
    assert result["published_to_primary"] is True
    assert result["semantic_gold_accepted"] is False
    assert result["primary_sync"]["dataset"]=="AlphaminiEnglishAi"
    assert result["graph_uri"].endswith(sha)
    assert stages==["CATALOGUE","RDF_SHACL","LEXICAL","PRIMARY_VERIFIED"]
    assert events==["approved"]


def test_existing_grade_source_same_sha_updates_same_graph_without_copy(
    monkeypatch,tmp_path,
):
    import src.web.new_grade_ingest_v3 as workflow
    filename,path,folder,sha=_physical_source(tmp_path,5,1)
    _mock_success(monkeypatch,sha)
    monkeypatch.setattr(workflow,"build_collections",lambda:{
        "collections":[{"grade":5,"children":[
            {"volume":1,"source_sha256":sha}
        ]}]
    })
    def forbid_registry(*args,**kwargs):
        pytest.fail("Grade 1-5 must not create duplicate source registry entries")
    monkeypatch.setattr(workflow,"register_uploaded_source",forbid_registry)
    result=ingest_global_success_into_primary(
        original_filename=filename,stored_pdf=path,dataset_dir=folder,
    )
    assert result["entry"]["sha256"]==sha
    assert result["published_to_primary"] is True


def test_source_fails_shacl_without_any_fuseki_publish(monkeypatch,tmp_path):
    import src.web.new_grade_ingest_v3 as workflow
    import src.kb.incremental_v3 as rdf
    import scripts.sync_v3_primary as primary
    filename,path,folder,sha=_physical_source(tmp_path,6,2)
    monkeypatch.setattr(workflow,"require_production_publish_approval",lambda _:None)
    monkeypatch.setattr(workflow,"register_uploaded_source",lambda *_a,**_k:{
        "sha256":sha,"dataset_id":folder.name,
    })
    monkeypatch.setattr(rdf,"build_source_rdf",lambda *_a,**_k:{
        "shacl_conforms":False,
    })
    monkeypatch.setattr(primary,"sync_primary",lambda **kwargs:
                        pytest.fail("Failed SHACL must block the primary publish"))
    with pytest.raises(RuntimeError,match="failed SHACL"):
        ingest_global_success_into_primary(
            original_filename=filename,stored_pdf=path,dataset_dir=folder,
        )


def test_missing_production_approval_prevents_source_registry_and_rdf_changes(
    monkeypatch,tmp_path,
):
    import src.web.new_grade_ingest_v3 as workflow
    filename,path,folder,sha=_physical_source(tmp_path,6,2)
    def disallow(_client):
        raise PermissionError("Production publish approval missing")
    monkeypatch.setattr(workflow,"require_production_publish_approval",disallow)
    monkeypatch.setattr(workflow,"register_uploaded_source",lambda *_a,**_k:
                        pytest.fail("No registry mutation without approval"))
    with pytest.raises(PermissionError,match="approval"):
        ingest_global_success_into_primary(
            original_filename=filename,stored_pdf=path,dataset_dir=folder,
        )


def test_duplicate_grade_volume_sha_is_rejected(monkeypatch,tmp_path):
    import src.web.new_grade_ingest_v3 as workflow
    filename,path,folder,sha=_physical_source(tmp_path,4,1)
    _mock_success(monkeypatch,sha)
    monkeypatch.setattr(workflow,"build_collections",lambda:{
        "collections":[{"grade":4,"children":[
            {"volume":1,"source_sha256":"b"*64}
        ]}]
    })
    with pytest.raises(ValueError,match="another source SHA"):
        ingest_global_success_into_primary(
            original_filename=filename,stored_pdf=path,dataset_dir=folder,
        )
