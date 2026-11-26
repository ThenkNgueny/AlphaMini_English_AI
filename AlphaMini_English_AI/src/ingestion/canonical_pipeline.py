"""Input -> identity/cache gate -> extraction -> cleaning -> validation -> canonical."""
from __future__ import annotations

import hashlib

__version__ = "2.0.0"
import json
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from threading import Event

from .cleaning import TEXT_CLEANING_VERSION
from .working_runs import WorkingRunStore
from .models import PIPELINE_VERSION, SCHEMA_VERSION, PipelineResult, summarize
from .page_processing import process_page
from .readers import SUPPORTED_EXTENSIONS, SourceReader
from .storage import CanonicalStore


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class InputCanonicalPipeline:
    """One orchestration line for PDF, text/Markdown and image inputs.

    The cache gate is deliberately before SourceReader. Identical source bytes and
    processing configuration can therefore return a verified canonical snapshot
    without rendering, MarkItDown conversion, image cleaning or OCR inference.
    """

    def __init__(
        self,
        *,
        ocr_backend=None,
        render_scale: float = 2.0,
        confidence_threshold: float = 0.85,
        watermarks=(),
        store: CanonicalStore | None = None,
        adaptive_scale: bool = True,
        page_cache_root: Path | None = None,
    ):
        if not 0.25 <= render_scale <= 4:
            raise ValueError("render_scale must be between 0.25 and 4")
        if not 0 <= confidence_threshold <= 1:
            raise ValueError("confidence_threshold must be between 0 and 1")
        if ocr_backend is None:
            from .ocr_backend import build_ocr_backend

            ocr_backend = build_ocr_backend()
        self.ocr_backend = ocr_backend
        self.render_scale = float(render_scale)
        self.confidence_threshold = float(confidence_threshold)
        self.adaptive_scale = bool(adaptive_scale)
        self.page_cache_root = Path(page_cache_root) if page_cache_root else None
        self.watermarks = tuple(
            sorted({str(value).strip() for value in watermarks if str(value).strip()})
        )
        self.store = store

    def configuration(self, suffix: str, page_numbers) -> dict:
        versions = {}
        for name in ("pypdf", "pypdfium2", "markitdown", "pdfminer-six", "Pillow"):
            try:
                versions[name] = version(name)
            except PackageNotFoundError:
                versions[name] = None
        backend = getattr(self.ocr_backend, "fingerprint", None)
        if callable(backend):
            backend = backend()
        if backend is None:
            cls = type(self.ocr_backend)
            backend = {"class": f"{cls.__module__}.{cls.__qualname__}"}
        # The classifier's thresholds decide which pages are answered by
        # the native text layer and which ones go to OCR.  They are part
        # of the cache key: a retuned threshold must not keep serving
        # pages that were classified under the old rules.
        from .page_classification import classifier_identity

        return {
            "pipeline_version": PIPELINE_VERSION,
            "schema_version": SCHEMA_VERSION,
            "text_cleaning": TEXT_CLEANING_VERSION,
            "page_classifier": classifier_identity(),
            "render_scale": self.render_scale,
            "adaptive_scale": self.adaptive_scale,
            "confidence_threshold": self.confidence_threshold,
            "watermarks": list(self.watermarks),
            "ocr": backend,
            "versions": versions,
            "input_suffix": suffix,
            "page_selection": page_numbers if page_numbers is not None else "ALL",
            "mixed_policy": "ocr_primary_native_preserved_review",
        }

    def process(
        self,
        source_file: str | Path,
        *,
        output_root: Path | None = None,
        page_numbers=None,
        force: bool = False,
        progress=None,
        stop_event: Event | None = None,
        working_root: Path | None = None,
    ) -> PipelineResult:
        source = Path(source_file).resolve()
        if not source.is_file():
            raise FileNotFoundError(source)
        suffix = source.suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"Unsupported input type: {suffix}")

        selected = None
        if page_numbers is not None:
            if not page_numbers or any(type(number) is not int or number < 1 for number in page_numbers):
                raise ValueError("Page selection must contain positive integers")
            selected = sorted(set(page_numbers))

        # 1) Identity is cheap and is always calculated before extraction/OCR.
        source_hash = sha256_file(source)
        config = self.configuration(suffix, selected)
        fingerprint = hashlib.sha256(
            json.dumps(
                config,
                sort_keys=True,
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()

        # 2) Canonical cache gate. No SourceReader is opened before this lookup.
        store = self._resolve_store(source, output_root)
        if store is not None and not force:
            cached = store.lookup(source_hash, fingerprint)
            if cached is not None:
                path, payload = cached
                result = self._from_payload(payload)
                result.cache_hit = True
                result.run_dir = path
                if progress:
                    progress(
                        {
                            "event": "cache_hit",
                            "run_dir": str(path),
                            # ``run_path`` is kept for consumers of the
                            # historical event payload; both name the
                            # same directory.
                            "run_path": str(path),
                            "completed": len(result.pages),
                            "total": int(result.book.get("selected_page_count", len(result.pages))),
                        }
                    )
                return result

        result = PipelineResult(
            book={
                "schema_version": SCHEMA_VERSION,
                "pipeline": PIPELINE_VERSION,
                "document_id": source_hash,
                "source_file": str(source),
                "source_sha256": source_hash,
                "source_size": source.stat().st_size,
                "source_type": suffix[1:],
                "source_archive": "sources/original" + suffix,
                "fingerprint": fingerprint,
                "configuration": config,
            }
        )

        # 3+) Read/classify -> clean text/images -> OCR where required -> page canonical.
        ocr_cache = self._build_page_cache(source_hash, store)
        with SourceReader(
            source,
            render_scale=self.render_scale,
            adaptive_scale=self.adaptive_scale,
        ) as reader:
            selected_pages = selected or list(range(1, reader.page_count + 1))
            if selected_pages[-1] > reader.page_count:
                raise ValueError(f"Page selection exceeds source page count {reader.page_count}")
            if progress:
                progress(
                    {
                        "event": "plan",
                        "selected_pages": list(selected_pages),
                        "total": len(selected_pages),
                        "source_page_count": reader.page_count,
                    }
                )
            result.book.update(
                page_count=reader.page_count,
                source_page_count=reader.page_count,
                selected_page_count=len(selected_pages),
                selected_pages=selected_pages,
                pages=selected_pages,
                is_full_document=selected_pages == list(range(1, reader.page_count + 1)),
                selection_complete=len(selected_pages) == reader.page_count,
            )
            working_run = None
            if working_root is not None:
                working_run = WorkingRunStore(Path(working_root)).open_or_resume(
                    source_hash, fingerprint, source, selected_pages
                )
                if working_run.completed_pages:
                    payload = working_run.load_payload()
                    result = self._from_payload(payload)
                    result.book.update(
                        page_count=reader.page_count,
                        source_page_count=reader.page_count,
                        selected_page_count=len(selected_pages),
                        selected_pages=selected_pages,
                        pages=selected_pages,
                    )
                    if progress:
                        progress({"event": "resume", "run_dir": str(working_run.path), "run_path": str(working_run.path), "completed_pages": working_run.completed_pages})

            for number in selected_pages:
                if number in {page["page_number"] for page in result.pages}:
                    continue
                if stop_event is not None and stop_event.is_set():
                    summarize(result)
                    result.book["status"] = "PARTIAL"
                    result.validation.update(status="PARTIAL", valid=False, reusable=False, pending_pages=[n for n in selected_pages if n not in {p["page_number"] for p in result.pages}])
                    if working_run is not None:
                        working_run.checkpoint(result.to_payload(), [p["page_number"] for p in result.pages])
                        result.run_dir = working_run.path
                    return result
                try:
                    source_page = reader.read(number)
                    page, blocks = process_page(
                        source_page,
                        source_hash=source_hash,
                        source_file=str(source),
                        ocr_backend=self.ocr_backend,
                        watermarks=self.watermarks,
                        confidence_threshold=self.confidence_threshold,
                        ocr_cache=ocr_cache,
                    )
                except Exception as exc:
                    page = {
                        "document_id": source_hash,
                        "page_id": f"{source_hash}-p{number:04d}",
                        "page_number": number,
                        "classification": "UNKNOWN",
                        "status": "FAILED",
                        "extraction_method": None,
                        "selected_source": None,
                        "block_ids": [],
                        "blocks": [],
                        "raw_sources": {},
                        "warnings": [],
                        "errors": [f"PAGE_READ_FAILED:{type(exc).__name__}:{str(exc)[:240]}"],
                        "provenance": {
                            "source_file": str(source),
                            "source_sha256": source_hash,
                            "page_number": number,
                        },
                    }
                    blocks = []
                result.pages.append(page)
                result.blocks.extend(blocks)
                if working_run is not None:
                    snapshot = result.to_payload()
                    snapshot["validation_report"] = {"status": "RUNNING", "reusable": False}
                    working_run.checkpoint(
                        snapshot,
                        [item["page_number"] for item in result.pages],
                        reason="PAGE_CHECKPOINT",
                    )
                    result.run_dir = working_run.path
                if progress:
                    progress(
                        {
                            "event": "page_processed",
                            "page_number": number,
                            "status": page["status"],
                            "classification": page["classification"],
                            "blocks": len(blocks),
                        }
                    )

        # Source is immutable by contract; reject a file changed during processing.
        if sha256_file(source) != source_hash:
            raise RuntimeError("Source changed during processing; no canonical was saved")

        summarize(result)
        if store is not None:
            # Phase 11.8: truyền pages_from/pages_to để run dir được đặt tên
            # theo range thực tế. pages_to=0 (ALL) được CanonicalStore.save()
            # tự chuyển thành 'all' cho readability.
            pages_from = selected[0] if selected else None
            pages_to = selected[-1] if selected else None
            result.run_dir = store.save(
                result.to_payload(), source, source_hash, fingerprint,
                pages_from=pages_from,
                pages_to=pages_to,
            )
            # Read-back validation proves the revision is self-consistent before success is reported.
            store.load(result.run_dir)
        if working_run is not None:
            working_run.complete()
        return result

    def _build_page_cache(self, source_hash: str, store: CanonicalStore | None = None):
        """Return the per-page OCR cache for this run, or ``None``.

        The cache lives next to the canonical store so it survives
        between runs: a page that was recognised once is not recognised
        again, even when the requested page range changes.

        The root is derived from the canonical store when it was not
        given explicitly — the cache is a *derived* artefact of the
        canonical data, but it lives in its **own** root next to the
        canonical one, never *inside* it: the canonical root is
        scanned by other tools that expect only ``s-<sha>``
        directories, and a cache directory must never be mistaken for
        canonical content.
        """

        root = self.page_cache_root
        effective = store if store is not None else self.store
        if root is None and effective is not None:
            root = Path(effective.root).parent / "page_cache"
        if root is None:
            return None
        from .page_cache import CachedOcr, PageOcrCache

        cache = PageOcrCache(root)
        return CachedOcr(cache, source_sha256=source_hash)

    def _resolve_store(self, source: Path, output_root: Path | None) -> CanonicalStore | None:
        if output_root is not None:
            output = Path(output_root).resolve()
            protected = next((parent for parent in source.parents if parent.name.lower() == "tailieu"), None)
            if protected is not None and output.is_relative_to(protected):
                raise ValueError("Output must be outside TaiLieu/")
            if self.store is not None and self.store.root != CanonicalStore(output).root:
                raise ValueError("Specify canonical storage either in constructor or output_root, not two roots")
            return self.store or CanonicalStore(output)
        return self.store

    @staticmethod
    def _from_payload(payload: dict) -> PipelineResult:
        return PipelineResult(
            book=payload["book"],
            pages=payload["pages"],
            blocks=payload["blocks"],
            validation=payload["validation_report"],
            review_queue=payload["review_queue"],
        )

    @classmethod
    def read(cls, run_dir: Path) -> PipelineResult:
        """Read canonical only; does not open the original source or initialize OCR."""
        run_dir = Path(run_dir)
        # Detect structure by checking what files exist at run_dir:
        # NEW: run_dir is the source directory — contains canonical.json directly
        # LEGACY: run_dir is a run directory — contains manifest.json + book.json
        if (run_dir / CanonicalStore._ONE_FILE).is_file():
            # New ONE structure: store_root = run_dir's parent
            store_root = run_dir.parent
            # Legacy run directory: store_root = run_dir.parent.parent.parent
            store_root = run_dir.parent.parent.parent
        store = CanonicalStore(store_root)
        result = cls._from_payload(store.load(run_dir))
        result.run_dir = run_dir
        result.cache_hit = True
        return result


# Backward-compatible name for existing PDF callers.
PdfCanonicalPipeline = InputCanonicalPipeline
