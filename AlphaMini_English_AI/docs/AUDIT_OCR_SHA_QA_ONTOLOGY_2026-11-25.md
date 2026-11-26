# AlphaMini English AI — Audit execution 2026-11-25

## Scope and verified facts
- Ran `python -m scripts.execute_ocr_gold_audit_v3 --no-render` successfully (read-only for official content). SHA-256 verified 16/16 official PDFs inside data/canonical; excluded one extra nonofficial canonical PDF.
- All 95 Gold-related SourceBlock metadata and raw OCR membership consistent; 82 PDF pages rendered previously/available for review. 11 directly flagged blocks, 24 additional OCR-quality-only flags, 35 high-priority blocks. 0/95 independently human-confirmed.
- 7,562 content warnings triaged: 4,004 ungrounded classification, 2,952 ambiguous segmentation, 606 ambiguous vocabulary semantics. Additional 20,724 OCR-quality flagged blocks; overlapping 2,799, giving 25,487 unique flagged blocks. These are pending independent decisions, not automatically corrected errors.
- OCR CER/WER: no independently transcribed ground truth among 192 stratified samples, so metrics cannot be reported and OCR acceptance is BLOCKED.
- `python -m scripts.audit_competency_readiness_v1`: 16 registered PDF slots, 1,624 pages processed, 89,088 unverified SourceBlocks; 384 candidate CQ questions (192 vi, 192 en), 0 independently approved Gold. CQ14/CQ15 machine invariant tests exist but not natural-language Gold.
- `python -m scripts.prepare_ontology_ablation_v2`: ONTOLOGY_ABLATION_BLOCKED; no independently frozen Gold, no verified before/after isolated graph snapshots, no alternate version, no human grading. Existing Rag/Hybrid paired report is machine Silver, NOT expert Gold accuracy.
- `python -m scripts.verify_ontology` failed because an auxiliary shape file `ontology/reviewed_vocabulary_shapes_v1.ttl` exists while its verifier explicitly allows only `education.ttl` and `education_shapes.ttl`. The auxiliary file is referenced by `src/ingestion/reviewed_vocab_promotion_v1.py` and tests, so deleting it blindly could break vocabulary promotion.
- Focused pytest group was interrupted by execution time limit of 180 seconds after progress dots; NOT a passing full test suite. No production RDF/Fuseki write or authoritative book-text change was made in this audit.

## Next concrete release gates
1. Obtain independent page-level review of the 35 priority OCR blocks and 192 stratified samples, recording source image, reference text, reviewer and decision. Compute CER/WER only then.
2. Resolve warnings by risk and source evidence (start with Gold-related, two suspicious encoding blocks, then critical confidence) using staged corrections; validate exact source SHA and do not automatically approve guesses.
3. Freeze a human-attested Gold QA dataset, verify identities and evidence; run isolated, identical KB-only/RAG-only/Hybrid benchmarks, recording retrieval, citation, accuracy, latency, abstention and hallucinations. Existing paired Silver reports may be used only for regression.
4. Reconcile auxiliary reviewed vocabulary SHACL file with canonical ontology contract without removing the module's validation. Run ontology validator and focused tests.
5. Stage proposed Ontology rules with proof traces and SHACL validation in isolation; perform pinned before/after ablation and only publish when all gates pass.

## Evidence paths
- `data/reports/ocr_acceptance_v1/summary.json`
- `data/reports/ocr_acceptance_v1/p2_gold_95_review.csv`
- `data/reports/ocr_acceptance_v1/p3_ocr_7562_triage.csv`
- `data/reports/ocr_acceptance_v1/p3_merged_25487_priority.csv`
- `data/reports/ocr_acceptance_v1/p4_stratified_ground_truth.csv`
- `data/reports/qa/ontology_ablation_readiness_v2.json`
- `data/reports/qa/competency_v2_final_rag_vs_hybrid_28.json`
