# AlphaMini English AI — OCR / three-arm QA / Ontology execution, 2026-11-25

## Objective results (do not label Gold)

### OCR original-source checks
- Re-ran `python -m scripts.execute_ocr_gold_audit_v3 --no-render`: 16/16 official source PDFs verified by SHA-256 inside `data/canonical`, one additional copy excluded.
- 95/95 Gold-related SourceBlock dataset/canonical metadata and raw OCR membership consistent, 82 original pages rendered; 35 high priority source blocks (11 content and 24 quality-only).
- 7,562 semantic/content flags machine classified into 4,004 classification, 2,952 segmentation, 606 vocabulary meaning. 20,724 OCR confidence/encoding flags; overlap 2,799; total 25,487 unique flagged blocks. Classification is not correction.
- 192 sampled CER/WER references still have ZERO independently transcribed and approved labels; CER/WER **undefined**, release OCR gate BLOCKED. Do not synthesize reference text or reviewer.
- Previous user-approved 3 P0 repairs remain in isolated shadow pending independent Gold, and lexical re-key impact must be addressed before production promotion.

### QA three arms
- Executed `python -m scripts.freeze_silver_benchmark_v2`; **same** 28 bilingual source-anchored cases (14 vi, 14 en), same ontology SHA and dataset inventory.
- Original source-backed Silver tests: KB-only 17/28 (60.7%), RAG-only 4/28 (14.3%), Hybrid 17/28 (60.7%).
- RAG-only frequently produces **zero** source-anchored result rows on CQ10–CQ13/CQ16 and even basic source retrieval CQ01–CQ06; result is diagnostic, not independently graded semantic answer correctness.
- Hybrid does not outperform KB-only on this fixture. Do not assert retrieval improvement or ontology causal uplift. Freeze Gold with independent answers and evidence before publication-level conclusions.
- Machine three-arm output: `data/reports/qa/competency_silver_three_arm_lock_v2.json`.

### Ontology
- Resolved duplicate-ontology-validator blockage by moving the separate reviewed vocabulary SHACL extension to `config/ontology_extensions/reviewed_vocabulary_shapes_v1.ttl` and updating the extension loader plus test fixture. Canonical 2 Turtle files remain authoritative. `python -m scripts.verify_ontology`: 1,601 TBox triples, 1,321 canonical SHACL triples, contract_ok=true.
- Added `src/ontology/evidence_reasoner_v1.py`: three grounded forward rules for Unit->Book->Grade and explicit source/Unit provenance. Reject ambiguous book/grade, missing type, conflicting grades; return per-triple premise proof. No arbitrary inverse expansion: the current TBox has type-domain/inverse mismatches, so don't promote unsound inverse relations.
- Added `tests/test_evidence_reasoner_v1.py`: five isolated safety tests; alongside 3 benchmark consistency tests, **8/8 passed**.
- Added `scripts/evaluate_evidence_reasoner_v1.py`; ran all **16/16** materialized official source RDF files, inspecting **1,420,706 source triples**, deriving **89,259 shadow triples with 89,259 verified premise sets**, **0 structural issues reported by these three rules**. This is machine proof integrity, NOT expert semantic correctness or SHACL clearance of production ontology revisions.
- `data/reports/qa/evidence_reasoner_isolated_smoke_v1.json` is the full 16-volume report. No production graph mutations.
- Five targeted reviewed-vocabulary/ontology-consolidation tests also passed using `.venv/Scripts/python.exe`. System `python` interpreter lacks PyYAML, while project venv has version 6.0.2; run tests from venv.

## Remaining independent release gates
1. Teacher/reviewer independently checks OCR against SHA-verified printed PDFs, accepts/corrects 95 Gold evidence items and 192 stratified transcription samples (or documented acceptance sample policy), computes defensible CER/WER.
2. Triage or correct 25,487 unique flagged SourceBlocks, prioritizing semantic Gold blocks and 2 suspicious encoding cases, with source trace and reversible staging.
3. Independently freeze Gold QA with valid answer and citations; compare all three modes on controlled identical fixture and selected source-graph snapshots; disclose whether RAG has matching retrieval scope, stale index, or API query mismatch.
4. Inspect ontology TBox inverse-property/domain mismatches, propose separate controlled revisions, SHACL/OWL consistency verification, run measured isolated before/after Gold ablation, only then promote to production with rollback.

**Overall release status: BLOCKED ON INDEPENDENT OCR/GOLD REVIEW. Not 100% qualified.**
