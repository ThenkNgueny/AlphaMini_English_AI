"""Mutable, resumable working state kept separate from immutable canonical storage."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


_PAYLOAD_FILES = {
    "book": "book.json",
    "pages": "pages.json",
    "blocks": "blocks.json",
    "validation_report": "validation_report.json",
    "review_queue": "review_queue.json",
}


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def _safe_run_id(source_hash: str, fingerprint: str) -> str:
    return hashlib.sha256(f"{source_hash}:{fingerprint}".encode("utf-8")).hexdigest()[:24]


@dataclass
class WorkingRun:
    path: Path
    source_hash: str
    fingerprint: str
    source_file: Path
    selected_pages: list[int]
    completed_pages: list[int]

    @property
    def pending_pages(self) -> list[int]:
        completed = set(self.completed_pages)
        return [number for number in self.selected_pages if number not in completed]

    def load_payload(self) -> dict:
        payload = {}
        for key, name in _PAYLOAD_FILES.items():
            file_path = self.path / name
            payload[key] = json.loads(file_path.read_text(encoding="utf-8")) if file_path.is_file() else ([] if key not in {"book", "validation_report"} else {})
        return payload

    def checkpoint(self, payload: dict, completed_pages: list[int], *, reason: str = "STOP_REQUESTED") -> None:
        completed = sorted(set(completed_pages))
        if not set(completed).issubset(self.selected_pages):
            raise ValueError("Completed pages must be selected pages")
        for key, name in _PAYLOAD_FILES.items():
            _atomic_write(
                self.path / name,
                json.dumps(payload[key], ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8"),
            )
        self.completed_pages = completed
        _atomic_write(
            self.path / "run_state.json",
            json.dumps(
                {
                    "status": "PARTIAL",
                    "reason": reason,
                    "source_sha256": self.source_hash,
                    "fingerprint": self.fingerprint,
                    "source_file": str(self.source_file),
                    "selected_pages": self.selected_pages,
                    "completed_pages": completed,
                    "pending_pages": self.pending_pages,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                },
                ensure_ascii=False,
                indent=2,
            ).encode("utf-8"),
        )

    def complete(self) -> None:
        _atomic_write(
            self.path / "run_state.json",
            json.dumps(
                {
                    "status": "COMPLETE",
                    "source_sha256": self.source_hash,
                    "fingerprint": self.fingerprint,
                    "source_file": str(self.source_file),
                    "selected_pages": self.selected_pages,
                    "completed_pages": self.selected_pages,
                    "pending_pages": [],
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                },
                ensure_ascii=False,
                indent=2,
            ).encode("utf-8"),
        )


class WorkingRunStore:
    """Stores partial work only; never reads, deletes, or mutates canonical output."""

    def __init__(self, root: Path):
        self.root = Path(root).resolve()

    def open_or_resume(self, source_hash: str, fingerprint: str, source_file: Path, selected_pages: list[int]) -> WorkingRun:
        run_path = self.root / _safe_run_id(source_hash, fingerprint)
        state_path = run_path / "run_state.json"
        if state_path.is_file():
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if state.get("status") == "PARTIAL" and state.get("source_sha256") == source_hash and state.get("fingerprint") == fingerprint and state.get("selected_pages") == selected_pages:
                return WorkingRun(run_path, source_hash, fingerprint, source_file, selected_pages, state.get("completed_pages", []))
        run_path.mkdir(parents=True, exist_ok=True)
        return WorkingRun(run_path, source_hash, fingerprint, source_file, selected_pages, [])

    def discard_for_other_source(self, source_hash: str) -> list[Path]:
        if not self.root.is_dir():
            return []
        removed = []
        for candidate in self.root.iterdir():
            state_path = candidate / "run_state.json"
            if not candidate.is_dir() or not state_path.is_file():
                continue
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if state.get("source_sha256") != source_hash and state.get("status") == "PARTIAL":
                shutil.rmtree(candidate)
                removed.append(candidate)
        return removed
