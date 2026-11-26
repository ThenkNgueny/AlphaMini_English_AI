"""Upload persistence — Phase 11.4.

Lưu file PDF upload vào ``data/web/uploads/<sha256[:2]>/<sha256>.<ext>``
theo cấu trúc 2 cấp để tránh quá nhiều file trong 1 thư mục.

Dùng SHA-256 để:
    - Dedup trùng file (DB có UNIQUE constraint trên sha256)
    - Đặt tên file canonical (an toàn, không phụ thuộc tên gốc)
"""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import time
from pathlib import Path

# PYTHONPATH guard
from . import _path  # noqa: F401

UPLOAD_ROOT = Path(__file__).resolve().parents[2] / "data" / "web" / "uploads"


class UploadTooLarge(Exception):
    """Raised when the upload exceeds the configured size limit."""


def sha256_of(path: Path) -> str:
    """Compute hex SHA-256 of a file (streamed — constant memory)."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def store_upload(
    *,
    src_path: Path,
    original_filename: str,
    max_bytes: int = 200 * 1024 * 1024,  # 200 MB
) -> tuple[str, int, Path]:
    """Move a temp upload file into the canonical store.

    Returns (sha256, size_bytes, stored_path).

    Raises UploadTooLarge if file size exceeds limit.
    """
    UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)

    size = src_path.stat().st_size
    if size > max_bytes:
        raise UploadTooLarge(f"file too large: {size} bytes (max {max_bytes})")

    sha = sha256_of(src_path)
    ext = Path(original_filename).suffix.lower() or ".pdf"
    target_dir = UPLOAD_ROOT / sha[:2]
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{sha}{ext}"

    if target.exists():
        # dedup — file already stored
        return sha, size, target

    # Copy + unlink với retry — shutil.move trên Windows có thể fail vì
    # handle vẫn đang mở ở caller (WinError 32). Copyfile + remove retry là
    # robust hơn.
    shutil.copyfile(str(src_path), str(target))
    _retry_unlink(src_path)
    return sha, size, target


def _retry_unlink(path: Path, *, attempts: int = 5, delay: float = 0.1) -> None:
    """Unlink với retry/backoff — workaround cho Windows file lock."""
    for i in range(attempts):
        try:
            os.unlink(str(path))
            return
        except (PermissionError, OSError):
            if i == attempts - 1:
                # Last attempt — leave it to OS temp cleanup
                return
            time.sleep(delay * (i + 1))


def save_stream_to_temp(stream, suffix: str = ".pdf") -> Path:
    """Save an async/spooled upload stream to a temp file. Returns path."""
    fd, name = tempfile.mkstemp(suffix=suffix, prefix="upload_")
    os.close(fd)
    tmp = Path(name)
    with tmp.open("wb") as out:
        shutil.copyfileobj(stream, out)
    return tmp
