"""Dynamic subject/book inventory for Review.

Nothing here defines a static list of subjects, grades or volumes. Only
registered, completed KB books and extra published active-revision books are
displayed. Raw uploads are *not* knowledge sources until publication.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from src.ingestion.grade_collections import runtime_collections
from src.data_source import datasets_root

ROOT = Path(__file__).resolve().parents[2]
_SHA = re.compile(r"^[a-f0-9]{64}$", re.I)
_NUMBER = re.compile(r"\b(?:lop|lớp|grade|class)?\s*(1[0-2]|[1-9])\b", re.I)
_VOLUME = re.compile(r"\b(?:tap|tập|volume|vol)\s*([1-9])\b", re.I)


def _slug(value: str) -> str:
    ascii_value = unicodedata.normalize("NFKD", value.casefold())
    ascii_value = "".join(c for c in ascii_value if not unicodedata.combining(c)).replace("đ", "d")
    return re.sub(r"[^a-z0-9]+", "-", ascii_value).strip("-")


def _title_subject(name: str) -> str:
    """Fallback classification based on *the published document title*,
    not a predetermined subject list or an invented grade catalogue.
    Explicit source metadata takes precedence.
    """
    title = Path(name).stem.replace("-", " ").replace("_", " ")
    title = re.sub(r"^(?:sgk|sách giáo khoa)\s+", "", title, flags=re.I).strip()
    match = _NUMBER.search(title)
    if match:
        title = title[:match.start()].strip()
    title = re.sub(r"\b(?:global\s*success|student\s*book)\b.*$", "", title, flags=re.I).strip()
    if not title:
        return "Chưa phân loại"
    words = " ".join(title.split())
    # Restore a common Vietnamese display name from unaccented filenames.
    # This is typography only; it does not determine which books exist.
    if _slug(words) == "tieng-anh":
        return "Tiếng Anh"
    return words[:80].title()


def _book_label(book: dict) -> str:
    filename = str(book.get("source_filename") or "")
    match = _VOLUME.search(Path(filename).stem.replace("-", " ").replace("_", " "))
    if match:
        return f"Tập {match.group(1)}"
    if "sách học sinh" in filename.casefold():
        return "Sách học sinh"
    return "Sách trọn bộ"


def inventory() -> dict:
    """Read actual published/registered sources on *every* request.

    New published subject metadata is visible without redeploying the web UI.
    The current QA parser only supports source-checked English glossary;
    unsupported subjects remain discoverable but never get invented quizzes.
    """
    listed: dict[tuple[str, int, int, str], dict] = {}
    unscoped: dict[tuple[str, str], dict] = {}
    registered = runtime_collections()
    registered_sha = set()
    for group in registered.get("collections", []):
        for book in group.get("children", []):
            if book.get("status") != "COMPLETE" or not book.get("physical_dataset_present"):
                continue
            sha = str(book.get("source_sha256") or "")
            grade = group.get("grade")
            volume = book.get("volume")
            if not _SHA.fullmatch(sha) or not isinstance(grade, int) or not isinstance(volume, int):
                continue
            filename = str(book.get("source_filename") or "")
            subject = (str(book.get("subject") or group.get("subject")
                           or group.get("domain") or "").strip()
                       or _title_subject(filename))
            key = _slug(subject)
            if not key:
                continue
            listed[(key, grade, volume, sha)] = {
                "subject_id": key, "subject": subject,
                "series": str(group.get("series") or ""),
                "grade": grade, "volume": volume, "label": _book_label(book),
                "filename": filename, "source_sha256": sha,
                "dataset_id": book.get("dataset_id"),
                "status": "COMPLETE",
            }
            registered_sha.add(sha)
    # Additional already-published sources: expose domain metadata when
    # available; never turn a RECEIVED upload into a published book.
    active = ROOT / "data/unified/active.json"
    try:
        active_data = json.loads(active.read_text(encoding="utf8"))
        manifest_rel = active_data.get("manifest")
        manifest_path = (ROOT / manifest_rel).resolve()
        if not manifest_path.is_relative_to((ROOT / "data/unified").resolve()):
            raise ValueError("Manifest outside unified KB")
        manifest = json.loads(manifest_path.read_text(encoding="utf8"))
        data_root = datasets_root()
        for item in manifest.get("files", []):
            sha = str(item.get("sha") or "")
            dsid = str(item.get("dataset_id") or "")
            if not _SHA.fullmatch(sha) or sha in registered_sha or dsid != "ds-" + sha[:16]:
                continue
            source_path = data_root / dsid / "dataset.json"
            if not source_path.is_file():
                continue
            data = json.loads(source_path.read_text(encoding="utf8"))
            if data.get("source_sha256") != sha or data.get("dataset_id") != dsid:
                continue
            meta = data.get("metadata") or {}
            if not isinstance(meta, dict):
                meta = {}
            filename = str(data.get("source_filename") or "")
            explicit_subject = item.get("subject") or meta.get("subject") or data.get("subject")
            subject = str(explicit_subject or _title_subject(filename)).strip()
            grade = meta.get("grade", data.get("grade"))
            if grade is None:
                match = _NUMBER.search(Path(filename).stem.replace("-", " ").replace("_", " "))
                grade = int(match.group(1)) if match else None
            volume = meta.get("volume", data.get("volume"))
            if isinstance(grade, str) and grade.isdecimal():
                grade = int(grade)
            if isinstance(volume, str) and volume.isdecimal():
                volume = int(volume)
            if volume is None:
                match = _VOLUME.search(Path(filename).stem.replace("-", " ").replace("_", " "))
                volume = int(match.group(1)) if match else 1
            if not isinstance(grade, int) or not 1 <= grade <= 12:
                # Published documents without a supported grade remain
                # discoverable, but cannot be used to invent a grade quiz.
                domain = str(explicit_subject or "Tài liệu chưa phân loại").strip()
                key = _slug(domain)
                if key:
                    unscoped[(key, sha)] = {
                        "id": key, "label": domain, "dataset_id": dsid,
                        "source_filename": filename,
                    }
                continue
            if not isinstance(volume, int) or not 1 <= volume <= 9:
                continue
            key = _slug(subject)
            if key:
                listed[(key, grade, volume, sha)] = {
                    "subject_id": key, "subject": subject,
                    "series": str(meta.get("series") or ""),
                    "grade": grade, "volume": volume,
                    "label": _book_label({"source_filename": filename}),
                    "filename": filename, "source_sha256": sha,
                    "dataset_id": dsid, "status": "COMPLETE",
                }
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        # The registered catalogue remains available if the active manifest
        # is temporarily unreadable; it is never replaced by upload filenames.
        pass

    subjects: dict[str, dict] = {}
    for book in listed.values():
        sid = book["subject_id"]
        subject = subjects.setdefault(sid, {"id": sid, "label": book["subject"], "grades": []})
        grade = next((g for g in subject["grades"] if g["grade"] == book["grade"]), None)
        if grade is None:
            grade = {"grade": book["grade"], "books": []}
            subject["grades"].append(grade)
        grade["books"].append({
            "volume": book["volume"], "label": book["label"],
            "source_filename": book["filename"], "dataset_id": book["dataset_id"],
            "source_sha256": book["source_sha256"],
        })
    for entry in unscoped.values():
        subject = subjects.setdefault(entry["id"], {
            "id": entry["id"], "label": entry["label"], "grades": [],
        })
        subject.setdefault("unscoped_documents", []).append({
            "dataset_id": entry["dataset_id"],
            "source_filename": entry["source_filename"],
        })
    for subject in subjects.values():
        subject["grades"].sort(key=lambda g: g["grade"])
        for grade in subject["grades"]:
            grade["books"].sort(key=lambda book: (book["volume"], book["label"]))
    return {"subjects": sorted(subjects.values(), key=lambda s: s["label"].casefold())}


def selected_book(subject_id: str | None, grade: int, volume: int, dataset_id: str | None = None) -> dict:
    choices = [
        (subject, book)
        for subject in inventory()["subjects"]
        for group in subject["grades"] if group["grade"] == grade
        for book in group["books"] if book["volume"] == volume
        if (subject_id is None or subject["id"] == subject_id)
        and (dataset_id is None or book["dataset_id"] == dataset_id)
    ]
    if len(choices) != 1:
        raise ValueError("Không có đúng một tài liệu đã đăng ký cho mảng/lớp/sách đã chọn.")
    subject, book = choices[0]
    return {**book, "subject_id": subject["id"], "subject": subject["label"],
            "grade": grade, "volume": volume}
