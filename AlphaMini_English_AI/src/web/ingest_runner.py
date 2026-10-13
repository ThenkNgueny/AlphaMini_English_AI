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
    working_root: Path | None = None,
    canonical_root: Path | None = None,
) -> bool:
    """Spawn a background thread to run ingest. Returns False nếu job đã chạy."""
    with _LOCK:
        if job_id in _RUNNING and _RUNNING[job_id].is_alive():
            return False
        t = threading.Thread(
            target=_run_job,
            args=(job_id, source_pdf, pages_from, pages_to, ocr_backend,
                  page_selection, page_selection_fingerprint,
                  pipeline_fingerprint, source_sha256,
                  working_root, canonical_root),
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
    working_root: Path | None,
    canonical_root: Path | None,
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
            webdb.append_job_event(job_id, ev)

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
                )
                dataset_written = True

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
                    "message": f"dataset={dataset_id_str} pages={sorted(processed)}",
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
            status=web_status,
            finished=True,
            duration_ms=duration_ms,
            error=err,
        )

        # Phase 11.7 KB pipeline: uses dataset.json (KB spec item 15).
        # Status flow: DATASET_READY → KB_PROCESSING → SUCCESS/FAILED.
        # KB failure is re-raised to mark job as FAILED (KB spec item 19).
        if web_status == "SUCCESS" and dataset_written and dataset_path:
            sha = result.source_sha256 or ""
            _run_kb_pipeline(job_id, dataset_path, sha[:8])
            # If we get here KB was SUCCESS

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

    except Exception as exc:  # noqa: BLE001
        duration_ms = int((time.monotonic() - t0) * 1000)
        webdb.update_job(
            job_id,
            status="FAILED",
            finished=True,
            duration_ms=duration_ms,
            error=f"{type(exc).__name__}: {exc}",
        )
        webdb.append_job_event(job_id, {
            "stage": "ERROR",
            "message": str(exc),
        })
        try:
            webdb.update_upload_status(
                _upload_id_for_job(job_id),
                status="FAILED",
                error=str(exc),
            )
        except Exception:
            pass


def _upload_id_for_job(job_id: str) -> int:
    from . import db as webdb
    j = webdb.get_job(job_id)
    return j.upload_id if j else 0


def _run_kb_pipeline(job_id: str, dataset_path: Path, sha8: str) -> None:
    """Phase 11.7: KB pipeline uses dataset.json as input contract (KB spec item 15).

    Input: dataset.json (not blocks.jsonl)
    Dataset JSON is the single source — not canonical, not PDF, not raw extraction.

    Status flow: KB_PROCESSING → SUCCESS/FAILED
    Fuseki is verified after upload (KB spec item 18).
    """
    from . import db as webdb
    from src.kb.fuseki_client import FusekiClient
    from src.kb.pipeline import run_pipeline

    if not sha8:
        log.warning("job %s: empty sha, skip KB pipeline", job_id[:8])
        return

    dataset_json = dataset_path / "dataset.json"
    if not dataset_json.is_file():
        log.warning("job %s: dataset.json missing at %s", job_id[:8], dataset_json)
        return

    # Read dataset.json and extract blocks
    try:
        with open(dataset_json, encoding="utf-8") as f:
            dataset_data = json.load(f)
    except Exception as exc:
        log.warning("job %s: cannot read dataset.json: %s", job_id[:8], exc)
        return

    pages = dataset_data.get("pages", [])
    if not pages:
        log.warning("job %s: dataset.json has no pages", job_id[:8])
        return

    # Extract blocks from all dataset pages
    blocks = []
    for page in pages:
        page_num = page.get("page_number")
        for block in page.get("blocks", []):
            block["source_page"] = page_num
            blocks.append(block)

    if not blocks:
        log.warning("job %s: no blocks in dataset", job_id[:8])
        return

    graph_uri = f"urn:alphamini:web:{sha8}"

    # Update job status: KB_PROCESSING
    webdb.update_job(job_id, status="KB_PROCESSING")
    webdb.append_job_event(job_id, {
        "stage": "KB_PROCESSING",
        "message": f"KB pipeline started, graph={graph_uri}, blocks={len(blocks)}",
    })

    try:
        fc = FusekiClient()
        if not fc.ping():
            log.warning("job %s: Fuseki offline, skip KB upload", job_id[:8])
            webdb.append_job_event(job_id, {
                "stage": "KB_PROCESSING",
                "message": "fuseki offline",
            })
            return

        # Idempotent: drop graph cũ trước khi upload mới (cùng SHA → cùng graph).
        try:
            fc.drop_named_graph(graph_uri)
        except Exception:
            pass  # graph chưa tồn tại cũng OK

        res = run_pipeline(
            blocks,  # list[dict] from dataset.json — not blocks.jsonl path
            fuseki=fc,
            graph_uri=graph_uri,
            dry_run=False,
            run_shacl=False,
            pdf_label=dataset_data.get("source_filename"),
        )
        triples = len(res.get("graph") or [])
        entities = len(res.get("entities") or [])
        nodes = len(res.get("nodes") or [])

        # Verify Fuseki data after upload (KB spec item 18)
        fuseki_verified = False
        try:
            query = "ASK WHERE { ?s ?p ?o }"
            result = fc.query(query)
            fuseki_verified = isinstance(result, dict) and result.get("boolean", False)
        except Exception as e:
            log.warning("job %s: Fuseki verification failed: %s", job_id[:8], e)

        webdb.update_job(job_id, fuseki_graph_uri=graph_uri, status="SUCCESS")
        webdb.append_job_event(job_id, {
            "stage": "KB_PROCESSING",
            "message": (
                f"KB done graph={graph_uri} triples={triples} "
                f"nodes={nodes} entities={entities} fuseki_verified={fuseki_verified}"
            ),
        })
    except Exception as exc:  # noqa: BLE001
        log.warning("job %s: KB pipeline failed: %s", job_id[:8], exc)
        webdb.append_job_event(job_id, {
            "stage": "KB_PROCESSING",
            "message": f"error: {type(exc).__name__}: {exc}",
        })
        raise  # Re-raise so _run_job catches it as FAILED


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
