"""Source Identification — Phase 1 of the 20-stage pipeline.

Provides deterministic identity for a PDF source independent of page ranges.

Responsibilities:
  - Compute SHA-256 of the entire PDF file.
  - Extract metadata: filename, total_pages, file_size, pdf_version.
  - Produce a SourceIdentity dataclass used by all downstream layers.

ONE PDF = ONE SOURCE (not one dataset).
SHA-256 is computed once; page ranges are processing parameters, NOT identity.

Usage:
    from src.ingestion.source_id import identify_source, SourceIdentity

    source = identify_source(Path("TaiLieu/Something.pdf"))
    # source.dataset_id  → derived from SHA-256 for backwards compat
    # source.source_sha256 → stable identity across all runs
"""
from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

# --------------------------------------------------------------------
# Dataclass
# --------------------------------------------------------------------


@dataclass
class SourceIdentity:
    """Identity of a PDF source document.

    Immutable. SHA-256 is computed over the raw PDF bytes so that any
    byte-level change (re-scan, re-export) produces a different identity.
    """

    # Raw PDF bytes
    source_sha256: str  # hex, 64 chars

    # Human-readable name
    source_filename: str  # original PDF filename

    # PDF metadata
    total_pages: int
    file_size_bytes: int
    pdf_version: str | None = None

    # Derived/stable IDs
    dataset_id: str = field(init=False)  # set in __post_init__

    def __post_init__(self) -> None:
        # dataset_id is derived from SHA-256 ONLY.
        # Per META 04: DATASET_ID = f(source_sha256) — NEVER includes
        # page_range, pipeline_version, processing_options, filename, or any
        # other processing metadata.
        #
        # The rule itself lives in
        # :func:`src.ingestion.dataset_identity.dataset_id_for_sha` so that
        # there is exactly ONE definition of the identity.
        from src.ingestion.dataset_identity import dataset_id_for_sha

        self.dataset_id = dataset_id_for_sha(self.source_sha256)

    def processing_request(
        self,
        pages: list[int] | None = None,
        pipeline_version: str = "1.0",
        processing_options: dict[str, str] | None = None,
    ) -> "ProcessingRequest":
        """Create a ProcessingRequest for a specific page range."""
        return ProcessingRequest(
            source_sha256=self.source_sha256,
            page_range=pages,
            pipeline_version=pipeline_version,
            processing_options=processing_options,
        )

    def to_dict(self) -> dict:
        return {
            "source_sha256": self.source_sha256,
            "source_filename": self.source_filename,
            "total_pages": self.total_pages,
            "file_size_bytes": self.file_size_bytes,
            "pdf_version": self.pdf_version,
            "dataset_id": self.dataset_id,
        }


@dataclass
class ProcessingRequest:
    """A request to process a specific page range of a source.

    page_range=None means "all pages".
    """

    source_sha256: str
    page_range: list[int] | None  # 1-based, e.g. [1, 2, 3] or None=all
    pipeline_version: str = "1.0"
    processing_options: dict[str, str] | None = None  # OCR model, extraction mode, etc.

    @property
    def is_full_pdf(self) -> bool:
        return self.page_range is None

    def page_set(self, total_pages: int) -> set[int]:
        """Return the set of 1-based page numbers this request covers."""
        if self.page_range is None:
            return set(range(1, total_pages + 1))
        return set(self.page_range)

    @property
    def processing_fingerprint(self) -> str:
        """Deterministic fingerprint of the processing request.

        Same source + same page_range + same pipeline_version + same options
        → same fingerprint.

        DATASET_ID = f(source_sha256)  ← NEVER includes page_range
        PROCESSING_ID = f(source_sha256, page_range, pipeline_version, options)
        """
        import json

        opts = self.processing_options or {}
        # Sort keys for deterministic ordering
        payload = {
            "source_sha256": self.source_sha256,
            "page_range": sorted(self.page_range) if self.page_range else None,
            "pipeline_version": self.pipeline_version,
            "options": {k: opts[k] for k in sorted(opts.keys())},
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()[:32]


@dataclass
class ProcessingIdentity:
    """Separates Dataset Identity from Processing Identity.

    Dataset Identity = source_sha256  (ONE source = ONE dataset)
    Processing Identity = processing_fingerprint  (includes page_range, pipeline, options)
    """

    dataset_id: str  # deterministic from source_sha256 — does NOT include page_range
    source_sha256: str
    processing_fingerprint: str
    page_range: list[int] | None
    pipeline_version: str
    processing_options: dict[str, str] | None


# --------------------------------------------------------------------
# Core function
# --------------------------------------------------------------------


def identify_source(pdf_path: Path | str) -> SourceIdentity:
    """Identify a PDF source: compute SHA-256 + extract metadata.

    Args:
        pdf_path: Path to the PDF file.

    Returns:
        SourceIdentity with stable, deterministic identity.

    Raises:
        FileNotFoundError: PDF does not exist.
        ValueError: Not a valid PDF.
    """
    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF not found: {path}")

    raw_bytes = path.read_bytes()
    file_size = len(raw_bytes)
    sha256 = hashlib.sha256(raw_bytes).hexdigest()

    filename = path.name

    # Extract page count and PDF version with pymupdf (lazy import)
    try:
        import pymupdf
        doc = pymupdf.open(path)
        total_pages = len(doc)
        pdf_version = doc.pdf_version()
        doc.close()
    except Exception as exc:
        log.warning("pymupdf failed to open %s: %s — using fallback", path, exc)
        # Fallback: count pages with raw bytes scan
        total_pages = raw_bytes.count(b"/Type /Page\n") + raw_bytes.count(b"/Type/Page\n")
        pdf_version = None

    return SourceIdentity(
        source_sha256=sha256,
        source_filename=filename,
        total_pages=total_pages,
        file_size_bytes=file_size,
        pdf_version=pdf_version,
    )


def get_canonical_folder_name(source: SourceIdentity) -> str:
    """Return the human-readable canonical folder name.

    Pattern: <safe-filename>-<short-sha>
    Example: Tieng-anh-1-Global-Success-3-trang-test-3bb55f06f7ffa20f
    """
    safe = re.sub(r"[^\w\-]", "-", source.source_filename)
    safe = re.sub(r"-+", "-", safe).strip("-")
    return f"{safe}-{source.source_sha256[:24]}"


# --------------------------------------------------------------------
# Source registry (disk-based, JSON)
# --------------------------------------------------------------------

def get_sources_root() -> Path:
    return Path("data/sources")


def get_source_map_path() -> Path:
    return get_sources_root() / "source_map.json"


def load_source_map() -> dict[str, dict]:
    """Load the source map from data/sources/source_map.json.

    Returns a dict keyed by source_sha256.
    """
    p = get_source_map_path()
    if not p.exists():
        return {}
    import json
    return json.loads(p.read_text(encoding="utf-8"))


def save_source_map(m: dict[str, dict]) -> None:
    """Save the source map to data/sources/source_map.json."""
    import json
    p = get_source_map_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")


def register_source(source: SourceIdentity) -> None:
    """Register a source in the source map (idempotent)."""
    m = load_source_map()
    key = source.source_sha256
    m[key] = source.to_dict()
    save_source_map(m)
    log.info("Registered source: %s (%s)", source.dataset_id, key[:16])


def find_source_by_sha(sha256: str) -> SourceIdentity | None:
    """Look up a source by SHA-256 in the source map."""
    m = load_source_map()
    d = m.get(sha256)
    if d is None:
        return None
    return SourceIdentity(
        source_sha256=d["source_sha256"],
        source_filename=d["source_filename"],
        total_pages=d["total_pages"],
        file_size_bytes=d["file_size_bytes"],
        pdf_version=d.get("pdf_version"),
    )


__all__ = [
    "SourceIdentity",
    "ProcessingRequest",
    "ProcessingIdentity",
    "identify_source",
    "get_canonical_folder_name",
    "register_source",
    "find_source_by_sha",
    "load_source_map",
    "get_sources_root",
]
