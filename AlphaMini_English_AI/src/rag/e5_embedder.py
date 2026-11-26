"""Offline multilingual E5 embedder adapted from upstream app/semantic_index.py.

Original RAG source: rag-global-success-main.zip, app/semantic_index.py
  MODEL = "intfloat/multilingual-e5-small", DIM = 384.
  passage:/query: prefixes, normalized CPU embeddings, local files only.

This optional backend fails explicitly when the model or dependencies are not
present. It NEVER silently falls back to hash embeddings or downloads a model.
"""
from __future__ import annotations

from pathlib import Path
from typing import Sequence
from functools import lru_cache
from os import getenv
from hashlib import sha256

from .embedder import Embedder, Vector


@lru_cache(maxsize=2)
def _load_local_model(path: str, fingerprint: str):
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(path, device="cpu", local_files_only=True)


class E5SmallEmbedder(Embedder):
    """Upstream multilingual-E5-small 384d CPU model; strictly offline."""

    dim = 384
    model_id = "intfloat/multilingual-e5-small"

    def __init__(self, cache_dir: Path = Path("data/models/semantic-e5")) -> None:
        # Use the actual local model directory when provided (no Hub request).
        # A bare cache directory is NOT itself a SentenceTransformer model.
        model_path = Path(getenv("ALPHAMINI_E5_MODEL_PATH", str(cache_dir))).expanduser()
        if not model_path.is_dir() or not (model_path / "config.json").is_file():
            raise RuntimeError(
                "Thiếu model E5 cục bộ: đặt weights/config/tokenizer trong "
                "data/models/semantic-e5 hoặc ALPHAMINI_E5_MODEL_PATH"
            )
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise RuntimeError(
                "E5 chưa sẵn sàng: cài sentence-transformers và torch "
                "và chuẩn bị model intfloat/multilingual-e5-small offline"
            ) from exc
        self.cache_dir = model_path
        model_files = sorted([*model_path.rglob("*.safetensors"),
                              *model_path.rglob("pytorch_model*.bin")])
        if not model_files:
            raise RuntimeError("Thiếu weights E5 trong thư mục model cục bộ")
        # Local file signature ties each index to its precise embedding model.
        parts = [f"{self.model_id}@614241f622f5"]
        for file in [model_path / "config.json", *model_files]:
            st = file.stat()
            parts.append(f"{file.relative_to(model_path)}:{st.st_size}:{st.st_mtime_ns}")
        self.model_signature = sha256("|".join(parts).encode()).hexdigest()
        # Cache model in-process instead of loading it on every HTTP request.
        # Model directory and local_files_only keep this fully offline.
        try:
            self.model = _load_local_model(str(model_path.resolve()), self.model_signature)
        except (OSError, RuntimeError, ValueError) as exc:
            raise RuntimeError(
                "Chưa có model E5 trong cache cục bộ; không tự tải từ Internet"
            ) from exc
        found = self.model.get_embedding_dimension()
        if found != self.dim:
            raise ValueError(f"Sai số chiều model E5: {found} thay vì {self.dim}")

    def _encode(self, texts: Sequence[str], *, prefix: str) -> list[Vector]:
        if not texts:
            return []
        vectors = self.model.encode(
            [prefix + text[:1100] for text in texts],
            batch_size=32,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        result = [vector.tolist() for vector in vectors]
        if any(len(v) != self.dim for v in result):
            raise ValueError("E5 đã trả vector sai số chiều")
        return result

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        return self._encode(texts, prefix="passage: ")

    def embed_query(self, questions: Sequence[str]) -> list[Vector]:
        return self._encode(questions, prefix="query: ")


def configured_embedder(name: str = "hash") -> Embedder:
    from .embedder import HashBagEmbedder
    name = name.strip().lower()
    if name == "hash":
        return HashBagEmbedder()
    if name == "e5":
        return E5SmallEmbedder()
    raise ValueError("RAG embedder chỉ hỗ trợ hash hoặc e5")


__all__ = ["E5SmallEmbedder", "configured_embedder"]
