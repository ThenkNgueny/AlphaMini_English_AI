"""Web UI package — Phase 11.

Layering:
    Browser -> FastAPI route (src/web/) -> Application Service (src/...)
            -> Domain -> Fuseki / Canonical / FAISS

Routes (registered in app.py):
    GET  /                          -> index (upload page)
    GET  /upload                    -> upload page
    GET  /chat                      -> chat page
    GET  /mapping                   -> mapping page
    GET  /status                    -> status page
    GET  /health                    -> liveness
    GET  /api/fuseki/ping           -> Fuseki liveness
    POST /api/upload                -> multipart upload -> ingest job
    GET  /api/jobs/{id}/events      -> SSE progress feed
    GET  /api/jobs/{id}             -> job snapshot
    GET  /api/jobs                  -> list recent jobs
    POST /api/chat                  -> JSON {question, ...} -> answer
    GET  /api/mapping/search        -> query by entity/chunk/block/page/book id
"""
from . import _path  # noqa: F401  (PYTHONPATH guard — must run first)
