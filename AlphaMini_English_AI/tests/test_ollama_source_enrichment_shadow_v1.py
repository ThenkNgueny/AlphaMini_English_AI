"""Fail-closed QA for Ollama shadow draft flow (not Gold)."""
from __future__ import annotations

import json

from scripts.ollama_source_enrichment_shadow_v1 import (
    _source_detail,
    candidate_cases,
    parse_model_draft,
)


def test_silver_enrichment_candidates_are_all_derived_not_hardcoded():
    cases = candidate_cases()
    assert 10 <= len(cases) <= 12
    assert len({(x["source_sha256"], x["unit"], x["word"].casefold())
                for x in cases}) == len(cases)
    assert all(len(x["case_ids"]) == 2 for x in cases)


def test_unknown_source_term_not_promoted_even_with_valid_source_sha():
    cases = candidate_cases()
    normal = next(x for x in cases if x["grade"] == 4)
    assert _source_detail(normal) is None


def test_original_sha_unit_and_exact_sourceblock_are_required():
    source = next(x for x in candidate_cases() if x["grade"] == 1)
    evidence = _source_detail(source)
    assert evidence is not None
    assert evidence["original_pdf_sha256_verified"] is True
    assert evidence["source_graph"].endswith(source["source_sha256"])
    assert evidence["source_block_id"].startswith("d")
    assert source["word"].casefold() in evidence["source_block_text"].casefold()
    changed = dict(source, source_sha256="0" * 64)
    assert _source_detail(changed) is None


def test_model_json_is_always_unverified_even_when_model_says_certain():
    draft = parse_model_draft(json.dumps({
        "meaning_vi": "sân trường", "ipa": "/skuːl/",
        "uncertain": False, "note": "confident",
    }, ensure_ascii=False))
    assert draft["meaning_vi"] == "sân trường"
    assert draft["ipa"] == "/skuːl/"
    assert draft["uncertain"] is True


def test_model_html_or_malformed_draft_is_rejected():
    injected = parse_model_draft(json.dumps({
        "meaning_vi": "<img onerror=alert(1)>",
        "ipa": "ok\nnot ok",
        "note": "<script>fake approval</script>",
    }))
    assert injected["meaning_vi"] == ""
    assert injected["ipa"] == ""
    assert injected["note"] == ""
    assert injected["uncertain"]
    assert parse_model_draft("not json")["meaning_vi"] == ""
    assert parse_model_draft("[]")["ipa"] == ""
