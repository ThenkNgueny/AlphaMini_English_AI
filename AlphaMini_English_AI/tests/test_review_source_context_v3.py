"""Source-context previews validate Dataset IDs and preserve human approval boundary."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.review_source_context_v3 import source_excerpt


def _fixture(tmp_path):
    sha="a"*64
    dataset_id="ds-"+sha[:16]
    folder=tmp_path/dataset_id
    folder.mkdir()
    (folder/"dataset.json").write_text(json.dumps({
        "source_sha256":sha,
        "dataset_id":dataset_id,
        "source_filename":"Book One.pdf",
        "pages":[{"page_number":4,"blocks":[
            {"block_id":"block-01","raw_text":"Hello, world!",
             "normalized_text":"hello, world!"}]},
            {"page_number":5,"blocks":[
            {"block_id":"block-02","raw_text":"I can run.",
             "normalized_text":"I can run."}]}],
    }),encoding="utf-8")
    return sha,dataset_id,folder/"dataset.json"


def test_source_context_exact_readback_and_no_mutation(tmp_path):
    sha,dataset_id,source=_fixture(tmp_path)
    before=source.read_bytes()
    evidence=source_excerpt(
        dataset_id=dataset_id,source_sha256=sha,
        block_ids=["block-02","block-01"],datasets_root=tmp_path
    )
    assert [b["page"] for b in evidence["source_blocks"]]==[5,4]
    assert evidence["source_blocks"][1]["normalized_text"]=="hello, world!"
    assert evidence["verified_against_dataset_json"] is True
    assert evidence["verified_against_original_pdf"] is False
    assert source.read_bytes()==before


def test_context_never_trusts_changed_dataset_identity(tmp_path):
    sha,dataset_id,source=_fixture(tmp_path)
    with pytest.raises(ValueError):
        source_excerpt(dataset_id=dataset_id,source_sha256="b"*64,
                       block_ids=["block-01"],datasets_root=tmp_path)
    with pytest.raises(ValueError):
        source_excerpt(dataset_id="../ds-"+sha[:16],source_sha256=sha,
                       block_ids=["block-01"],datasets_root=tmp_path)


def test_context_fails_closed_if_cited_block_missing(tmp_path):
    sha,dataset_id,_=_fixture(tmp_path)
    with pytest.raises(ValueError,match="Referenced source block not found"):
        source_excerpt(dataset_id=dataset_id,source_sha256=sha,
                       block_ids=["nonexistent"],datasets_root=tmp_path)


def test_context_truncation_is_explicit(tmp_path):
    sha,dataset_id,_=_fixture(tmp_path)
    evidence=source_excerpt(dataset_id=dataset_id,source_sha256=sha,
                            block_ids=["block-01"],datasets_root=tmp_path,max_chars=5)
    assert evidence["source_blocks"][0]["truncated"] is True
    assert evidence["source_blocks"][0]["raw_text"]=="Hello"
