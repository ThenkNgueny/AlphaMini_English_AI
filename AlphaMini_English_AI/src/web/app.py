"""Single AlphaMini FastAPI application — unified KB + E5-backed RAG.

Browser -> Web routes -> Application/QA -> Canonical JSON + RDF/Fuseki.
RAG reads SHA-verified KB Dataset chunks through E5-small + FTS5/SQLite;
FAISS and a second PDF/RAG ingestion server are not used by this Web.

Authoritative version/host/port: src.runtime_contract (config/app.yaml).
Run in the VS Code foreground with: scripts/dev_web.ps1
"""
from __future__ import annotations

import logging
import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

# --- PYTHONPATH guard (must run first) ---
from . import _path  # noqa: F401

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel

# UTF-8 stdout for Windows cp1258 / cp1252 issue when uvicorn runs the file directly
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

log = logging.getLogger("src.web.app")

STATIC_DIR = Path(__file__).resolve().parent / "static"


# --- Pydantic schemas (module-level per project convention) ---

class HealthOut(BaseModel):
    status: str
    version: str
    fuseki_url: str
    fuseki_dataset: str


class FusekiPingOut(BaseModel):
    endpoint: str
    dataset: str
    ping: bool
    latency_ms: float | None = None
    error: str | None = None


class GraphRow(BaseModel):
    graph: str
    triples: int


class FusekiStatusOut(BaseModel):
    endpoint: str
    dataset: str
    ping: bool
    latency_ms: float | None
    error: str | None
    graphs: list[GraphRow]


class DBStatusOut(BaseModel):
    path: str
    exists: bool
    size_bytes: int
    schema_version: int
    tables: dict[str, int]


from src.runtime_contract import RUNTIME

APP_VERSION = RUNTIME.version


# --- lifespan: init DB once on boot ---

@asynccontextmanager
async def lifespan(app: FastAPI):
    from . import db as webdb
    try:
        v = webdb.init_db()
        log.info("web DB initialized, schema_version=%d", v)
    except Exception as exc:  # noqa: BLE001
        log.error("web DB init failed: %s", exc)
    # A job whose worker died with the previous process is still marked
    # RUNNING in the DB.  Reap it on boot so the UI does not show a job
    # that can never finish, and so a retry is not blocked by it.
    try:
        reaped = webdb.reap_orphaned_jobs()
        if reaped:
            log.warning(
                "reaped %d orphaned job(s) from a previous process: %s",
                len(reaped),
                ", ".join(j[:8] for j in reaped),
            )
    except Exception as exc:  # noqa: BLE001
        log.error("orphan reaper failed: %s", exc)
    yield


# --- App factory ---

def create_app() -> FastAPI:
    app = FastAPI(
        title="AlphaMini English AI — Web UI",
        version=APP_VERSION,
        docs_url="/api/docs",
        redoc_url=None,
        lifespan=lifespan,
    )

    from fastapi import Request
    from fastapi.responses import JSONResponse
    from src.robot import study_policy_v1 as study

    @app.middleware("http")
    async def robot_study_capability(request: Request, call_next):
        token=request.cookies.get(study.COOKIE)
        path=request.url.path
        # A learner request must never fall through to the older local
        # control interface just because its cookie expired or was cleared.
        learner_transport=request.headers.get("x-alphamini-study")=="1"
        if token is not None or learner_transport:
            if path in study.LOGIN_PATHS:
                response=await call_next(request)
                response.headers["Cache-Control"]="no-store"
                return response
            if path == "/robot/chat" or path == "/favicon.ico" or path.startswith("/static/"):
                return await call_next(request)
            if not study.session_ok(token):
                # The learner session is kept in process memory, while its
                # HttpOnly cookie survives uvicorn --reload. After a reload an
                # expired/stale cookie must not lock the owner out of the
                # ordinary browser UI. Recover ONLY top-level HTML navigation
                # with no explicit learner-transport header; API calls still
                # fail closed and live learner sessions stay isolated.
                normal_pages = {
                    "/", "/upload", "/chat", "/mapping", "/status",
                    "/library", "/llm", "/review", "/review/quiz",
                    "/review/game", "/robot", "/robot/control",
                    "/robot/listening", "/robot/system",
                }
                if (token is not None and not learner_transport
                        and request.method in ("GET", "HEAD")
                        and path in normal_pages):
                    response = await call_next(request)
                    response.delete_cookie(study.COOKIE, path="/")
                    response.headers["Cache-Control"] = "no-store"
                    return response
                # Mark only the denial that occurs BEFORE the route executes.
                # A client can re-establish learner access and safely retry this request once.
                return JSONResponse({"error":"Cần kết nối lại Chat với Robot."},status_code=401,
                                    headers={"Cache-Control":"no-store","X-AlphaMini-Chat-Reconnect":"1"})
            if not study.allowed_api(request.method,path):
                return JSONResponse({"error":study.NOTICE},status_code=403,headers={"Cache-Control":"no-store"})
            request.state.robot_study=True
            response=await call_next(request)
            if response.status_code>=400:
                messages={
                    400:"Lựa chọn chưa phù hợp. Kiểm tra lại lớp hoặc bài học.",
                    401:"Kiểm tra lại quyền truy cập Robot Chat.",
                    403:study.NOTICE, 404:"Không tìm thấy nội dung trong phiên học này.",
                    409:"Chưa thực hiện được. Kiểm tra robot đã kết nối và dừng nghe trước khi đổi bài.",
                    413:"Đoạn ghi âm chưa đúng thời lượng. Hãy thử nói lại.",
                    415:"Chưa đọc được loại nội dung này.",
                    422:"Yêu cầu chưa hợp lệ cho phiên học.",
                }
                return JSONResponse({"error":messages.get(response.status_code,study.TRY_AGAIN)},
                                    status_code=response.status_code,headers={"Cache-Control":"no-store"})
            response.headers["Cache-Control"]="no-store"
            return response
        return await call_next(request)

    # --- static ---
    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> FileResponse:
        """Serve the browser's requested icon from the local static assets."""
        return FileResponse(
            STATIC_DIR / "favicon.ico", media_type="image/x-icon",
            headers={"Cache-Control": "no-store, must-revalidate"},
        )

    # --- HTML pages ---
    from .routes_pages import router as pages_router
    app.include_router(pages_router)

    # --- Upload + Jobs REST ---
    from .routes_upload import router as upload_router
    app.include_router(upload_router)

    # --- Chat NLP REST ---
    from .routes_chat import router as chat_router
    app.include_router(chat_router)

    # --- RAG retrieval from already-ingested physical KB JSON (no PDF ingest) ---
    from .routes_rag import router as rag_router
    app.include_router(rag_router)

    # --- Mapping search REST ---
    from .routes_mapping import router as mapping_router
    app.include_router(mapping_router)

    # Review/Quiz runs on the same registered KB source and FastAPI process.
    from .routes_review import router as review_router
    app.include_router(review_router)

    # Robot control and learning are native modules of this application.
    from .routes_robot import router as robot_router
    app.include_router(robot_router)
    from .routes_llm import router as llm_router
    app.include_router(llm_router)

    # --- /health ---
    @app.get("/health", response_model=HealthOut)
    def health() -> HealthOut:
        return HealthOut(
            status="ok",
            version=APP_VERSION,
            fuseki_url=RUNTIME.fuseki_url,
            fuseki_dataset=RUNTIME.fuseki_dataset,
        )

    # --- /api/fuseki/ping ---
    @app.get("/api/fuseki/ping", response_model=FusekiPingOut)
    def fuseki_ping() -> FusekiPingOut:
        from src.kb.fuseki_client import FusekiClient
        # One project KB, regardless of stale environment variables.
        endpoint = RUNTIME.fuseki_url
        dataset = RUNTIME.fuseki_dataset
        fc = FusekiClient(endpoint=endpoint, dataset=dataset, timeout=5.0)
        t0 = time.monotonic()
        try:
            ok = bool(fc.ping())
            lat_ms = round((time.monotonic() - t0) * 1000.0, 2)
            return FusekiPingOut(endpoint=endpoint, dataset=dataset, ping=ok, latency_ms=lat_ms)
        except Exception as exc:  # noqa: BLE001
            lat_ms = round((time.monotonic() - t0) * 1000.0, 2)
            return FusekiPingOut(
                endpoint=endpoint, dataset=dataset, ping=False,
                latency_ms=lat_ms, error=str(exc),
            )

    # --- /api/fuseki/status (with graph breakdown) ---
    @app.get("/api/fuseki/status", response_model=FusekiStatusOut)
    def fuseki_status() -> FusekiStatusOut:
        from src.kb.fuseki_client import FusekiClient
        # One project KB, regardless of stale environment variables.
        endpoint = RUNTIME.fuseki_url
        dataset = RUNTIME.fuseki_dataset
        fc = FusekiClient(endpoint=endpoint, dataset=dataset, timeout=10.0)
        t0 = time.monotonic()
        graphs: list[GraphRow] = []
        err: str | None = None
        ok = False
        try:
            ok = bool(fc.ping())
            # Liệt kê graph bằng SPARQL: SELECT ?g (COUNT(*) as ?n) WHERE { GRAPH ?g { ?s ?p ?o } } GROUP BY ?g
            graphs: list[GraphRow] = []
            if ok:
                try:
                    res = fc.query(
                        "SELECT ?g (COUNT(*) AS ?n) WHERE { GRAPH ?g { ?s ?p ?o } } GROUP BY ?g"
                    )
                    bindings = (res.get("results") or {}).get("bindings") or []
                    for b in bindings:
                        g_v = (b.get("g") or {}).get("value", "")
                        n_v = (b.get("n") or {}).get("value", "0")
                        try:
                            n = int(n_v)
                        except (TypeError, ValueError):
                            n = 0
                        graphs.append(GraphRow(graph=str(g_v), triples=n))
                except Exception as exc:  # noqa: BLE001
                    err = f"graph_query: {exc}"
            if not graphs and ok:
                # default graph fallback
                try:
                    res = fc.query("SELECT (COUNT(*) AS ?n) WHERE { ?s ?p ?o }")
                    bindings = (res.get("results") or {}).get("bindings") or []
                    n = 0
                    if bindings:
                        try:
                            n = int((bindings[0].get("n") or {}).get("value", "0"))
                        except (TypeError, ValueError):
                            n = 0
                    graphs.append(GraphRow(graph="(default)", triples=n))
                except Exception:
                    graphs.append(GraphRow(graph="(default)", triples=0))
        except Exception as exc:  # noqa: BLE001
            err = str(exc)
        lat_ms = round((time.monotonic() - t0) * 1000.0, 2)
        return FusekiStatusOut(
            endpoint=endpoint, dataset=dataset,
            ping=ok, latency_ms=lat_ms, error=err, graphs=graphs,
        )

    # --- /api/status (DB + Fuseki combined) ---
    @app.get("/api/status", response_model=DBStatusOut)
    def api_status() -> DBStatusOut:
        from . import db as webdb
        s = webdb.db_status()
        return DBStatusOut(
            path=s["path"], exists=s["exists"], size_bytes=s["size_bytes"],
            schema_version=s["schema_version"], tables=s["tables"],
        )

    return app


# Module-level app for `uvicorn src.web.app:app`
app = create_app()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "src.web.app:app",
        host="127.0.0.1",
        port=8000,
        reload=False,
        log_level="info",
    )
