"""Safely retire duplicate, inactive RAG unit indices after canonical E5 sync.

Only recognised legacy derived index directories are archived, SHA-verified and
removed; model weights, canonical E5/all-units, KB, RDF and PDF are NEVER touched.

Usage:
  python -m scripts.archive_legacy_rag_indices         # dry-run
  python -m scripts.archive_legacy_rag_indices --apply # archive then remove
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
from zipfile import ZIP_DEFLATED, ZipFile

from src.rag.kb_adapter import KBDataReader

ROOT = Path("data/rag/kb")
BACKUP = Path(".runtime/embedding/archive/rag-legacy-indices.zip")
REPORT = Path("data/reports/rag/e5-legacy-archive.json")
_EXPECTED = {"manifest.json", "chunks.jsonl", "vectors.jsonl", "hybrid.sqlite"}


def analyze(root: Path = ROOT):
    reader = KBDataReader()
    registered = []
    for grade in range(1, 13):
        for volume in (1, 2):
            try:
                source = reader.registered_source(grade, volume)
            except ValueError:
                continue
            registered.append(source)
            index = root / source.dataset_id / "e5" / "all-units" / "manifest.json"
            if not index.is_file():
                raise RuntimeError(f"Canonical E5 index missing: {index}")
            manifest = json.loads(index.read_text(encoding="utf8"))
            if (manifest.get("embedder") != "E5SmallEmbedder"
                    or manifest.get("dim") != 384
                    or manifest.get("source_sha256") != source.source_sha256
                    or manifest.get("unit") is not None
                    or manifest.get("index_version") != 3):
                raise RuntimeError(f"Canonical E5 index mismatch: {index}")
    if not registered:
        raise RuntimeError("No registered KB Dataset for E5, refuse archive")
    legacy = []
    for path in sorted(root.rglob("manifest.json")):
        folder = path.parent
        if folder.name == "all-units" and folder.parent.name == "e5":
            continue
        files = {f.name for f in folder.iterdir() if f.is_file()}
        if files != _EXPECTED or any(f.is_dir() for f in folder.iterdir()):
            raise RuntimeError(f"Unknown index contents; do not delete: {folder}")
        info = json.loads(path.read_text(encoding="utf8"))
        if (info.get("embedder") not in ("HashBagEmbedder", "E5SmallEmbedder")
                or info.get("unit") is None
                or (folder.name != f"unit-{info['unit']:02d}")
                or not (info.get("dataset_id") == folder.parent.name
                        or (folder.parent.name == "e5"
                            and info.get("dataset_id") == folder.parent.parent.name))):
            raise RuntimeError(f"Unrecognised legacy index: {folder}")
        # Never remove an active whole-book index or anything outside data/rag/kb.
        if not folder.resolve().is_relative_to(root.resolve()):
            raise RuntimeError(f"Outside RAG index root: {folder}")
        legacy.append(folder)
    return registered, legacy


def archive(*, apply: bool = False, root: Path = ROOT, backup: Path = BACKUP):
    registered, legacy = analyze(root)
    report = {
        "registered_e5_books": len(registered),
        "active_model": "E5SmallEmbedder",
        "active_layout": "e5/all-units",
        "legacy_folders": [str(folder) for folder in legacy],
        "legacy_count": len(legacy),
        "backup": str(backup),
        "status": "DRY_RUN" if not apply else "ARCHIVED",
    }
    if apply and legacy:
        if backup.exists():
            raise RuntimeError(f"Archive already exists; refusing overwrite: {backup}")
        backup.parent.mkdir(parents=True, exist_ok=True)
        tmp = backup.with_suffix(".zip.tmp")
        written = {}
        try:
            with ZipFile(tmp, "w", compression=ZIP_DEFLATED) as z:
                for folder in legacy:
                    for f in sorted(folder.iterdir()):
                        name = f.relative_to(root).as_posix()
                        data = f.read_bytes()
                        z.writestr(name, data)
                        written[name] = sha256(data).hexdigest()
                z.writestr("archive-manifest.json", json.dumps(written, indent=2))
            with ZipFile(tmp) as z:
                if z.testzip() is not None:
                    raise RuntimeError("Archive CRC integrity validation failed")
                for name, digest in written.items():
                    if sha256(z.read(name)).hexdigest() != digest:
                        raise RuntimeError(f"Archive SHA mismatch: {name}")
            tmp.replace(backup)
            # Bytes are now verified and stored in a single ignored project-local ZIP.
            for folder in legacy:
                shutil.rmtree(folder)
        finally:
            tmp.unlink(missing_ok=True)
        report["files_archived"] = len(written)
        report["archive_sha256"] = sha256(backup.read_bytes()).hexdigest()
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    archive(apply=args.apply)


if __name__ == "__main__":
    main()
