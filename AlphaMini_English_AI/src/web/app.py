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
    # Real project launch only: automatically warm SDK/BLE/Whisper without
    # connecting a robot or blocking Web startup. TestClient remains isolated.
    from src.robot.runtime_startup import start_in_background
    start_in_background()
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
    @app.middleware("http")
    async def retire_obsolete_robot_study_cookie(request: Request, call_next):
        """Never gate the entire website behind a robot learning session.

        A legacy HttpOnly cookie may survive code reloads or browser restarts.
        Browser navigation, regular Chat and the web-only AlphaMini simulator
        are normal application features. Robot hardware security remains in
        the existing require_local/require_auth endpoint checks.
        """
        # Retire the legacy study-token/header privilege path completely.
        # The normal website and Chat have no expiring access session.
        response = await call_next(request)
        if request.cookies.get("alpha_mini_study_session") is not None:
            response.delete_cookie("alpha_mini_study_session", path="/")
            response.headers["Cache-Control"] = "no-store"
        return response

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
    from .routes_pronunciation import router as pronunciation_router
    app.include_router(pronunciation_router)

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
