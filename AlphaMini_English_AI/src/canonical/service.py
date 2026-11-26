"""Canonical domain service — wrap ingestion + load from store + export markdown.

Phase 1 (2026-09-15):
- Wraps :func:`src.ingestion.service.run_ingest` để ingest PDF.
- Đọc canonical payload từ :class:`src.ingestion.storage.CanonicalStore`.
- Xuất Markdown (``data/extracted/<sha8>__<slug>.md``) qua
  :func:`src.canonical.markdown.canonical_to_markdown`.

Backward compat:
- :mod:`src.ingestion` vẫn hoạt động độc lập; service này chỉ là facade.
- Nếu OCR backend chưa sẵn sàng (vd paddle fail), :func:`run` vẫn trả
  ``IngestResult`` với status thật — không nuốt lỗi.
"""
from __future__ import annotations

__version__ = "1.2.0"

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from src.ingestion.service import (
    IngestOptions,
    IngestResult,
    run_ingest,
)
from src.ingestion.storage import CanonicalStore

from .markdown import canonical_to_markdown


def _find_latest_fingerprint_dir(store_root: Path, source_sha256: str) -> Path | None:
    """Tìm thư mục fingerprint mới nhất cho 1 source.

    Layout chuẩn:
        ``<root>/s-<sha32:0-32>/f-<sha256(fingerprint)[:32]>/<run_id>/``

    Tên thư mục fingerprint được băm từ fingerprint text (SHA-256 hex đầu 32 ký tự
    + prefix ``f-``). Do đó không thể liệt kê "fingerprint gốc" — chỉ có thể so
    sánh thư mục. Tại đây em lấy ``mtime`` mới nhất làm proxy cho "mới nhất".
    """
    if not source_sha256:
        return None
    parent = store_root / f"s-{source_sha256[:32]}"
    if not parent.is_dir():
        return None
    candidates = [p for p in parent.iterdir() if p.is_dir() and p.name.startswith("f-")]
    if not candidates:
        return None
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0]


_SLUG_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def _slugify(value: str) -> str:
    """Biến tên file PDF thành slug an toàn cho filename output."""
    s = _SLUG_SAFE.sub("-", value.strip())
    s = s.strip("-")
    return s[:80] or "document"


@dataclass
class CanonicalService:
    """Facade cho Phase 1: PDF → Canonical → Markdown export.

    Không gọi Fuseki, không gọi KB. Chỉ wrap ingestion + render markdown.
    """

    canonical_root: Path
    extracted_root: Path = field(default_factory=lambda: Path("data/extracted"))

    # ----- ingest -----------------------------------------------------------

    def run(
        self,
        source: Path,
        *,
        pages: list[int] | None = None,
        force: bool = False,
        det_model: str = "PP-OCRv6_medium_det",
        rec_model: str = "PP-OCRv6_medium_rec",
        render_scale: float = 2.0,
        watermarks: tuple[str, ...] = (),
        progress: Any | None = None,
        working_root: Path | None = None,
        stop_event: Any | None = None,
    ) -> IngestResult:
        """Chạy pipeline ingest qua service layer (không gọi trực tiếp CLI)."""
        opts = IngestOptions(
            canonical_root=self.canonical_root,
            pages=pages,
            force=force,
            det_model=det_model,
            rec_model=rec_model,
            render_scale=render_scale,
            watermarks=watermarks,
        )
        return run_ingest(
            source,
            opts,
            working_root=working_root,
            stop_event=stop_event,
            progress=progress,
        )

    # ----- load from store --------------------------------------------------

    # ----- listing -----------------------------------------------------
    def list_documents(self) -> list[dict[str, object]]:
        """Liệt kê tất cả canonical trong ``canonical_root``.

        Trả về list các dict, mỗi dict gồm:

        - ``sha``        : SHA-256 hex đầy đủ của file PDF nguồn
        - ``sha8``       : 8 ký tự đầu của SHA-256 (display)
        - ``filename``   : tên file nguồn (book.source_filename)
        - ``page_count`` : số trang đã extract
        - ``status``     : trạng thái validation (COMPLETE / FAILED / ...)
        - ``reusable``   : payload có tái sử dụng được hay không
        - ``fingerprint``: pipeline fingerprint tương ứng

        Sắp xếp theo ``mtime`` giảm dần (mới nhất trước).
        """
        if not self.canonical_root.is_dir():
            return []
        results: list[dict[str, object]] = []
        # Layout ONE (hiện hành): <root>/s-<sha32>/canonical.json
        # Một thư mục = một nguồn; payload là bản merge của mọi run.
        #
        # Khác với layout legacy (mỗi thư mục = *một* run), payload của
        # layout ONE là bản merge của tất cả các lần ingest của nguồn đó.
        # Một run có thể FAILED ở vài trang trong khi các trang khác vẫn
        # tốt — nên verdict được báo *đúng như nó là* thay vì bị lọc bỏ:
        # người dùng cần biết tài liệu này còn trang nào chưa xử lý được.
        # Việc payload có tái sử dụng được hay không được quyết định bởi
        # ``validation_report.reusable``, và người gọi tự kiểm tra cờ đó.
        for source_dir in self.canonical_root.iterdir():
            if not source_dir.is_dir() or not source_dir.name.startswith("s-"):
                continue
            one_json = source_dir / CanonicalStore._ONE_FILE
            if not one_json.is_file():
                continue
            try:
                payload = json.loads(one_json.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            book = payload.get("book") or {}
            sha = str(book.get("source_sha256") or "")
            if not sha:
                continue
            report = payload.get("validation_report") or {}
            status = str(report.get("status") or "UNKNOWN")
            reusable = bool(report.get("reusable"))
            # The canonical payload carries the *stored* path of the
            # source (``source_file``), not the original upload name.
            # The upload name lives in the upload table (the KB layer
            # looks it up from there), so the stored path is the best
            # available label here.
            source_file = str(book.get("source_file") or "")
            filename = str(book.get("source_filename") or "")
            if not filename and source_file:
                filename = Path(source_file).name
            results.append({
                "sha": sha,
                "sha8": sha[:8],
                "filename": filename,
                "title": book.get("title") or "",
                "page_count": len(payload.get("pages") or []),
                "status": status,
                "reusable": reusable,
                "fingerprint": book.get("fingerprint") or "",
                "run_dir": str(source_dir),
                "run_id": source_dir.name,
                "mtime": one_json.stat().st_mtime,
            })
        # Layout legacy: <root>/s-<sha32>/f-<fp32>/<run_id>/{book.json,...}
        for source_dir in self.canonical_root.iterdir():
            if not source_dir.is_dir() or not source_dir.name.startswith("s-"):
                continue
            for fp_dir in source_dir.iterdir():
                if not fp_dir.is_dir() or not fp_dir.name.startswith("f-"):
                    continue
                run_dirs = [p for p in fp_dir.iterdir() if p.is_dir()]
                if not run_dirs:
                    continue
                run_dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
                for run_dir in run_dirs:
                    book_path = run_dir / "book.json"
                    manifest_path = run_dir / "manifest.json"
                    if not book_path.is_file():
                        continue
                    try:
                        book = json.loads(book_path.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        continue
                    sha = str(book.get("source_sha256") or "")
                    if not sha:
                        # Không có SHA → không liệt kê.
                        continue
                    pages_count = len(
                        [p for p in (run_dir / "pages.jsonl").read_text(encoding="utf-8").splitlines() if p.strip()]
                    ) if (run_dir / "pages.jsonl").is_file() else int(book.get("selected_pages") and len(book["selected_pages"])) or 0
                    # status + reusable lấy từ validation_report.json (canonical contract),
                    # không phải manifest.json (chỉ chứa file metadata).
                    status = "UNKNOWN"
                    reusable = False
                    vr_path = run_dir / "validation_report.json"
                    if vr_path.is_file():
                        try:
                            vr = json.loads(vr_path.read_text(encoding="utf-8"))
                            status = str(vr.get("status") or "UNKNOWN")
                            reusable = bool(vr.get("reusable"))
                        except (OSError, json.JSONDecodeError):
                            pass
                    if status != "COMPLETE" or not reusable:
                        continue
                    results.append({
                        "sha": sha,
                        "sha8": sha[:8],
                        "filename": book.get("source_filename") or "",
                        "title": book.get("title") or "",
                        "page_count": pages_count,
                        "status": status,
                        "fingerprint": book.get("fingerprint") or "",
                        "run_dir": str(run_dir),
                        "run_id": run_dir.name,
                        "mtime": run_dir.stat().st_mtime,
                    })
        # Sắp xếp theo mtime giảm dần, rồi theo sha.
        results.sort(key=lambda d: (float(d.get("mtime", 0.0)), str(d.get("sha", ""))), reverse=True)
        return results

    def load_payload(self, source_sha256: str, fingerprint: str | None = None) -> dict:
        """Đọc payload canonical từ store.

        Args:
            source_sha256: SHA-256 hex đầy đủ của file PDF nguồn.
            fingerprint: nếu biết → load chính xác. Nếu ``None`` → lấy
                fingerprint mới nhất của source đó (ưu tiên CACHE HIT).

        Returns:
            Payload dict có keys ``book``, ``pages``, ``blocks``, ``images``,
            ``validation_report``, ``review_queue`` và ``run_dir``/
            ``fingerprint``/``run_id`` extras.
        """
        store = CanonicalStore(self.canonical_root)
        if fingerprint is not None:
            hit = store.lookup(source_sha256, fingerprint)
            if hit is None:
                raise FileNotFoundError(
                    f"Canonical not found (or not reusable) for "
                    f"source_sha256={source_sha256} fingerprint={fingerprint}"
                )
            run_path, payload = hit
            return {
                **payload,
                "run_dir": str(run_path),
                "fingerprint": fingerprint,
                "run_id": run_path.name,
            }

        # Không biết fingerprint: ưu tiên layout ONE (hiện hành) —
        # một thư mục = một nguồn, payload là bản merge của mọi run.
        #
        # Layout ONE chỉ có *một* payload cho mỗi nguồn, và nó là bản merge:
        # một lần ingest có thể FAILED ở vài trang trong khi các trang khác
        # vẫn tốt.  Từ chối toàn bộ payload vì một trang lỗi sẽ giấu mất
        # những trang đã thành công — nên payload được trả về kèm verdict
        # của nó (``validation_report``), và người gọi tự quyết định có
        # dùng lại hay không (cờ ``reusable``).
        one_dir = store.find_one(source_sha256)
        if one_dir is not None:
            payload = store.load(one_dir)
            book = payload.get("book", {})
            return {
                **payload,
                "run_dir": str(one_dir),
                "fingerprint": book.get("fingerprint", ""),
                "run_id": one_dir.name,
            }

        # Legacy layout: thử từng fingerprint_dir mới nhất cho tới khi
        # tìm được 1 reusable run COMPLETE.
        fp_dir = _find_latest_fingerprint_dir(self.canonical_root, source_sha256)
        if fp_dir is None:
            raise FileNotFoundError(
                f"No canonical directory for source_sha256={source_sha256}"
            )
        # fp_dir.name = "f-<sha32>"; ta không biết fingerprint gốc text → thử
        # tất cả run_id trong fp_dir với store.lookup (cần fingerprint text).
        # Tuy nhiên ``store.lookup`` cần fingerprint text để _validate_fingerprint
        # nên ta fallback: đọc manifest.json trực tiếp từ run_dir mới nhất.
        run_dirs = sorted(
            (p for p in fp_dir.iterdir() if p.is_dir()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for run_dir in run_dirs:
            payload = store.load(run_dir)
            book = payload.get("book", {})
            if book.get("source_sha256") != source_sha256:
                continue
            report = payload.get("validation_report", {})
            if report.get("status") != "COMPLETE":
                continue
            return {
                **payload,
                "run_dir": str(run_dir),
                "fingerprint": book.get("fingerprint", ""),
                "run_id": run_dir.name,
            }
        raise FileNotFoundError(
            f"No COMPLETE canonical for source_sha256={source_sha256}"
        )

    def payload_to_markdown(
        self,
        payload: Mapping[str, Any],
        *,
        preview_chars: int | None = None,
    ) -> str:
        """Render payload canonical thành Markdown."""
        return canonical_to_markdown(
            payload.get("book", {}),
            payload.get("pages", []),
            payload.get("blocks", []),
            preview_chars=preview_chars,
        )

    # ----- export -----------------------------------------------------------

    def export_markdown(
        self,
        source_sha256: str,
        *,
        fingerprint: str | None = None,
        preview_chars: int | None = None,
        output_path: Path | None = None,
        pages_from: int | None = None,
        pages_to: int | None = None,
    ) -> Path:
        """Ghi Markdown ra ``data/extracted/<sha8>__<slug>.md``.

        Phase 11.8: nếu truyền pages_from + pages_to thì tên file có thêm
        ``pages-<from>-<to>`` để phản ánh phạm vi đã xử lý, vd:
            ``data/extracted/Tieng-Anh-4-pages-1-3__363b9c0.md``
        pages_to=0 → coi như ALL (label "all" cho readability).

        Returns:
            Đường dẫn file Markdown đã ghi.
        """
        payload = self.load_payload(source_sha256, fingerprint=fingerprint)
        book = payload.get("book", {})
        sha8 = source_sha256[:8] if source_sha256 else "unknown"
        slug = _slugify(
            str(book.get("source_filename") or book.get("title") or "document")
        )
        self.extracted_root.mkdir(parents=True, exist_ok=True)
        if output_path is None:
            if pages_from is not None and pages_to is not None:
                to_label = pages_to if pages_to > 0 else "all"
                fname = f"{slug}__pages-{pages_from}-{to_label}__{sha8}.md"
            else:
                fname = f"{sha8}__{slug}.md"
            output_path = self.extracted_root / fname
        else:
            output_path.parent.mkdir(parents=True, exist_ok=True)
        md = self.payload_to_markdown(payload, preview_chars=preview_chars)
        output_path.write_text(md, encoding="utf-8")
        return output_path


__all__ = ["CanonicalService", "_slugify"]
