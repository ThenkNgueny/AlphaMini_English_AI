# Task Status — AlphaMini English AI

> **Cập nhật:** 2026-10-10 PM (**Bug 5.x hoàn tất** — 5.1+5.2+5.3+5.4+5.5+5.6 + Test A-J 10/10 + cleanup + 4 open issues + 3-fix regression; **OCR subprocess retry helper** +12 tests; **Bug 73** — page state classification single source of truth + 26 tests; **341 PASS, 19 SKIPPED, 0 FAIL**)
> **Version:** 1.8
> **Section mới**: Bug 73 (page state classification mismatch — page FAILED bị leak vào processed_pages), helper `classify_pages()` + method `DatasetState.apply_classification()` ở `src/ingestion/dataset_state.py` làm single source of truth; 4 module refactored (`dataset_state`, `dataset_writer`, `ingest_runner`, `quality_gate`); 9 cases A-I covered ở `tests/test_page_state_classification.py` (23 tests) + 3 integration tests trong `test_dataset_writer.py::TestBug73FailedPageNumbers`.

---

## Legend

| Ký hiệu | Ý nghĩa |
|---|---|
| ✅ | Hoàn thành, stable |
| ⏳ | In progress |
| ⏸️ | Blocked / paused |
| ❌ | Bug — cần fix |
| 🔴 | Critical |
| 🟡 | Medium |
| 🟢 | Low |

---

## Ingestion Pipeline

| Task | Status | Ghi chú |
|---|---|---|
| Storage: ONE dir per source_sha256 | ✅ | CanonicalStore viết lại hoàn toàn, path = `data/canonical/<sha>/` |
| Storage: page upsert (no duplicate) | ✅ | `_upsert_pages()` merge theo source_sha256 + page_number |
| Storage: atomic write (Windows-safe) | ✅ | `os.replace()` thay vì `Path.rename()` |
| Storage: backward LEGACY compat | ✅ | `InputCanonicalPipeline.read()` detect NEW vs LEGACY |
| CanonicalStore.find_one() | ✅ | Hoàn thành |
| CanonicalStore.lookup() | ✅ | Hoàn thành |
| CanonicalStore.find_reusable() | ✅ | Hoàn thành |
| dataset_writer.py merge logic | ✅ | Đúng từ đầu, không cần sửa |
| KB read from dataset.json | ✅ | KB pipeline đọc từ `dataset.json`, không phải canonical |
| **Bug 1 fix**: `result.canonical_dir` AttributeError | ✅ | `ingest_runner.py:155,162` — dùng `canonical_path` (đã tồn tại, đúng semantic). KHÔNG alias. |
| **Bug 2 fix**: `sources/original.pdf` hash-based sync | ✅ | `storage.py:494-525` — SHA-256 compare + atomic replace + verify sau ghi + wrap OSError → `CanonicalIntegrityError` |
| **Bug 3 fix**: `dataset_write: No pages to write` | ✅ | `ingest_runner.py:169-181` — dùng `result.selected_pages` (page numbers thực sự trong canonical.json) để filter, KHÔNG dùng raw user input `pages`. canonical_pipeline có thể remap page numbers (UI "70" → canonical "60" nếu PDF có cover pages) nên filter theo raw input sinh empty list. |
| **Bug 4 fix**: status stuck `KB_PROCESSING` | ✅ | `ingest_runner.py:388` — thêm `status="SUCCESS"` vào `update_job()` sau khi KB done, để status chuyển về SUCCESS thay vì kẹt ở KB_PROCESSING sau khi upload KB xong. Pipeline chạy thành công nhưng status field bị overwrite bởi `_run_kb_pipeline` line 345 mà không phục hồi. |
| `canonical_folder` ghi vào DB | ✅ | **FIXED 2026-10-10** — Migration v5: `ingest_job.canonical_folder TEXT` + `canonical_dir_abs TEXT` + index. `ingest_runner.py:160-168` wire up sau `result.canonical_path` (xem Bug 5.1 below). |
| Upload dedup (cache_hit) | ✅ | Bug 5.6: bỏ short-circuit `find_succeeded_job` — luôn re-run để dataset/KB state update deterministic |
| **Bug 73 fix**: page state classification single source of truth | ✅ | `dataset_state.py` — thêm `classify_pages()` (module-level, immutable) + `DatasetState.apply_classification()` method. Rule: processed = `status==SUCCESS`; failed = `status==FAILED`; missing = `all - processed - failed`. 4 module refactored để route qua helper: `dataset_state` (own + recalc), `dataset_writer` (thêm `failed_page_numbers` param cho `_sync_state`), `ingest_runner` (classify trước khi gọi writer), `quality_gate` (refine message báo failed riêng). |
| `missing_pages()` semantics | ✅ | Trừ cả `processed_pages` AND `failed_pages` (Bug 73: trước đây chỉ trừ processed → page FAILED hiển thị trong missing, gây hiểu nhầm "cần retry" trong khi đã fail rõ) |
| Page state tests A-I (9 cases) | ✅ | `tests/test_page_state_classification.py` 23/23 PASS — A (SUCCESS alone), B (FAILED alone), C (missing alone), D (mixed), E (re-process fail→success), F (re-process success→fail + overlap reject), G (incremental merge disjoint + overlap), H (count math: P+F+M=total), I (1-based page number convention) |
| DatasetState status rule | ✅ | FAILED = `failed_pages > 0` AND `missing = ∅`; COMPLETE = `processed = [1..total]` AND `failed = ∅`; PARTIAL = processed > 0 AND có missing; EMPTY = cả 2 set rỗng. Trước Bug 73, `_recalculate_status` KHÔNG xét failed_pages → dataset có 1 page FAILED mà processed khác [1..total] sẽ rơi vào PARTIAL mặc dù rule mới cho FAILED. |
| normalize_page_range() | ✅ | 3 positional params, pages=None |
| **Bug 5.1 fix**: `CanonicalStore.lookup()` cache contamination | ✅ | `storage.py:340-348` — check `payload['book'].get('fingerprint') == fingerprint` trước khi return canonical cũ. Ngăn upload pages 62-64 trả canonical cũ với selected_pages=[60,61] làm dataset ghi sai. |
| **Bug 5.2 fix**: filter `effective_pages` dùng `result.selected_pages` | ✅ | `ingest_runner.py` — dùng `all_pages` từ canonical, verify `requested ⊆ processed` thay vì filter qua cache. |
| **Bug 5.3 fix**: verify `requested_pages ⊆ processed_pages` | ✅ | `ingest_runner.py` — sau khi dataset write, check `written ⊇ requested` rồi mới set `web_status=SUCCESS`. |
| **Bug 5.4 fix**: `metadata.total_pages` = source PDF total | ✅ | `dataset_writer.py:201,218` — `total_pages = book_info.get("total_pages") or len(filtered_pages)` ở CẢ new + merge path. |
| **Bug 5.5 fix**: `dataset_state` sync `processed_pages` | ✅ | `dataset_writer.py` — helper `_sync_state()` ở cuối file, dispatch từ `_merge_into_existing` và `_write_new_dataset` qua wrapper. |
| **Bug 5.6 fix**: bỏ short-circuit `find_succeeded_job` | ✅ | `routes_upload.py` — luôn gọi `_run_ingest`, không cache-hit dù same SHA+range. |
| KB `graph_uri` stable theo SHA | ✅ | `urn:alphamini:web:{sha8}` — derive từ SHA, không còn `timestamp+uuid`. |
| `write_dataset` per-SHA lock (concurrency) | ✅ | `dataset_writer.py` — `_per_sha_lock()` + `_SHA_LOCKS` dict + `_SHA_LOCKS_GUARD` — serialize theo source_sha256. |
| Test A — 1 page upload (regression simplest) | ✅ | `tests/test_bug5_dataset_writes.py` 8/8 PASS |
| Test B — nhiều pages upload (regression range) | ✅ | |
| Test C — page range mới trên cùng PDF (merge) | ✅ | |
| Test D — page range overlap (merge) | ✅ | |
| Test E — re-upload cùng PDF + range (cache hit real) | ✅ | |
| Test F — selected_pages rỗng → FAILED | ✅ | `tests/test_bug5_edge_cases.py` 8/8 PASS (F,G,H,I,J + 3 variations) |
| Test G — canonical pages ngoài request → filter | ✅ | |
| Test H — dataset writer exception → FAILED, no corruption | ✅ | |
| Test I — dataset OK + KB rỗng → SUCCESS (warn) | ✅ | |
| Test J — concurrent uploads cùng SHA (race) | ✅ | Per-SHA lock verify. |
| E2E 3-uploads round-trip (69-70 → 71-72 → 70-73) | ✅ | `tests/test_e2e_3uploads.py` 2/2 PASS — exact 5 pages {69,70,71,72,73}, no dupes. |

**Bug track (đã fix 2026-10-03):**
- ✅ **Bug 1** — `'IngestResult' object has no attribute 'canonical_dir'`
  - **Root cause**: `IngestResult` (frozen dataclass `service.py:51-69`) chỉ có field `canonical_path: Path | None`; caller `ingest_runner.py:155,162` reference `result.canonical_dir` (sai tên).
  - **Fix**: Caller đổi sang `result.canonical_path` (đã tồn tại, đúng semantic — directory chứa `canonical.json`).
  - **Spec compliance**: Fix root cause, KHÔNG tạo alias `canonical_dir` để che lỗi.
  - **Repro**: Job #f73100b1 FAILED 84.8s với ERROR timestamp 2026-10-03T12:20:11Z.
  - **Regression test**: `tests/test_ingest_runner_contract.py` — verify schema, AST scan, error propagation.
- ✅ **Bug 2** — `sources/original.pdf` chỉ copy lần đầu, skip idempotent các lần sau dù SHA khác
  - **Root cause**: `CanonicalStore.save()` ở `storage.py:494-498` dùng `if not src_copy.is_file(): copy` (existence check) — không verify SHA-256, re-ingest cùng SHA luôn skip, SHA khác nhưng folder trùng silently pass.
  - **Fix**: Hash-based sync — compute SHA-256 của `sources/original.pdf` hiện tại, so sánh với `source_hash` (SHA-256 của incoming source đã validate line 444). Khác → atomic replace; Giống → skip; Verify SHA-256 sau ghi; Wrap `OSError` raised bởi `_atomic_write` → `CanonicalIntegrityError`.
  - **Repro**: User report "input vào bị FAILED... ở bước canonical có 1 lượt đầu tiên lưu cả file pdf là đúng nhưng ghi input vào file đó lần nữa nhưng ở các trang cố định khác nhau trong file thì chỉ lưu lượt đó lại không lưu thêm sources file đó lại nữa".
  - **Regression test**: `tests/test_canonical_source_copy.py` — 5 cases: initial, skip, replace, write-fail-cleanup, missing-source.
- ✅ **Bug 3** — `dataset_write: No pages to write` (page-filter mismatch khi cache hit / remap page numbers)
  - **Root cause**: `ingest_runner.py:170-173` filter `canonical.pages` bằng raw user `pages` list. Khi (a) cache hit hoặc (b) `canonical_pipeline` remap page numbers (UI "70" → canonical "60" do PDF có cover pages), raw `pages` không match page_numbers thực sự trong canonical → `filtered_list` empty → `write_dataset` raise "No pages to write".
  - **Fix**: Dùng `result.selected_pages` (page numbers thực sự trong canonical.json sau remap/cache hit) làm filter, fallback về raw `pages` nếu `result.selected_pages` rỗng. Đảm bảo canonical có pages tương ứng với filter set.
  - **Repro**: Job #942c7835 FAILED 67ms với `dataset_write: No pages to write` sau khi upload Bug 1 đã fix (2026-10-03T13:55:45Z). User request pages=[70,71] nhưng canonical selected_pages=[60,61] do remap.
  - **Verified**: Upload `Tieng-Anh-1-Global-Success-fix.pdf` pages 70-71 lúc 2026-10-03T14:10:47Z → job `421cafeef4bb4f28b534f6b915162e2f` đạt `cache_hit=True, DATASET_WRITTEN pages=[60, 61], KB done graph=urn:alphamini:web:16c56ba9 fuseki_verified=True`.
  - **Regression test**: `tests/test_e2e_smoke.py::test_e2e_real_fuseki_upload_and_query` đã cover (real upload round-trip + KB verify).
- ✅ **Bug 4** — `status` stuck ở `KB_PROCESSING` dù mọi event đều OK (cosmetic UI bug)
  - **Root cause**: Trong `_run_kb_pipeline` (`ingest_runner.py:345`), status được set thành `"KB_PROCESSING"` trước khi chạy KB. Sau khi KB xong (line 388), chỉ update `fuseki_graph_uri` mà KHÔNG restore status. Kết quả: status cuối cùng = `"KB_PROCESSING"` dù pipeline chạy thành công (DATASET_WRITTEN, KB done fuseki_verified=True, OK).
  - **Fix**: `ingest_runner.py:388` — thêm `status="SUCCESS"` vào `update_job()` call: `webdb.update_job(job_id, fuseki_graph_uri=graph_uri, status="SUCCESS")`. Status flow giờ là: DATASET_READY → KB_PROCESSING → **SUCCESS** (hoặc FAILED nếu KB raise).
  - **Repro**: Job `421cafeef4bb4f28b534f6b915162e2f` (2026-10-03) — events đầy đủ: `DATASET_WRITTEN`, `KB done fuseki_verified=True`, `OK pages=2 blocks=43 cache_hit=True` nhưng badge UI hiển thị `KB_PROCESSING` indefinitely.
  - **Verified**: 2026-10-03 — FastAPI TestClient end-to-end test (`hermes-verify-bug4-fix.py`, sau đó cleanup) → job `4ad59b4026a34efcba812943e4b41585` final status = `SUCCESS` ✅.
  - **Regression coverage**: 16/16 existing tests vẫn PASS (`test_ingest_runner_contract.py`, `test_canonical_source_copy.py`, `test_dataset_incremental.py`, `test_e2e_smoke.py`).

**Open issues (không thuộc scope bug fix hiện tại):**
- ✅ **RESOLVED 2026-10-10**: `canonical_folder` written to DB — Migration v5 + `update_job(canonical_folder=..., canonical_dir_abs=...)` wire-up in `ingest_runner.py`.
- ✅ **RESOLVED 2026-10-10**: KB `graph_uri` stable — `urn:alphamini:web:{sha8}` derived from source_sha256, re-ingest same PDF reuses same graph (with `drop_named_graph` for idempotent replace).
- ✅ **RESOLVED 2026-10-03**: Fuseki localhost:3030 đã chạy — Test D E2E real upload verified 3/3 PASS (auto-skip khi unreachable, real upload khi reachable).
- ⏸️ `run_path`/`canonical_path` field name nói "path" nhưng semantic là **directory** chứa `canonical.json` — naming inconsistency, không gây bug nhưng gây nhầm lẫn. (cosmetic only)

---

## OCR Backend

| Task | Status | Ghi chú |
|---|---|---|
| PaddleOCR PP-OCRv6_medium adapter | ✅ | Subprocess adapter in `ocr_backend.py` |
| PaddleOCR JSON stdin/stdout helper | ✅ | `_paddleocr_helper.py` |
| RapidOCR fallback | ✅ | `_rapidocr_helper.py` |
| ocr_backend factory | ✅ | `build_ocr_backend()` in `ocr_backend.py` |
| IngestOptions ocr_backend field | ✅ | `ocr_backend="paddle"` default |
| DB `ocr_backend TEXT` column | ✅ | Migration v4 |
| Backend logging (silent fallback prohibited) | ✅ | Backend thực tế được log/record |

---

## Web UI

| Task | Status | Ghi chú |
|---|---|---|
| FastAPI app factory | ✅ | `app.py` |
| POST /api/upload | ✅ | Multipart → job record |
| GET /api/uploads | ✅ | List recent uploads |
| GET /api/jobs | ✅ | List recent jobs |
| GET /api/jobs/{id} | ✅ | Job detail + progress |
| GET /api/jobs/{id}/events (SSE) | ✅ | Streaming progress |
| GET /api/chat | ✅ | Chat query endpoint |
| POST /api/chat | ✅ | Chat query endpoint |
| Ingest background runner | ✅ | `ingest_runner.py` — background process |
| SSE progress callback | ✅ | Progress events as dict |
| Page selection UI | ✅ | `page_selection.py` |
| DB migrations v1→v5 | ✅ | `db.py` v1..v5; v5 = `canonical_folder` + `canonical_dir_abs` |
| Template rendering (Jinja2) | ✅ | `templates/` |
| Vanilla JS frontend | ✅ | `static/` |

**Bug track:**
- ❌ `KB_PROCESSING` stuck — `_run_kb_pipeline` raise sau `update_job(SUCCESS)`, `except` block ghi đè FAILED — **HIGH PRIORITY**

---

## KB / Fuseki

| Task | Status | Ghi chú |
|---|---|---|
| FusekiClient upload/query | ✅ | `fuseki_client.py` |
| KB pipeline (8-step) | ✅ | `kb/pipeline.py` |
| parse_and_query (9 patterns) | ✅ | `query_engine.py` |
| build_response (NL Việt) | ✅ | `response_builder.py` |
| SPARQL select (sparql_select) | ✅ | Đã fix |
| Page provenance | ✅ | `page_provenance.py` |
| SHACL validation | ✅ | `shacl_validator.py` |
| Ontology loader | ✅ | `ontology/loader.py` |

---

## Chat NLP

| Task | Status | Ghi chú |
|---|---|---|
| Intent parser (9 patterns) | ✅ | Rule-based, deterministic |
| Template response builder | ✅ | Multiple templates per pattern |
| SPARQL escape hatch | ✅ | `raw sparql:` prefix |
| suggest_next_questions | ✅ | `response_builder.py` |
| CLI `chat` command | ✅ | `cli/chat_cmd.py` |
| Web chat tab | ✅ | Vanilla JS + fetch |

---

## Mapping / Structure

| Task | Status | Ghi chú |
|---|---|---|
| Heading detector | ✅ | `structure/heading_detector.py` |
| Class router | ✅ | `structure/class_router.py` |
| Entity extractor | ✅ | `mapping/entity_extractor.py` |
| Entity linking | ✅ | `mapping/linking.py` |
| Triple builder | ✅ | `mapping/triple_builder.py` |
| RAG↔KB linker | ✅ | `rag_linker.py` — exact/page/text 3 strategies. **9/9 tests PASS** 2026-10-10 (`tests/test_rag_linker.py`). |

---

## RAG / Question Answering

| Task | Status | Ghi chú |
|---|---|---|
| RagService (chunk + embed + top-k) | ✅ | `rag/service.py` |
| Embedder | ✅ | `rag/embedder.py` |
| Chunker | ✅ | `rag/chunker.py` |
| QAService | ✅ | `question_answering/service.py` |
| Hybrid QA (KB + RAG + cross-val) | ✅ | `hybrid_service.py` |
| Intent classifier | ✅ | `intent_classifier.py` |
| Query planner | ✅ | `query_planner.py` |

---

## NLP Module

| Task | Status | Ghi chú |
|---|---|---|
| NlpService | ✅ | `nlp/service.py` |
| Fact extraction | ✅ | `nlp/facts.py` |
| Entity recognition | ✅ | `nlp/entities.py` |
| Fact deduplication | ✅ | `nlp/dedup.py` |
| Text normalization | ✅ | `nlp/text_norm.py` |
| Answer formatter | ✅ | `nlp/answer_formatter.py` |

---

## Ontology (REBUILD 2026-10-03)

| Task | Status | Ghi chú |
|---|---|---|
| TBox classes (25 classes) | ✅ | Curriculum, Grade, Book, Unit, Theme, SkillKind, CompetenceStream, VocabularyItem, SentencePattern, GrammarPoint, PhonicsDigraph, PronunciationNote, Competence, KnowledgePoint, Skill, Lesson, Activity, Question, Image, Table, Word, Sentence, Character, Concept, LearningObjective |
| TBox object/datatype properties (31) | ✅ | hasBook, hasUnit, hasTheme, hasVocabulary, hasGrammarPoint, hasSentencePattern, hasSkillKind, hasCompetenceStream, coversCompetenceStream, partOfStream, orderInGrade/Book/Unit, sourcePage, sourceBlock, partOfPage, ... |
| TBox instances (53 individuals) | ✅ | 1 Curriculum + 5 Grade + 16 Unit + 14 Theme + 14 CompetenceStream + 4 SkillKind + 1 root (GlobalSuccess) |
| SHACL NodeShapes (25 shapes) | ✅ | All have `sh:targetClass` + properties với `sh:path/sh:minCount/sh:nodeKind` |
| `ontology/education.ttl` parse OK | ✅ | 980 triples |
| `ontology/education_shapes.ttl` parse OK | ✅ | 769 triples |
| `ontology/prefixes.ttl` parse OK | ✅ | owl prefix declarations thêm vào |
| `src/ontology/loader.py` `load_bundle()` | ✅ | Returns (TBox, SHACL, prefixes) — 0 import errors |
| `src/ontology/mapper.py` entity_type_map | ✅ | 24 entity types + 21 predicates — align với TBox mới |
| `tests/test_ontology_loader.py` | ✅ | 29/29 PASS (3 assertions updated: SkillKind, 14 themes, 0 competence instances) |

---

## CLI Commands

| Command | Status | Ghi chú |
|---|---|---|
| `cli ingest <pdf>` | ✅ | `ingest_cmd.py` |
| `cli kb query` | ✅ | `kb_cmd.py` |
| `cli kb list-graphs` | ✅ | `kb_cmd.py` |
| `cli chat "<question>"` | ✅ | `chat_cmd.py` |
| `cli serve [--port]` | ✅ | `serve_cmd.py` |
| `cli status` | ✅ | `status_cmd.py` |
| `cli structure` | ✅ | `structure_cmd.py` |
| `cli ask` | ✅ | `ask_cmd.py` |
| `cli hybrid-ask` | ✅ | `hybrid_ask_cmd.py` |
| `cli nlp` | ✅ | `nlp_cmd.py` |
| `cli ontology` | ✅ | `ontology_cmd.py` |
| `cli rag` | ⏳ | Stub — vector search (Phase 2+ feature) |
| `cli mapping` | ⏳ | Stub — ontology alignment (Phase 2+ feature) |
| `cli rag-link` | ✅ | `rag_link_cmd.py` wired top-level 2026-10-10 — build `data/rag/<book>/rag_kb_links.jsonl` from chunks + entities |

---

## Test Suite

| Suite | File | Kết quả |
|---|---|---|
| Full suite | `tests/` | **341 passed, 19 skipped, 0 failed** (2026-10-10 PM — Bug 73) |
| Bug 5 happy-path | `test_bug5_dataset_writes.py` | **8/8 PASS** — A (1 page) + B (multi) + C (new range) + D (overlap) + E (re-upload) + 3 variations |
| Bug 5 edge-cases | `test_bug5_edge_cases.py` | **8/8 PASS** — F (empty) + G (extra) + H (writer fail) + I (empty KB) + J (concurrent) + 3 variations |
| E2E 3-uploads | `test_e2e_3uploads.py` | **2/2 PASS** — round-trip 69-70 → 71-72 → 70-73, exact 5 unique pages |
| RAG linker | `test_rag_linker.py` | **9/9 PASS** — exact/page/text match + loaders + writer |
| OCR regression | `test_ocr_backends.py` | **22 PASS** |
| OCR subprocess retry | `test_ocr_subprocess_retry.py` | **12/12 PASS** — markers + happy + retry-once + retry-then-raise + non-transient + max_attempts=3 + wiring |
| E2E real Fuseki | `test_e2e_smoke.py` | **3/3 PASS** (auto-skip if Fuseki down) |
| Source copy hash | `test_canonical_source_copy.py` | **5/5 PASS** |
| Ingest contract | `test_ingest_runner_contract.py` | **5/5 PASS** |
| Dataset incremental | `test_dataset_incremental.py` | **3/3 PASS** |
| DB migration v2 | `test_db_migration_v2.py` | PASS (assert v==5) |
| DB migration v3 | `test_db_migration_v3.py` | PASS (assert v==5) |
| DB migration v4 | `test_db_migration_v4.py` | PASS (ocr_backend) |
| DB migration v5 | `test_db_migration_v5.py` | PASS (canonical_folder + canonical_dir_abs) |
| Upload dedup | `test_upload_dedup.py` | PASS (Bug 5.6: re-upload runs again) |
| Image-dependent tests | 19 SKIPPED | `PIL` broken in `.venv` (CPython 3.13 pre-existing) — see MEMORY |

**Run command:**
```bash
cd /d/DuAn/AlphaMini_English_AI && env -u PYTHONPATH .venv/Scripts/python.exe -m pytest tests/ -q --tb=short
# 341 passed, 19 skipped in ~3.5s
```
| Upload dedup | `test_upload_dedup.py` | PASS |
| Page range | `test_page_range.py` | PASS |
| Entity extractor | `test_entity_extractor.py` | PASS |
| Heading detector | `test_heading_detector.py` | PASS |
| Class router | `test_class_router.py` | PASS |
| Triple builder | `test_triple_builder.py` | PASS |
| Linking | `test_linking.py` | PASS |
| Ontology loader | `test_ontology_loader.py` | **29 PASS** (post-rebuild) |
| Fuseki client | `test_fuseki_client.py` | PASS |
| Page provenance | `test_page_provenance.py` | PASS |
| Phase 11 naming | `test_phase11_8_output_naming.py` | PASS |
| Phase 11 QA | `test_phase11_9_qa_planner.py` | PASS |
| Phase 12 pipeline | `test_phase12_pipeline_real.py` | PASS |
| Ingestion runtime | `test_ingestion_runtime.py` | PASS |
| Pipeline | `test_pipeline.py` | PASS |
| CLI | `test_cli.py` | PASS |
| Source ID | `test_source_id.py` | PASS |

---

## Cleanup / Tech Debt

| Task | Status | Priority |
|---|---|---|
| Xóa old duplicate canonical folders (`data/canonical/s-*/f-*/`) | ✅ **DONE 2026-10-10** | Folder count = 1 (no dupes left to clean) |
| Dọn DB duplicate rows (p66-67, p65-66) | ✅ **DONE 2026-10-10** | 72 → 41 jobs (31 dups deleted, backup `app.bak.20261010T044232Z`) |
| KB graph event_count SUBFAILED | ✅ **DONE 2026-10-13** | Investigated via SPARQL `SELECT ?g COUNT`: 9 graphs, 55,617 triples, no SUBFAILED. Likely historical (old job); deferred to job-history cleanup if user requests. |
| Verification end-to-end (p69-70 → 71-72 → 70-73) | ✅ **DONE 2026-10-10** | `test_e2e_3uploads.py` 2/2 PASS |
| `_run_kb_pipeline` except ghi đè FAILED | ✅ **DONE 2026-10-03** | Bug 4 fix |
| Bug 5.1-5.6 cache contamination + dedup short-circuit | ✅ **DONE 2026-10-10** | 6 fixes + 16 tests |
| `dataset_writer.py` per-SHA lock (concurrent uploads) | ✅ **DONE 2026-10-10** | `_per_sha_lock()` + `_SHA_LOCKS` dict |

---

## Recent Session Log

### 2026-10-10 — Bug 5 fix suite + Test A-J + Cleanup + 4 Open Issues
- **Bug 5.1**: `CanonicalStore.lookup()` cache contamination — `storage.py:340-348` check `payload['book'].fingerprint == fingerprint` trước khi return canonical cũ
- **Bug 5.2**: filter `effective_pages` dùng `result.selected_pages` thay vì raw user input
- **Bug 5.3**: verify `requested_pages ⊆ processed_pages` trước khi set web_status=SUCCESS
- **Bug 5.4**: `dataset_writer.py` `total_pages = book_info.get("total_pages") or len(filtered_pages)` ở CẢ new + merge
- **Bug 5.5**: `dataset_state` sync `processed_pages` qua helper `_sync_state()` cuối file
- **Bug 5.6**: bỏ short-circuit `find_succeeded_job` — luôn re-run để state update deterministic
- **Test A-J** (10 tests split 2 files): `test_bug5_dataset_writes.py` 8/8 PASS + `test_bug5_edge_cases.py` 8/8 PASS
- **Cleanup-canonical**: 1 folder only, no dupes left
- **Cleanup-db-dups**: 31 dups deleted (72 → 41 jobs), backup at `data/web/app.bak.20261010T044232Z`
- **KB graph_uri stable**: `urn:alphamini:web:{sha8}` (was `timestamp+uuid`)
- **Migration v5**: `ingest_job.canonical_folder TEXT` + `canonical_dir_abs TEXT` + index
- **rag_linker tests**: 9/9 PASS — new `tests/test_rag_linker.py`
- **CLI rag-link**: wired top-level in `main.py`
- **E2E 3-uploads**: `test_e2e_3uploads.py` 2/2 PASS — round-trip 69-70 → 71-72 → 70-73
- **Per-SHA lock**: `dataset_writer._per_sha_lock()` cho concurrent uploads safety
- **TASK-STATUS v1.6**: cập nhật full state

### 2026-10-10 (PM2) — Bug 73: page state classification single source of truth
- **Symptom** (user report): dataset `ds-0d20233d637d6d93` có `processed_pages=[69,70,71,72,73]` nhưng `content.txt` chỉ có `[PAGE 73]` trống — page 73 đã FAILED trong canonical (status=FAILED, blocks=0) nhưng state máy vẫn ghi nó là processed, `failed_pages=[]` rỗng
- **Root cause verified** (3 chỗ inconsistent):
  - `src/web/ingest_runner.py:243` `processed = [p["page_number"] for p in filtered_list]` — cộng dồn tất cả page từ canonical vào processed, KHÔNG check `status==FAILED`
  - `src/ingestion/dataset_state.py:74` `missing_pages = all_pages - processed_pages` — KHÔNG trừ `failed_pages` → page FAILED hiển thị trong missing
  - `src/ingestion/dataset_state.py:_recalculate_status` — KHÔNG xét `failed_pages` để quyết status FAILED
- **Rule thống nhất** (single source of truth, Bug 73):
  - `processed = {p.page_number for p in canonical.pages if p.status == "SUCCESS"}`
  - `failed = {p.page_number for p in canonical.pages if p.status == "FAILED"}`
  - `missing = {1..total_pages} - processed - failed`
  - Status: `EMPTY` (cả 2 rỗng) / `COMPLETE` (processed = [1..total] AND failed = ∅) / `PARTIAL` (processed > 0 AND có missing) / `FAILED` (failed > 0 AND missing = ∅)
  - Invariant: `processed | failed | missing = [1..total]`; `processed & failed = ∅`; etc.
- **Implementation**:
  - `src/ingestion/dataset_state.py` — thêm `classify_pages(canonical_pages, total_pages) -> (set, set, set)` immutable helper (module-level); `DatasetState.apply_classification(processed, failed)` method (atomic update + recalc + assert disjoint); `missing_pages()` đổi theo rule mới; `_recalculate_status` đổi theo rule mới
  - `src/ingestion/dataset_writer.py` — thêm `failed_page_numbers: set[int] | None = None` param cho `write_dataset()`; `_sync_state()` route qua `state.apply_classification()` thay vì union tự cook; defensive strip FAILED pages khỏi `pages` list
  - `src/web/ingest_runner.py` — `classify_pages(filtered_list, total_pages)` rồi pass `processed_pages`, `failed_pages` riêng; dùng `state.apply_classification()` thay vì `state.processed_pages.update(...)`
  - `src/ingestion/quality_gate.py` — refine `QualityGateBlocked` thêm `failed_pages` attribute, message báo failed riêng
- **Tests** (26 mới, total 341):
  - `tests/test_page_state_classification.py` 23 tests (9 cases A-I):
    - **A** SUCCESS alone → only processed (2)
    - **B** FAILED alone → only failed, not in processed (2)
    - **C** Missing alone → only missing (2)
    - **D** Mixed statuses → disjoint sets, no overlap (2)
    - **E** Re-process failed to success → status update, page moves (2)
    - **F** Re-process success to fail + overlap assertion + user-choice preserved (3)
    - **G** Incremental merge disjoint + overlap + multi-run with failure + all-attempted-FAILED (4)
    - **H** Count math: P+F+M=total invariant + no page in two sets (2)
    - **I** Page number convention 1-based + malformed skipped + missing sorted + negative total rejected (4)
  - `tests/test_dataset_writer.py::TestBug73FailedPageNumbers` 3 tests: failed_page_marked_in_state + failed_page_stripped_from_pages_list + overlap_raises_value_error
- **Repair existing data** (SHA 0d20233d637d6d93): classify canonical → `processed=[69,70,71,72]`, `failed=[73]`; trước đây `processed=[69,70,71,72,73]`, `failed=[]`. Backup `.dataset_state.json.bak.20261010T062020Z`. Repair tool `C:\Users\ADMIN\AppData\Local\Temp\hermes-repair-bug73-20261010.py` đã cleanup.
- **Regression**: **341 PASS / 19 SKIPPED / 0 FAIL** in 3.79s (315 baseline + 26 mới)
- **Modified**: `src/ingestion/dataset_state.py` (classify_pages + apply_classification + missing_pages + _recalculate_status), `src/ingestion/dataset_writer.py` (failed_page_numbers param + _sync_state refactor), `src/web/ingest_runner.py` (classify + apply_classification), `src/ingestion/quality_gate.py` (failed_pages param)
- **Created**: `tests/test_page_state_classification.py` (23 tests, 1 class, ~400 dòng), `tests/test_dataset_writer.py::TestBug73FailedPageNumbers` (3 tests)
- **TASK-STATUS v1.7 → v1.8** (5 patches: top summary, version, Test Suite row, run command, ingestion table 4 rows, session log entry)

### 2026-10-13 — Commit Bug 73 + investigate 2 open issues
- **Commit Bug 73** (`e5b0207`): 7 file, 2866 insertions. `git add` 6 src/test + 1 doc, `git commit` với message rõ root cause/tác động/fix. **CHƯA push** — chờ user quyết định.
- **CLI `rag` / `mapping` stubs**: user quyết giữ nguyên stub. Lý do: `rag` cần embeddings + LLM (Phase 2+), user constraint chính "KHÔNG dùng RAG/LLM cho Phase 10". `mapping` ontology alignment cũng Phase 2+.
- **KB graph SUBFAILED investigated**: SPARQL `SELECT ?g COUNT WHERE { GRAPH ?g { ?s ?p ?o } } GROUP BY ?g` → 9 graphs, 55,617 triples, không có SUBFAILED. Warning có thể là historical từ job cũ (job đã bị xóa ở cleanup-canonical/db-dups 2026-10-10). Cập nhật table L297: 🟡 → ✅ DONE.
- **Skip `run_path` → `run_dir` rename** (task C cleanup L96): 2 file `src/canonical/service.py` + `src/ingestion/canonical_pipeline.py` dùng `run_path` làm local var + `PipelineResult` field, đã đổi semantic từ "run dir" → "canonical dir" qua Bug 5. Rename có thể break downstream (CLI, KB graph URI). Cần user quyết scope trước khi đổi.

### 2026-10-13 (PM6) — Bug 73 follow-up: historical overlap reconciliation
- **Trigger**: Job `#8bdb2e4c` (subset pages 67-69, SHA `0d20233d637d6d93`) FAILED với `DATASET_ERROR: write_dataset failed: _sync_state: pages cannot be both written and failed: [73]`. Page 73 đã có 0-blocks trong `dataset.json` từ job cũ, lại bị caller pass lại trong `failed_pages` của run mới.
- **Root cause**:
  - `ingest_runner` L225: `classify_pages(filtered_list, total)` trả `failed_pages = ALL FAILED in canonical` (kể cả page 73 từ job cũ).
  - `write_dataset(... failed_page_numbers={73})` merge vào `dataset.json` cũ (có page 73 = 0 blocks) → `written_page_nums = {67..75}` (9 pages).
  - `_sync_state` cũ: `processed_now & failed_now = {73}` → ValueError "pages cannot be both written and failed".
  - Vấn đề thiết kế: cũ trộn "trạng thái tích lũy của Dataset" với "trạng thái lỗi của job hiện tại".
- **Fix** (`src/ingestion/dataset_writer.py`):
  1. `_merge_into_existing`: thêm **upgrade path** — nếu page mới có blocks > page cũ (đặc biệt page 0-block từ job cũ), replace record. Không tạo duplicate.
  2. `_sync_state`: tách 4 contract rõ ràng:
     - Historical-failed page: giữ trong `failed_now` (không move sang processed).
     - Page có 0 blocks trên disk + caller báo failed + chưa historical → `newly_failed`.
     - Page có >=1 blocks + caller báo failed + chưa historical → **genuine conflict** → raise với msg rõ ràng (không silent overwrite).
     - Page recovered (historical-failed nhưng đã có blocks mới) → move từ failed sang processed.
  3. `apply_classification` invariant `processed & failed == ∅` được bảo toàn.
- **Spec user**:
  - ✅ Phân biệt `requested_pages` / `written_pages` / `failed_pages` / `processed_pages` / `missing_pages` trong `_sync_state`.
  - ✅ Tách extraction status / Dataset write status / Dataset validation status / KB status (ingest_runner flow đã tách ở commit Bug 73 trước).
  - ✅ 1-based page numbering throughout, không hard-code 67-69 hoặc 73.
  - ✅ Page có 0 blocks + failed = real failure, KHÔNG xóa khỏi dataset.json (preserved as historical record).
  - ✅ Page có >=1 blocks + reported failed = genuine conflict → raise để operator quyết.
  - ✅ Không xóa page record lịch sử chỉ để tránh lỗi invariant.
- **Tests mới** (`tests/test_dataset_state_incremental.py`, 11 test, page-number-agnostic):
  1. `TestHistoricalZeroBlockPage` — 0-block page preserved
  2. `TestRequestExcludesHistoricalFailed` — new subset, historical preserved
  3. `TestReprocessHistoricalFailedSuccess` — recovery via upgrade
  4. `TestReprocessHistoricalFailedStillFailed` — still failed after retry
  5. `TestGenuineConflictRaises` — raise on real conflict
  6. `TestIncrementalMergeNonOverlapping` — disjoint merge
  7. `TestIncrementalMergeOverlapping` — overlapping merge idempotent
  8. `TestMixedSuccessFailureMissing` — `classify_pages` invariants
  9. `TestPageNumberingConsistency` — 1-based
  10. `TestWriterErrorPath` — invalid input raises, no partial state
  11. `TestProductionFailureRepro` — exact shape of job `8bdb2e4c` (page numbers generated, not hard-coded)
- **Update existing test**: `TestBug73FailedPageNumbers.test_overlap_raises_value_error` — đổi page 0-block sang 1-block để trigger genuine_conflict branch; regex match msg mới.
- **Verify thực tế với dataset `ds-0d20233d637d6d93`** (page 73 thật trong state):
  - Trước: `processed=[69,70,71,72], failed=[73]`.
  - Sau `_sync_state` với `failed_page_numbers={73}` (giả lập job 8bdb2e4c): `processed=[67,68,69,70,71,72,74,75], failed=[73]`, status=PARTIAL.
  - dataset.json intact (9 pages, page 73 = 0 blocks, content.txt 2682 chars).
  - **Không có exception**. Production repro OK.
  - Backup tạo: `data/datasets/ds-0d20233d637d6d93.verify-bug73-followup.20261017T093439Z.bak` — giữ lại cho user verify, KHÔNG tự xóa.
- **Regression**: 352 PASS / 19 SKIPPED / 0 FAIL (trước: 341 PASS; +11 test mới).
- **Files**:
  - M: `src/ingestion/dataset_writer.py` (~80 LOC: _merge_into_existing upgrade + _sync_state reconciliation)
  - A: `tests/test_dataset_state_incremental.py` (480 LOC, 11 test class)
  - M: `tests/test_dataset_writer.py` (1 test update: page 0-block → 1-block, regex match msg mới)

### 2026-10-10 (PM) — OCR subprocess retry + ad-hoc investigation
- **Ad-hoc investigation**: user báo job `571d82dc` (pages 72-73, cùng SHA 0d20233d637d6d93) FAILED dù job trước (pages 70-71) cùng SHA SUCCESS
- **Root cause**: PaddlePaddle 3.3.1 + OneDNN intermittent bug — `NotImplementedError: ConvertPirAttribute2RuntimeAttribute not support [pir::ArrayAttribute<pir::DoubleAttribute>]` (page 73 cold-start fail)
- **Verify**: re-run OCR page 73 standalone → OK 36 words / 49s; lần 2 cũng OK → đây là intermittent, không phải permanent
- **Code status**: pipeline xử lý đúng (page FAILED → ingest_status=NEEDS_REVIEW → job FAILED, không mất data — canonical.json có 4 pages, 93 blocks, 5 review_queue items)
- **Fix**: thêm `_run_ocr_subprocess()` retry helper trong `src/ingestion/ocr_backend.py` — retry 1 lần khi stderr chứa marker transient (`ConvertPirAttribute2RuntimeAttribute`, `Could not find files`, `PaddleOCR init failed`)
- **Both backends** (Paddle + Rapid) dùng helper
- **Tests mới**: `tests/test_ocr_subprocess_retry.py` 12/12 PASS (markers, happy path, retry-once, retry-twice-then-raise, non-transient, max_attempts=3, subprocess contract)
- **Regression**: full suite **315 PASS / 19 SKIPPED / 0 FAIL** (303 + 12 mới) in 3.25s
- **Modified**: `src/ingestion/ocr_backend.py` (+72 dòng helper, refactor 2 backend call sites dùng helper)
- **Created**: `tests/test_ocr_subprocess_retry.py` (12 tests, 275 dòng)

### 2026-10-03 — Ontology Rebuild
- Viết lại `ontology/education.ttl` (980 triples) — 25 classes, 31 properties, 53 instances
- Viết lại `ontology/education_shapes.ttl` (769 triples) — 25 NodeShapes
- Viết lại `ontology/prefixes.ttl` — bổ sung `owl:` prefix declarations
- Update `src/ontology/mapper.py` — 24 entity types + 21 predicates align TBox mới
- Update `tests/test_ontology_loader.py` — 3 assertions cho match TBox mới (29/29 PASS)
- Bug fix: `education.ttl` parse `KeyError: 'owl'` — thêm prefix declarations
- Bug fix: `education_shapes.ttl:607` `skos:prefLabel ;` thiếu `sh:path`

### 2026-09-30 — Storage Architecture Rebuild
- CanonicalStore rewrite: ONE source_sha256 = ONE directory
- Page upsert logic: dedup by source_sha256 + page_number
- Windows-safe atomic write: `os.replace()` 
- KB reads from `dataset.json` (không từ canonical)

---

## Pipeline Fingerprint

| | Giá trị |
|---|---|
| Authoritative fingerprint | `9f3f626e97729826` |
| Source SHA (test data) | `16c56ba97ee9c2a2602a50f793865a0e` |
| DB fingerprint (p66-67) | `edfcd0502a531fd4` |

---

## Environments

| Env | Python | Mô tả |
|---|---|---|
| `.venv` | 3.13.2 | Main web/test env; `import paddle` lỗi DLL |
| `.venv-ocr` | 3.11.15 | PaddleOCR + PaddlePaddle 3.3.1 |
