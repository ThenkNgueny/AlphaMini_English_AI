"""Upload + jobs REST routes — Phase 11.4 + 11.5.

Phase 11.4: nhận file, lưu store, tạo upload + job record.
Phase 11.5: schedule background ingest runner + SSE progress endpoint.

Endpoints:
    POST /api/upload                   -> multipart file upload -> {upload_id, job_id}
    GET  /api/uploads                  -> recent uploads list
    GET  /api/uploads/{id}             -> upload detail
    GET  /api/jobs                     -> recent jobs list
    GET  /api/jobs/{id}                -> job detail + progress events
    GET  /api/jobs/{id}/events         -> SSE stream of new progress events
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path
from typing import Annotated, Any

# PYTHONPATH guard
from . import _path  # noqa: F401

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, StrictBool

# UTF-8 stdout
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from . import db as webdb
from . import ingest_runner
from . import upload_store
from .ingest_runner import _map_ocr_backend
from .page_selection import normalize_page_selection
from .pipeline_fingerprint import compute_pipeline_fingerprint

log = logging.getLogger("src.web.routes_upload")

router = APIRouter()


# --- schemas ---

class UploadOut(BaseModel):
    id: int
    filename: str
    sha256: str
    size_bytes: int
    page_count: int | None
    status: str
    error: str | None
    created_at: str
    updated_at: str


class JobOut(BaseModel):
    id: str
    upload_id: int
    status: str
    started_at: str | None
    finished_at: str | None
    duration_ms: int | None
    error: str | None
    progress_events: list[dict[str, Any]]
    created_at: str
    updated_at: str


class UploadAccepted(BaseModel):
    upload_id: int
    job_id: str
    sha256: str
    size_bytes: int
    stored_path: str
    deduplicated: bool  # true nếu file đã tồn tại trong store
    #: The Dataset identity of the source file.  It is derived from the
    #: SHA-256 only, so the same PDF always resolves to the same Dataset
    #: whatever page range was requested.
    dataset_id: str | None = None


def _upload_to_out(u: webdb.Upload) -> UploadOut:
    return UploadOut(
        id=u.id, filename=u.filename, sha256=u.sha256,
        size_bytes=u.size_bytes, page_count=u.page_count,
        status=u.status, error=u.error,
        created_at=u.created_at, updated_at=u.updated_at,
    )


def _job_to_out(j: webdb.IngestJob) -> JobOut:
    return JobOut(
        id=j.id, upload_id=j.upload_id, status=j.status,
        started_at=j.started_at, finished_at=j.finished_at,
        duration_ms=j.duration_ms, error=j.error,
        progress_events=j.progress_events,
        created_at=j.created_at, updated_at=j.updated_at,
    )


# --- POST /api/upload ---

@router.post("/api/upload", response_model=UploadAccepted)
async def api_upload(
    file: Annotated[UploadFile, File(description="PDF file")],
    pages_from: Annotated[int, Form()] = 1,
    pages_to: Annotated[int, Form()] = 0,
    ocr_backend: Annotated[str, Form()] = "auto",
    learn_ontology: Annotated[bool, Form()] = False,
    domain_name: Annotated[str, Form()] = "",
) -> UploadAccepted:
    """Nhận PDF, lưu vào store, tạo upload + job record. Trả job_id.

    Phase 11.4 chỉ lưu file + tạo record — pipeline ingest chạy ở phase 11.5.
    """
    if not file.filename:
        raise HTTPException(400, "missing filename")

    from src.ontology.source_domains_v1 import normalize_name, set_domain
    try:
        domain_name=normalize_name(domain_name)
    except ValueError as exc:
        raise HTTPException(400,str(exc)) from exc

    # Save to temp
    tmp = upload_store.save_stream_to_temp(file.file, suffix=".pdf")
    try:
        try:
            sha, size, stored = upload_store.store_upload(
                src_path=tmp, original_filename=file.filename
            )
        except upload_store.UploadTooLarge as exc:
            raise HTTPException(413, str(exc)) from exc
    finally:
        # nếu store_upload đã move, tmp không còn tồn tại -> ignore
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass

    try:
        set_domain(sha,domain_name,datasets_root=Path.cwd()/"data/datasets")
    except (ValueError,OSError) as exc:
        raise HTTPException(409,str(exc)) from exc

    # Dedup detection: nếu file đã tồn tại trước, store_upload trả về path
    # hiện tại và KHÔNG move. Ta xác định dedup bằng cách check upload row
    # đã có sha này chưa.
    upload_id = webdb.insert_upload(
        filename=file.filename,
        sha256=sha,
        size_bytes=size,
        stored_path=str(stored),
        page_count=None,
        status="RECEIVED",
    )

    # Phase 11.6: dedup identity = (sha, page_selection, pipeline_fingerprint).
    # page_selection hỗ trợ ALL / list literal / range int (UI hiện tại).
    # pages_from/pages_to chỉ là field UI tiện dụng, KHÔNG phải identity.
    page_selection, page_selection_fp = normalize_page_selection(
        pages_from=pages_from, pages_to=pages_to,
    )
    pipeline_fp = compute_pipeline_fingerprint()
    # New/unregistered content must never fall into the legacy publisher.
    # Source identity is based on SHA, not filename or grade guessing.
    from hashlib import sha256 as hash_text
    import json as _json_module
    registry_path = Path(__file__).resolve().parents[2] / "data/collections/official_sources.json"
    try:
        registry = _json_module.loads(registry_path.read_text(encoding="utf-8"))
        registered = any(isinstance(item, dict) and item.get("source_sha256") == sha
                         for item in registry["sources"])
    except (OSError, ValueError, KeyError, TypeError):
        registered = False
        log.warning("Official source registry unavailable; routing upload to isolated review")
    learn_ontology = bool(learn_ontology or not registered)
    if learn_ontology:
        pipeline_fp = hash_text((pipeline_fp + "|ontology-learning-v1").encode("utf8")).hexdigest()
    # OCR engine participates in the dedup identity: PaddleOCR output must
    # never be served from a job that ran RapidOCR.
    engine = _map_ocr_backend(ocr_backend)
    # The Dataset identity is resolved from the content hash ONLY — the
    # page range, the job id and the upload id are NOT part of it, so
    # re-uploading the same PDF (with another page range) always lands
    # in the same Dataset.
    try:
        from src.ingestion.dataset_identity import dataset_id_for_sha

        dataset_id = dataset_id_for_sha(sha)
    except Exception as exc:  # noqa: BLE001
        log.warning("cannot resolve the Dataset identity of %s: %s", sha, exc)
        dataset_id = None

    identity_kw = dict(
        source_sha256=sha,
        pages_from=pages_from,
        pages_to=pages_to,
        page_selection=page_selection,
        page_selection_fingerprint=page_selection_fp,
        pipeline_fingerprint=pipeline_fp,
        ocr_backend=engine,
        dataset_id=dataset_id,
    )

    # Bug 5.6 fix: do NOT short-circuit on previous SUCCESS jobs. We always
    # run the pipeline (which may itself be a cache hit at the canonical
    # store level) so that:
    #   1. ``dataset.json`` is rewritten / verified for the current request.
    #   2. ``.dataset_state.json`` is updated with the requested pages.
    #   3. If a previous SUCCESS was itself a stale cache hit (e.g. the
    #      classic Bug-5 case where ``result.selected_pages`` did not
    #      reflect the user's request), the new run will fail loudly
    #      instead of silently re-using corrupt state.
    job_id = webdb.insert_job(upload_id, **identity_kw)
    deduplicated = False
    scheduled = False
    try:
        scheduled = ingest_runner.schedule(
            job_id=job_id,
            source_pdf=stored,
            learn_ontology=learn_ontology,
            **identity_kw,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("ingest_runner.schedule failed: %s", exc)
    # Note: ``existing`` was previously used to short-circuit here. We still
    # query it for logging/audit purposes but do not branch on it.
    _ = webdb.find_succeeded_job(
        source_sha256=sha,
        page_selection_fingerprint=page_selection_fp,
        pipeline_fingerprint=pipeline_fp,
        ocr_backend=engine,
    )

    # stored_path: trả relative nếu nằm trong cwd, else absolute
    try:
        rel = stored.relative_to(Path.cwd())
        stored_str = str(rel)
    except ValueError:
        # không nằm trong cwd (vd test dùng tmp_path) → trả absolute
        stored_str = str(stored)

    return UploadAccepted(
        upload_id=upload_id,
        job_id=job_id,
        sha256=sha,
        size_bytes=size,
        stored_path=stored_str,
        deduplicated=deduplicated,
        dataset_id=dataset_id,
    )


@router.get("/api/ontology/official-books")
def api_ontology_official_books():
    from src.ontology.source_domains_v1 import official_books
    try:return official_books()
    except (OSError,ValueError,KeyError,TypeError) as exc:
        raise HTTPException(409,"Không đọc được danh mục Global Success.") from exc


@router.get("/api/ontology/domains")
def api_ontology_domains():
    from src.ontology.source_domains_v1 import list_domains
    try:return list_domains(datasets_root=Path.cwd()/"data/datasets")
    except (OSError,ValueError) as exc:
        raise HTTPException(409,"Không đọc được danh mục lĩnh vực.") from exc


# --- Read-only ontology candidate catalogue ---
@router.get("/api/ontology/candidates")
def api_ontology_candidates(limit: int = Query(20,ge=1,le=30)):
    from src.ontology.learning_catalog_v1 import list_candidates
    return list_candidates(limit=limit)


@router.get("/api/ontology/candidates/{sha}/{run}")
def api_ontology_candidate(sha: str,run: str):
    from src.ontology.learning_catalog_v1 import detail
    try:return detail(sha,run)
    except FileNotFoundError as exc:
        raise HTTPException(404,"Không tìm thấy bản ứng viên.") from exc
    except (OSError,ValueError,KeyError,TypeError) as exc:
        raise HTTPException(409,"Bản ứng viên không vượt kiểm tra định danh/toàn vẹn.") from exc


class LibraryReviewIn(BaseModel):
    reviewer: str
    acknowledged: StrictBool
    manifest_sha256: str


class LibraryDeactivateIn(BaseModel):
    release_id: str


@router.get("/api/ontology/library")
def api_ontology_library():
    from src.ontology.learning_library_v1 import list_active
    return list_active()


@router.post("/api/ontology/library/{sha}/{run}/activate")
def api_ontology_activate(sha: str,run: str,body: LibraryReviewIn):
    from src.ontology.learning_library_v1 import activate
    try:
        return activate(sha,run,body.reviewer,acknowledged=body.acknowledged,manifest_sha256=body.manifest_sha256)
    except (OSError,ValueError,KeyError,TypeError,RuntimeError) as exc:
        raise HTTPException(409,str(exc)[:500]) from exc


@router.post("/api/ontology/library/{sha}/deactivate")
def api_ontology_deactivate(sha: str,body: LibraryDeactivateIn):
    from src.ontology.learning_library_v1 import deactivate
    try:return deactivate(sha,body.release_id)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        raise HTTPException(409,str(exc)[:500]) from exc


# --- GET /api/uploads ---

@router.get("/api/uploads", response_model=list[UploadOut])
def api_list_uploads(
    limit: int = Query(50, ge=1, le=200),
    status: str | None = Query(None),
) -> list[UploadOut]:
    return [_upload_to_out(u) for u in webdb.list_uploads(limit=limit, status=status)]


@router.get("/api/uploads/{upload_id}", response_model=UploadOut)
def api_get_upload(upload_id: int) -> UploadOut:
    u = webdb.get_upload(upload_id)
    if not u:
        raise HTTPException(404, f"upload {upload_id} not found")
    return _upload_to_out(u)


# --- GET /api/jobs ---

@router.get("/api/jobs", response_model=list[JobOut])
def api_list_jobs(
    limit: int = Query(50, ge=1, le=200),
    upload_id: int | None = Query(None),
) -> list[JobOut]:
    return [_job_to_out(j) for j in webdb.list_jobs(limit=limit, upload_id=upload_id)]


@router.get("/api/jobs/{job_id}", response_model=JobOut)
def api_get_job(job_id: str) -> JobOut:
    j = webdb.get_job(job_id)
    if not j:
        raise HTTPException(404, f"job {job_id} not found")
    return _job_to_out(j)


# --- GET /api/jobs/{id}/events — SSE stream of progress events ---

@router.get("/api/jobs/{job_id}/events")
async def api_job_events(job_id: str) -> StreamingResponse:
    """Server-Sent Events stream: phát events mới khi job chạy.

    Định dạng:
        data: {"ts":..., "stage":..., "message":...}\\n\\n

    Kết thúc khi job ở trạng thái terminal (SUCCESS|FAILED|NEEDS_REVIEW).
    Client nên reconnect nếu cần.
    """
    job = webdb.get_job(job_id)
    if not job:
        raise HTTPException(404, f"job {job_id} not found")

    async def gen():
        last_count = 0
        idle_polls = 0
        max_idle = 120  # ~60s không có event mới + job đã xong -> đóng
        terminal = {"SUCCESS", "FAILED", "NEEDS_REVIEW", "CACHE_HIT"}

        # Replay các events đã có
        cur = webdb.get_job(job_id)
        for ev in cur.progress_events:
            yield _sse({"event": "progress", "data": ev})
        last_count = len(cur.progress_events)

        # Polling loop
        while True:
            cur = webdb.get_job(job_id)
            if not cur:
                yield _sse({"event": "closed", "data": {"reason": "job_missing"}})
                return
            evs = cur.progress_events or []
            if len(evs) > last_count:
                for ev in evs[last_count:]:
                    yield _sse({"event": "progress", "data": ev})
                last_count = len(evs)
                idle_polls = 0
            else:
                idle_polls += 1

            yield _sse({"event": "heartbeat", "data": {
                "status": cur.status,
                "duration_ms": cur.duration_ms,
                "events": len(evs),
            }})

            if cur.status in terminal and cur.finished_at:
                yield _sse({"event": "done", "data": {
                    "status": cur.status,
                    "duration_ms": cur.duration_ms,
                    "error": cur.error,
                }})
                return

            if idle_polls >= max_idle:
                yield _sse({"event": "closed", "data": {"reason": "idle_timeout"}})
                return

            await asyncio.sleep(0.5)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",  # disable nginx buffering
            "Connection": "keep-alive",
        },
    )


def _sse(payload: dict[str, Any]) -> bytes:
    """Serialize một SSE event từ dict."""
    event = payload.get("event", "message")
    data = payload.get("data")
    line = f"event: {event}\n"
    if isinstance(data, (dict, list)):
        line += "data: " + json.dumps(data, ensure_ascii=False) + "\n"
    elif data is not None:
        line += f"data: {data}\n"
    return (line + "\n").encode("utf-8")
