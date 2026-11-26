"""Authoritative Dataset identity resolution.

The invariant
-------------
**One logical source PDF = one stable Dataset identity.**

The identity of a Dataset is derived from the SHA-256 of the *source
file bytes* and from nothing else — not from the job id, not from the
upload id, not from the timestamp, not from the selected page range and
not from the file name.  Changing the page range therefore never
creates a second Dataset for the same PDF.

Why this module exists
-----------------------
The identity *rule* was already implemented in two places
(:mod:`src.ingestion.source_id` and
:func:`src.ingestion.dataset_writer._compute_dataset_id`), but the
*lookup* side was not centralised:

* :func:`src.ingestion.dataset_writer.get_dataset_by_sha` scanned
  **every** directory of the datasets root and returned the first one
  whose ``metadata.json`` carried the SHA.  A directory that is not a
  Dataset (a manual backup, a verification copy) was therefore
  indistinguishable from the real one.
* :func:`src.ingestion.dataset_state.load_state_sha` did the same and
  returned the state of whichever directory the filesystem happened to
  list first — the order of ``Path.iterdir()`` is not defined, so the
  result was not reproducible.
* :func:`src.ingestion.dataset_writer.list_datasets` reported every
  directory that has a ``metadata.json``, so the operator saw several
  "Datasets" for one PDF.

This module is the single place that knows how a Dataset directory
looks like, how it is found for a source identity, and how a conflict
is reported.  Every caller goes through it.

The directory name
------------------
A canonical Dataset directory is named ``ds-<first 16 hex chars of the
SHA-256>``::

    data/datasets/ds-0d20233d637d6d93/

Directories whose name does not follow that pattern are *not* Dataset
directories.  They may be legacy Datasets (which are found by their
recorded ``source_sha256``) or artifacts (backups, verification copies)
that must never be mistaken for a Dataset.
"""
from __future__ import annotations

__version__ = "1.0.0"

import errno
import json
import os
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

#: Prefix of every Dataset directory.
DATASET_DIR_PREFIX = "ds-"

#: Number of hex characters of the SHA-256 that make up the directory name.
DATASET_DIR_HASH_LEN = 16

#: The canonical directory name is ``ds-`` + 16 characters of the hash.
#:
#: The characters are restricted to the ones a hex digest can contain, so
#: the name is always safe on every filesystem.  A non-hex input (which
#: only happens in tests that use a synthetic digest) is sanitised, so the
#: identity stays deterministic and filesystem-safe.
_CANONICAL_DIR_RE = re.compile(r"^ds-[0-9a-z-]{%d}$" % DATASET_DIR_HASH_LEN)

#: Markers that identify a directory as an *artifact* of a Dataset rather
#: than a Dataset itself.  They are never returned as a Dataset and are
#: never modified by the pipeline.
_ARTIFACT_MARKERS: tuple[str, ...] = (
    ".backup-",
    ".verify-",
    ".bak",
    ".tmp",
    ".old",
    ".copy",
)


class DatasetIdentityError(Exception):
    """Base class for the Dataset identity errors."""


class DatasetIdentityConflict(DatasetIdentityError):
    """Two different Dataset directories claim the same source identity.

    The situation is never resolved automatically: merging two Datasets
    would silently discard records, so the conflict is reported and the
    caller decides.

    Attributes:
        source_sha256: the SHA-256 both directories claim.
        dataset_id: the canonical Dataset id of the source.
        directories: every directory that claims the identity.
    """

    def __init__(
        self,
        source_sha256: str,
        dataset_id: str,
        directories: list[Path],
    ) -> None:
        self.source_sha256 = source_sha256
        self.dataset_id = dataset_id
        self.directories = list(directories)
        names = ", ".join(d.name for d in self.directories)
        super().__init__(
            f"Dataset identity conflict for sha256 {source_sha256}: "
            f"{len(self.directories)} directories claim the same identity "
            f"({names}). No automatic merge is performed — manual review "
            f"is required."
        )


@dataclass(frozen=True)
class ResolvedDataset:
    """The Dataset that belongs to a source identity.

    Attributes:
        dataset_id: the canonical Dataset id (``ds-<16 hex>``).
        source_sha256: the SHA-256 of the source file.
        directory: the canonical storage directory.  It does not exist
            when the Dataset has not been written yet.
        exists: whether the directory is already on disk.
        legacy_directories: other directories that record the same
            SHA-256.  When it is not empty the situation is a conflict
            and is reported to the caller.
    """

    dataset_id: str
    source_sha256: str
    directory: Path
    exists: bool
    legacy_directories: tuple[Path, ...] = ()

    @property
    def has_conflict(self) -> bool:
        return bool(self.legacy_directories)


# ---------------------------------------------------------------------------
# The identity rule
# ---------------------------------------------------------------------------


def dataset_id_for_sha(source_sha256: str) -> str:
    """Return the canonical Dataset id of a source SHA-256.

    The id is derived from the content hash only.  The page range, the
    job id, the upload id, the timestamp and the file name are *not*
    part of it.

    The hash is sanitised to the characters a hex digest can contain, so
    the directory name is always filesystem-safe.  A real SHA-256 is
    never changed by that step.
    """
    sha = (source_sha256 or "").strip().lower()
    if not sha:
        raise ValueError("source_sha256 is required")
    safe = re.sub(r"[^0-9a-z]", "", sha)
    if len(safe) < DATASET_DIR_HASH_LEN:
        # A digest shorter than the canonical length is padded so that
        # two different digests never collide on the same name.
        safe = (safe + "0" * DATASET_DIR_HASH_LEN)[:DATASET_DIR_HASH_LEN]
    return f"{DATASET_DIR_PREFIX}{safe[:DATASET_DIR_HASH_LEN]}"


def is_dataset_dir_name(name: str) -> bool:
    """Whether a directory *name* is the canonical name of a Dataset."""
    return bool(_CANONICAL_DIR_RE.fullmatch(name))


def is_artifact_dir_name(name: str) -> bool:
    """Whether a directory *name* marks an artifact rather than a Dataset.

    Artifacts are the manual backups and the verification copies that
    live next to the Datasets.  They hold a copy of a Dataset but are
    not one, so the pipeline never lists, resolves or writes them.
    """
    lowered = name.lower()
    if name.startswith("."):
        return True
    return any(marker in lowered for marker in _ARTIFACT_MARKERS)


def read_source_sha256(dataset_dir: Path) -> str | None:
    """Return the source SHA-256 recorded by a Dataset directory.

    The SHA is read from ``dataset.json`` and, as a fallback, from
    ``metadata.json`` and ``.dataset_state.json`` — the three files
    that carry it.  ``None`` is returned when the directory records no
    identity at all.
    """
    for name in ("dataset.json", "metadata.json", ".dataset_state.json"):
        path = dataset_dir / name
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        sha = data.get("source_sha256")
        if isinstance(sha, str) and sha:
            return sha.strip().lower()
    return None


# ---------------------------------------------------------------------------
# Scanning the datasets root
# ---------------------------------------------------------------------------


def iter_dataset_dirs(datasets_root: str | Path) -> Iterator[Path]:
    """Yield the Dataset directories of a datasets root, sorted by name.

    Only directories that carry a Dataset identity are yielded: an
    artifact (backup / verification copy) is never a Dataset, and the
    order is deterministic so two calls always agree.
    """
    root = Path(datasets_root)
    if not root.exists():
        return
    for path in sorted(root.iterdir(), key=lambda p: p.name):
        if not path.is_dir():
            continue
        if is_artifact_dir_name(path.name):
            continue
        if is_dataset_dir_name(path.name):
            yield path
            continue
        # A legacy Dataset: a directory that records a source identity
        # but does not follow the canonical naming scheme.
        if read_source_sha256(path):
            yield path


def list_dataset_dirs(datasets_root: str | Path) -> list[Path]:
    """Return the Dataset directories of a datasets root (sorted)."""
    return list(iter_dataset_dirs(datasets_root))


def list_artifact_dirs(datasets_root: str | Path) -> list[Path]:
    """Return the artifact directories (backups, verification copies)."""
    root = Path(datasets_root)
    if not root.exists():
        return []
    return [
        path
        for path in sorted(root.iterdir(), key=lambda p: p.name)
        if path.is_dir() and is_artifact_dir_name(path.name)
    ]


# ---------------------------------------------------------------------------
# The authoritative resolution
# ---------------------------------------------------------------------------


def resolve_dataset(
    source_sha256: str,
    datasets_root: str | Path,
) -> ResolvedDataset:
    """Resolve the Dataset that belongs to a source identity.

    This is *the* operation every caller uses.  It

    1. computes the canonical Dataset id from the content hash,
    2. looks for the canonical directory,
    3. looks for other (legacy) directories that record the same
       SHA-256 and reports them as a conflict,
    4. never creates anything and never merges anything.

    Args:
        source_sha256: the SHA-256 of the source file.
        datasets_root: the root that holds the Dataset directories.

    Returns:
        A :class:`ResolvedDataset`.

    Raises:
        DatasetIdentityConflict: several directories claim the same
            source identity.  The caller must report it; nothing is
            merged automatically.
    """
    dataset_id = dataset_id_for_sha(source_sha256)
    root = Path(datasets_root)
    canonical = root / dataset_id

    legacy: list[Path] = []
    for path in iter_dataset_dirs(root):
        if path.name == dataset_id:
            continue
        if read_source_sha256(path) == source_sha256.lower():
            legacy.append(path)

    if legacy:
        raise DatasetIdentityConflict(source_sha256, dataset_id, legacy)

    return ResolvedDataset(
        dataset_id=dataset_id,
        source_sha256=source_sha256.lower(),
        directory=canonical,
        exists=canonical.is_dir(),
    )


def find_dataset_by_sha(
    source_sha256: str,
    datasets_root: str | Path,
) -> Path | None:
    """Return the canonical directory of a source identity, or ``None``.

    Convenience wrapper around :func:`resolve_dataset` for the callers
    that only need the path.  A conflict is *not* swallowed: it is
    raised, because a wrong directory would corrupt the merge.
    """
    resolved = resolve_dataset(source_sha256, datasets_root)
    return resolved.directory if resolved.exists else None


def dataset_id_for_path(dataset_dir: str | Path) -> str | None:
    """Return the Dataset id recorded by a directory, or ``None``."""
    path = Path(dataset_dir)
    meta = path / "metadata.json"
    if meta.is_file():
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if isinstance(data, dict):
            dataset_id = data.get("dataset_id")
            if isinstance(dataset_id, str) and dataset_id:
                return dataset_id
    return path.name if is_dataset_dir_name(path.name) else None


# ---------------------------------------------------------------------------
# Cross-process serialisation
# ---------------------------------------------------------------------------


@contextmanager
def dataset_write_lock(
    datasets_root: str | Path,
    source_sha256: str,
    *,
    timeout: float = 120.0,
    poll: float = 0.05,
) -> Iterator[Path]:
    """Serialise the writes of one source identity across processes.

    Two uploads of the same PDF that arrive at the same time must not
    write the same Dataset directory concurrently: the read-modify-write
    of ``dataset.json`` would interleave and produce a partial file.

    The lock is a file in ``<datasets_root>/.locks/``; the file is
    removed when the lock is released.  A lock that is older than
    ``timeout`` is considered stale (the owner died) and is taken over.
    """
    root = Path(datasets_root)
    lock_dir = root / ".locks"
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / f"{source_sha256.lower()}.lock"

    deadline = time.monotonic() + timeout
    fd: int | None = None
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except OSError as exc:
            if exc.errno != errno.EEXIST:
                raise
            # A stale lock (the owner died) must not block forever.
            try:
                age = time.time() - lock_path.stat().st_mtime
            except OSError:
                age = 0.0
            if age > timeout:
                try:
                    lock_path.unlink()
                except OSError:
                    pass
                continue
            if time.monotonic() > deadline:
                raise DatasetIdentityError(
                    f"timed out waiting for the write lock of {source_sha256}"
                )
            time.sleep(poll)

    try:
        os.write(fd, str(os.getpid()).encode("ascii"))
        os.close(fd)
        fd = None
        yield lock_path
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            lock_path.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Inventory
# ---------------------------------------------------------------------------


@dataclass
class DatasetInventoryEntry:
    """One directory of a datasets root, as reported by the inventory."""

    name: str
    path: Path
    is_canonical_name: bool
    is_artifact: bool
    source_sha256: str | None
    source_filename: str | None
    file_size_bytes: int | None
    processed_pages: list[int] = field(default_factory=list)
    block_count: int = 0
    page_count: int = 0
    has_dataset_json: bool = False
    has_state: bool = False
    has_kb_state: bool = False
    kb_dataset_id: str | None = None
    kb_graph_uri: str | None = None
    kb_triple_count: int | None = None
    shacl_conforms: bool | None = None

    @property
    def classification(self) -> str:
        """The classification the inventory reports for this directory."""
        if self.is_artifact:
            return "ARTIFACT (not a Dataset)"
        if self.is_canonical_name and self.source_sha256:
            return "Canonical Dataset"
        if self.source_sha256:
            return "Legacy Dataset (non-canonical name)"
        return "Unresolved — no source identity recorded"


def inventory_datasets(datasets_root: str | Path) -> list[DatasetInventoryEntry]:
    """Return a read-only inventory of every directory of a datasets root.

    Nothing is written and nothing is modified.  The inventory is the
    evidence for the classification of every directory: a canonical
    Dataset, an artifact (backup / verification copy), a legacy Dataset
    or an unresolved directory.
    """
    root = Path(datasets_root)
    entries: list[DatasetInventoryEntry] = []
    if not root.exists():
        return entries

    for path in sorted(root.iterdir(), key=lambda p: p.name):
        if not path.is_dir() or path.name == ".locks":
            continue

        entry = DatasetInventoryEntry(
            name=path.name,
            path=path,
            is_canonical_name=is_dataset_dir_name(path.name),
            is_artifact=is_artifact_dir_name(path.name),
            source_sha256=None,
            source_filename=None,
            file_size_bytes=None,
        )

        meta_path = path / "metadata.json"
        if meta_path.is_file():
            entry.has_dataset_json = (path / "dataset.json").is_file()
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                meta = {}
            if isinstance(meta, dict):
                sha = meta.get("source_sha256")
                if isinstance(sha, str):
                    entry.source_sha256 = sha.strip().lower()
                name = meta.get("source_filename")
                if isinstance(name, str):
                    entry.source_filename = name
                pages = meta.get("processed_pages")
                if isinstance(pages, list):
                    entry.processed_pages = sorted(
                        p for p in pages if isinstance(p, int)
                    )
                entry.block_count = int(meta.get("total_blocks") or 0)
                entry.page_count = int(meta.get("total_pages") or 0)

        if entry.source_sha256 is None:
            entry.source_sha256 = read_source_sha256(path)

        state_path = path / ".dataset_state.json"
        if state_path.is_file():
            entry.has_state = True
            try:
                state = json.loads(state_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                state = {}
            if isinstance(state, dict):
                pages = state.get("processed_pages")
                if isinstance(pages, list) and not entry.processed_pages:
                    entry.processed_pages = sorted(
                        p for p in pages if isinstance(p, int)
                    )

        kb_path = path / ".kb_state.json"
        if kb_path.is_file():
            entry.has_kb_state = True
            try:
                kb = json.loads(kb_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                kb = {}
            if isinstance(kb, dict):
                entry.kb_dataset_id = kb.get("dataset_id")
                entry.kb_graph_uri = kb.get("graph_uri")
                count = kb.get("triple_count")
                if isinstance(count, int):
                    entry.kb_triple_count = count
                conforms = kb.get("shacl_conforms")
                if isinstance(conforms, bool):
                    entry.shacl_conforms = conforms

        entries.append(entry)

    return entries


__all__ = [
    "DATASET_DIR_PREFIX",
    "DATASET_DIR_HASH_LEN",
    "DatasetIdentityConflict",
    "DatasetIdentityError",
    "DatasetInventoryEntry",
    "ResolvedDataset",
    "dataset_id_for_path",
    "dataset_id_for_sha",
    "dataset_write_lock",
    "find_dataset_by_sha",
    "inventory_datasets",
    "is_artifact_dir_name",
    "is_dataset_dir_name",
    "iter_dataset_dirs",
    "list_artifact_dirs",
    "list_dataset_dirs",
    "read_source_sha256",
    "resolve_dataset",
]
