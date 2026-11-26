"""Shared fixture helpers — đọc canonical store ở layout ONE.

Canonical store hiện hành ghi **một thư mục cho mỗi nguồn**::

    data/canonical/s-<sha32>/canonical.json

Layout cũ (``s-<sha32>/f-<fp>/<run_id>/blocks.jsonl``) không còn trên đĩa
⇒ mọi test trỏ vào nó đều **skip**, tức là coverage đã biến mất mà không
ai biết.  Module này là một nguồn sự thật cho các test cần dữ liệu thật:
tìm canonical store theo layout ONE và trả về blocks của nó.

Không hard-code SHA hay tên file: store được chọn theo tiêu chí *có
trang trong khoảng yêu cầu* hoặc theo tiêu chí *còn tồn tại*.
"""
from __future__ import annotations

import json
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

CANONICAL_ROOT = Path("data/canonical")


def canonical_stores(root: Path | None = None) -> list[Path]:
    """Every canonical store directory in the ONE-per-source layout."""
    base = root or CANONICAL_ROOT
    if not base.is_dir():
        return []
    return [
        d for d in sorted(base.glob("s-*"))
        if (d / "canonical.json").is_file()
    ]


def load_canonical_payload(directory: Path) -> dict:
    """Read the ``canonical.json`` payload of one store."""
    return json.loads((directory / "canonical.json").read_text(encoding="utf-8"))


def canonical_blocks(directory: Path) -> list[dict]:
    """Every block of one canonical store, in stored order."""
    payload = load_canonical_payload(directory)
    blocks = payload.get("blocks") or []
    return [b for b in blocks if isinstance(b, dict)]


def stores_with_pages(pages: set[int]) -> list[Path]:
    """Canonical stores whose blocks cover at least one of ``pages``."""
    out: list[Path] = []
    for d in canonical_stores():
        try:
            blocks = canonical_blocks(d)
        except (OSError, ValueError):
            continue
        seen = {b.get("page_number") for b in blocks}
        if seen & pages:
            out.append(d)
    return out


def first_store_with_blocks() -> Path | None:
    """The first canonical store that actually carries blocks."""
    for d in canonical_stores():
        try:
            if canonical_blocks(d):
                return d
        except (OSError, ValueError):
            continue
    return None


@contextmanager
def blocks_jsonl(directory: Path) -> Iterator[Path]:
    """Yield a temporary ``blocks.jsonl`` holding the store's blocks.

    A few APIs still take a *file* (e.g. ``detect_headings_from_jsonl``);
    the canonical store keeps the same blocks inside ``canonical.json``.
    """
    blocks = canonical_blocks(directory)
    with tempfile.NamedTemporaryFile(
        "w", suffix=".jsonl", delete=False, encoding="utf-8"
    ) as fh:
        for block in blocks:
            fh.write(json.dumps(block) + "\n")
        path = Path(fh.name)
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


__all__ = [
    "canonical_stores",
    "canonical_blocks",
    "load_canonical_payload",
    "stores_with_pages",
    "first_store_with_blocks",
    "blocks_jsonl",
]
