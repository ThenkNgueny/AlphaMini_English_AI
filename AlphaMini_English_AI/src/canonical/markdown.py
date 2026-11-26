"""Markdown builder cho canonical payload.

Spec §4 + rule 36 (KISS, pure function, không I/O).

Đầu vào:
- book: dict từ ``canonical/<sha>/<fp>/<run>/book.json``
- pages: list[dict] từ ``pages.jsonl``
- blocks: list[dict] từ ``blocks.jsonl``

Đầu ra:
- str Markdown với heading theo page, sub-heading theo block_id.

Thiết kế:
- Không tự ý đoán grammar / vocab / sentence-pattern ở đây (Phase 3+).
- Chỉ render raw_text/normalized_text có sẵn.
- Heading level: 1 = book, 2 = page, 3 = block.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping


def _safe(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return str(value)


def _book_title(book: Mapping[str, Any]) -> str:
    """Sinh tiêu đề sách cho Markdown heading 1.

    Ưu tiên: ``book.title`` > ``book.series + book.grade + book.volume`` >
    ``book.source_filename`` > ``"Untitled"``.
    """
    if book.get("title"):
        return str(book["title"])
    series = _safe(book.get("series"))
    grade = _safe(book.get("grade"))
    volume = _safe(book.get("volume"))
    if series or grade or volume:
        bits = [b for b in (series, grade, volume) if b]
        return " · ".join(bits)
    return _safe(book.get("source_filename"), "Untitled")


def _page_label(page: Mapping[str, Any]) -> str:
    """Nhãn trang: ``Trang {page_number}`` + classification status nếu có."""
    pn = page.get("page_number", "?")
    cls = _safe(page.get("classification"))
    status = _safe(page.get("status"))
    extra = " · ".join(b for b in (cls, status) if b)
    return f"Trang {pn}" + (f" ({extra})" if extra else "")


def _block_text(block: Mapping[str, Any]) -> str:
    """Lấy text dùng để render. Ưu tiên ``normalized_text`` > ``raw_text``.

    Nếu cả 2 đều trống: trả ``""`` (không tự sinh nội dung).
    """
    return _safe(block.get("normalized_text")) or _safe(block.get("raw_text"))


def _block_meta_line(block: Mapping[str, Any]) -> str:
    """Một dòng meta ngắn dưới heading: block_type · method · confidence.

    Không bắt buộc; trả ``""`` nếu không có thông tin hữu ích.
    """
    bits: list[str] = []
    bt = _safe(block.get("block_type"))
    if bt:
        bits.append(bt)
    method = _safe(block.get("extraction_method"))
    if method:
        bits.append(method)
    conf = block.get("confidence")
    if isinstance(conf, (int, float)):
        bits.append(f"conf={conf:.2f}")
    return " · ".join(bits)


def canonical_to_markdown(
    book_or_payload: Mapping[str, Any] | None = None,
    pages: Iterable[Mapping[str, Any]] | None = None,
    blocks: Iterable[Mapping[str, Any]] | None = None,
    *,
    payload: Mapping[str, Any] | None = None,
    preview_chars: int | None = None,
) -> str:
    """Render canonical payload thành Markdown.

    Hai cách gọi (tương đương):

    1. 3 positional — khớp với canonical_store raw load::

           canonical_to_markdown(book, pages, blocks)

    2. 1 positional ``payload`` hoặc keyword ``payload=`` — tiện cho UI/API::

           canonical_to_markdown({"book": ..., "pages": ..., "blocks": ...})
           canonical_to_markdown(payload={"book": ..., "pages": ..., "blocks": ...})

    Args:
        book_or_payload: book dict (3-arg form) HOẶC full payload dict
            (1-arg form). Nếu có ``payload`` keyword, ưu tiên dùng.
        pages: list các page (chỉ dùng ở 3-arg form).
        blocks: list các block (chỉ dùng ở 3-arg form).
        payload: payload dict đầy đủ (tuỳ chọn, ghi đè book_or_payload nếu set).
        preview_chars: nếu set, cắt mỗi block text còn tối đa ``preview_chars``
            ký tự (hữu ích cho UI preview 500 chars đầu). ``None`` = full text.

    Returns:
        Markdown string (UTF-8, không kèm BOM).
    """
    if payload is None:
        if book_or_payload is not None and pages is None and blocks is None:
            # 1-arg form: book_or_payload thực ra là full payload dict
            payload = book_or_payload
        else:
            payload = {
                "book": book_or_payload or {},
                "pages": list(pages or []),
                "blocks": list(blocks or []),
            }
    book_dict = payload.get("book", {}) if payload else {}
    pages_list = list(payload.get("pages", []) if payload else [])
    blocks_list = list(payload.get("blocks", []) if payload else [])

    # Group blocks theo page_id để render đúng thứ tự.
    by_page: dict[str, list[Mapping[str, Any]]] = {}
    for b in blocks_list:
        pid = _safe(b.get("page_id"))
        by_page.setdefault(pid, []).append(b)

    # Sort blocks trong mỗi page theo (reading_order, block_id).
    for pid, items in by_page.items():
        items.sort(
            key=lambda b: (
                b.get("reading_order", 0) or 0,
                _safe(b.get("block_id", "")),
            )
        )

    # Sort pages theo page_number.
    pages_sorted = sorted(pages_list, key=lambda p: (p.get("page_number", 0) or 0))

    title = _book_title(book_dict)
    out: list[str] = []
    out.append(f"# {title}")
    out.append("")

    # Book-level metadata block.
    src = _safe(book_dict.get("source_filename"))
    sha = _safe(book_dict.get("source_sha256"))
    fp = _safe(book_dict.get("fingerprint"))
    if src or sha or fp:
        meta_bits = []
        if src:
            meta_bits.append(f"**Nguồn:** {src}")
        if sha:
            meta_bits.append(f"**SHA-256:** `{sha[:12]}…`")
        if fp:
            meta_bits.append(f"**Pipeline fingerprint:** `{fp}`")
        out.extend(meta_bits)
        out.append("")

    # Mỗi page = heading 2 + blocks heading 3.
    for page in pages_sorted:
        pid = _safe(page.get("page_id"))
        out.append(f"## {_page_label(page)}")
        out.append("")
        for blk in by_page.get(pid, []):
            bid = _safe(blk.get("block_id"), "(no-id)")
            out.append(f"### `{bid}`")
            meta = _block_meta_line(blk)
            if meta:
                out.append(f"_{meta}_")
                out.append("")
            text = _block_text(blk)
            if preview_chars is not None and len(text) > preview_chars:
                text = text[:preview_chars] + "…"
            if text:
                # Markdown escape ký tự heading đầu dòng nếu cần.
                if text.lstrip().startswith(("#", ">", "-", "*", "`")):
                    text = "\\" + text
                out.append(text)
                out.append("")
            else:
                out.append("_(khối rỗng)_")
                out.append("")

    return "\n".join(out).rstrip() + "\n"


__all__ = ["canonical_to_markdown"]
