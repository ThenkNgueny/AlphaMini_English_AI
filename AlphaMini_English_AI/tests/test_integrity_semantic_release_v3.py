"""Nghiệm thu PK/FK, lexical form và fail-closed release gate."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from src.kb.identity_keys_v3 import (
    DatasetIntegrityError, validate_disk_dataset, validate_source_dataset
)
from src.mapping.corpus_lexical_links_v3 import extract_forms, normalize_form
from scripts.acceptance_v3 import assess


def example_dataset():
    sha="a"*64
    block_id="d"+sha[:24]+"-p0001-b0001"
    return {
        "dataset_id":"ds-"+sha[:16],
        "source_sha256":sha,
        "source_filename":"Tieng-anh-3-Global-Success-Tap-1.pdf",
        "total_pages":1,
        "total_blocks":1,
        "pages":[{
            "page_number":1,"block_count":1,
            "blocks":[{
                "block_id":block_id,
                "document_id":sha,
                "source_page":1,"page_number":1,
                "normalized_text":"hello",
                "provenance":{"source_sha256":sha,"page_number":1},
                "parent_block_id":None,
            }]
        }],
    }


def test_pk_fk_valid_source_and_idempotent_identity():
    data=example_dataset()
    result=validate_source_dataset(data)
    assert result.complete
    assert len(result.seen_blocks)==1
    assert result.dataset_id=="ds-"+data["source_sha256"][:16]


@pytest.mark.parametrize("mutator,error", [
    (lambda d: d.update(dataset_id="ds-fake"),"primary key"),
    (lambda d: d["pages"].append(copy.deepcopy(d["pages"][0])),"duplicate PDF page"),
    (lambda d: d["pages"][0]["blocks"][0].update(document_id="x"*64),"document foreign key"),
    (lambda d: d["pages"][0]["blocks"][0].update(source_page=2),"page foreign key"),
    (lambda d: d["pages"][0]["blocks"][0].update(block_id="d"+"b"*24+"-p0001-b0001"),"does not encode"),
    (lambda d: d["pages"][0]["blocks"][0].update(parent_block_id="not-found"),"dangling block parent"),
    (lambda d: d.update(total_blocks=2),"total_blocks"),
])
def test_reject_corrupt_datasets_before_owl_mapping(mutator,error):
    dataset=example_dataset()
    mutator(dataset)
    with pytest.raises(DatasetIntegrityError,match=error):
        validate_source_dataset(dataset)


def test_disk_metadata_must_match_dataset_json(tmp_path):
    data=example_dataset()
    folder=tmp_path/data["dataset_id"]
    folder.mkdir()
    (folder/"dataset.json").write_text(json.dumps(data),encoding="utf-8")
    meta={
        "dataset_id":data["dataset_id"],
        "source_sha256":data["source_sha256"],
        "total_pages":1,
        "processed_pages":[1],
    }
    (folder/"metadata.json").write_text(json.dumps(meta),encoding="utf-8")
    assert validate_disk_dataset(folder).complete
    meta["processed_pages"]=[]
    (folder/"metadata.json").write_text(json.dumps(meta),encoding="utf-8")
    with pytest.raises(DatasetIntegrityError,match="processed_pages"):
        validate_disk_dataset(folder)


def test_vocabulary_lists_produce_lexical_forms_without_guessing_sense():
    forms,state=extract_forms({"normalized_text":"ball, bike, book","content_type":"vocabulary"})
    assert forms==["ball","bike","book"]
    assert state=="FORM_ONLY"
    assert normalize_form("  BOOK  ")=="book"
    forms,state=extract_forms({
        "normalized_text":"glue stick / Mary's",
        "vocabulary_headword":"glue stick",
    })
    assert forms==["glue stick"] and state=="FORM_ONLY"
    forms,state=extract_forms({"normalized_text":"Yes,she is./"})
    assert state=="NEEDS_REVIEW"
    assert len(forms)==1


def test_release_gate_cannot_self_certify_without_gold_data(tmp_path):
    result=assess(
        semantic_report=tmp_path/"semantic-never-supplied.json",
        qa_report=tmp_path/"qa-never-supplied.json",
    )
    assert result["ready_for_production_approval"] is False
    assert result["acceptance_status"]=="NOT_ACCEPTED"
    assert any("Semantic Word Sense" in issue for issue in result["blocking_reasons"])
    assert any("gold NLP QA" in issue for issue in result["blocking_reasons"])
