# AlphaMini — Source Coverage, Competency Questions & Human Gold QA

## Scope and invariants (2026-11-23)

Architecture stays **one Fuseki primary dataset /AlphaminiEnglishAi**, one official source manifest with 16 SHA-identified Global Success PDFs, existing Dataset JSON, RDF source graphs, ontology, SHACL and unchanged OCR. No LLM/embedding changes, no production writes or PDF deletion.

The confirmed Global Success catalogue has **16 grade/book slots**: Grades 1–2 each have one book, Grades 3–6 have two volumes, and **Grades 7–12 each have one book**. All **16/16** source PDFs are SHA-registered and all **1,624 PDF pages** have been processed. The previous 22-slot count was a configuration error; there are **no six missing Volume 2 books** in Grades 7–12. OCR and Gold QA still require independent review.

## Auditing and using source coverage

From VS Code at `D:\DuAn\AlphaMini_English_AI`:

```powershell
.\.venv\Scripts\python.exe -m scripts.audit_source_coverage_v1 --write
.\.venv\Scripts\python.exe -m scripts.audit_source_coverage_v1 --check
.\.venv\Scripts\python.exe -m scripts.audit_source_coverage_v1 --grade 7
.\.venv\Scripts\python.exe -m scripts.audit_source_coverage_v1 --grade 7 --volume 2
```

Output: `data/reports/coverage/source_coverage_v1.json`, built solely from `data/collections/official_sources.json` and source Dataset JSON; it requires no physical `TaiLieu` directory or live Fuseki.

The read-only API `GET /api/chat/coverage` accepts optional `grade`, `volume`, `page`, and returns the audited scope and the matching slot list.

- `SOURCE_DATASET_COMPLETE` means the registered PDF's Dataset has a complete page list; it **does not** mean human-reviewed content, correct OCR, complete vocab, or full curriculum coverage.
- `SOURCE_PAGES_PARTIAL` / `SOURCE_DATASET_INVALID` means no reliable complete source assertion.
- `REGISTERED_SCOPE_PARTIAL` means some locally configured volume is unregistered or an existing source is incomplete.
- `SOURCE_NOT_REGISTERED` means an ACTUALLY configured volume has no registered source. `OUTSIDE_CONFIGURED_VOLUMES` means the requested volume is not part of the textbook structure (for example Grade 7 Volume 2) and must not be presented as a missing source.
- `PAGE_OUTSIDE_SOURCE_PDF` is a provable page-range negative **for one registered book**.
- `NOT_OBSERVED_IN_REGISTERED_SOURCES` is **never** a negative claim about books which were not loaded.

The Chat answer contract adds `coverage` and `kb_telemetry.source_scope`; the source drawer reports registered vs missing sources. When the answer depends on insufficient examples and the grade is only partially covered, the assistant appends a precise **source coverage caveat**, not a made-up textbook answer.

## Competency Questions (CQs): exact purpose

`data/qa_eval/competency_questions_v1.json` defines 16 CQ capabilities including catalogue-boundary checks (CQ09), source-grounded facts, lexical review, multipart questions, cross-grade evidence and provenance. CQ09 now tests that Grade 7–12 Volume 2 is outside the known catalogue, not an unregistered book.

A **CQ specification is not an executed test**. `candidate_counts` and `uncovered_cq_ids` explicitly show which CQ categories already have real candidate questions and which categories still require source-backed test authoring. Nothing is marked as implemented simply because it is listed.

## Gold QA without synthetic approval

```powershell
.\.venv\Scripts\python.exe -m scripts.competency_gold_v1 --build
.\.venv\Scripts\python.exe -m scripts.competency_gold_v1 --stats
.\.venv\Scripts\python.exe -m scripts.competency_gold_v1 --inspect --limit 5
```

`--build` constructs a **deterministic bilingual PENDING review queue** `data/qa_eval/competency_gold_candidates_v1.json` from registered source PDF SHA, normalized Dataset pages/SourceBlocks, and source-derived Unit profiles. Current expanded wave: **384 candidates**, 192 Vietnamese + 192 English, 14 of 16 CQ types, zero human approvals, and zero machine-invalid source anchors. CQ14 (idempotent updates) and CQ15 (stale/tampered provenance) remain isolated system invariants rather than natural-language QA tests. Candidates are **not certified Gold** even if their source block matches.

Candidate IDs and `evidence_signature` are stable. Repeated generation preserves a previous individual approval **only** when the question, expected facts, source blocks, SHA, page digests, and scope are identical. Changed source pages or question definitions invalidate the approval.

To approve one candidate, an independent reviewer must inspect the **original source PDF**, confirm the expected fact and scope, then explicitly sign:

```powershell
.\.venv\Scripts\python.exe -m scripts.competency_gold_v1 --approve "CQ01-g01v1-vi" --reviewer "Họ tên người duyệt" --note "Đã mở PDF gốc, xác minh Unit, trang và đúng SourceBlock" --pdf-checked
```

The command checks that the source page SHA and SourceBlock are still unchanged, and requires a nonempty individual reviewer name and detailed note. **Do not run `--approve` unless a real person has reviewed that exact PDF and expected answer.** `--compile` refuses Gold output if **any** candidate remains unapproved, is stale, lacks the original PDF check, or the dataset scope is invalid:

```powershell
.\.venv\Scripts\python.exe -m scripts.competency_gold_v1 --compile
```

Gold file `data/gold/competency_gold_v1.json` **is intentionally not created** while teacher approvals are pending. Any automatic evaluation based on an unreviewed question set must remain `SILVER_MACHINE_ONLY_NOT_GOLD`.

## Reproducible source-grounded baseline and later comparison

```powershell
.\.venv\Scripts\python.exe -m scripts.competency_gold_v1 --baseline --limit 12
.\.venv\Scripts\python.exe -m scripts.competency_gold_v1 --baseline --limit 40
# Only AFTER independently reviewed Gold exists:
.\.venv\Scripts\python.exe -m scripts.competency_gold_v1 --evaluate-gold
```

Output: `data/reports/qa/competency_machine_baseline_v1.json`. It contains individual case IDs/CQ IDs, source SHA integrity status, anchored SourceBlock hits, source-only QA status, and any exact excerpt text coverage. It uses **KB-only** requests to `/api/chat`, never RAG/LLM, and does not mutate Fuseki. Report status always discloses the limitation; `human_gold_semantic_accuracy` remains `null` until independently graded content decisions exist. Text substring coverage and SourceBlock match are **proxies**, not expert judgments of correctness.

Existing `scripts.qa_grade1_12_benchmark` Silver tests remain available separately; they cannot replace Gold.

### Baseline A/B ngày 23-11-2026

Vòng thử nghiệm đầu trên cùng 12 câu (8 ca có tiêu chí đối chiếu nội dung dạng mặt chữ) được lưu trong `data/reports/qa/competency_machine_baseline_pre_scopefix_v1.json`. Kết quả trước sửa: 6/8 câu khớp nguồn theo proxy, 0/2 ca CQ06 (câu ví dụ Unit 1 lớp 1) khớp nguồn. Kiểm tra live cho thấy parser bỏ qua số lượng diễn đạt bằng chữ và `source_sentence_batch_v3.py` truy xuất toàn bộ 16 sách mà không giới hạn grade/volume/unit, khiến câu lớp 3 xuất hiện trong yêu cầu lớp 1. Đã sửa **tổng quát** phần đếm `một / one` và dùng grade/volume/page range của Unit profile SHA-verified để giới hạn SPARQL ở corpus sentences. Sau sửa trên đúng mẫu: 8/8 ca khớp mặt chữ, CQ06 2/2, không có hồi quy trong 8 ca được so sánh. Đối chiếu bằng:

```powershell
.\.venv\Scripts\python.exe -m scripts.compare_competency_baselines_v1
```

Report: `data/reports/qa/competency_scopefix_delta_v1.json` với từng CQ và ID ca thay đổi. **Đây không phải 100% QA semantic accuracy.** Mẫu chỉ có 12 ca, 4 ca chưa có tiêu chí máy chấm, và câu ví dụ khác cũng có thể hợp lệ dù không trùng đúng một excerpt của fixture.

## Verified source coverage and review-gate dashboard

Run from the AlphaMini project directory:

```powershell
.\\.venv\\Scripts\\python.exe -m scripts.audit_competency_readiness_v1 --write --check-evidence
.\\.venv\\Scripts\\python.exe -m pytest -q tests/test_competency_gold_v1.py tests/test_competency_readiness_and_ablation_v1.py tests/test_source_coverage_v1.py
```

Two outputs: `data/reports/qa/competency_readiness_v1.json` separates configured source slots, registered PDFs, processed pages, extracted SourceBlocks, unreviewed OCR flags, CQ type coverage and independent Gold review; `data/qa_eval/competency_review_batch_v1.json` is a 48-case balanced **PENDING** original-PDF review queue. Neither file approves any answer. Current evidence: 16/22 local configured slots registered, 1,624/1,624 registered PDF pages processed, 89,088 extracted blocks, **7,562 block review flags**, 384/384 mechanically valid QA anchor sets and 0/384 human Gold approvals.

`CQ07` currently exercises the **unverified meaning/IPA gate** (not a positive translation or IPA Gold). `CQ11`, `CQ12`, `CQ13` contain multiple independently pinned SourceBlocks from different grade PDFs. Similar titles/words are not declared `owl:sameAs`. Do not conflate these semantic limitations with source identity correctness.

### Paired machine-only ablation

```powershell
.\\.venv\\Scripts\\python.exe -m scripts.competency_gold_v1 --baseline --mode rag --limit 24 --report-out data/reports/qa/competency_run_rag_v1.json
.\\.venv\\Scripts\\python.exe -m scripts.competency_gold_v1 --baseline --mode hybrid --limit 24 --report-out data/reports/qa/competency_run_hybrid_v1.json
.\\.venv\\Scripts\\python.exe -m scripts.compare_competency_runs_v1 --before data/reports/qa/competency_run_rag_v1.json --after data/reports/qa/competency_run_hybrid_v1.json
```

Both runs use a stratified same-case sample across CQ types and grades, identical registered source inventory, `ollama_enabled=False`, one protected Fuseki at port 3030, and no production writes. Reports pin the source fixture SHA, source inventory and active ontology SHA. Comparison refuses mismatched case sets or source revisions and accounts for unscored questions and API failures. The result is **SILVER machine proxy**, not proof of causal reasoning improvement or Gold QA semantic accuracy. Formal ablation requires independent PDF review, reasoning-rule traces, the same model/index/version, and a larger balanced frozen benchmark.

## Next-stage execution: isolated system contracts + observed Silver comparison

Run the system contract suite (nothing writes production Dataset JSON or live Fuseki):

```powershell
.\\.venv\\Scripts\\python.exe -m scripts.validate_competency_system_invariants_v1
.\\.venv\\Scripts\\python.exe -m scripts.audit_competency_readiness_v1 --write --check-evidence
```

The CQ14 idempotent/update system-contract suite passed **13/13 isolated tests** and the CQ15 source-tamper/provenance suite passed **5/5 isolated tests**. Source test files are SHA-pinned in `data/reports/qa/competency_system_invariants_v1.json`; stale reports are rejected as evidence of machine readiness by the audit. Together with 14 natural-language candidate categories, every one of the 16 CQ *definitions* has a test mechanism. This does not imply any category has teacher-certified Gold.

The original 24-case Silver comparison is **historical and superseded** by the corrected, bilingual 28-case evaluation in `data/reports/qa/competency_silver_three_arm_lock_v2.json`. Never use its old 22-slot source-completeness interpretation.

Next immediate priority is to independently review the 48 cases in `data/qa_eval/competency_review_batch_v1.json`, especially CQ10–CQ13 and CQ16. The initial machine grader must be extended only after obtaining independently reviewed answer and evidence rubrics. Acquiring the six missing Grade7–12 volume-2 sources and triaging the 7,562 OCR review flags must be tracked separately from question-answer correctness.

## Immediate continuation after the foundation

1. **Coverage-gated answer evidence** — implemented `src/kb/source_coverage_v1.py` + Web `coverage` and `kb_telemetry.source_scope`; for missing examples on partial grade, Chat displays the exact missing volume. Added `src/kb/source_assertion_contract_v1.py` to check returned SHA, page, original SourceBlock against Dataset JSON and report direct evidence vs derived/unanchored rows through `kb_telemetry.assertion_evidence`. This verifies **identity**, not OCR text truth, WordSense or teacher approval. Broader typed ontology assertion/rule contracts are the next stage.
2. **Knowledge Assertions and review lifecycle** — preserve raw OCR, image-checked correction, teacher-approved semantic knowledge in separate statuses with exact source signatures. Do not merge cross-grade WordSenses by spelling.
3. **Query planner by ontology facets** — build on existing `semantic_query_planner_v3.py` and `ontology_dynamic_qa.py` rather than writing one parser per example. Enforce permitted predicate/classes, bounded graph joins and read-only SPARQL.
4. **CQ expansion** — author source-anchored question cases for `uncovered_cq_ids` (especially multi-intent, homonymous titles, cross-grade fact reasoning and counterexamples), then an independent review/Gold baseline.
5. **Only then add bounded reasoning rules** — show each derived answer's source facts and rule trace, check SHACL and compare against the frozen Gold.

Risks: source OCR errors passing SHA checks, Wordlist meaning and IPA not independently confirmed, semantics not implied by page completeness, and benchmark overfitting. Never relabel machine-verified evidence as teacher Gold or confuse missing registered sources with proven nonexistence.
