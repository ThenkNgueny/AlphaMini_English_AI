"""Global Success source inventory with stable SHA physical Dataset identity.

Grades 1-5 retain their eight original physical PDF sources. Grades 6-12
are optional extensions of the SAME GlobalSuccess series, never fabricated
before an actual PDF exists. A new grade may be partially available. Uploads
are SHA-registered only after physical Dataset ingestion succeeds.

No PDF/Dataset is copied, rehashed to another ID, silently merged, or moved.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path

__version__ = "1.2.0"

BASELINE_VOLUMES = {1: (1,), 2: (1,), 3: (1, 2), 4: (1, 2), 5: (1, 2)}
EXTENSION_VOLUMES = {6: (1, 2), **{grade: (1,) for grade in range(7, 13)}}
ALL_VOLUMES = {**BASELINE_VOLUMES, **EXTENSION_VOLUMES}


def _ascii(value: str) -> str:
    name = unicodedata.normalize("NFKD", value.lower())
    return "".join(ch for ch in name if not unicodedata.combining(ch)).replace("đ", "d")


def grade_volume(filename: str) -> tuple[int, int] | None:
    name = _ascii(Path(filename).stem)
    if "test" in name or "3-trang" in name:
        return None
    # School uploads may prefix the official title with "SGK". Retain
    # anchoring at the beginning and require Global Success for grades 6-12.
    match = re.search(r"^(?:sgk[-_ ]+)?tieng[-_ ]?anh[-_ ]*(\d+)\b", name)
    if not match:
        return None
    grade = int(match.group(1))
    if grade not in ALL_VOLUMES:
        return None
    # Every extension must explicitly identify the series so an unrelated
    # high-school English textbook never enters GlobalSuccess by accident.
    if grade in EXTENSION_VOLUMES and not re.search(
        r"global[-_ ]*success", name
    ):
        return None
    # An explicit unsupported volume must fail closed, not become volume 1.
    named_volume = re.search(r"(?:tap|volume|vol)[-_ ]*(\d+)\b", name)
    if named_volume and int(named_volume.group(1)) not in (1, 2):
        return None
    found = re.search(r"(?:tap|volume|vol)[-_ ]*([12])\b", name)
    volume = int(found.group(1)) if found else 1
    # Grades 7-12 have one book, not a missing Volume 2.
    # Explicitly named incompatible volumes must fail closed.
    if volume not in ALL_VOLUMES[grade]:
        return None
    return grade, volume


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _registry_path(datasets_root: Path) -> Path:
    return datasets_root.parent / "collections" / "source_registry.json"


def register_uploaded_source(
    original_filename: str,
    stored_path: str | Path,
    *,
    datasets_root: str | Path = "data/datasets",
    registry_path: str | Path | None = None,
) -> dict:
    """Register a verified, already-ingested grade 6-12 PDF by its original name.

    Atomic registry update; not called for incomplete or failed Dataset
    writes. The registry references the existing upload blob and NEVER
    creates a second copy of the PDF or physical Dataset.
    """
    scope = grade_volume(original_filename)
    if scope is None or scope[0] not in EXTENSION_VOLUMES:
        raise ValueError("Only explicitly named Global Success grade 6-12 PDFs may be registered")
    source = Path(stored_path).resolve(strict=True)
    if source.suffix.lower() != ".pdf":
        raise ValueError("Registered source must be a PDF")
    root = Path(datasets_root)
    sha = sha256_file(source)
    ds_id = "ds-" + sha[:16]
    ds_path = root / ds_id / "dataset.json"
    if not ds_path.is_file():
        raise ValueError("The original SHA Dataset must be written before registration")
    dataset = json.loads(ds_path.read_text(encoding="utf-8"))
    if dataset.get("source_sha256") != sha or dataset.get("dataset_id") != ds_id:
        raise ValueError("Dataset PK does not match the uploaded PDF SHA")
    registry = Path(registry_path) if registry_path else _registry_path(root)
    payload = {"schema_version": 1, "series": "GlobalSuccess", "sources": []}
    if registry.is_file():
        payload = json.loads(registry.read_text(encoding="utf-8"))
        if payload.get("series") != "GlobalSuccess":
            raise ValueError("Unexpected source registry format")
    existing = list(payload.get("sources", []))
    for item in existing:
        if item["sha256"] == sha:
            if tuple(item["grade_volume"]) != scope:
                raise ValueError("One PDF SHA cannot belong to two grade-volume slots")
            return item
        if tuple(item["grade_volume"]) == scope:
            raise ValueError("Different PDF SHA for an already registered grade-volume slot")
    entry = {
        "source_filename": Path(original_filename).name,
        "source_path": str(source),
        "sha256": sha,
        "grade_volume": list(scope),
        "dataset_id": ds_id,
    }
    payload["sources"] = existing + [entry]
    registry.parent.mkdir(parents=True, exist_ok=True)
    tmp = registry.with_suffix(".json.pending")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, registry)
    return entry


def _source_candidates(
    source_root: Path, registry: Path, datasets_root: Path,
) -> list[tuple[Path, str]]:
    """Only *physical* PDFs, when available; Dataset JSON is the runtime source.

    A missing old upload blob is not a missing textbook after its SHA Dataset
    is committed. A present but tampered blob is never silently accepted.
    """
    candidates = [(p, p.name) for p in sorted(source_root.glob("*.pdf"))]
    if registry.is_file():
        payload = json.loads(registry.read_text(encoding="utf-8"))
        if payload.get("series") != "GlobalSuccess":
            raise ValueError("Source registry must describe GlobalSuccess")
        for item in payload.get("sources", []):
            filename = str(item["source_filename"])
            scope = grade_volume(filename)
            if (scope is None or scope[0] not in EXTENSION_VOLUMES
                    or list(scope) != item.get("grade_volume")):
                raise ValueError("Registry contains an invalid grade 6-12 source")
            sha = str(item.get("sha256", "")).lower()
            path = Path(item["source_path"])
            dataset_path = datasets_root / ("ds-" + sha[:16]) / "dataset.json"
            if not re.fullmatch(r"[a-f0-9]{64}", sha) or not dataset_path.is_file():
                raise ValueError(f"Registered dataset absent or invalid: {filename}")
            dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
            if (dataset.get("source_sha256") != sha
                    or grade_volume(str(dataset.get("source_filename"))) != scope
                    or dataset.get("dataset_id") != "ds-" + sha[:16]):
                raise ValueError(f"Registered source identity changed: {filename}")
            if path.is_file():
                if sha256_file(path) != sha:
                    raise ValueError(f"Registered source absent or changed: {filename}")
                candidates.append((path, filename))
            # Otherwise its verified Dataset is sufficient. No fake PDF is made.
    return candidates


def build_collections(
    source_root: str | Path = "TaiLieu",
    datasets_root: str | Path = "data/datasets",
    *,
    registry_path: str | Path | None = None,
) -> dict:
    """Immutable source-SHA catalogue from committed Dataset JSON, not PDFs.

    Works if TaiLieu has been moved/deleted, and if registered grade 6-12
    upload blobs were archived. A physically *present* original is still
    verified against its SHA and page count, so tampering fails closed.

    A new, not-yet-ingested local PDF appears as NOT_INGESTED only while
    physically available; ingesting new files still uses the Upload pipeline.
    The older source_path is descriptive metadata and may no longer exist.
    """
    src = Path(source_root)
    # Simulate an archived/deleted TaiLieu without moving user-owned files.
    if str(source_root) == "TaiLieu":
        src = Path(os.getenv("ALPHAMINI_SOURCE_PDF_ROOT", "TaiLieu"))
    root = Path(datasets_root)
    if not root.is_dir():
        raise FileNotFoundError("The committed Dataset root must exist")
    if src.exists() and not src.is_dir():
        raise ValueError("source_root exists but is not a directory")
    registered = Path(registry_path) if registry_path else _registry_path(root)
    # Physical Dataset directory can also contain historical samples and OCR
    # pilots (e.g. a 38-page Grade 6 excerpt). They are NOT official books
    # and must not replace the 16 curated full-volume datasets after TaiLieu
    # is removed. Pin only SHA + grade/volume, never a local PDF path.
    official_path = root.parent / "collections" / "official_sources.json"
    official: dict[str, dict] | None = None
    if official_path.is_file():
        payload = json.loads(official_path.read_text(encoding="utf-8"))
        if payload.get("schema_version") != 1 or payload.get("series") != "GlobalSuccess":
            raise ValueError("Invalid official Dataset source inventory")
        official = {}
        slots = set()
        for item in payload.get("sources", []):
            sha = str(item.get("source_sha256", "")).lower()
            slot = (item.get("grade"), item.get("volume"))
            if (not re.fullmatch(r"[0-9a-f]{64}", sha) or
                    grade_volume(str(item.get("source_filename", ""))) != slot or
                    item.get("dataset_id") != f"ds-{sha[:16]}"):
                raise ValueError("Invalid official Dataset source identity")
            if sha in official or slot in slots:
                raise ValueError("Duplicate source identity or grade/volume slot")
            slots.add(slot)
            official[sha] = item
    existing: dict[str, dict] = {}
    for path in root.glob("ds-*/dataset.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        sha = str(data.get("source_sha256", "")).lower()
        if not re.fullmatch(r"[a-f0-9]{64}", sha):
            raise ValueError(f"Invalid Dataset physical SHA: {path}")
        if official is not None and sha not in official:
            # Keep historical pilot datasets intact but outside live scope.
            continue
        if official is not None and data.get("source_filename") != official[sha]["source_filename"]:
            raise ValueError(f"Official source filename differs from Dataset: {path}")
        if sha in existing:
            raise ValueError(f"duplicate physical dataset for SHA {sha}")
        if (data.get("dataset_id") != f"ds-{sha[:16]}"
                or path.parent.name != data["dataset_id"]):
            raise ValueError(f"wrong source dataset identity in {path}")
        existing[sha] = data
    if official is not None and set(existing) != set(official):
        raise ValueError("Official source inventory and committed Dataset SHA differ")

    # Registry keeps the human-readable original name even if its physical
    # blob was archived. Its scope must agree with the stored Dataset.
    registry_names: dict[str, str] = {}
    if registered.is_file():
        for item in json.loads(registered.read_text("utf-8")).get("sources", []):
            registry_names[str(item["sha256"]).lower()] = str(item["source_filename"])
    # Registry supplies the original uploaded path when it still exists; it
    # does not own the Dataset and can never discard an already ingested book.
    candidates = _source_candidates(src, registered, root)
    by_sha: dict[str, tuple[Path, str]] = {}
    for path, filename in candidates:
        scope = grade_volume(filename)
        if scope is None:
            continue
        sha = sha256_file(path)
        if official is not None and sha not in official:
            # Do not let unapproved/historical PDFs displace a verified slot.
            continue
        prior = by_sha.get(sha)
        if prior is not None:
            if grade_volume(prior[1]) != scope:
                raise ValueError(f"one PDF SHA used for different book slots: {path}")
            continue
        by_sha[sha] = (path, filename)

    # Include all verified Dataset metadata, even with zero PDF files.
    for sha, data in existing.items():
        filename = registry_names.get(sha) or str(data.get("source_filename") or "")
        if grade_volume(filename) is None:
            continue  # Historical test datasets are not official textbooks.
        if sha not in by_sha:
            physical = src / filename
            by_sha[sha] = (physical, filename)

    collections: dict[int, dict] = {
        grade: {"collection_id": f"gs-grade-{grade}", "grade": grade,
                "series": "GlobalSuccess", "children": []}
        for grade in BASELINE_VOLUMES
    }
    seen_slots: dict[tuple[int, int], str] = {}
    for sha, (source, filename) in by_sha.items():
        scope = grade_volume(filename)
        if scope is None:
            continue
        grade, volume = scope
        if scope in seen_slots and seen_slots[scope] != sha:
            raise ValueError(f"duplicate grade/volume source: {scope}")
        seen_slots[scope] = sha
        current = existing.get(sha)
        present = source.is_file()
        if current:
            if grade_volume(str(current.get("source_filename"))) != scope:
                raise ValueError(f"Dataset source grade/volume disagrees with {filename}")
            total = current.get("total_pages")
            if not isinstance(total, int) or total <= 0:
                raise ValueError(f"Dataset missing verified total_pages: {filename}")
        else:
            total = None
        if present:
            # Physical verification is for audit/ingestion, never required by
            # the source-backed QA runtime when the originals are archived.
            if sha256_file(source) != sha:
                raise ValueError(f"Registered source absent or changed: {filename}")
            import pymupdf
            with pymupdf.open(str(source)) as pdf:
                original_pages = len(pdf)
            if total is not None and total != original_pages:
                raise ValueError(f"Dataset PDF page count changed: {filename}")
            total = original_pages
        if total is None:
            raise ValueError(f"Source has no PDF and no committed Dataset: {filename}")
        page_list = current.get("pages", []) if current else []
        page_numbers = [int(p["page_number"]) for p in page_list]
        if len(page_numbers) != len(set(page_numbers)):
            raise ValueError(f"Duplicate physical PDF page in Dataset: {filename}")
        if any(p < 1 or p > total for p in page_numbers):
            raise ValueError(f"out-of-range page in {filename}")
        pages = sorted(page_numbers)
        missing = sorted(set(range(1, total + 1)) - set(pages))
        group = collections.setdefault(grade, {
            "collection_id": f"gs-grade-{grade}", "grade": grade,
            "series": "GlobalSuccess", "children": [],
        })
        group["children"].append({
            "source_filename": filename,
            "source_path": str(source),
            "source_pdf_available": present,
            "source_sha256": sha,
            "dataset_id": f"ds-{sha[:16]}",
            "volume": volume,
            "pdf_total_pages": total,
            "processed_pages": pages,
            "missing_pages": missing,
            "status": "COMPLETE" if not missing else (
                "PARTIAL" if pages else "NOT_INGESTED"),
            "physical_dataset_path": str(root / f"ds-{sha[:16]}"),
            "physical_dataset_present": current is not None,
        })
    for grade, volumes in BASELINE_VOLUMES.items():
        if sorted(c["volume"] for c in collections[grade]["children"]) != list(volumes):
            raise ValueError(f"baseline Grade {grade} expected volumes {list(volumes)}")
    for grade, group in sorted(collections.items()):
        children = sorted(group["children"], key=lambda x: x["volume"])
        unsplit_extension = (
            grade in EXTENSION_VOLUMES and len(children) == 1
            and children[0]["volume"] == 1
            and not re.search(
                r"(?:tap|volume|vol)[-_ ]*\d+\b",
                _ascii(children[0]["source_filename"]),
            )
        )
        expected = (1,) if unsplit_extension else ALL_VOLUMES[grade]
        if any(x["volume"] not in expected for x in children):
            raise ValueError(f"unsupported volume in Grade {grade}")
        group["children"] = children
        group["expected_volumes"] = list(expected)
        group["source_format"] = (
            "unsplit_full_book" if unsplit_extension else "split_volumes"
        ) if grade in EXTENSION_VOLUMES else "legacy_baseline"
        group["missing_volumes"] = [v for v in expected
                                    if v not in {x["volume"] for x in children}]
        group["status"] = (
            "COMPLETE" if not group["missing_volumes"] and
                          all(x["status"] == "COMPLETE" for x in children)
            else "PARTIAL" if any(x["processed_pages"] for x in children)
            else "NOT_INGESTED"
        )
    return {
        "schema_version": "3.1", "type": "grade_collection_catalogue",
        "series": "GlobalSuccess",
        "physical_dataset_identity": "sha256_pdf_bytes",
        "one_pdf_one_physical_dataset": True,
        "collections": [collections[g] for g in sorted(collections)],
    }


# Runtime-only catalogue cache. Strict ingestion/audit callers continue using
# build_collections() directly. Revalidate on any ordinary file/registry change
# or after a short maximum lifetime, and never cache failed validations.
from threading import RLock
from time import monotonic
from copy import deepcopy

_runtime_catalogue_lock = RLock()
_runtime_catalogue_state = None


def _runtime_catalogue_fingerprint():
    src = Path(os.getenv("ALPHAMINI_SOURCE_PDF_ROOT", "TaiLieu")).resolve()
    root = Path("data/datasets").resolve()
    registry = _registry_path(root)
    official = root.parent / "collections" / "official_sources.json"
    paths = {registry, official, *root.glob("ds-*/dataset.json"), *src.glob("*.pdf")}
    if registry.is_file():
        payload = json.loads(registry.read_text("utf8"))
        for item in payload.get("sources", []):
            paths.add(Path(item["source_path"]).resolve())
    def version(p):
        try:
            st = p.stat()
            return (str(p), st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        except FileNotFoundError:
            return (str(p), None, None, None)
    return (str(src), str(root), tuple(version(p) for p in sorted(paths,key=str)))


def runtime_collections() -> dict:
    """Share validated metadata across live QA/RAG, never mutable QA state."""
    global _runtime_catalogue_state
    with _runtime_catalogue_lock:
        fingerprint = _runtime_catalogue_fingerprint()
        previous = _runtime_catalogue_state
        if previous and previous[0] == fingerprint and monotonic()-previous[1]<60:
            return deepcopy(previous[2])
        catalogue = build_collections()
        if _runtime_catalogue_fingerprint() != fingerprint:
            raise RuntimeError("Source inventory changed during validation; retry")
        _runtime_catalogue_state = (fingerprint, monotonic(), catalogue)
        return deepcopy(catalogue)


def write_collections(catalogue: dict, output_root: str | Path = "data/collections") -> list[Path]:
    """Write only logical manifests; never move/copy/rewrite physical Datasets."""
    root = Path(output_root)
    destinations = []
    for grade in catalogue["collections"]:
        target = root / grade["collection_id"] / "manifest.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        data = {**grade, "schema_version": catalogue["schema_version"],
                "type": "grade_collection", "source_identity_rule": "sha256_pdf_bytes"}
        serial = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        if target.exists() and target.read_text(encoding="utf-8") == serial:
            destinations.append(target)
            continue
        tmp = target.with_suffix(".json.pending")
        tmp.write_text(serial, encoding="utf-8")
        os.replace(tmp, target)
        destinations.append(target)
    return destinations
