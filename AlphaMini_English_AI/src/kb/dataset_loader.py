"""Dataset JSON loader — the single entry point between the Dataset and the KB.

Why this module exists
----------------------
Before this module, ``src/kb/sync_service.py`` flattened ``dataset.json``
inline with a ten-line loop::

    for page in data.get("pages", []) or []:
        for block in page.get("blocks", []) or []:
            bb = dict(block)
            bb["source_page"] = page_num
            ...

That loop had four defects that the KB could not see:

1. **Silent drops.**  A block without a usable ``page_number`` was still
   appended, and a block with no text was appended as an empty record.
   Nothing was ever reported, so a Dataset that lost content looked
   exactly like a Dataset that never had it.
2. **No schema validation.**  A Dataset written by an older writer
   (schema 1.0, flattened blocks) was accepted and produced an empty
   graph — the "job SUCCESS, 0 triples" failure mode.
3. **Wrong-run reads.**  Nothing tied the ``dataset.json`` that was read
   to the dataset id in its directory, so a stale or hand-copied file
   could be published under another dataset's identity.
4. **No provenance check.**  Blocks without a page reference produced
   ``SourceBlock`` nodes that could not be traced back to a page.

Contract implemented here
-------------------------
* Every record that is *not* published is reported with an explicit
  reason (``DatasetLoadReport.skipped``).  Nothing disappears silently.
* The loader refuses a Dataset whose ``dataset_id`` does not match the
  directory it lives in, and refuses a Dataset whose declared
  ``source_sha256`` contradicts the blocks' ``document_id``.
* Source page, sequence, reading order, content type, region and the
  parent reference survive into the loaded block.
* The loader is *pure*: it reads one file and returns data.  It never
  writes, never touches Fuseki and never mutates the source dict.

The Dataset remains the source of truth: this module reads the file that
was actually written to disk, it never re-derives content from canonical.
"""

from __future__ import annotations

__version__ = "1.0.0"

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: Dataset schema version this loader understands.  ``2.0`` is the
#: current writer contract (full provenance per record).
DATASET_SCHEMA_VERSION = "2.0"

#: Schema versions the loader can still read.  Older versions are
#: *readable* but flagged, because a 1.0 Dataset has no provenance and
#: therefore cannot produce trustworthy knowledge relations.
SUPPORTED_SCHEMA_VERSIONS = ("1.0", "2.0")

#: Fields a record must carry to be publishable.  A record that is
#: missing one of them cannot be traced back to a page and is therefore
#: not published.
REQUIRED_RECORD_FIELDS = ("block_id", "text")

#: Content types the taxonomy can emit.  A record with an unknown type
#: is still published (the type is advisory, the text is the fact) but
#: it is counted in ``unknown_content_types`` so the operator can see
#: that the taxonomy and the writer disagree.
KNOWN_CONTENT_TYPES = frozenset(
    {
        "heading",
        "vocabulary",
        "sentence_pattern",
        "example_sentence",
        "dialogue",
        "instruction",
        "exercise",
        "chant",
        "grammar",
        "phonics",
        "other",
        "needs_review",
    }
)


class DatasetLoadError(RuntimeError):
    """The Dataset cannot be loaded at all (unreadable / wrong identity)."""


@dataclass
class SkippedRecord:
    """One record that was *not* published, with the reason why."""

    page_number: int | None
    block_id: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "page_number": self.page_number,
            "block_id": self.block_id,
            "reason": self.reason,
        }


@dataclass
class DatasetLoadReport:
    """Counters describing exactly what the loader did with the file.

    The four counts always add up to the number of records seen::

        loaded + skipped == total_records
    """

    dataset_id: str = ""
    schema_version: str = ""
    source_sha256: str = ""
    source_filename: str = ""
    total_pages: int = 0
    total_records: int = 0
    loaded: int = 0
    skipped: int = 0
    pages_seen: list[int] = field(default_factory=list)
    pages_without_content: list[int] = field(default_factory=list)
    skipped_records: list[SkippedRecord] = field(default_factory=list)
    unknown_content_types: dict[str, int] = field(default_factory=dict)
    content_type_counts: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset_id": self.dataset_id,
            "schema_version": self.schema_version,
            "source_sha256": self.source_sha256,
            "source_filename": self.source_filename,
            "total_pages": self.total_pages,
            "total_records": self.total_records,
            "loaded": self.loaded,
            "skipped": self.skipped,
            "pages_seen": list(self.pages_seen),
            "pages_without_content": list(self.pages_without_content),
            "skipped_records": [s.to_dict() for s in self.skipped_records],
            "unknown_content_types": dict(self.unknown_content_types),
            "content_type_counts": dict(self.content_type_counts),
            "warnings": list(self.warnings),
        }


def _record_text(block: dict) -> str:
    """The text of a record, preferring the cleaned form but never
    substituting it for the raw one — both are kept separately."""
    for key in ("normalized_text", "cleaned_text", "raw_text", "text"):
        value = block.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _coerce_page_number(value: Any) -> int | None:
    """Page numbers are integers in the contract; a string is tolerated
    but an unusable value is reported, not silently coerced to 0."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def load_dataset(dataset_dir: Path | str) -> tuple[dict, list[dict], DatasetLoadReport]:
    """Load one Dataset from disk.

    Args:
        dataset_dir: the directory that holds ``dataset.json``.  Its
            *name* is the dataset id (e.g. ``ds-0d20233d637d6d93``).

    Returns:
        ``(dataset_json, blocks, report)`` — the raw JSON, the flattened
        publishable blocks, and a report naming every skipped record.

    Raises:
        DatasetLoadError: the file is missing, unreadable, not valid
            JSON, has no pages, or belongs to a different dataset.
    """
    dataset_dir = Path(dataset_dir)
    dataset_id = dataset_dir.name
    path = dataset_dir / "dataset.json"

    if not path.is_file():
        raise DatasetLoadError(f"dataset.json missing at {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DatasetLoadError(f"cannot read dataset.json: {exc}") from exc
    if not isinstance(data, dict):
        raise DatasetLoadError(
            f"dataset.json must contain a JSON object, got {type(data).__name__}"
        )

    report = DatasetLoadReport(dataset_id=dataset_id)
    report.schema_version = str(data.get("version") or data.get("schema_version") or "")
    report.source_sha256 = str(data.get("source_sha256") or "")
    report.source_filename = str(data.get("source_filename") or "")

    declared_id = str(data.get("dataset_id") or "")
    if declared_id and declared_id != dataset_id:
        raise DatasetLoadError(
            f"dataset.json declares dataset_id={declared_id!r} but lives in "
            f"{dataset_id!r} — refusing to publish one dataset under another id"
        )

    if report.schema_version and report.schema_version not in SUPPORTED_SCHEMA_VERSIONS:
        raise DatasetLoadError(
            f"unsupported dataset schema version {report.schema_version!r} "
            f"(supported: {', '.join(SUPPORTED_SCHEMA_VERSIONS)})"
        )
    if report.schema_version != DATASET_SCHEMA_VERSION:
        report.warnings.append(
            f"dataset schema version {report.schema_version!r} is not the "
            f"current {DATASET_SCHEMA_VERSION!r} — records may lack provenance"
        )

    pages = data.get("pages")
    if not isinstance(pages, list) or not pages:
        raise DatasetLoadError("dataset.json contains no pages")

    blocks: list[dict] = []
    seen_block_ids: set[str] = set()
    document_ids: set[str] = set()

    for page in pages:
        if not isinstance(page, dict):
            report.warnings.append("skipped a page entry that is not an object")
            continue
        page_number = _coerce_page_number(page.get("page_number"))
        if page_number is None:
            report.warnings.append(
                f"skipped a page with an unusable page_number "
                f"({page.get('page_number')!r})"
            )
            continue
        report.pages_seen.append(page_number)

        raw_blocks = page.get("blocks")
        if raw_blocks is None:
            raw_blocks = []
        if not isinstance(raw_blocks, list):
            report.warnings.append(
                f"page {page_number}: 'blocks' is not a list — treated as empty"
            )
            raw_blocks = []

        page_loaded = 0
        for index, raw in enumerate(raw_blocks):
            report.total_records += 1
            if not isinstance(raw, dict):
                report.skipped_records.append(
                    SkippedRecord(
                        page_number=page_number,
                        block_id=f"#{index}",
                        reason="record is not a JSON object",
                    )
                )
                report.skipped += 1
                continue

            block_id = str(raw.get("block_id") or "").strip()
            text = _record_text(raw)

            if not block_id:
                report.skipped_records.append(
                    SkippedRecord(
                        page_number=page_number,
                        block_id=f"#{index}",
                        reason="missing block_id — cannot be traced to a page",
                    )
                )
                report.skipped += 1
                continue

            if block_id in seen_block_ids:
                report.skipped_records.append(
                    SkippedRecord(
                        page_number=page_number,
                        block_id=block_id,
                        reason="duplicate block_id — already loaded",
                    )
                )
                report.skipped += 1
                continue

            if not text:
                report.skipped_records.append(
                    SkippedRecord(
                        page_number=page_number,
                        block_id=block_id,
                        reason="record carries no text",
                    )
                )
                report.skipped += 1
                continue

            # --- the record is publishable -----------------------------
            block = dict(raw)
            # The page the record is *listed under* is authoritative: it
            # is the page the writer committed it to.
            block["page_number"] = page_number
            block["source_page"] = page_number
            if block.get("normalized_text") is None:
                block["normalized_text"] = text
            if block.get("raw_text") is None:
                block["raw_text"] = text
            if block.get("text") is None:
                block["text"] = text
            if not block.get("block_type"):
                block["block_type"] = raw.get("type") or "TextBlock"
            if not block.get("document_id"):
                block["document_id"] = report.source_sha256
            if not block.get("source_filename"):
                block["source_filename"] = report.source_filename

            content_type = str(block.get("content_type") or "needs_review")
            block["content_type"] = content_type
            report.content_type_counts[content_type] = (
                report.content_type_counts.get(content_type, 0) + 1
            )
            if content_type not in KNOWN_CONTENT_TYPES:
                report.unknown_content_types[content_type] = (
                    report.unknown_content_types.get(content_type, 0) + 1
                )

            doc_id = block.get("document_id")
            if isinstance(doc_id, str) and doc_id:
                document_ids.add(doc_id)

            seen_block_ids.add(block_id)
            blocks.append(block)
            page_loaded += 1
            report.loaded += 1

        if page_loaded == 0:
            report.pages_without_content.append(page_number)

    if not blocks:
        raise DatasetLoadError(
            "dataset contains no publishable record "
            f"({report.total_records} record(s) seen, all skipped)"
        )

    # The Dataset identity is the source PDF, not the page range.  A
    # mismatch between the declared SHA and the SHA carried by the
    # records means the file was mixed with another run — refuse it.
    if report.source_sha256 and document_ids:
        other = sorted(d for d in document_ids if d != report.source_sha256)
        if other:
            raise DatasetLoadError(
                "dataset.json records carry a different source_sha256 than the "
                f"dataset declares: {', '.join(other[:3])}"
            )

    report.total_pages = len(report.pages_seen)
    return data, blocks, report


__all__ = [
    "DATASET_SCHEMA_VERSION",
    "DatasetLoadError",
    "DatasetLoadReport",
    "SkippedRecord",
    "load_dataset",
]
