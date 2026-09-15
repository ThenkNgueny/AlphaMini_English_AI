"""Local FastAPI mini-server: serve UI + REST endpoints for ingest + chat NLP.

This is the *opt-in* companion to the CLI in :mod:`src.cli.main`. The CLI remains
the primary surface — this server exists so a user can drag-drop a PDF into the
browser and ask Fuseki questions without touching the terminal.

Usage (from the project root)::

    .venv\\Scripts\\python.exe -m src.cli.main serve
    .venv\\Scripts\\python.exe -m src.cli.main serve --port 8765

Endpoints
---------
``GET  /``              Static UI (form upload PDF + textarea chat NLP).
``POST /api/ingest``    multipart/form-data with ``file`` field -> runs
                        :func:`src.ingestion.service.run_ingest` synchronously
                        and returns the ``IngestResult`` as JSON.
``POST /api/chat``      JSON body ``{"question": "..."}`` -> runs
                        :func:`src.kb.query_engine.parse_and_query` plus
                        :func:`src.kb.response_builder.build_response` and
                        returns both the SPARQL rows and the natural-language
                        response.
``GET  /api/health``    Liveness probe + Fuseki status.
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path
from typing import Any

# UTF-8 stdout fix (must run before any print on Windows cp1258)
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

# FastAPI imports at module scope so pydantic v2 type adapters can resolve
# ForwardRef('UploadFile') and Annotated[File] without `rebuild()` calls.
from fastapi import Body, FastAPI, File, HTTPException, UploadFile  # noqa: E402
from fastapi.responses import HTMLResponse, JSONResponse  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from src.ingestion.service import IngestOptions, run_ingest  # noqa: E402


_UI_DIR = Path(__file__).resolve().parent


class ChatRequest(BaseModel):
    """Body schema for ``POST /api/chat``."""

    question: str = Field(..., min_length=1, max_length=2000)


# Rebuild the type adapter now that the class is fully resolved at module
# scope — pydantic v2 raises PydanticUserError(forward-ref-not-fully-defined)
# otherwise.
ChatRequest.model_rebuild()


def register(parser: argparse.ArgumentParser) -> None:
    """Wire CLI arguments for ``python -m src.cli.main serve``."""
    parser.add_argument("--host", default="127.0.0.1",
                        help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765,
                        help="Bind port (default: 8765)")
    parser.add_argument("--canonical-root", type=Path, default=Path("data/canonical"),
                        help="Canonical store root (default: data/canonical)")
    parser.add_argument("--model-cache", type=Path, default=None,
                        help="PaddleX official_models dir; missing models fail instead of auto-downloading")
    parser.add_argument("--det-model", default="PP-OCRv6_mobile_det",
                        help="PaddleOCR detection model (default: PP-OCRv6_mobile_det)")
    parser.add_argument("--rec-model", default="latin_PP-OCRv6_mobile_rec",
                        help="PaddleOCR recognition model (default: latin_PP-OCRv6_mobile_rec)")
    parser.add_argument("--render-scale", type=float, default=2.0,
                        help="Render scale for PDF rasterisation (default: 2.0)")
    parser.add_argument("--log-level", default="info",
                        choices=("critical", "error", "warning", "info", "debug", "trace"),
                        help="Uvicorn log level (default: info)")


def run(args: argparse.Namespace, *, fuseki_url: str, fuseki_dataset: str) -> int:
    """Launch the FastAPI mini-server. Blocks until uvicorn exits."""
    return main(
        host=args.host,
        port=args.port,
        canonical_root=args.canonical_root,
        fuseki_endpoint=fuseki_url,
        fuseki_dataset=fuseki_dataset,
        model_cache=args.model_cache,
        det_model=args.det_model,
        rec_model=args.rec_model,
        render_scale=args.render_scale,
        log_level=args.log_level,
    )


def _build_app(
    *,
    canonical_root: Path,
    fuseki_endpoint: str,
    fuseki_dataset: str,
    model_cache: Path | None,
    det_model: str,
    rec_model: str,
    render_scale: float,
) -> Any:
    """Construct the FastAPI app. Factored so tests can build isolated instances."""
    app = FastAPI(
        title="AlphaMini English AI - local serve",
        version="phase-11",
        docs_url=None,
        redoc_url=None,
    )

    # --- UI -------------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        ui_path = _UI_DIR / "serve_ui.html"
        return ui_path.read_text(encoding="utf-8")

    # --- health ---------------------------------------------------------
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        from src.kb.fuseki_client import FusekiClient

        fuseki_ok = False
        fuseki_error: str | None = None
        try:
            fc = FusekiClient(endpoint=fuseki_endpoint, dataset=fuseki_dataset, timeout=3.0)
            fuseki_ok = fc.ping()
        except Exception as exc:  # noqa: BLE001 - probe must never crash
            fuseki_error = f"{type(exc).__name__}: {exc}"

        return {
            "status": "ok" if fuseki_ok else "degraded",
            "fuseki": {
                "endpoint": fuseki_endpoint,
                "dataset": fuseki_dataset,
                "reachable": fuseki_ok,
                "error": fuseki_error,
            },
            "canonical_root": str(canonical_root),
            "model_cache": str(model_cache) if model_cache else None,
        }

    # --- ingest ---------------------------------------------------------
    @app.post("/api/ingest")
    async def ingest(
        file: UploadFile = File(...),
        pages: str | None = None,
        force: bool = False,
    ) -> JSONResponse:
        """Upload a PDF/TXT/image, run the pipeline synchronously, return JSON."""
        # Parse optional pages list (e.g. "1,2,10")
        pages_list: list[int] | None = None
        if pages:
            try:
                pages_list = [
                    int(p.strip()) for p in pages.split(",") if p.strip()
                ]
            except ValueError as exc:
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid --pages value: {pages!r} ({exc})",
                ) from exc

        # Save upload to a temp file so the existing pipeline (path-based) can read it.
        suffix = Path(file.filename or "upload.bin").suffix.lower()
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=suffix or ".bin"
        ) as tmp:
            data = await file.read()
            tmp.write(data)
            tmp_path = Path(tmp.name)

        try:
            opts = IngestOptions(
                canonical_root=canonical_root,
                pages=pages_list,
                force=force,
                det_model=det_model,
                rec_model=rec_model,
                model_cache=model_cache,
                render_scale=render_scale,
            )
            events: list[dict[str, Any]] = []

            def _capture(event: dict[str, Any]) -> None:
                events.append(event)

            result = run_ingest(tmp_path, opts, progress=_capture)
            payload = result.to_dict()
            payload["uploaded_filename"] = file.filename
            payload["uploaded_bytes"] = len(data)
            return JSONResponse(payload)
        except Exception as exc:  # noqa: BLE001 - surface real error to caller
            raise HTTPException(
                status_code=500,
                detail=f"Ingest failed: {type(exc).__name__}: {exc}",
            ) from exc
        finally:
            tmp_path.unlink(missing_ok=True)

    # --- chat NLP -------------------------------------------------------
    @app.post("/api/chat")
    def chat_endpoint(payload: ChatRequest = Body(...)) -> dict[str, Any]:
        """Run rule-based NL chat against Fuseki."""
        from src.kb.fuseki_client import FusekiClient
        from src.kb.query_engine import parse_and_query
        from src.kb.response_builder import build_response

        try:
            fc = FusekiClient(endpoint=fuseki_endpoint, dataset=fuseki_dataset)
            qresult = parse_and_query(payload.question, fc=fc)
        except Exception as exc:  # noqa: BLE001
            return {
                "question": payload.question,
                "pattern": "error",
                "sparql": "",
                "columns": [],
                "rows": [],
                "count": 0,
                "response_vi": f"L\u1ed7i: {type(exc).__name__}: {exc}",
                "error": f"{type(exc).__name__}: {exc}",
            }

        try:
            response_vi = build_response(qresult)
        except Exception as exc:  # noqa: BLE001
            response_vi = (
                f"Tim thay {qresult.count} ket qua nhung response_builder loi: "
                f"{type(exc).__name__}: {exc}"
            )

        return {
            "question": payload.question,
            "pattern": qresult.pattern,
            "sparql": qresult.query,
            "columns": qresult.columns,
            "rows": qresult.rows,
            "count": qresult.count,
            "response_vi": response_vi,
        }

    return app


def main(
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    canonical_root: Path = Path("data/canonical"),
    fuseki_endpoint: str = "http://localhost:3030",
    fuseki_dataset: str = "AlphaminiEnglishAi",
    model_cache: Path | None = None,
    det_model: str = "PP-OCRv6_mobile_det",
    rec_model: str = "latin_PP-OCRv6_mobile_rec",
    render_scale: float = 2.0,
    log_level: str = "info",
) -> int:
    """Run uvicorn. Returns the uvicorn exit code."""
    # Imported lazily so the module stays importable without uvicorn installed.
    import uvicorn

    canonical_root = canonical_root.resolve()
    model_cache = model_cache.resolve() if model_cache else None

    app = _build_app(
        canonical_root=canonical_root,
        fuseki_endpoint=fuseki_endpoint,
        fuseki_dataset=fuseki_dataset,
        model_cache=model_cache,
        det_model=det_model,
        rec_model=rec_model,
        render_scale=render_scale,
    )

    print(f"Serving on http://{host}:{port}")
    print(f"  canonical_root = {canonical_root}")
    print(f"  fuseki         = {fuseki_endpoint}/{fuseki_dataset}")
    if model_cache:
        print(f"  model_cache    = {model_cache}")

    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level=log_level,
        access_log=True,
    )
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Run local FastAPI mini-server (UI + ingest + chat NLP)."
    )
    register(parser)
    args = parser.parse_args()
    raise SystemExit(
        run(
            args,
            fuseki_url="http://localhost:3030",
            fuseki_dataset="AlphaminiEnglishAi",
        )
    )
