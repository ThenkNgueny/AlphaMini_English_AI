"""Background ingest runner — Phase 11.5.

Đẩy việc chạy :func:`src.ingestion.service.run_ingest` sang background
(thread executor) để không block event loop FastAPI. Progress events được
capture qua callback và ghi vào SQLite — SSE endpoint sẽ poll DB và
stream ra client.

Flow:
    api_upload (Phase 11.4) -> schedule(ingest_runner, job_id, opts)
    ingest_runner:
        - webdb.update_job(status='RUNNING', started=True)
        - gọi run_ingest với progress=lambda ev: webdb.append_job_event(...)
        - webdb.update_job(status=SUCCESS|FAILED, finished=True, duration=...)
        - webdb.update_upload_status(...) kết thúc
"""
from __future__ import annotations

__version__ = "1.2.0"

import json
import logging
import sys
import threading
import time
from pathlib import Path
from typing import Any

# PYTHONPATH guard
from . import _path  # noqa: F401
from .page_selection import normalize_page_range

# UTF-8 stdout
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

log = logging.getLogger("src.web.ingest_runner")

# Track running jobs (in-process — single uvicorn worker assumed)
_RUNNING: dict[str, threading.Thread] = {}
_LOCK = threading.Lock()


# --- public API ---

def schedule(
    *,
    job_id: str,
    source_pdf: Path,
    pages_from: int,
    pages_to: int,
    ocr_backend: str,
    page_selection: str | None = None,
    page_selection_fingerprint: str | None = None,
    pipeline_fingerprint: str | None = None,
    source_sha256: str | None = None,
    dataset_id: str | None = None,
    working_root: Path | None = None,
    canonical_root: Path | None = None,
    learn_ontology: bool = False,
) -> bool:
    """Spawn a background thread to run ingest. Returns False nếu job đã chạy."""
    # A job left RUNNING by a process that died would otherwise look
    # "still in progress" forever.  Reap it before starting a new one so
    # a retry of the same upload is not blocked by a dead predecessor.
    try:
        from . import db as _webdb

        _webdb.reap_orphaned_jobs()
    except Exception:  # pragma: no cover - reaping must never block a job
        log.exception("could not reap orphaned jobs before scheduling %s", job_id)
    with _LOCK:
        if job_id in _RUNNING and _RUNNING[job_id].is_alive():
            return False
        t = threading.Thread(
            target=_run_job,
            args=(job_id, source_pdf, pages_from, pages_to, ocr_backend,
                  page_selection, page_selection_fingerprint,
                  pipeline_fingerprint, source_sha256, dataset_id,
                  working_root, canonical_root, learn_ontology),
            name=f"ingest-{job_id[:8]}",
            daemon=True,
        )
        _RUNNING[job_id] = t
        t.start()
        return True


def is_running(job_id: str) -> bool:
    with _LOCK:
        t = _RUNNING.get(job_id)
        return bool(t and t.is_alive())


# --- internal ---

def _progress_event(ev: dict[str, Any]) -> dict[str, Any]:
    """Normalise a pipeline progress event for the job timeline.

    The ingestion pipeline emits *structured* events::

        {"event": "page_processed", "page_number": 73,
         "status": "SUCCESS", "classification": "SCAN", "blocks": 36}

    The timeline UI renders ``stage`` + ``message``.  Without a
    ``message`` the row showed the timestamp and the level but an
    **empty** text — the operator could see that something happened
    but not what.  The same applied to the ``resume`` event.

    This function derives the missing parts from the structured payload,
    so the event stays machine-readable *and* human-readable.  No
    value is invented: a message is only built from fields the event
    actually carries.
    """
    out = dict(ev)
    if out.get("message"):
        return out

    kind = str(out.get("event") or "")
    if kind == "page_processed":
        page = out.get("page_number")
        status = out.get("status")
        blocks = out.get("blocks")
        out["stage"] = "PAGE" if status == "SUCCESS" else "PAGE_ERROR"
        parts = [f"page {page}"]
        if out.get("classification"):
            parts.append(str(out["classification"]))
        if status:
            parts.append(str(status))
        if blocks is not None:
            parts.append(f"blocks={blocks}")
        out["message"] = " — ".join(parts)
        return out
    if kind == "resume":
        out["stage"] = "RESUME"
        completed = out.get("completed_pages")
        out["message"] = (
            f"tiếp tục từ checkpoint ({completed} trang đã xử lý)"
            if completed is not None
            else "tiếp tục từ checkpoint"
        )
        return out
    if kind:
        out.setdefault("stage", "INFO")
        out["message"] = kind.replace("_", " ")
    return out


def _run_job(
    job_id: str,
    source_pdf: Path,
    pages_from: int,
    pages_to: int,
    ocr_backend: str,
    page_selection: str | None,
    page_selection_fingerprint: str | None,
    pipeline_fingerprint: str | None,
    source_sha256: str | None,
    dataset_id: str | None = None,
    working_root: Path | None = None,
    canonical_root: Path | None = None,
    learn_ontology: bool = False,
) -> None:
    """Chạy trong thread riêng. Ghi mọi event vào DB + log."""
    from . import db as webdb

    pages: list[int] | None = None
    if pages_from or pages_to:
        # normalize_page_range is the SINGLE SOURCE of truth for page range.
        # Contract: 1-based inclusive, pages_to=0 means "all pages".
        # Raises ValueError for invalid ranges.
        pages = normalize_page_range(pages_from or 1, pages_to, total_pages=None)

    # Canonical root and working root
    canon_root = canonical_root or (Path.cwd() / "data" / "canonical")
    work_root = working_root or (Path.cwd() / "data" / "working")

    webdb.append_job_event(job_id, {"stage": "QUEUED", "message": f"job {job_id[:8]} accepted"})
    webdb.update_job(job_id, status="RUNNING", started=True)

    t0 = time.monotonic()
    dataset_written = False
    dataset_id_str = None
    dataset_path: Path | None = None
    canonical_data = None
    try:
        from src.ingestion.service import IngestOptions, run_ingest

        opts = IngestOptions(
            canonical_root=canon_root,
            pages=pages,
            force=False,
            ocr_backend=_map_ocr_backend(ocr_backend),
        )

        def _progress(ev: dict[str, Any]) -> None:
            webdb.append_job_event(job_id, _progress_event(ev))

        result = run_ingest(
            source=source_pdf,
            opts=opts,
            working_root=work_root,
            progress=_progress,
        )

        # Map ingest status to web status
        if result.status == "SUCCESS":
            web_status = "SUCCESS"
            err = None
        elif result.status == "PARTIAL":
            web_status = "NEEDS_REVIEW"
            err = None
        else:
            web_status = "FAILED"
            err = f"ingest_status={result.status}"

        # Phase 11.8: write dataset.json after ingest succeeds
        dataset_written = False
        dataset_id_str = None
        if result.canonical_path and result.status in ("SUCCESS", "PARTIAL"):
            # Record where the canonical.json for this job lives so audit
            # and UI can navigate from job id to on-disk folder without
            # re-deriving it from source_sha256. Done BEFORE the dataset
            # write so it survives even if the dataset stage fails.
            canon_dir = Path(result.canonical_path)
            webdb.update_job(
                job_id,
                canonical_folder=canon_dir.name,
                canonical_dir_abs=str(canon_dir),
            )
            from src.ingestion.dataset_writer import write_dataset, read_dataset
            from src.ingestion.dataset_state import (
                load_state_sha, save_state_sha, update_state,
                DatasetState, DatasetStatus,
            )
            try:
                webdb.append_job_event(job_id, {"stage": "DATASET_WRITING", "message": "Đang chuẩn hóa và ghi Dataset JSON"})
                # canonical_path is the canonical DIRECTORY (contains canonical.json),
                # not a file path. See IngestResult contract.
                canon_path = Path(result.canonical_path)
                from src.ingestion.canonical_pipeline import CanonicalStore
                cs = CanonicalStore(canon_path.parent)
                canonical_data = cs.load(canon_path)

                # Build the requested page set from the user's input (raw
                # ``pages``). Do NOT use ``result.selected_pages`` because
                # cache hits (Bug 5) can return a payload whose
                # ``selected_pages`` reflects an earlier job's page range,
                # not the current request. The actual user request lives in
                # the ``pages`` parameter.
                requested_pages = pages or list(result.selected_pages or [])
                requested_set = set(requested_pages)
                all_pages = canonical_data.get("pages", [])

                # Bug 5.2 fix: write the full canonical set, not a filtered
                # subset. Filtering is done at write time inside
                # ``write_dataset`` if needed; here we want the dataset to
                # contain every page that was actually materialised so
                # successive jobs can merge into a single dataset.json.
                # Bug 5.2 invariant: every requested page must be present in
                # ``all_pages``. If not, the cache returned a stale payload
                # that does not reflect this request, and we must fail loudly
                # rather than silently dropping pages.
                available = {p["page_number"] for p in all_pages}
                missing = sorted(requested_set - available)
                if missing:
                    raise ValueError(
                        f"canonical is missing requested pages {missing}; "
                        f"requested={sorted(requested_set)} available={sorted(available)}"
                    )

                # Use the full page list for dataset materialisation.
                filtered_list = all_pages

                book_info = canonical_data.get("book", {})
                # The canonical payload only carries the stored path (which
                # contains the SHA).  The KB layer needs the ORIGINAL upload
                # name to derive the ``ex:sourcePdf`` label, so look it up
                # from the upload table via the job.
                source_filename = _original_filename_for_job(job_id)
                if source_filename:
                    book_info = {**book_info, "source_filename": source_filename}
                # Bug 5.4 fix: prefer the *source* page count from the PDF
                # (book_info["source_page_count"] / "total_pages") so
                # metadata.json reflects the full PDF, not the partial run.
                total_pages = book_info.get("total_pages") or book_info.get("source_page_count") or 0
                sha = result.source_sha256
                datasets_root = Path.cwd() / "data" / "datasets"

                # Bug 73 fix: classify pages by canonical status BEFORE
                # handing them to the writer. Only pages with
                # status=SUCCESS are materialised into dataset.json;
                # pages with status=FAILED are passed as a separate
                # argument so the state machine marks them as failed
                # (not silently dropped into processed, not silently
                # counted as missing).
                from src.ingestion.dataset_state import classify_pages
                processed_pages, failed_pages, _missing = classify_pages(
                    filtered_list, total_pages
                )

                dataset_id_str, dataset_path, meta = write_dataset(
                    pdf_path=source_pdf,
                    pages=filtered_list,
                    book_info={**book_info, "total_pages": total_pages, "source_page_count": total_pages},
                    datasets_root=datasets_root,
                    failed_page_numbers=failed_pages,
                    # The run record must describe *this* request, not the
                    # pages the Dataset has accumulated over every earlier
                    # run.  ``filtered_list`` holds all materialised pages
                    # (35-40 plus the earlier 67-75), so passing it on
                    # would make this run claim fifteen pages.
                    requested_pages=sorted(requested_set),
                )
                dataset_written = True
                # The resolved Dataset identity is recorded on the job, so
                # a job that fails later (e.g. at the SHACL gate) still
                # points at the Dataset it was working on.  It is derived
                # from the source SHA-256 only — the page range never
                # changes it.
                if dataset_id_str:
                    webdb.update_job(job_id, dataset_id=dataset_id_str)

                # Verify dataset is readable
                ds = read_dataset(dataset_path)
                if ds is None:
                    raise ValueError("read_dataset returned None")

                # Update state (Bug 73 fix: single source of truth via
                # apply_classification — preserves the old processed
                # pages that were not in this run, drops failed_pages
                # membership for pages now processed, and ensures
                # status reflects the new accounting).
                state = load_state_sha(datasets_root, sha)
                if state is None:
                    state = DatasetState(
                        dataset_id=dataset_id_str,
                        source_sha256=sha,
                        source_filename=source_pdf.name,
                        total_pages=total_pages,
                        processed_pages=set(),
                        failed_pages=set(),
                        status=DatasetStatus.PARTIAL,
                    )
                state.total_pages = total_pages or state.total_pages
                state.apply_classification(
                    processed=set(processed_pages),
                    failed=set(failed_pages),
                )
                save_state_sha(datasets_root, sha, state)

                # Bug 5.3 fix: verify every requested page is now in the
                # dataset before declaring SUCCESS. If even one is missing,
                # surface it as a hard failure with explicit page numbers.
                written = {p["page_number"] for p in ds.get("pages", [])}
                still_missing = sorted(requested_set - written)
                if still_missing:
                    raise ValueError(
                        f"dataset does not contain requested pages {still_missing} "
                        f"after write; requested={sorted(requested_set)} "
                        f"written={sorted(written)}"
                    )

                webdb.append_job_event(job_id, {
                    "stage": "DATASET_WRITTEN",
                    "message": (
                        f"dataset={dataset_id_str} "
                        f"pages={sorted(processed_pages)}"
                    ),
                })
            except Exception as exc:
                webdb.append_job_event(job_id, {
                    "stage": "DATASET_ERROR",
                    "message": f"write_dataset failed: {exc}",
                })
                web_status = "FAILED"
                err = f"dataset_write: {exc}"

        duration_ms = int((time.monotonic() - t0) * 1000)
        webdb.update_job(
            job_id,
            status="KB_PROCESSING" if learn_ontology and web_status=="SUCCESS" and dataset_written else web_status,
            duration_ms=duration_ms,
            error=err,
        )

        # Phase 11.7 KB pipeline: uses dataset.json (KB spec item 15).
        # Status flow: DATASET_READY → KB_PROCESSING → SUCCESS/FAILED.
        # KB failure is re-raised to mark job as FAILED (KB spec item 19).
        if web_status == "SUCCESS" and dataset_written and dataset_path:
            sha = result.source_sha256 or ""
            # All explicitly named Global Success Grades 1-6 use the
            # one SHA-addressed v3 source graph in the existing main KB.
            from .new_grade_ingest_v3 import (
                is_global_success_source, ingest_global_success_into_primary,
            )
            original = _original_filename_for_job(job_id) or ""
            webdb.append_job_event(job_id, {"stage": "KB_PROCESSING", "message": "Bắt đầu xây dựng tri thức từ Dataset"})
            if learn_ontology:
                # Explicit experimental mode never enters either production
                # publishing route, even for an already registered book.
                from src.ontology.learning_v1 import run as learn_schema
                webdb.update_job(job_id,status="KB_PROCESSING")
                def _learning_event(stage,message):
                    webdb.append_job_event(job_id,{"stage":stage,"message":message})
                report=learn_schema(dataset_path,pages=sorted(requested_set & set(processed_pages)),
                                    max_batches=8,on_progress=_learning_event)
                web_status="NEEDS_REVIEW"
                webdb.update_job(job_id,
                                 kb_dataset_id=dataset_path.name,
                                 kb_version="ontology-learning-v1-candidate",
                                 kb_triple_count=report["abox_triples"],
                                 kb_shacl_conforms=report["shacl_conforms"])
                _learning_event("CANDIDATE_READY" if report["status"] == "CANDIDATE_REVIEW_REQUIRED" else "NEEDS_REVIEW",
                    f'{report["status"]}; classes={report["new_classes"]}; '
                    f'coverage={report["examined_blocks"]}/{report["eligible_blocks"]}; '
                    f'production={report["production_integration_gate"]}; '
                    f'published=false; {report["output_directory"]}')
                webdb.update_job(job_id,status=web_status)
            elif is_global_success_source(original):
                webdb.update_job(job_id, status="KB_PROCESSING")

                def _grade6_event(stage: str, message: str) -> None:
                    webdb.append_job_event(job_id, {
                        "stage": stage, "message": message,
                    })

                verified = ingest_global_success_into_primary(
                    original_filename=original,
                    stored_pdf=source_pdf,
                    dataset_dir=dataset_path,
                    on_progress=_grade6_event,
                )
                built = verified["rdf"]
                webdb.update_job(
                    job_id,
                    status="SUCCESS",
                    fuseki_graph_uri=verified["graph_uri"],
                    kb_dataset_id=dataset_path.name,
                    kb_dataset_fingerprint=built["dataset_sha256"],
                    kb_version="kb-v3-primary",
                    kb_triple_count=built["rdf_triples"],
                    kb_last_sync_at=_now_iso(),
                    kb_shacl_conforms=True,
                )
            else:
                _run_kb_pipeline(job_id, dataset_path, sha[:8])

        # The job is only finished once EVERY stage has completed — the KB
        # publish is a stage of this job, not a separate one.  Setting
        # ``finished_at`` before the KB stage would make a worker that
        # dies mid-publish look "finished", and the orphan reaper (which
        # only reaps rows with ``finished_at IS NULL``) would never clean
        # the row up: the job would stay ``KB_PROCESSING`` forever.
        webdb.update_upload_status(
            _upload_id_for_job(job_id),
            status="SUCCESS" if web_status == "SUCCESS" else web_status,
            page_count=result.page_count,
        )
        webdb.append_job_event(job_id, {
            "stage": "OK" if web_status == "SUCCESS" else "NEEDS_REVIEW",
            "message": (
                f"pages={result.page_count} blocks={result.block_count} "
                f"cache_hit={result.cache_hit}"
            ),
        })
        webdb.update_job(job_id, finished=True, duration_ms=int((time.monotonic() - t0) * 1000))

    except Exception as exc:  # noqa: BLE001
        duration_ms = int((time.monotonic() - t0) * 1000)
        webdb.append_job_event(job_id, {
            "stage": "ERROR",
            "message": str(exc),
        })
        webdb.update_job(
            job_id,
            status="FAILED",
            finished=True,
            duration_ms=duration_ms,
            error=f"{type(exc).__name__}: {exc}",
        )
        try:
            webdb.update_upload_status(
                _upload_id_for_job(job_id),
                status="FAILED",
                error=str(exc),
            )
        except Exception:
            pass


def _now_iso() -> str:
    """UTC ISO-8601 timestamp (second precision)."""
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _upload_id_for_job(job_id: str) -> int:
    from . import db as webdb
    j = webdb.get_job(job_id)
    return j.upload_id if j else 0


def _original_filename_for_job(job_id: str) -> str | None:
    """Original upload file name of the job (e.g. ``book.pdf``).

    The stored path contains only the SHA, so the original name — which
    carries the series / grade / tap information the KB layer needs to
    derive the ``ex:sourcePdf`` label — is read from the upload table.
    """
    from . import db as webdb
    try:
        job = webdb.get_job(job_id)
        if not job:
            return None
        upload = webdb.get_upload(job.upload_id)
        if not upload:
            return None
        return upload.filename
    except Exception:  # pragma: no cover - metadata lookup must not break ingest
        return None


def _run_kb_pipeline(job_id: str, dataset_path: Path, sha8: str) -> None:
    """Phase 11.7: publish the Dataset into its Fuseki named graph.

    Input: ``dataset.json`` (not ``blocks.jsonl``) — the Dataset is the
    single source of truth.

    The whole stage logic lives in :mod:`src.kb.sync_service` so it can
    be tested without the web layer.  This function only translates the
    outcome into job status + progress events.

    Contract:
    * A KB failure marks the job ``FAILED`` — it is never swallowed.
    * ``fuseki_graph_uri`` is written **only** after the read-back
      verification passed, so the field never points at an empty graph.
    * The named graph is derived from the Dataset content fingerprint, so
      a re-ingest of unchanged content is a no-op and a content change
      produces a fresh graph instead of duplicate triples.
    """
    from . import db as webdb
    from src.kb.sync_service import sync_dataset_to_kb
    from src.kb.sync_state import Stage

    webdb.update_job(job_id, status="KB_PROCESSING")
    webdb.append_job_event(job_id, {
        "stage": "KB_PROCESSING",
        "message": f"KB pipeline started, dataset={dataset_path.name}",
    })

    def _on_stage(stage, status, detail):
        webdb.append_job_event(job_id, {
            "stage": status.upper(),
            "message": f"{stage.value} {detail}" if detail else stage.value,
        })

    result = sync_dataset_to_kb(
        dataset_path,
        # SHACL is a gate, not a warning: a graph that violates a shape
        # must not be published.
        run_shacl=True,
        on_stage=_on_stage,
    )

    if not result.ok:
        webdb.append_job_event(job_id, {
            "stage": "KB_PROCESSING",
            "message": f"error at {result.stage.value}: {result.error}",
        })
        # Surface the failing stage in the job error so the operator can
        # see *where* the pipeline stopped.
        webdb.update_job(job_id, error=f"kb_{result.stage.value.lower()}: {result.error}")
        raise RuntimeError(
            f"kb pipeline failed at {result.stage.value}: {result.error}"
        )

    # The final event is written **before** the job is marked SUCCESS.
    # A consumer that polls the job (the web UI, the E2E harness) stops
    # waiting as soon as it sees SUCCESS, so an event appended after
    # that point would never be observed — the job would look
    # successful but its last stage would be missing.
    webdb.append_job_event(job_id, {
        "stage": "KB_READY",
        "message": (
            f"graph={result.graph_uri} triples={result.triple_count} "
            f"nodes={result.node_count} entities={result.entity_count} "
            f"verified={result.verified} skipped={result.skipped}"
        ),
    })

    # Verified: the graph exists in Fuseki with the expected triple count.
    webdb.update_job(
        job_id,
        fuseki_graph_uri=result.graph_uri,
        status="SUCCESS",
        kb_dataset_id=dataset_path.name,
        kb_dataset_fingerprint=result.dataset_fingerprint,
        kb_version=result.kb_version,
        kb_triple_count=result.triple_count,
        kb_last_sync_at=_now_iso(),
    )
    if result.shacl_conforms is not None:
        # Only record the validation outcome when SHACL actually ran.
        webdb.update_job(job_id, kb_shacl_conforms=bool(result.shacl_conforms))


def _map_ocr_backend(name: str) -> str:
    """Map frontend value -> ingestion backend name.

    Backend code chỉ chấp nhận 'paddle' hoặc 'rapidocr'. 'auto' và 'none'
    map về 'paddle' (default trong ingestion).
    """
    name = (name or "auto").lower()
    return {
        "auto": "paddle",
        "paddle": "paddle",
        "rapidocr": "rapidocr",
        "none": "paddle",
        "text": "paddle",
    }.get(name, "paddle")
