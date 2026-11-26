"""Final OCR shadow QA, acceptance and cross-graph production migration guard."""
from __future__ import annotations
from scripts.execute_ocr_gold_audit_v3 import OUTPUT,load


def test_shadow_mapping_regression_and_shacl_are_green_without_publishing():
    d=load(OUTPUT/"p0_user_chat_shadow_qa_v2.json")
    assert d["status"]=="ISOLATED_SHADOW_KB_SOURCE_SHACL_PASS_PRODUCTION_NOT_PUBLISHED"
    assert d["user_chat_approval_recorded"]==3
    assert d["shadow_books_validated"]==3
    assert d["source_identity_and_block_counts_preserved"] is True
    assert d["title_reconstructions_evidence_linked"]==2
    assert d["targeted_shadow_exact_text_query_found"]=="a kite"
    assert [x["mapped_triples"] for x in d["mapper_dry_run"]]==[972,972]
    assert all(x["shacl_conforms"] and x["shacl_violations"]==0 for x in d["mapper_dry_run"])
    assert d["production_dataset_or_canonical_mutated"] is False
    assert d["Fuseki_primary_mutated"] is False
    assert d["RAG_vector_index_rebuilt"] is False
    assert d["human_gold_approved"] is False


def test_production_source_and_lexical_graph_require_joint_migration():
    d=load(OUTPUT/"p0_fuseki_promotion_impact_v2.json")
    assert d["status"]=="PRODUCTION_PROMOTION_BLOCKED_UNTIL_CROSS_GRAPH_LEXICAL_REKEY_VALIDATED"
    assert len(d["impacted_named_graphs"])==2
    assert d["impacted_literal_triples"]==7
    assert d["source_graph_literal_triples"]==5
    assert d["lexical_graph_literal_triples"]==2
    assert d["sourceRawText_preservation_required"] is True
    assert d["lexical_resource_form_key_rebuild_required"] is True
    assert d["direct_production_single_property_replacement_safe"] is False
    assert d["no_update_endpoint_called"] is True
    assert d["production_source_graph_changed"] is False


def test_completion_status_does_not_conflate_chat_consent_with_gold_ground_truth():
    d=load(OUTPUT/"completion_status_20261124.json")
    assert d["user_chat_approval_scope"]["machine_repair_proposals_user_approved"]==3
    assert d["pdf_sources_sha_verified"]==16
    assert d["p2"]["gold_evidence_machine_provenance_consistent"]==95
    assert d["p3"]["unique_risk_blocks"]==25487
    assert d["p4"]["independently_transcribed_reference_samples"]==0
    assert d["p4"]["CER"] is None
    assert d["p4"]["WER"] is None
    assert d["global_acceptance"]=="BLOCKED_NOT_YET_100_PERCENT_VERIFIED_OCR"
