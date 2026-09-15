"""Local web UI for resumable document ingestion; starts no browser by itself.

Phase 7+8 (2026-09-13): thêm endpoints cho KB ingest + query workbench:
  POST /api/ingest          Upload PDF + trigger full pipeline → Fuseki
  POST /api/ingest-mock     Trigger mock pipeline (test/dev, no PDF)
  POST /api/ingest-all      Loop TaiLieu/*.pdf chưa có named graph
  GET  /api/query?q=...     Natural-language → SPARQL → text rows
  GET  /api/graphs          List named graphs + triple counts
  GET  /api/health          Health check
"""
from __future__ import annotations

import subprocess
import sys
import threading
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .canonical_pipeline import InputCanonicalPipeline, sha256_file
from .ocr_backend import PaddleOcrBackend
from .readers import SUPPORTED_EXTENSIONS as READER_SUPPORTED_EXTENSIONS
from .working_runs import WorkingRunStore
from src.kb.fuseki_client import FusekiClient
from src.kb.query_engine import parse_and_query, QueryResult  # Phase 7.1 + Phase 10 chat
from src.kb.response_builder import build_response, examples as chat_examples, suggest_next_questions

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_ROOT = PROJECT_ROOT / "data"
INPUT_ROOT = DATA_ROOT / "input"
CANONICAL_ROOT = DATA_ROOT / "canonical"
WORKING_ROOT = DATA_ROOT / "working-runs"
DOCS_DIR = PROJECT_ROOT / "docs"
SUPPORTED_EXTENSIONS = set(READER_SUPPORTED_EXTENSIONS)


@dataclass
class RunState:
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    worker: threading.Thread | None = field(default=None, repr=False)
    stop_event: threading.Event | None = field(default=None, repr=False)
    source_path: Path | None = None
    source_hash: str | None = None
    status: str = "IDLE"
    progress: dict[str, Any] = field(default_factory=lambda: {"completed": 0, "total": 0})
    working_path: str | None = None
    canonical_path: str | None = None
    cache_status: str = "NOT_CHECKED"
    result_summary: dict[str, Any] = field(default_factory=dict)
    logs: list[str] = field(default_factory=list)
    error: str | None = None

    def append_log(self, message: str) -> None:
        self.logs = (self.logs + [message])[-100:]

    def payload(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "source": str(self.source_path) if self.source_path else None,
            "source_name": self.source_path.name if self.source_path else None,
            "source_size": self.source_path.stat().st_size if self.source_path and self.source_path.exists() else None,
            "source_sha256": self.source_hash,
            "progress": self.progress,
            "working_path": self.working_path,
            "canonical_path": self.canonical_path,
            "cache_status": self.cache_status,
            "result_summary": self.result_summary,
            "logs": self.logs,
            "error": self.error,
            "can_start": self.source_path is not None and self.status in {"IDLE", "PARTIAL", "COMPLETE", "SUCCESS", "FAILED"},
            "can_stop": self.status in {"RUNNING", "STOPPING"},
        }


class StartRequest(BaseModel):
    pages: list[int] | None = None
    force: bool = False


class SelectInputRequest(BaseModel):
    filename: str


state = RunState()
app = FastAPI(title="AlphaMini Ingestion", docs_url=None, redoc_url=None)

# Serve static UI (workbench.html + css/js/assets) tại /static/*
if DOCS_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(DOCS_DIR), html=False), name="workbench-static")

# CORS: cho phép workbench HTML (mở file:// hoặc localhost khác port) gọi API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # local dev only; KHÔNG dùng production
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


def _safe_filename(value: str) -> str:
    name = Path(value).name.strip()
    if not name or Path(name).suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            400,
            "Chỉ hỗ trợ PDF, TXT, MD, PNG, JPG/JPEG, TIFF, BMP hoặc WEBP.",
        )
    return name


def _set_source(source: Path) -> dict[str, Any]:
    source_hash = sha256_file(source)
    with state.lock:
        if state.worker and state.worker.is_alive():
            raise HTTPException(409, "Đang xử lý. Bấm Dừng lại và chờ PARTIAL trước khi đổi file.")
        removed = WorkingRunStore(WORKING_ROOT).discard_for_other_source(source_hash)
        state.source_path = source
        state.source_hash = source_hash
        state.status = "IDLE"
        state.progress = {"completed": 0, "total": 0}
        state.working_path = None
        state.canonical_path = None
        state.cache_status = "NOT_CHECKED"
        state.result_summary = {}
        state.error = None
        state.logs = [f"Đã chọn: {source.name}"]
        if removed:
            state.append_log(f"Đã xóa {len(removed)} working run PARTIAL của file trước.")
        return state.payload()


def _progress(event: dict[str, Any]) -> None:
    with state.lock:
        if event["event"] == "plan":
            state.progress["total"] = event["total"]
            if state.cache_status != "BYPASSED":
                state.cache_status = "MISS"
            state.append_log(
                f"Kế hoạch xử lý: {event['total']}/{event['source_page_count']} trang."
            )
        elif event["event"] == "resume":
            state.working_path = event["run_path"]
            state.progress["completed"] = len(event["completed_pages"])
            state.append_log("Resume từ checkpoint.")
        elif event["event"] == "cache_hit":
            state.cache_status = "HIT"
            state.canonical_path = event["run_path"]
            state.progress = {"completed": event["completed"], "total": event["total"]}
            state.append_log("CACHE HIT: dùng canonical COMPLETE, không OCR/làm sạch lại.")
        elif event["event"] == "page_processed":
            state.progress["completed"] += 1
            state.append_log(f"Đã xử lý trang {event['page_number']}: {event['status']}.")


def _run(source: Path, pages: list[int] | None, force: bool, stop_event: threading.Event) -> None:
    try:
        pipeline = InputCanonicalPipeline(ocr_backend=PaddleOcrBackend())
        result = pipeline.process(
            source,
            output_root=CANONICAL_ROOT,
            working_root=WORKING_ROOT,
            page_numbers=pages,
            force=force,
            progress=_progress,
            stop_event=stop_event,
        )
        with state.lock:
            state.status = result.book["status"]
            state.working_path = str(result.run_path) if result.book["status"] == "PARTIAL" else state.working_path
            state.canonical_path = str(result.run_path) if result.book["status"] == "SUCCESS" else state.canonical_path
            state.progress["completed"] = len(result.pages)
            state.result_summary = {
                "mode": "CACHE HIT" if result.cache_hit else "PROCESSED",
                "pages": len(result.pages),
                "blocks": len(result.blocks),
                "images": len(result.images),
                "review_items": len(result.review_queue),
            }
            state.append_log(f"Kết thúc: {state.status}.")
    except Exception as exc:
        with state.lock:
            state.status = "FAILED"
            state.error = f"{type(exc).__name__}: {exc}"
            state.append_log(state.error)
            state.append_log(traceback.format_exc(limit=3))


@app.get("/", response_class=HTMLResponse)
@app.get("/workbench", response_class=HTMLResponse)
@app.get("/workbench.html", response_class=HTMLResponse)
def index():
    """Serve UI tại http://localhost:8000/ thay vì mở file://."""
    wb = DOCS_DIR / "workbench.html"
    if wb.is_file():
        return FileResponse(str(wb), media_type="text/html")
    return HTMLResponse(_HTML)


@app.get("/api/state")
def get_state() -> dict[str, Any]:
    with state.lock:
        return state.payload()


@app.get("/api/input")
def list_input_files() -> list[dict[str, Any]]:
    INPUT_ROOT.mkdir(parents=True, exist_ok=True)
    return [
        {"name": path.name, "size": path.stat().st_size}
        for path in sorted(INPUT_ROOT.iterdir(), key=lambda item: item.name.casefold())
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
    ]


@app.post("/api/input/select")
def select_input_file(request: SelectInputRequest) -> dict[str, Any]:
    safe_name = _safe_filename(request.filename)
    source = INPUT_ROOT / safe_name
    if not source.is_file():
        raise HTTPException(404, "Không tìm thấy file trong data/input.")
    return _set_source(source)


@app.post("/api/run/start")
def start(request: StartRequest) -> dict[str, Any]:
    if request.pages is not None and (not request.pages or any(type(page) is not int or page < 1 for page in request.pages)):
        raise HTTPException(400, "Pages phải là danh sách số nguyên dương.")
    with state.lock:
        if state.source_path is None:
            raise HTTPException(400, "Hãy chọn file trong data/input trước.")
        if state.worker and state.worker.is_alive():
            raise HTTPException(409, "Worker đang chạy.")
        state.status = "RUNNING"
        state.error = None
        state.cache_status = "BYPASSED" if request.force else "CHECKING"
        state.result_summary = {}
        state.progress = {"completed": 0, "total": len(request.pages or [])}
        state.append_log("Bắt đầu xử lý." + (" Bỏ qua cache theo yêu cầu." if request.force else " Đang kiểm tra canonical cache."))
        state.stop_event = threading.Event()
        state.worker = threading.Thread(
            target=_run,
            args=(state.source_path, request.pages, request.force, state.stop_event),
            name="ingestion-worker",
            daemon=True,
        )
        state.worker.start()
        return state.payload()


@app.post("/api/run/stop")
def stop() -> dict[str, Any]:
    with state.lock:
        if not state.worker or not state.worker.is_alive() or not state.stop_event:
            raise HTTPException(409, "Không có worker đang chạy.")
        state.stop_event.set()
        state.status = "STOPPING"
        state.append_log("Đã yêu cầu dừng sau trang đang chọn.")
        return state.payload()


# ===========================================================================
# Phase 7+8: KB ingest + query endpoints (2026-09-13)
# ===========================================================================

# Module-level cache: 1 FusekiClient, lazy init
_fc: FusekiClient | None = None


def _get_fc() -> FusekiClient:
    global _fc
    if _fc is None:
        _fc = FusekiClient(dataset="AlphaminiEnglishAi")
    return _fc


@app.get("/api/health")
def health() -> dict[str, Any]:
    """Health check — Fuseki + KB stats."""
    try:
        fc = _get_fc()
        # Light ping: count triples in default graph
        q = "SELECT (COUNT(*) AS ?n) WHERE { ?s ?p ?o }"
        res = fc.query(q)
        triple_count = int(res.get("results", {}).get("bindings", [{}])[0].get("n", {}).get("value", 0))
        return {"status": "ok", "fuseki": "alive", "triples": triple_count}
    except Exception as e:
        return JSONResponse({"status": "error", "error": str(e)}, status_code=500)


@app.get("/api/query")
def api_query(q: str) -> dict[str, Any]:
    """Natural-language query → SPARQL → text rows.

    Examples:
      /api/query?q=vocabulary+grade+3
      /api/query?q=unit+5+grade+3
      /api/query?q=list+grades
      /api/query?q=topic+My+family
    """
    fc = _get_fc()
    result = parse_and_query(q, fc)
    return result.to_dict()


@app.get("/api/graphs")
def api_graphs() -> dict[str, Any]:
    """List named graphs + triple counts (overview của KB)."""
    fc = _get_fc()
    sparql = """
SELECT ?g (COUNT(*) AS ?n) WHERE { GRAPH ?g { ?s ?p ?o }}
GROUP BY ?g ORDER BY DESC(?n)
""".strip()
    try:
        res = fc.query(sparql)
        graphs = [
            {"graph": b["g"]["value"], "triples": int(b["n"]["value"])}
            for b in res.get("results", {}).get("bindings", [])
        ]
        return {"graphs": graphs, "count": len(graphs)}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


# ---------------------------------------------------------------------------
# Phase 10: Chat NLP — natural-language → intent → SPARQL → KB → NL response
# ---------------------------------------------------------------------------

class ChatRequest(BaseModel):
    question: str
    history: list[dict[str, Any]] | None = None  # optional, cho follow-up context


@app.get("/api/chat/examples")
def api_chat_examples() -> dict[str, Any]:
    """Trả về danh sách câu NL mẫu (UI dùng để hiện chips + empty state)."""
    return {"examples": chat_examples()}


@app.post("/api/chat")
def api_chat(request: ChatRequest) -> dict[str, Any]:
    """Chat NLP: NL câu hỏi → parse intent → query KB → NL response.

    Body (JSON):
      {
        "question": "từ vựng lớp 3",
        "history": [{"role":"user","text":"..."}, ...]  // optional
      }

    Response:
      {
        "ok": true,
        "reply": "Lớp 3 có 42 từ vựng qua 5 đơn vị. Đầu tiên...",
        "pattern": "vocab_grade",
        "count": 42,
        "suggestions": ["bài 5 lớp 3", "chủ đề family", ...],
        "raw": {"query": "...", "columns": [...], "rows": [...], "count": 42, "pattern": "..."}
      }
    """
    question = (request.question or "").strip()
    if not question:
        return {
            "ok": True,
            "reply": build_response(QueryResult("", [], [], 0, "empty")),
            "pattern": "empty",
            "count": 0,
            "suggestions": suggest_next_questions("", "empty"),
            "raw": {"query": "", "columns": [], "rows": [], "count": 0, "pattern": "empty"},
        }

    fc = _get_fc()
    try:
        result = parse_and_query(question, fc)
        reply = build_response(result)
        suggestions = suggest_next_questions(question, result.pattern, result)
        return {
            "ok": True,
            "reply": reply,
            "pattern": result.pattern,
            "count": result.count,
            "suggestions": suggestions,
            "raw": result.to_dict(),
        }
    except Exception as exc:
        return JSONResponse(
            {
                "ok": False,
                "error": str(exc),
                "reply": f"⚠️ Lỗi chat backend: {exc}",
                "pattern": "error",
                "count": 0,
                "suggestions": suggest_next_questions(question, "nomatch"),
                "raw": {"query": "", "columns": [], "rows": [], "count": 0, "pattern": "error"},
            },
            status_code=500,
        )


@app.post("/api/ingest-mock")
def api_ingest_mock(book_id: str = Form(...)) -> dict[str, Any]:
    """Trigger mock pipeline (test/dev): generate → upload → cross-link.

    Body (form): book_id=gs-g3-b1
    """
    cmd = [
        sys.executable, "-m", "scripts.ingest_book",
        "--mock",
        "--book-id", book_id,
    ]
    state.append_log(f"Mock ingest start: book_id={book_id}")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        state.append_log(f"Mock ingest exit={result.returncode}")
        return {
            "book_id": book_id,
            "returncode": result.returncode,
            "stdout_tail": result.stdout[-2000:],
            "stderr_tail": result.stderr[-1000:],
        }
    except subprocess.TimeoutExpired:
        return JSONResponse({"error": "Mock ingest timeout (5 min)"}, status_code=500)


def _run_ingest_subprocess(book_id: str, pdf_path: Path) -> dict[str, Any]:
    """Chạy scripts.ingest_book (subprocess), push logs vào state.

    Trả về dict tóm tắt; raise exception nếu fail.
    Dùng để chạy trong background thread.
    """
    cmd = [
        sys.executable, "-m", "scripts.ingest_book",
        "--pdf", str(pdf_path),
        "--book-id", book_id,
    ]
    state.append_log(f"Ingest start: book_id={book_id}, pdf={pdf_path.name}")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)  # 30 min
        state.append_log(f"Ingest exit={result.returncode}")
        return {
            "book_id": book_id,
            "pdf_path": str(pdf_path),
            "returncode": result.returncode,
            "stdout_tail": result.stdout[-2000:],
            "stderr_tail": result.stderr[-1000:],
        }
    except subprocess.TimeoutExpired:
        state.append_log("Ingest TIMEOUT (30 min)")
        raise


@app.post("/api/ingest")
async def api_ingest(
    book_id: str = Form(...),
    pdf: UploadFile = File(...),
) -> dict[str, Any]:
    """Upload PDF + trigger full pipeline → Fuseki (non-blocking, background thread).

    Body (multipart form):
      book_id=gs-g3-b1
      pdf=@path/to/file.pdf

    Trả {status:"QUEUED", ...} ngay; UI poll /api/state để xem progress/logs.
    Worker chạy trên background thread; status trong state: RUNNING → SUCCESS/FAILED.
    """
    # Save uploaded PDF to data/inbox/
    inbox_dir = PROJECT_ROOT / "data" / "inbox"
    inbox_dir.mkdir(parents=True, exist_ok=True)
    safe_name = _safe_filename(pdf.filename or "upload.pdf")
    pdf_path = inbox_dir / f"{book_id}_{safe_name}"

    content = await pdf.read()
    pdf_path.write_bytes(content)
    state.append_log(f"PDF saved: {pdf_path.name} ({len(content):,} bytes)")

    # Reject nếu đã có worker đang chạy
    with state.lock:
        if state.worker and state.worker.is_alive():
            return JSONResponse(
                {"error": "Worker đang chạy job khác. Dừng trước khi ingest mới."},
                status_code=409,
            )

    # Start background thread
    state.status = "RUNNING"
    state.error = None
    state.result_summary = {}
    state.progress = {"completed": 0, "total": 1}  # 1 PDF = 1 job
    state.stop_event = threading.Event()
    state.worker = threading.Thread(
        target=_worker_ingest,
        args=(state, state.stop_event, book_id, pdf_path),
        name="ingest-worker",
        daemon=True,
    )
    state.worker.start()

    return {
        "status": "QUEUED",
        "book_id": book_id,
        "pdf_path": str(pdf_path),
        "poll_url": "/api/state",
        "message": "Ingest đã được đưa vào queue. Poll /api/state để xem tiến trình.",
    }


def _worker_ingest(
    runtime_state: RunState,
    stop_event: threading.Event,
    book_id: str,
    pdf_path: Path,
) -> None:
    """Background worker: chạy ingest subprocess, push logs + summary vào state."""
    try:
        # Check stop_event đầu job (nếu user yêu cầu stop)
        if stop_event.is_set():
            runtime_state.status = "STOPPED"
            runtime_state.append_log("Ingest bị stop trước khi bắt đầu.")
            return

        summary = _run_ingest_subprocess(book_id, pdf_path)
        with runtime_state.lock:
            runtime_state.progress["completed"] = 1
            runtime_state.result_summary = {
                "mode": "INGEST",
                "book_id": book_id,
                "pdf": pdf_path.name,
                "returncode": summary["returncode"],
            }
            runtime_state.status = "SUCCESS" if summary["returncode"] == 0 else "FAILED"
            if summary["returncode"] != 0:
                runtime_state.error = f"Ingest exit={summary['returncode']}"
    except subprocess.TimeoutExpired:
        with runtime_state.lock:
            runtime_state.status = "FAILED"
            runtime_state.error = "Ingest timeout (30 min)"
            runtime_state.append_log(runtime_state.error)
    except Exception as exc:
        with runtime_state.lock:
            runtime_state.status = "FAILED"
            runtime_state.error = f"{type(exc).__name__}: {exc}"
            runtime_state.append_log(runtime_state.error)
            runtime_state.append_log(traceback.format_exc(limit=3))


@app.post("/api/ingest-all")
def api_ingest_all() -> dict[str, Any]:
    """Loop TaiLieu/*.pdf chưa có named graph, ingest từng cái."""
    cmd = [sys.executable, "-m", "scripts.auto_ingest_all"]
    state.append_log("Auto-ingest-all start")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)  # 60 min
        state.append_log(f"Auto-ingest exit={result.returncode}")
        return {
            "returncode": result.returncode,
            "stdout_tail": result.stdout[-3000:],
            "stderr_tail": result.stderr[-1000:],
        }
    except subprocess.TimeoutExpired:
        return JSONResponse({"error": "Auto-ingest timeout (60 min)"}, status_code=500)


_HTML = """<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AlphaMini English AI · Canonical Ingestion</title>
<style>
:root{
  --bg:#f4f7fb;--surface:#fff;--surface-2:#f8fafc;--ink:#152033;--muted:#687386;
  --line:#e3e8ef;--blue:#246bfd;--blue-2:#0f56e8;--blue-soft:#edf4ff;--cyan:#0ea5c6;
  --green:#138a5b;--green-soft:#e9f8f1;--amber:#a56609;--amber-soft:#fff5df;
  --red:#c53a43;--red-soft:#fff0f1;--shadow:0 10px 30px rgba(25,42,70,.07);
}
*{box-sizing:border-box}
html{color-scheme:light}
body{margin:0;background:linear-gradient(180deg,#eef4ff 0,#f4f7fb 260px);color:var(--ink);font:14px/1.5 Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
button,input{font:inherit}
button{cursor:pointer}
button:disabled{cursor:not-allowed;opacity:.48}
code,.mono{font-family:"SFMono-Regular",Consolas,"Liberation Mono",monospace}
.app{max-width:1240px;margin:0 auto;padding:26px 22px 54px}
.header{display:flex;align-items:center;justify-content:space-between;gap:22px;margin-bottom:22px}
.brand{display:flex;align-items:center;gap:14px}
.logo{width:48px;height:48px;border-radius:14px;display:grid;place-items:center;color:#fff;font-weight:800;letter-spacing:-1px;background:linear-gradient(135deg,var(--blue),var(--cyan));box-shadow:0 8px 24px rgba(36,107,253,.25)}
.brand h1{margin:0;font-size:22px;line-height:1.2;letter-spacing:-.5px}
.brand p{margin:4px 0 0;color:var(--muted);font-size:13px}
.header-tags{display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end}
.chip{display:inline-flex;align-items:center;gap:7px;padding:7px 10px;border:1px solid #dbe4f1;border-radius:999px;background:rgba(255,255,255,.76);color:#445066;font-size:12px;font-weight:600}
.dot{width:7px;height:7px;border-radius:50%;background:#18a66a;box-shadow:0 0 0 3px #dff7ec}
.pipeline{display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin-bottom:18px}
.pipe-step{position:relative;padding:12px 12px 12px 42px;border:1px solid var(--line);border-radius:12px;background:rgba(255,255,255,.82);color:#7a8495;min-height:64px;transition:.2s}
.pipe-step b{display:block;color:#485467;font-size:12px}.pipe-step span{font-size:11px}
.pipe-num{position:absolute;left:12px;top:13px;width:22px;height:22px;border-radius:7px;background:#eef1f5;color:#798395;display:grid;place-items:center;font:700 11px/1 Consolas,monospace}
.pipe-step.active{border-color:#9bbcff;background:#fff;box-shadow:0 8px 20px rgba(36,107,253,.09)}
.pipe-step.active .pipe-num{background:var(--blue);color:#fff}.pipe-step.active b{color:var(--blue-2)}
.layout{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(340px,.65fr);gap:18px;align-items:start}
.card{background:var(--surface);border:1px solid var(--line);border-radius:16px;box-shadow:var(--shadow)}
.card-head{display:flex;align-items:flex-start;justify-content:space-between;gap:14px;padding:18px 20px;border-bottom:1px solid var(--line)}
.card-head h2{margin:0;font-size:16px;letter-spacing:-.25px}.card-head p{margin:3px 0 0;color:var(--muted);font-size:12px}
.card-body{padding:20px}
.dropzone{position:relative;border:1.5px dashed #b9c7dc;border-radius:14px;background:linear-gradient(180deg,#fbfdff,#f7faff);padding:26px 20px;text-align:center;transition:.18s}
.dropzone.drag{border-color:var(--blue);background:var(--blue-soft);transform:translateY(-1px)}
.drop-icon{width:46px;height:46px;margin:0 auto 10px;border-radius:13px;display:grid;place-items:center;background:var(--blue-soft);color:var(--blue);font-size:21px;font-weight:700}
.dropzone strong{display:block;font-size:15px}.dropzone p{margin:4px 0 14px;color:var(--muted);font-size:12px}
.file-input{position:absolute;inset:0;width:100%;height:100%;opacity:0;cursor:pointer}
.btn{border:0;border-radius:10px;padding:10px 14px;font-weight:700;font-size:13px;transition:.15s}
.btn-primary{background:linear-gradient(180deg,var(--blue),var(--blue-2));color:#fff;box-shadow:0 5px 14px rgba(36,107,253,.2)}
.btn-primary:hover:not(:disabled){transform:translateY(-1px)}
.btn-soft{background:var(--blue-soft);color:var(--blue-2)}
.btn-ghost{background:#fff;color:#445066;border:1px solid var(--line)}
.btn-danger{background:var(--red-soft);color:var(--red);border:1px solid #ffd5d8}
.file-preview{display:none;align-items:center;gap:12px;margin-top:14px;padding:12px 14px;border:1px solid var(--line);border-radius:12px;background:var(--surface-2)}
.file-preview.show{display:flex}.file-mark{width:38px;height:38px;border-radius:10px;background:#eaf1ff;color:var(--blue);display:grid;place-items:center;font-weight:800;font-size:11px}
.file-meta{min-width:0;flex:1}.file-meta strong{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.file-meta span{color:var(--muted);font-size:11px}.verified{color:var(--green);font-weight:700;font-size:11px}
.options{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:18px}.field label{display:block;margin-bottom:6px;font-size:12px;font-weight:700;color:#3c4759}.field small{font-weight:400;color:var(--muted)}
.input{width:100%;height:40px;padding:0 11px;border:1px solid #dbe1ea;border-radius:10px;background:#fff;color:var(--ink);outline:none}.input:focus{border-color:#8eb2ff;box-shadow:0 0 0 3px #edf4ff}
.switch-row{height:40px;display:flex;align-items:center;justify-content:space-between;gap:10px;padding:0 11px;border:1px solid #dbe1ea;border-radius:10px;background:#fff}.switch-row span{font-size:12px;color:#4a5568}.switch{position:relative;width:38px;height:22px;flex:0 0 auto}.switch input{opacity:0;width:0;height:0}.slider{position:absolute;inset:0;border-radius:999px;background:#d8dee8;transition:.2s}.slider:before{content:"";position:absolute;width:16px;height:16px;left:3px;top:3px;border-radius:50%;background:#fff;box-shadow:0 1px 3px #0003;transition:.2s}.switch input:checked+.slider{background:var(--red)}.switch input:checked+.slider:before{transform:translateX(16px)}
.explain{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:14px}.explain-item{padding:12px;border:1px solid var(--line);border-radius:11px;background:#fbfcfe}.explain-item b{display:block;font-size:12px;margin-bottom:2px}.explain-item span{color:var(--muted);font-size:11px}.label-mini{display:inline-flex;margin-bottom:6px;padding:2px 7px;border-radius:999px;background:#eef3f9;color:#687386;font:700 10px/1.6 Consolas,monospace}
.action-row{display:flex;gap:9px;margin-top:18px}.action-row .btn-primary{flex:1}.action-row .btn-danger{min-width:150px}
.status-card{overflow:hidden}.status-top{padding:18px 20px;background:linear-gradient(135deg,#16243d,#213c66);color:#fff}.status-line{display:flex;align-items:center;justify-content:space-between;gap:10px}.status-line h2{margin:0;font-size:15px}.status-badge{padding:5px 9px;border-radius:999px;background:#ffffff1a;border:1px solid #ffffff24;font:700 11px Consolas,monospace}.status-badge.RUNNING{background:#1d78ff33;border-color:#6ba9ff66}.status-badge.SUCCESS,.status-badge.COMPLETE{background:#15a86c33;border-color:#56dda066}.status-badge.PARTIAL,.status-badge.STOPPING{background:#f3a51b33;border-color:#ffcf7166}.status-badge.FAILED{background:#e94a5533;border-color:#ff8a9266}
.progress-number{display:flex;align-items:flex-end;gap:7px;margin-top:18px}.progress-number strong{font-size:34px;line-height:1;letter-spacing:-1.2px}.progress-number span{color:#c9d4e5;font-size:12px;padding-bottom:3px}.progress-track{height:8px;border-radius:99px;background:#ffffff24;overflow:hidden;margin-top:11px}.progress-bar{height:100%;width:0;background:linear-gradient(90deg,#52c8ff,#6b8cff);border-radius:inherit;transition:width .3s ease}.cache-panel{padding:15px 20px;border-bottom:1px solid var(--line)}
.cache-line{display:flex;align-items:center;justify-content:space-between;gap:10px}.cache-line b{font-size:12px}.cache-pill{padding:5px 9px;border-radius:999px;background:#f0f2f5;color:#657083;font:800 10px Consolas,monospace}.cache-pill.HIT{background:var(--green-soft);color:var(--green)}.cache-pill.MISS{background:var(--amber-soft);color:var(--amber)}.cache-pill.CHECKING{background:var(--blue-soft);color:var(--blue)}.cache-pill.BYPASSED{background:var(--red-soft);color:var(--red)}
.cache-help{margin-top:6px;color:var(--muted);font-size:11px}.summary{padding:16px 20px}.summary-grid{display:grid;grid-template-columns:1fr 1fr;gap:8px}.metric{padding:11px;border:1px solid var(--line);border-radius:11px;background:#fbfcfe}.metric strong{display:block;font-size:20px;line-height:1.1}.metric span{color:var(--muted);font-size:10px;text-transform:uppercase;letter-spacing:.05em}.mode{grid-column:1/-1;display:flex;align-items:center;justify-content:space-between;padding:10px 11px;border-radius:10px;background:var(--blue-soft);color:var(--blue-2);font-size:11px;font-weight:700}.empty-summary{color:var(--muted);font-size:12px;padding:2px 0 4px}
.paths{border-top:1px solid var(--line);padding:14px 20px 18px}.path{margin-top:10px}.path:first-child{margin-top:0}.path-head{display:flex;align-items:center;justify-content:space-between;gap:10px}.path-head b{font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:#687386}.copy{border:0;background:transparent;color:var(--blue);font-size:11px;font-weight:700;padding:2px 0}.path code{display:block;margin-top:4px;padding:8px 9px;border-radius:8px;background:#f5f7fa;color:#4b5565;font-size:10px;line-height:1.4;overflow-wrap:anywhere}
.log-card{grid-column:1/-1;overflow:hidden}.log-toolbar{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:14px 18px;border-bottom:1px solid var(--line)}.log-toolbar h2{margin:0;font-size:14px}.log-toolbar span{color:var(--muted);font-size:11px}.log-wrap{background:#111827;position:relative}.log-wrap:before{content:"LIVE";position:absolute;top:12px;right:14px;color:#75f4b5;font:800 9px Consolas,monospace;letter-spacing:.1em}.log{min-height:180px;max-height:300px;overflow:auto;margin:0;padding:16px 18px;color:#cde8dc;font:11px/1.65 "SFMono-Regular",Consolas,monospace;white-space:pre-wrap;word-break:break-word}.tip{margin-top:12px;padding:10px 12px;border-radius:10px;background:#fff9e9;border:1px solid #f6e3ae;color:#70571f;font-size:11px}
.toast{position:fixed;right:22px;bottom:22px;max-width:360px;padding:11px 14px;border-radius:11px;background:#182235;color:#fff;box-shadow:0 14px 40px #0003;font-size:12px;opacity:0;transform:translateY(10px);pointer-events:none;transition:.2s;z-index:20}.toast.show{opacity:1;transform:translateY(0)}.toast.error{background:#a92f38}
@media(max-width:900px){.pipeline{grid-template-columns:1fr 1fr}.layout{grid-template-columns:1fr}.options{grid-template-columns:1fr}.log-card{grid-column:auto}.header{align-items:flex-start}.header-tags{max-width:290px}.action-row .btn-danger{min-width:0}.explain{grid-template-columns:1fr}}
@media(max-width:560px){.app{padding:18px 12px 38px}.header{display:block}.header-tags{justify-content:flex-start;margin-top:13px}.pipeline{grid-template-columns:1fr}.pipe-step{min-height:auto}.card-head,.card-body,.status-top,.cache-panel,.summary,.paths{padding-left:14px;padding-right:14px}.action-row{flex-direction:column}.action-row .btn{width:100%}.summary-grid{grid-template-columns:1fr 1fr}}
</style>
</head>
<body>
<main class="app">
  <header class="header">
    <div class="brand">
      <div class="logo">AM</div>
      <div>
        <h1>AlphaMini English AI</h1>
        <p>Canonical Ingestion · Làm sạch văn bản & hình ảnh trước khi vào KB/RAG</p>
      </div>
    </div>
    <div class="header-tags">
      <span class="chip"><span class="dot"></span> Local server</span>
      <span class="chip">Canonical-first</span>
      <span class="chip">OCR khi cần</span>
    </div>
  </header>

  <nav class="pipeline" aria-label="Pipeline xử lý">
    <div class="pipe-step active" id="step-source"><span class="pipe-num">1</span><b>Input</b><span>Chọn tài liệu</span></div>
    <div class="pipe-step" id="step-cache"><span class="pipe-num">2</span><b>Cache Gate</b><span>SHA-256 + fingerprint</span></div>
    <div class="pipe-step" id="step-clean"><span class="pipe-num">3</span><b>Clean & OCR</b><span>Text / Image</span></div>
    <div class="pipe-step" id="step-validate"><span class="pipe-num">4</span><b>Validate</b><span>Review & integrity</span></div>
    <div class="pipe-step" id="step-output"><span class="pipe-num">5</span><b>Canonical</b><span>Lưu immutable</span></div>
  </nav>

  <section class="layout">
    <section class="card">
      <div class="card-head">
        <div><h2>1. Tài liệu đầu vào</h2><p>Tự chép file vào <code>data/input/</code>, làm mới danh sách rồi chọn file để xử lý.</p></div>
        <span class="chip">PDF · TXT · MD · IMAGE</span>
      </div>
      <div class="card-body">
        <div class="options">
          <div class="field">
            <label for="input-files">File trong <code>data/input/</code></label>
            <select class="input" id="input-files"><option value="">Chưa có file phù hợp</option></select>
          </div>
          <div class="field action-row" style="align-items:end">
            <button class="btn btn-ghost" id="refresh-btn" onclick="refreshInputFiles()">Làm mới danh sách</button>
            <button class="btn btn-soft" id="select-btn" onclick="selectInputFile()">Chọn file</button>
          </div>
        </div>

        <div class="file-preview" id="file-preview">
          <div class="file-mark" id="file-ext">FILE</div>
          <div class="file-meta"><strong id="file-name">Chưa chọn file</strong><span id="file-size"></span></div>
          <span class="verified" id="file-state">Chờ xác nhận</span>
        </div>


        <div class="options">
          <div class="field">
            <label for="pages">Trang cần xử lý <small>· để trống = toàn bộ</small></label>
            <input class="input" id="pages" placeholder="Ví dụ: 1,2,3">
          </div>
          <div class="field">
            <label>Cache <small>· chỉ bật Force khi cần test lại</small></label>
            <div class="switch-row">
              <span>Buộc xử lý lại</span>
              <label class="switch"><input id="force" type="checkbox"><span class="slider"></span></label>
            </div>
          </div>
        </div>

        <div class="explain">
          <div class="explain-item"><span class="label-mini">TEXT LAYER</span><b>PDF có chữ / TXT / MD</b><span>Giữ raw → chuẩn hoá text → tạo canonical block.</span></div>
          <div class="explain-item"><span class="label-mini">IMAGE / SCAN</span><b>Ảnh hoặc PDF scan</b><span>Giữ raw image → clean image → OCR → canonical block.</span></div>
        </div>

        <div class="action-row">
          <button class="btn btn-primary" id="start" onclick="start()">▶ Bắt đầu xử lý</button>
          <button class="btn btn-danger" id="stop" onclick="stop()">■ Dừng sau trang hiện tại</button>
        </div>
        <div class="tip">Nếu cache <b>HIT</b>, hệ thống trả Canonical ngay và không chạy lại Reader / Clean / OCR. Nếu dừng giữa chừng, lần chạy sau có thể Resume từ working checkpoint phù hợp.</div>
      </div>
    </section>

    <aside class="card status-card" aria-live="polite">
      <div class="status-top">
        <div class="status-line"><h2>2. Tiến trình xử lý</h2><span class="status-badge" id="status">IDLE</span></div>
        <div class="progress-number"><strong id="progress-completed">0</strong><span id="progress-total">/ ? trang</span></div>
        <div class="progress-track"><div class="progress-bar" id="bar"></div></div>
      </div>

      <div class="cache-panel">
        <div class="cache-line"><b>Canonical Cache Gate</b><span class="cache-pill" id="cache">NOT_CHECKED</span></div>
        <div class="cache-help" id="cache-help">Chưa kiểm tra. Cache được kiểm tra trước Reader / OCR.</div>
      </div>

      <div class="summary" id="summary"><div class="empty-summary">Chưa có kết quả. Chọn file và bấm Bắt đầu xử lý.</div></div>

      <div class="paths">
        <div class="path">
          <div class="path-head"><b>Working checkpoint</b><button class="copy" onclick="copyPath('working')">Copy</button></div>
          <code id="working-path">Chưa tạo</code>
        </div>
        <div class="path">
          <div class="path-head"><b>Canonical output</b><button class="copy" onclick="copyPath('canonical')">Copy</button></div>
          <code id="canonical-path">Chưa tạo</code>
        </div>
        <div class="path">
          <div class="path-head"><b>Source SHA-256</b><button class="copy" onclick="copyPath('hash')">Copy</button></div>
          <code id="source-hash">Chưa có</code>
        </div>
      </div>
    </aside>

    <section class="card log-card">
      <div class="log-toolbar"><div><h2>Nhật ký runtime</h2><span>Theo dõi từng trang, cache và checkpoint</span></div><span>Tự cập nhật mỗi 0.8 giây</span></div>
      <div class="log-wrap"><pre class="log" id="log">Chọn một file để bắt đầu.</pre></div>
    </section>
  </section>
</main>
<div class="toast" id="toast"></div>
<script>
const $=id=>document.getElementById(id);
let inputFiles=[],lastState={};
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}[c]));
const formatBytes=n=>{if(n==null)return '';if(n<1024)return n+' B';const u=['KB','MB','GB'];let x=n/1024,i=0;while(x>=1024&&i<u.length-1){x/=1024;i++}return x.toFixed(x>=10?1:2)+' '+u[i]};
function toast(message,error=false){const t=$('toast');t.textContent=message;t.className='toast show'+(error?' error':'');clearTimeout(toast.timer);toast.timer=setTimeout(()=>t.className='toast',2600)}
async function api(url,opt={}){const r=await fetch(url,opt);let x={};try{x=await r.json()}catch{}if(!r.ok)throw Error(x.detail||'Request failed');return x}
function setStep(name){['source','cache','clean','validate','output'].forEach(id=>$('step-'+id).classList.toggle('active',id===name))}
function cacheHelp(value){return {NOT_CHECKED:'Chưa kiểm tra. Cache được kiểm tra trước Reader / OCR.',CHECKING:'Đang đối chiếu SHA-256 và pipeline fingerprint.',HIT:'Đã có canonical COMPLETE hợp lệ — không xử lý lại.',MISS:'Không có cache phù hợp — đang chạy pipeline làm sạch/OCR.',BYPASSED:'Force đang bật — bỏ qua cache và xử lý lại.'}[value]||'Trạng thái cache chưa xác định.'}
function renderSummary(s){const r=s.result_summary||{};if(!Object.keys(r).length){$('summary').innerHTML='<div class="empty-summary">Chưa có kết quả cuối. Tiến trình và log sẽ cập nhật trong lúc chạy.</div>';return}$('summary').innerHTML=`<div class="summary-grid"><div class="mode"><span>Kết quả</span><strong>${esc(r.mode||'—')}</strong></div><div class="metric"><strong>${Number(r.pages||0)}</strong><span>Pages</span></div><div class="metric"><strong>${Number(r.blocks||0)}</strong><span>Text blocks</span></div><div class="metric"><strong>${Number(r.images||0)}</strong><span>Images</span></div><div class="metric"><strong>${Number(r.review_items||0)}</strong><span>Review items</span></div></div>`}
function show(s){lastState=s||{};const p=s.progress||{},total=Number(p.total||0),done=Number(p.completed||0),percent=total?Math.min(100,done/total*100):0;$('status').textContent=s.status||'IDLE';$('status').className='status-badge '+(s.status||'IDLE');$('progress-completed').textContent=done;$('progress-total').textContent='/ '+(total||'?')+' trang';$('bar').style.width=percent+'%';const c=s.cache_status||'NOT_CHECKED';$('cache').textContent=c;$('cache').className='cache-pill '+c;$('cache-help').textContent=cacheHelp(c);$('working-path').textContent=s.working_path||'Chưa tạo';$('canonical-path').textContent=s.canonical_path||'Chưa tạo';$('source-hash').textContent=s.source_sha256||'Chưa có';$('log').textContent=(s.logs||[]).join('\n')+(s.error?'\nERROR: '+s.error:'');$('start').disabled=!s.can_start;$('stop').disabled=!s.can_stop;renderSummary(s);if(s.source_name){$('file-preview').classList.add('show');$('file-name').textContent=s.source_name;$('file-size').textContent=formatBytes(s.source_size);$('file-ext').textContent=(s.source_name.split('.').pop()||'FILE').toUpperCase().slice(0,5);$('file-state').textContent='Đã nạp';}if(s.canonical_path)setStep('output');else if(s.status==='RUNNING'||s.status==='STOPPING')setStep(c==='CHECKING'?'cache':'clean');else if(s.status==='PARTIAL')setStep('validate');else if(s.source)setStep('cache');else setStep('source')}
function renderInputFiles(files){inputFiles=files;const select=$('input-files'),current=select.value;select.innerHTML='';if(!files.length){select.innerHTML='<option value="">Chưa có file phù hợp trong data/input/</option>';return}select.append(new Option('Chọn một file', ''));files.forEach(file=>select.append(new Option(`${file.name} · ${formatBytes(file.size)}`,file.name)));if(files.some(file=>file.name===current))select.value=current}
async function refreshInputFiles(){try{const files=await api('/api/input');renderInputFiles(files);toast(files.length?`Đã tìm thấy ${files.length} file.`:'Chưa có file phù hợp trong data/input/.',!files.length)}catch(e){toast(e.message,true)}}
async function selectInputFile(){const filename=$('input-files').value;if(!filename){toast('Hãy chọn file trong data/input/.',true);return}try{$('select-btn').disabled=true;show(await api('/api/input/select',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({filename})}));toast('Đã chọn file và tính SHA-256.')}catch(e){toast(e.message,true)}finally{$('select-btn').disabled=false}}
function parsePages(){const raw=$('pages').value.trim();if(!raw)return null;const parts=raw.split(',').map(v=>v.trim()).filter(Boolean);const nums=parts.map(Number);if(!nums.length||nums.some(n=>!Number.isInteger(n)||n<1))throw Error('Trang phải có dạng 1,2,3 và là số nguyên dương.');return [...new Set(nums)].sort((a,b)=>a-b)}
async function start(){try{const pages=parsePages(),force=$('force').checked;show(await api('/api/run/start',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({pages,force})}));toast(force?'Đã bắt đầu và bỏ qua cache.':'Đã bắt đầu — đang kiểm tra cache.')}catch(e){toast(e.message,true)}}
async function stop(){try{show(await api('/api/run/stop',{method:'POST'}));toast('Sẽ dừng sau trang đang xử lý.')}catch(e){toast(e.message,true)}}
async function copyPath(type){const value=type==='working'?lastState.working_path:type==='canonical'?lastState.canonical_path:lastState.source_sha256;if(!value){toast('Chưa có dữ liệu để copy.',true);return}try{await navigator.clipboard.writeText(value);toast('Đã copy.')}catch{toast('Trình duyệt không cho phép copy tự động.',true)}}
setInterval(()=>api('/api/state').then(show).catch(()=>{}),800);api('/api/state').then(show).catch(()=>{});refreshInputFiles();
</script>
</body>
</html>"""


def main() -> int:
    import argparse
    import uvicorn

    parser = argparse.ArgumentParser(description="AlphaMini Ingestion Web")
    parser.add_argument("--port", type=int, default=8000, help="Port (default 8000)")
    parser.add_argument("--host", default="127.0.0.1", help="Host (default 127.0.0.1)")
    args = parser.parse_args()

    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
