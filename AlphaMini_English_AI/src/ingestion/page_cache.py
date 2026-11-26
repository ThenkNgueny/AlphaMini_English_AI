"""Per-page OCR cache.

Why a per-page cache
--------------------
The canonical cache is keyed by ``source + fingerprint + page_selection``.
Changing the page selection therefore changes the fingerprint, and every
page that was already OCR-ed is OCR-ed *again* — even though the OCR
result of page 17 does not depend on which other pages were requested.

The OCR result of one page depends on exactly four things:

* the source bytes (``source_sha256``) — the page image itself,
* the page number,
* the render scale the page was rendered with,
* the OCR configuration (models, versions, adapter).

Those four are the cache key.  A page that was OCR-ed once keeps its
result, so re-ingesting a different page range of the same book costs
nothing for the pages that are already known.

Contract
--------
* The cache is **content-addressed**: the key is a SHA-256 over the four
  inputs, so a cache hit can only ever return the result of the very
  same computation.
* A cache entry that cannot be parsed is ignored (treated as a miss),
  never fatal: a damaged cache must never fail an ingest.
* Writes are atomic (``os.replace``) so a crashed ingest cannot leave a
  half-written entry behind.
* The cache stores the *OCR words*, not the canonical blocks.  The
  blocks are still built by the normal code path, so cleaning, layout
  and taxonomy rules keep applying exactly as before.
"""

from __future__ import annotations

__version__ = "1.0.0"

import hashlib
import json
import os
from pathlib import Path
from typing import Any

CACHE_VERSION = 1


def words_to_payload(words) -> list[dict]:
    """Convert OCR words into the plain dicts the cache stores."""

    payload: list[dict] = []
    for word in words:
        if isinstance(word, dict):
            payload.append(dict(word))
            continue
        payload.append(
            {
                "text": getattr(word, "text", ""),
                "bbox": getattr(word, "bbox", None),
                "score": getattr(word, "confidence", None),
                "reading_order": getattr(word, "reading_order", 0),
            }
        )
    return payload


def words_from_payload(payload: list[dict]):
    """Rebuild OCR words from a cache entry."""

    from .ocr_backend import OcrWord

    words = []
    for order, raw in enumerate(payload, start=1):
        if not isinstance(raw, dict):
            continue
        text = raw.get("text")
        if not isinstance(text, str):
            continue
        score = raw.get("score")
        confidence = float(score) if isinstance(score, (int, float)) else None
        bbox = raw.get("bbox")
        if not isinstance(bbox, list):
            bbox = None
        reading_order = raw.get("reading_order")
        if not isinstance(reading_order, int) or reading_order < 1:
            reading_order = order
        words.append(
            OcrWord(
                text=text,
                bbox=bbox,
                confidence=confidence,
                reading_order=reading_order,
            )
        )
    return words


def page_cache_key(
    *,
    source_sha256: str,
    page_number: int,
    render_scale: float | None,
    ocr_fingerprint: Any,
) -> str:
    """Return the cache key of one page's OCR result.

    The key is a SHA-256 over a canonical JSON document that carries
    the four inputs.  ``ocr_fingerprint`` may be any JSON-serialisable
    value (the backend's fingerprint dict); it is sorted so the key
    does not depend on dict ordering.
    """

    payload = {
        "cache_version": CACHE_VERSION,
        "source_sha256": str(source_sha256),
        "page_number": int(page_number),
        "render_scale": None if render_scale is None else round(float(render_scale), 6),
        "ocr_fingerprint": ocr_fingerprint,
    }
    canonical = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class PageOcrCache:
    """A content-addressed cache of OCR results, one file per page.

    The cache lives under ``root/<source_sha256[:2]>/<source_sha256>/``.
    The source hash is part of the *path* as well as of the key, so a
    lookup never has to read a file that belongs to another document.
    """

    def __init__(self, root: Path | str):
        self.root = Path(root)

    # -- paths --------------------------------------------------------------

    def _source_dir(self, source_sha256: str) -> Path:
        return self.root / source_sha256[:2] / source_sha256

    def _entry_path(self, source_sha256: str, key: str) -> Path:
        return self._source_dir(source_sha256) / f"{key}.json"

    # -- API ----------------------------------------------------------------

    def get(self, *, source_sha256: str, key: str) -> dict | None:
        """Return the cached OCR result, or ``None`` on a miss.

        A damaged or unreadable entry is a miss — never an error.
        """

        path = self._entry_path(source_sha256, key)
        if not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(payload, dict):
            return None
        if payload.get("cache_version") != CACHE_VERSION:
            return None
        if payload.get("key") != key:
            return None
        words = payload.get("words")
        if not isinstance(words, list):
            return None
        return payload

    def put(
        self,
        *,
        source_sha256: str,
        key: str,
        words: list[dict],
        model: str,
        extra: dict | None = None,
    ) -> None:
        """Store an OCR result.  Failures are swallowed: a cache that
        cannot be written must not fail the ingest."""

        payload = {
            "cache_version": CACHE_VERSION,
            "key": key,
            "source_sha256": str(source_sha256),
            "model": str(model),
            "words": list(words),
        }
        if extra:
            payload["extra"] = extra
        path = self._entry_path(source_sha256, key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".json.tmp")
            temporary.write_text(
                json.dumps(payload, ensure_ascii=False, allow_nan=False),
                encoding="utf-8",
            )
            os.replace(temporary, path)
        except (OSError, TypeError, ValueError):
            return

    def stats(self, source_sha256: str) -> dict:
        """Return how many entries the cache holds for one source."""

        directory = self._source_dir(source_sha256)
        if not directory.is_dir():
            return {"entries": 0, "path": str(directory)}
        return {
            "entries": sum(1 for _ in directory.glob("*.json")),
            "path": str(directory),
        }


class CachedOcr:
    """Resolve one page's OCR result through the per-page cache.

    The cache lives *around* the recognition call, not around the whole
    backend, because the cache key carries the **effective** render
    scale of the page — and with adaptive rendering that scale is only
    known once the page has been read.

    Usage::

        result = CachedOcr.resolve(
            cache=cache,
            source_sha256=sha,
            page_number=17,
            render_scale=1.5051,
            ocr_fingerprint=fingerprint,
            recognize=lambda: backend.recognize(image_bytes, page_number=17),
        )

    A miss falls through to ``recognize`` and writes the result back;
    a hit never calls it at all.
    """

    def __init__(self, cache: PageOcrCache, *, source_sha256: str):
        self.cache = cache
        self.source_sha256 = str(source_sha256)
        self.hits = 0
        self.misses = 0

    def key(
        self,
        *,
        page_number: int,
        render_scale: float | None,
        ocr_fingerprint: Any,
    ) -> str:
        return page_cache_key(
            source_sha256=self.source_sha256,
            page_number=page_number,
            render_scale=render_scale,
            ocr_fingerprint=ocr_fingerprint,
        )

    def resolve(
        self,
        *,
        page_number: int,
        render_scale: float | None,
        ocr_fingerprint: Any,
        recognize,
    ):
        """Return the OCR result for one page, using the cache if it can.

        ``recognize`` is a callable that performs the actual inference.
        It is only called on a cache miss.
        """

        from .ocr_backend import OcrResult

        key = self.key(
            page_number=page_number,
            render_scale=render_scale,
            ocr_fingerprint=ocr_fingerprint,
        )
        entry = self.cache.get(source_sha256=self.source_sha256, key=key)
        if entry is not None:
            words = words_from_payload(entry.get("words") or [])
            self.hits += 1
            return OcrResult(
                words=words,
                model=str(entry.get("model") or "cached"),
            )
        self.misses += 1
        result = recognize()
        try:
            self.cache.put(
                source_sha256=self.source_sha256,
                key=key,
                words=words_to_payload(result.words),
                model=result.model,
            )
        except Exception:
            pass
        return result


__all__ = [
    "CACHE_VERSION",
    "CachedOcr",
    "PageOcrCache",
    "page_cache_key",
    "words_from_payload",
    "words_to_payload",
]
