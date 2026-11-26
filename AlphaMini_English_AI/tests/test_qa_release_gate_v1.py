from scripts.qa_release_gate_v1 import assess

def ready_inputs():
    o={"checks":{
        "all_original_pdf_SHA_unchanged":True,
        "p2_all_95_attested_against_original_PDF":True,
        "p3_all_7562_and_20724_quality_independently_dispositioned":True,
        "p4_all_192_have_independent_reference_text":True,
        "p4_CER_at_most_1_percent":True,
        "p4_WER_at_most_2_percent":True,
    }}
    ids=[f"case-{i}" for i in range(28)]
    b={"fixture_sha256":"sha","same_cases_all_modes":True,
       "selected_case_ids":ids, "metrics":{m:{"total":28} for m in ("kb","rag","hybrid")},
       "cases":{m:[{"id":i} for i in ids] for m in ("kb","rag","hybrid")},
       "status":"CONTROLLED_SILVER_NOT_HUMAN_GOLD"}
    n={"sources":[{"status":"READ_ONLY_PROOFS_VERIFIED",
                   "proofs_verified":1,"shadow_inferred_triples":1} for _ in range(16)]}
    return o,b,n

def test_silver_cannot_pass_release_even_with_ocr_confirmed():
    o,b,n=ready_inputs()
    result=assess(o,b,n,"sha")
    assert result["status"]=="RELEASE_BLOCKED"
    assert result["checks"]["qa_gold_reference_approved"] is False
    assert result["checks"]["ontology_isolated_gold_ablation_approved"] is False

def test_bad_fixture_hash_blocks_fair_comparison():
    o,b,n=ready_inputs()
    assert not assess(o,b,n,"tampered")["checks"]["qa_three_arm_fair_source_contract_run"]

def test_pdf_sha_not_enough_for_ocr_acceptance():
    o,b,n=ready_inputs()
    o["checks"]["p4_all_192_have_independent_reference_text"]=False
    result=assess(o,b,n,"sha")
    assert result["checks"]["ocr_all_pdf_hashes_match"]
    assert not result["checks"]["ocr_192_groundtruth_human_verified"]

def test_ontology_proof_only_is_not_gold_ablation():
    o,b,n=ready_inputs()
    result=assess(o,b,n,"sha")
    assert result["checks"]["ontology_16_sources_machine_proof_valid"]
    assert not result["checks"]["ontology_isolated_gold_ablation_approved"]
