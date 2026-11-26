# AlphaMini English AI — Continuation audit, 2026-11-25

## Verified intervention
1. Re-validated OCR acceptance using `.venv/Scripts/python.exe -m scripts.score_ocr_gold_review_v1`. Original PDF SHA unchanged, but original PDF text review 0/95 and independent CER/WER ground truth 0/192; release status `OCR_ACCEPTANCE_BLOCKED_REVIEW_NOT_COMPLETE`. The 7,562 content flags and 20,724 quality flags are machine-triaged, not independently disposed.
2. Verified canonical ontology using `.venv/Scripts/python.exe -m scripts.verify_ontology`: 1,601 TBox triples, 1,321 SHACL triples, `contract_ok=True`. Previous three isolated Ontology rules have 89,259 premise-backed inferences on 16 materialized source graphs, not production claims.
3. Diagnosed locked original Silver 28: KB-only 17 PASS, RAG-only 4 PASS, Hybrid 17 PASS. Generated `data/reports/qa/competency_silver_diagnostics_v3.json` with 24 failing Silver cases. Crucial: `src/web/routes_chat.py` deliberately returns `rows = kb.rows if kb is not None else []`; RAG evidence appears in `evidence[].raw`. Thus `rows=0` does **not** prove zero RAG hits; original rubric inspected the KB-specific rows.
4. Ran a live RAG-only CQ01 probe. Before repair it reported `rag_telemetry.status=unavailable` and zero evidence. Direct exception trace isolated the real defect: `KBBackedRagService.search()` preferred an existing **stale shared all-units E5 index**; `KBRagProvider._kb_matches()` rebuilt a *per-unit* index on failure, but the retry again read the stale shared index. Patched `src/rag/pipeline_adapter.py` to rebuild the exact preferred shared index when its manifest exists, or the per-unit index otherwise. After patch direct RAG returned `answered`, 3 source hits.
5. New `scripts/rag_silver_evidence_v3.py` validates every RAG citation against registered PDF source SHA, Dataset ID, source graph, grade, volume, physical page and actual Dataset SourceBlock IDs. Invalid citations are rejected and never silently used as rows. Benchmark adapter does not change public Chat API's fields, only score input.
6. `scripts/probe_rag_silver_evidence_v3.py` re-executed **all 28 bilingual Silver** original fixture cases using live native `rag_only` after repair; report `data/reports/qa/rag_evidence_silver_28_v3.json`. Results: **7 PASS, 21 FAIL**, 5 actual answered-with-source cases, 23 insufficient evidence, 290 canonical SourceBlock references verified, 0 rejected citations. CQ01 both vi/en PASS; CQ07 both and CQ09 both PASS for safety/abstention; CQ10 en PASS. Some CQs intentionally require cross-grade or structured reasoning that RAG's strict single-Unit passage router does not support; do not defeat source scope guards to chase benchmark pass count.
7. Regressions: 7/7 index-rebuild/evidence safety tests PASS; 8/8 evidence-scoring/diagnostic tests PASS; prior 11/11 Ontology/consolidation/three-arm tests PASS. Larger suite status should be reported separately (not assumed).
8. Source original, canonical, Fuseki production, human Gold approvals not deliberately changed. Native RAG rebuild updated only the index under data/rag/kb; no indiscriminate index deletion, model switch or new OCR assertions.

## Code and reports
- `src/rag/pipeline_adapter.py` (stale shared-index fix)
- `scripts/rag_silver_evidence_v3.py`, `tests/test_rag_silver_evidence_v3.py`
- `scripts/diagnose_competency_three_arm_v3.py`, `tests/test_diagnose_competency_three_arm_v3.py`
- `scripts/probe_rag_silver_evidence_v3.py`, `scripts/probe_rag_exception_v3.py`
- `tests/test_rag_shared_index_repair_v3.py`
- `data/reports/qa/competency_silver_diagnostics_v3.json`
- `data/reports/qa/rag_evidence_silver_28_v3.json`
- `data/reports/ocr_acceptance_v1/acceptance_gate.json`

## Objective limitations
- Old 4/28 vs new 7/28 are **not** a clean causal improvement measurement; runtime code and measurement representation changed. No Gold semantic accuracy is certified.
- Native RAG is intentionally single-book/single-Unit in many content paths; use a capability-aware evaluation matrix. Do not fabricate cross-grade ability by broadening source scope without exact evidence.
- Reviewer must independently transcribe/check original PDF before OCR can achieve its CER<=1%/WER<=2% acceptance targets; those metrics remain undefined.
- Future ontology before/after release still requires frozen independent Gold, isolated Fuseki snapshots, SHACL, and proof review.
