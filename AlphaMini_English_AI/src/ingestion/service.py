"""Reusable ingestion service used by both ``cli.py`` and ``cli/ingest_cmd.py``.

The CLI entrypoints must not duplicate pipeline orchestration. This module owns:

* :class:`IngestOptions` — keyword-only config for a single ingest run.
* :class:`IngestResult` — CLI-friendly summary that wraps :class:`PipelineResult`.
* :func:`run_ingest` — synchronous runner that captures progress events.

Progress events emitted by :class:`InputCanonicalPipeline` are buffered and exposed
on :attr:`IngestResult.progress_events` so HTML reporters can render an audit log
without subscribing to a live callback.
"""
from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from .canonical_pipeline import InputCanonicalPipeline
from .models import PipelineResult

ProgressCallback = Callable[[dict], None]


@dataclass(frozen=True)
class IngestOptions:
    """Validated configuration for one ingest run.

    The frozen dataclass shape keeps callers (CLI subcommands, batch jobs, tests)
    from mutating shared config mid-run.
    """

    canonical_root: Path
    pages: list[int] | None = None
    force: bool = False
    det_model: str = "PP-OCRv6_medium_det"
    rec_model: str = "PP-OCRv6_medium_rec"
    model_cache: Path | None = None
    render_scale: float = 2.0
    watermarks: tuple[str, ...] = ()

    # Backend preference: "paddle" (default, PaddleOCR in .venv-ocr) or
    # "rapidocr". Passed through to build_ocr_backend(); drives which OCR
    # engine the web upload form actually selects.
    ocr_backend: str = "paddle"


@dataclass(frozen=True)
class IngestResult:
    """Normalized ingest summary returned by :func:`run_ingest`.

    Wraps :class:`PipelineResult` with the small set of fields the CLI/HTML
    reports need, plus the captured progress log. ``raw`` is preserved for
    advanced callers that need access to pages/blocks/images/validation.
    """

    status: str  # "SUCCESS" | "PARTIAL" | "FAILED"
    cache_hit: bool
    source_sha256: str
    fingerprint: str
    selected_pages: list[int]
    page_count: int
    block_count: int
    image_count: int
    review_items: list[dict]
    canonical_path: Path | None
    progress_events: list[dict]
    raw: PipelineResult

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "cache_hit": self.cache_hit,
            "source_sha256": self.source_sha256,
            "fingerprint": self.fingerprint,
            "selected_pages": list(self.selected_pages),
            "page_count": self.page_count,
            "block_count": self.block_count,
            "image_count": self.image_count,
            "review_items": list(self.review_items),
            "canonical_path": str(self.canonical_path) if self.canonical_path else None,
            "progress_events": list(self.progress_events),
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent, allow_nan=False)


def _build_pipeline(opts: IngestOptions) -> InputCanonicalPipeline:
    from .ocr_backend import build_ocr_backend

    backend = build_ocr_backend(
        prefer=opts.ocr_backend,
        text_detection_model=opts.det_model,
        text_recognition_model=opts.rec_model,
        model_cache_dir=opts.model_cache,
    )
    return InputCanonicalPipeline(
        ocr_backend=backend,
        render_scale=opts.render_scale,
        watermarks=list(opts.watermarks),
    )


def _wrap(raw: PipelineResult, events: list[dict]) -> IngestResult:
    # ``PipelineResult`` carries no image list — count image blocks in the payload.
    image_count = sum("Image" in str(b.get("block_type", "")) for b in raw.blocks)
    return IngestResult(
        status=str(raw.book.get("status", "UNKNOWN")),
        cache_hit=bool(raw.cache_hit),
        source_sha256=str(raw.book.get("source_sha256", "")),
        fingerprint=raw.fingerprint,
        selected_pages=list(raw.book.get("selected_pages", [])),
        page_count=len(raw.pages),
        block_count=len(raw.blocks),
        image_count=image_count,
        review_items=list(raw.review_queue),
        canonical_path=raw.run_path,
        progress_events=list(events),
        raw=raw,
    )


def run_ingest(
    source: Path,
    opts: IngestOptions,
    *,
    working_root: Path | None = None,
    stop_event: threading.Event | None = None,
    progress: ProgressCallback | None = None,
) -> IngestResult:
    """Run the full ingestion pipeline synchronously and return a normalized result.

    The ``progress`` callback exposed by :class:`InputCanonicalPipeline` is captured
    into :attr:`IngestResult.progress_events`. If a ``progress`` callback is also
    supplied here it is invoked for every event after the internal capture so the
    caller can stream progress to the terminal without losing the audit log.
    ``working_root`` enables the stop/resume checkpoint store; ``stop_event``
    allows the caller to interrupt the run (the pipeline then returns a
    ``PARTIAL`` result).
    """
    events: list[dict] = []

    def _capture(event: dict) -> None:
        events.append(dict(event))
        if progress is not None:
            try:
                progress(event)
            except Exception:
                # Never let a noisy callback kill the pipeline.
                pass

    pipeline = _build_pipeline(opts)
    raw = pipeline.process(
        source,
        output_root=opts.canonical_root,
        page_numbers=opts.pages,
        force=opts.force,
        progress=_capture,
        stop_event=stop_event,
        working_root=working_root,
    )
    return _wrap(raw, events)


def run_ingest_streaming(
    source: Path,
    opts: IngestOptions,
    *,
    working_root: Path | None = None,
    stop_event: threading.Event | None = None,
    progress: ProgressCallback | None = None,
) -> Iterator[IngestResult]:
    """Streaming variant that yields one :class:`IngestResult` per progress batch.

    Currently yields the final aggregated result (same as :func:`run_ingest`) so
    callers can switch to the streaming signature without code changes when the
    underlying pipeline exposes partial checkpoints.
    """
    yield run_ingest(
        source,
        opts,
        working_root=working_root,
        stop_event=stop_event,
        progress=progress,
    )


__all__ = ["IngestOptions", "IngestResult", "ProgressCallback", "run_ingest", "run_ingest_streaming"]
