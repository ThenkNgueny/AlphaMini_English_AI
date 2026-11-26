"""Read-only bridge from AlphaMini's physical KB datasets to RAG chunks.

This module NEVER reads PDFs, performs OCR, alters RDF/Fuseki, or duplicates the
KB ingestion pipeline. The physical dataset is the only text authority.
Verified Unit ranges come from the KB-derived unit profiles for the same SHA.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import Any, Iterator

from .chunker import chunk_text

_SHA = re.compile(r"^[0-9a-f]{64}$")
_BLOCK_MIN = 3
_GRAPH = "urn:alphamini:kb-v3:source:"


def _registry_fingerprint() -> tuple[tuple[str, int, int], ...]:
    """Invalidate the expensive official SHA/PDF catalogue on source updates.

    Stat paths (not PDF contents) are enough to detect ordinary upload/replace;
    authoritative build_collections() uses committed Dataset SHA and can operate without the original PDF on a
    cache miss. Separate per-search manifest SHA checks protect RAG indices.
    """
    rows = []
    for root, pattern in ((Path("TaiLieu"), "*.pdf"),
                          (Path("data/datasets"), "ds-*/dataset.json"),
                          (Path("data/datasets"), "*.json")):
        for path in sorted(root.glob(pattern)):
            stat = path.stat()
            rows.append((str(path), stat.st_size, stat.st_mtime_ns))
    return tuple(rows)


@lru_cache(maxsize=2)
def _official_registry(fingerprint: tuple[tuple[str, int, int], ...]) -> dict:
    from src.ingestion.grade_collections import build_collections
    return build_collections()


@dataclass(frozen=True)
class KBSource:
    dataset_id: str
    source_sha256: str
    grade: int
    volume: int
    dataset_path: Path


@dataclass(frozen=True)
class KBChunk:
    chunk_id: str
    dataset_id: str
    source_sha256: str
    source_graph: str
    grade: int
    volume: int
    unit: int
    page: int
    source_block_ids: tuple[str, ...]
    text: str
    content_hash: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class KBDataReader:
    """Resolve official registered KB datasets and source-backed Unit chunks.

    Paths are derived from the trusted KB registration, not supplied by user
    input. Optional registry injection exists for isolated contract tests.
    """

    def __init__(
        self,
        datasets_root: Path = Path("data/datasets"),
        profiles_root: Path = Path("data/working/unit_profiles_v1"),
        registry: dict | None = None,
    ):
        self.datasets_root = Path(datasets_root)
        self.profiles_root = Path(profiles_root)
        self._registry = registry

    def registered_source(self, grade: int, volume: int) -> KBSource:
        if not 1 <= grade <= 12 or not 1 <= volume <= 2:
            raise ValueError("Lớp hoặc tập không hợp lệ")
        if self._registry is None:
            self._registry = _official_registry(_registry_fingerprint())
        registry = self._registry
        for group in registry.get("collections", []):
            if group.get("grade") != grade:
                continue
            for child in group.get("children", []):
                if child.get("volume") != volume or child.get("status") != "COMPLETE":
                    continue
                sha = child.get("source_sha256", "")
                did = child.get("dataset_id", "")
                if not _SHA.fullmatch(str(sha)) or did != "ds-" + sha[:16]:
                    raise ValueError("Định danh Dataset trong KB không hợp lệ")
                return KBSource(
                    dataset_id=did,
                    source_sha256=sha,
                    grade=grade,
                    volume=volume,
                    dataset_path=self.datasets_root / did / "dataset.json",
                )
        raise ValueError(f"Chưa có Dataset KB hoàn chỉnh: lớp {grade}, tập {volume}")

    def _dataset(self, source: KBSource) -> dict:
        dataset = json.loads(source.dataset_path.read_text(encoding="utf-8"))
        if (dataset.get("dataset_id") != source.dataset_id
                or dataset.get("source_sha256") != source.source_sha256):
            raise ValueError("Dataset JSON không trùng định danh đăng ký trong KB")
        if not isinstance(dataset.get("pages"), list):
            raise ValueError("KB Dataset không có danh sách trang")
        return dataset

    def _unit_pages(self, source: KBSource) -> dict[int, int]:
        """Verified KB unit boundaries only. Never infer a Unit from keywords."""
        folder = self.profiles_root / source.source_sha256
        scopes: dict[int, int] = {}
        for path in sorted(folder.glob("unit-*.json")):
            profile = json.loads(path.read_text(encoding="utf-8"))
            if (profile.get("source_graph") != _GRAPH + source.source_sha256
                    or profile.get("grade") != source.grade
                    or profile.get("volume") != source.volume):
                continue
            unit = int(profile["unit"])
            page_range = profile.get("pdf_pages") or {}
            start = int(page_range.get("start") or 0)
            stop = int(page_range.get("exclusive_end") or 0)
            # Some final-Unit profiles use 99999 as an open-ended sentinel.
            # The same verified profile records its last actual text page.
            if stop > 2000:
                last = int(page_range.get("last_with_text") or 0)
                if start <= last < 2000:
                    stop = last + 1
            if not 1 <= unit <= 30 or not 1 <= start < stop <= 2000:
                continue
            for page in range(start, stop):
                if page in scopes and scopes[page] != unit:
                    raise ValueError(f"Unit được gắn chồng phạm vi trang {page}")
                scopes[page] = unit
        return scopes

    def chunks(
        self,
        grade: int,
        volume: int,
        *,
        unit: int | None = None,
        max_tokens: int = 120,
    ) -> tuple[KBSource, list[KBChunk]]:
        """Produce provenance-exact chunks; no OCR, Wordlist guessing or PDF read."""
        if max_tokens < 16:
            raise ValueError("max_tokens phải >= 16")
        source = self.registered_source(grade, volume)
        dataset = self._dataset(source)
        unit_by_page = self._unit_pages(source)
        if unit is not None and unit not in unit_by_page.values():
            raise ValueError(f"Unit {unit} chưa có phạm vi trang đã xác định trong KB")

        out: list[KBChunk] = []
        seen_ids: set[str] = set()

        def emit(page: int, unit_number: int, block_ids: list[str], text: str) -> None:
            text = text.strip()
            if not text:
                return
            digest = sha256(("\n".join(block_ids) + "\n" + text).encode("utf-8")).hexdigest()
            cid = f"kb-{source.source_sha256[:16]}-p{page:04d}-{digest[:20]}"
            if cid in seen_ids:
                return
            seen_ids.add(cid)
            out.append(KBChunk(
                chunk_id=cid,
                dataset_id=source.dataset_id,
                source_sha256=source.source_sha256,
                source_graph=_GRAPH + source.source_sha256,
                grade=grade,
                volume=volume,
                unit=unit_number,
                page=page,
                source_block_ids=tuple(block_ids),
                text=text,
                content_hash=digest,
            ))

        for page in dataset["pages"]:
            number = int(page.get("page_number") or 0)
            unit_number = unit_by_page.get(number)
            if unit_number is None or (unit is not None and unit_number != unit):
                continue
            pending: list[str] = []
            ids: list[str] = []
            tokens = 0

            def flush() -> None:
                nonlocal pending, ids, tokens
                if pending:
                    emit(number, unit_number, ids, "\n".join(pending))
                pending, ids, tokens = [], [], 0

            for block in page.get("blocks") or []:
                block_id = str(block.get("block_id") or "")
                text = " ".join(str(block.get("normalized_text") or "").split())
                if (not block_id or len(text) < _BLOCK_MIN
                        or block.get("needs_review") is True
                        or (block.get("quality") or {}).get("needs_review") is True):
                    continue
                if block.get("page_number") not in (None, number):
                    continue
                if block.get("content_subtype") in (
                    "non_vocabulary_uppercase_label", "page_number",
                ):
                    continue
                words = text.split()
                if len(words) > max_tokens:
                    flush()
                    # Reuse the existing local RAG chunker's splitting logic,
                    # but retain the precise single SourceBlock provenance.
                    pieces = chunk_text(
                        source.dataset_id, number, block_id, text,
                        max_tokens=max_tokens, overlap_tokens=0,
                    )
                    for piece in pieces:
                        emit(number, unit_number, [block_id], piece.text)
                    continue
                if pending and tokens + len(words) > max_tokens:
                    flush()
                pending.append(text)
                ids.append(block_id)
                tokens += len(words)
            flush()
        return source, out


__all__ = ["KBSource", "KBChunk", "KBDataReader"]
