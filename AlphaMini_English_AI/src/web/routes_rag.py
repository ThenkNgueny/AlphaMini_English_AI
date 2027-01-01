"""Read-only RAG search endpoint sourced from the established KB index.

Index preparation is separate: python -m scripts.kb_rag --sync ...
This endpoint NEVER uploads PDF, calls OCR or writes to Fuseki/KB.
"""
from __future__ import annotations

from dataclasses import asdict
from os import getenv

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from src.rag.kb_service import KBBackedRagService
from src.rag.e5_embedder import configured_embedder
from src.rag.embedding_config import active_embedder_name

router = APIRouter()

def _rag_assets() -> tuple[bool, bool]:
    """Only the canonical, active data revision may back the indexed RAG."""
    from src.data_source import datasets_root, rag_root_for
    root = datasets_root()
    return root.is_dir(), rag_root_for(root).is_dir()

def _require_rag_assets() -> None:
    datasets, index = _rag_assets()
    if not datasets:
        raise HTTPException(404, "Thiếu Dataset JSON chuẩn trên máy này; kho RDF Fuseki vẫn có thể được tra cứu ở chế độ phục hồi. Cần đồng bộ dữ liệu gốc từ máy đã xây dựng Dataset.")
    if not index:
        raise HTTPException(404, "Thiếu index RAG cho Dataset chuẩn. Cần đồng bộ index từ KB trước khi truy xuất.")


@router.get("/api/rag/status")
def rag_local_status() -> dict:
    """Inspect offline embedding prerequisites without downloading anything."""
    from pathlib import Path
    from importlib.util import find_spec
    from os import getenv
    model_path = Path(getenv("ALPHAMINI_E5_MODEL_PATH",
                             "data/models/semantic-e5")).expanduser()
    configuration = model_path / "config.json"
    weights = any((model_path / name).is_file() for name in (
        "model.safetensors", "pytorch_model.bin",
    )) or bool(list(model_path.glob("model-*.safetensors")))
    dependencies = {
        "torch": find_spec("torch") is not None,
        "sentence_transformers": find_spec("sentence_transformers") is not None,
    }
    configured = bool(configuration.is_file() and weights and all(dependencies.values()))
    datasets, index = _rag_assets()
    return {
        "canonical_dataset_present": datasets,
        "index_root_present": index,
        "assets_ready": bool(datasets and index and configured),
        "unavailable_reason": "canonical_dataset_missing" if not datasets else ("rag_index_missing" if not index else ("embedding_prerequisites_missing" if not configured else None)),
        "retrieval": "sqlite_fts5_bm25_plus_cosine_rrf_k50",
        "source_authority": "physical_kb_dataset",
        "active_embedder": active_embedder_name(),
        "e5_model": "intfloat/multilingual-e5-small",
        "e5_configured": configured,
        "e5_runtime_verified": False,  # full model load not attempted by status
        "e5_model_files_present": bool(configuration.is_file() and weights),
        "dependencies": dependencies,
        "offline_only": True,
    }


class KBRagSearchIn(BaseModel):
    question: str = Field(min_length=1, max_length=1500)
    grade: int = Field(ge=1, le=12)
    volume: int = Field(ge=1, le=2)
    unit: int | None = Field(default=None, ge=1, le=30)
    top_k: int = Field(default=5, ge=1, le=20)


@router.post("/api/rag/search")
def rag_search_from_kb(request: KBRagSearchIn) -> dict:
    _require_rag_assets()
    try:
        configured = active_embedder_name()
        service = KBBackedRagService(embedder=configured_embedder(configured))
        hits = service.search(
            request.question, grade=request.grade,
            volume=request.volume, unit=request.unit,
            top_k=request.top_k,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail="Index RAG chưa được tạo từ KB. Chạy scripts.kb_rag --sync.",
        ) from exc
    except ValueError as exc:
        # Missing registry, mismatch, stale/invalid index are NOT allowed to
        # return approximate results from another book or Unit.
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "backend": "kb_backed_rag",
        "source_authority": "physical_kb_dataset",
        "retrieval": "sqlite_fts5_bm25_plus_cosine_rrf_k50",
        "embedding_model": type(service.embedder).__name__,
        "grade": request.grade, "volume": request.volume, "unit": request.unit,
        "count": len(hits),
        "hits": [asdict(hit) for hit in hits],
    }


class KBRagQueryIn(BaseModel):
    """Query the single RAG engine using canonical KB Dataset evidence."""
    question: str = Field(min_length=1, max_length=1500)
    grade: int | None = Field(default=None, ge=1, le=12)
    volume: int | None = Field(default=None, ge=1, le=2)
    unit: int | None = Field(default=None, ge=1, le=30)
    selected_graph: str | None = Field(default=None, min_length=91, max_length=91,
        pattern=r"^urn:alphamini:kb-v3:source:[0-9a-f]{64}$")
    top_k: int = Field(default=5, ge=1, le=12)
    generation_mode: str = Field(default="deterministic",
        pattern=r"^(deterministic|local_ollama)$")


@router.post("/api/rag/original/query", include_in_schema=False)
@router.post("/api/rag/query")
def kb_rag_query(body: KBRagQueryIn) -> dict:
    """Native KB-backed RAG. Legacy URL remains an undocumented alias."""
    _require_rag_assets()
    from src.rag.pipeline_adapter import run_rag_from_kb
    try:
        service = KBBackedRagService(embedder=configured_embedder(
            active_embedder_name()
        ))
        output = run_rag_from_kb(
            body.question, grade=body.grade, volume=body.volume,
            unit_number=body.unit, selected_graph=body.selected_graph,
            rag_service=service, top_k=body.top_k,
            generation_mode=body.generation_mode,
        )
    except (RuntimeError, OSError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    response = output.as_dict()
    if body.generation_mode == "local_ollama":
        from .chat_language import language_assist
        response["answer"], language_status = language_assist(
            output.answer, question=body.question, source_mode="rag_only",
            enabled=True, has_evidence=bool(output.sources),
        )
        response["generation_trace"] = {
            "requested_mode": body.generation_mode,
            "validation_status": language_status["status"],
            "role": "language_only", "remote_api_used": False,
        }
    return {
        "pipeline": "kb_rag_native",
        "source_authority": "physical_kb_dataset",
        "generation": "evidence_first_optional_language_assist",
        "no_pdf_ingestion": True,
        **response,
    }
