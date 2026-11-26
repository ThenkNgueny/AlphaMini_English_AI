"""Canonical data contract shared by every input branch."""
from __future__ import annotations

#: Bumped to 2.0.0 when the canonical payload started carrying the page
#: classifier identity (its thresholds) in ``book.configuration``.  The
#: configuration is the cache key, so the version moves with it.
__version__ = "2.0.0"

import json
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA_VERSION = "2.0"
#: Bumped to 2.8 when the **assembly** learned that two entries printed
#: one below the other ("3. A: What colour" / "B: They're") are two
#: records, not one: joining them destroyed the question/answer pair and
#: the second entry never reached the knowledge base.  The configuration
#: is the canonical cache key, so the version moves with it.
PIPELINE_VERSION = "input-canonical-2.8"


@dataclass(init=False)
class PipelineResult:
    """The result of a canonical run.

    Contract note — ``run_dir`` vs ``run_path``
    -----------------------------------------
    The value is a *directory*: the canonical directory that holds
    ``canonical.json`` (the "one per source" layout) or, for the legacy
    layout, the run directory that holds ``manifest.json``/``book.json``.

    The name ``run_path`` was ambiguous — "path" could be read as a file
    path, and the value is a directory.  The canonical attribute is
    therefore ``run_dir``.  ``run_path`` is kept as a read/write alias
    for backwards compatibility: :mod:`src.ingestion.service` (which is
    outside the scope of the rename) still reads ``raw.run_path``.

    Both names refer to the same field, so a caller may use either.
    """

    book: dict
    pages: list[dict] = field(default_factory=list)
    blocks: list[dict] = field(default_factory=list)
    validation: dict = field(default_factory=dict)
    review_queue: list[dict] = field(default_factory=list)
    cache_hit: bool = False
    run_dir: Path | None = None

    def __init__(
        self,
        book: dict,
        pages: list[dict] | None = None,
        blocks: list[dict] | None = None,
        validation: dict | None = None,
        review_queue: list[dict] | None = None,
        cache_hit: bool = False,
        run_dir: Path | None = None,
        *,
        run_path: Path | None = None,
    ):
        # ``run_path`` is accepted as a constructor alias so existing
        # callers keep working.  When both are given, ``run_dir`` wins.
        self.book = book
        self.pages = pages if pages is not None else []
        self.blocks = blocks if blocks is not None else []
        self.validation = validation if validation is not None else {}
        self.review_queue = review_queue if review_queue is not None else []
        self.cache_hit = cache_hit
        self.run_dir = run_dir if run_dir is not None else run_path

    @property
    def run_path(self) -> Path | None:
        """Backwards-compatible alias of :attr:`run_dir`."""
        return self.run_dir

    @run_path.setter
    def run_path(self, value: Path | None) -> None:
        self.run_dir = value

    @property
    def fingerprint(self) -> str:
        return str(self.book.get("fingerprint", ""))

    @property
    def canonical_dir(self) -> Path | None:
        return self.run_dir

    def to_payload(self) -> dict:
        payload = {
            key: getattr(self, key)
            for key in ("book", "pages", "blocks", "review_queue")
        }
        payload["validation_report"] = self.validation
        return payload

    def to_json(self) -> str:
        return json.dumps(self.to_payload(), ensure_ascii=False, indent=2, allow_nan=False)

    def write(self, output_dir: Path) -> Path:
        """Append an immutable run; never overwrite an existing canonical revision."""
        from .storage import CanonicalStore

        fingerprint = self.book.get("fingerprint", self.book["source_sha256"])
        self.run_dir = CanonicalStore(Path(output_dir)).save(
            self.to_payload(),
            Path(self.book["source_file"]),
            self.book["source_sha256"],
            fingerprint,
        )
        return self.run_dir


def build_validation(book: dict, pages: list, blocks: list) -> tuple[dict, list]:
    errors, review = [], []
    page_numbers = {page["page_number"] for page in pages}
    block_ids = {block["block_id"] for block in blocks}
    if len(page_numbers) != len(pages):
        errors.append("DUPLICATE_PAGE_NUMBER")
    if len(block_ids) != len(blocks):
        errors.append("DUPLICATE_BLOCK_ID")

    failed_pages = []
    for page in pages:
        if not set(page["block_ids"]).issubset(block_ids):
            errors.append("PAGE_BLOCK_REFERENCE_MISSING")
        if page["status"] == "FAILED":
            failed_pages.append(page["page_number"])
            errors.append(f"PAGE_FAILED:{page['page_number']}")
        for reason in page.get("warnings", []):
            review.append(
                {
                    "page_number": page["page_number"],
                    "reason": reason,
                    "target_id": page["page_id"],
                }
            )

    for record, id_key in [(b, "block_id") for b in blocks]:
        if record["page_number"] not in page_numbers:
            errors.append("ORPHAN_RECORD")
        for reason in record.get("quality", {}).get("review_reasons", []):
            review.append(
                {
                    "page_number": record["page_number"],
                    "reason": reason,
                    "target_id": record[id_key],
                }
            )

    status = "COMPLETE" if not failed_pages and not errors else "FAILED"
    return (
        {
            "schema_version": SCHEMA_VERSION,
            "status": status,
            "valid": not errors,
            "reusable": not errors and book.get("status") == "SUCCESS",
            "errors": errors,
            "failed_pages": failed_pages,
            "review_count": len(review),
            "page_count": len(pages),
            "block_count": len(blocks),
            "note": "Structural validity is not a guarantee of OCR or semantic accuracy.",
        },
        review,
    )


def summarize(result: PipelineResult) -> PipelineResult:
    """Finalize counts/status and build validation/review records once."""
    result.book["block_count"] = len(result.blocks)
    result.book["status"] = (
        "FAILED" if any(page.get("status") == "FAILED" for page in result.pages) else "SUCCESS"
    )
    result.validation, result.review_queue = build_validation(
        result.book, result.pages, result.blocks
    )
    return result
