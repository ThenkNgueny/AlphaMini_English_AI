"""Pipeline fingerprint — Phase 11.6.

Mục đích: phát hiện khi code pipeline (extraction → clean → structure →
NLP → ontology → upload Fuseki → RAG → link) thay đổi — để dedup không
trả về cache cũ sau khi đã sửa bug hoặc nâng cấp thuật toán.

Quy tắc:
    - Mỗi module pipeline khai báo `__version__` (string, bất kỳ format).
    - Nếu module không có `__version__` thì dùng fallback: hash theo
      (file mtime_ns, file size) — đủ để phân biệt "chưa đụng" vs "đã sửa".
    - fingerprint = SHA-256 của canonical string ghép các phiên bản.

Các module được tính (theo thứ tự canonical):
    - src.canonical.service
    - src.structure.heading_detector
    - src.structure.class_router
    - src.mapping.entity_extractor
    - src.mapping.linking
    - src.mapping.triple_builder
    - src.ontology.loader
    - src.kb.page_provenance
    - src.kb.pipeline

Lưu ý: mọi module trong PIPELINE_MODULES phải khai báo `__version__` tường minh.
Module thiếu `__version__` sẽ fallback sang mtime — chỉ cần lưu file là đổi
fingerprint, khiến cache miss và sinh canonical folder mới.

Lưu ý: hàm này KHÔNG import module nặng (rdflib, paddleocr). Chỉ inspect
`__version__` attribute và file path. Fallback khi attribute không tồn tại
là `unreadable` — vẫn tạo fingerprint hợp lệ (chỉ kém uniqueness).
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

# Thứ tự canonical — thay đổi thứ tự SẼ đổi fingerprint. Đây là intentional
# để phát hiện khi ai đó reorder import.
PIPELINE_MODULES: tuple[str, ...] = (
    "src.canonical.service",
    "src.structure.heading_detector",
    "src.structure.class_router",
    "src.structure.shape_requirements",
    "src.structure.orphan_classification",
    "src.mapping.entity_extractor",
    "src.mapping.linking",
    "src.mapping.triple_builder",
    "src.mapping.link_builder",
    "src.ontology.loader",
    "src.ontology.constraints",
    "src.kb.book_identity",
    "src.kb.page_provenance",
    "src.kb.pipeline",
    "src.ingestion.dataset_identity",
    "src.ingestion.models",
    "src.ingestion.cleaning",
    "src.ingestion.readers",
    "src.ingestion.page_classification",
    "src.ingestion.page_cache",
    "src.ingestion.page_processing",
    "src.ingestion.layout_regions",
    "src.ingestion.content_taxonomy",
    "src.ingestion.vocabulary_evidence",
    "src.ingestion.vocabulary_gate",
    "src.ingestion.english_filter",
    "src.ingestion.ocr_backend",
    "src.ingestion.canonical_pipeline",
)

#: Extra module-level constants that are part of the pipeline identity.
#:
#: A constant such as ``PIPELINE_VERSION`` is bumped when the canonical
#: *contract* changes, but it lives *next to* ``__version__`` rather than
#: replacing it.  A module token therefore has to carry both, or a
#: contract change would leave the dedup fingerprint untouched and an
#: upload of the same PDF would be deduplicated against a job that ran
#: under the previous contract.
PIPELINE_CONSTANTS: dict[str, tuple[str, ...]] = {
    "src.ingestion.models": ("PIPELINE_VERSION", "SCHEMA_VERSION"),
    "src.ingestion.cleaning": ("TEXT_CLEANING_VERSION",),
}


#: Modules that expose a zero-argument identity function describing the
#: module's decision rules.
#:
#: A module's ``__version__`` only moves when a developer remembers to
#: bump it.  A *threshold* can be retuned without touching the version,
#: and then the canonical cache invalidates (the thresholds live in the
#: canonical configuration) while the web dedup fingerprint stays put —
#: the web layer then short-circuits to a job whose canonical was
#: produced under the old rule.
#:
#: Naming the identity function here makes both axes read the *same*
#: source of truth, so they cannot drift apart.
PIPELINE_IDENTITY: dict[str, str] = {
    "src.ingestion.page_classification": "classifier_identity",
}


def _module_version_token(name: str) -> str:
    """Trả về token dạng 'module@version' hoặc 'module@file:<mtime>:<size>'.

    Không raise nếu module không tồn tại / lỗi import — trả về token
    'module@error:<type>' để fingerprint vẫn ổn định.

    Test override: gắn attribute `__version__` vào module để giả lập
    version mới (vd `src.canonical.pipeline.__version__ = "9.9.9"`).
    """
    try:
        mod = sys.modules.get(name)
        if mod is None:
            import importlib
            mod = importlib.import_module(name)
        parts: list[str] = []
        version = getattr(mod, "__version__", None)
        if version:
            parts.append(str(version))
        # The constants declared for this module are part of its identity
        # as well: ``PIPELINE_VERSION`` moves when the canonical contract
        # changes, and that change must reach the fingerprint.
        for constant in PIPELINE_CONSTANTS.get(name, ()):  # noqa: B009
            value = getattr(mod, constant, None)
            if value is not None:
                parts.append(f"{constant}={value}")
        # The identity function — when the module has one — describes the
        # decision rules *as they are right now*, thresholds included.
        # It is the same dict the canonical cache key is built from, so
        # the two cache layers cannot disagree about what "the current
        # rules" means.
        identity_name = PIPELINE_IDENTITY.get(name)
        if identity_name:
            identity = getattr(mod, identity_name, None)
            if callable(identity):
                try:
                    identity_payload = identity()
                except Exception:  # noqa: BLE001
                    identity_payload = None
                if identity_payload is not None:
                    parts.append(
                        f"identity={json.dumps(identity_payload, sort_keys=True, default=str)}"
                    )
        if parts:
            return f"{name}@" + ",".join(parts)
        # Fallback: file path + mtime + size
        file = getattr(mod, "__file__", None)
        if file:
            p = Path(file)
            try:
                st = p.stat()
                return f"{name}@file:{st.st_mtime_ns}:{st.st_size}"
            except OSError:
                pass
        return f"{name}@unknown"
    except Exception as exc:  # noqa: BLE001
        return f"{name}@error:{type(exc).__name__}"


def compute_pipeline_fingerprint() -> str:
    """Tính pipeline fingerprint — SHA-256 hex 16 chars."""
    tokens = [_module_version_token(n) for n in PIPELINE_MODULES]
    canonical = "|".join(tokens)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


# Legacy marker cho data migrate từ v1. Các job cũ có pipeline_fingerprint
# NULL, không đủ info để verify — KHÔNG được coi là cache hit.
LEGACY_FINGERPRINT = "legacy-v1"


__all__ = [
    "PIPELINE_MODULES",
    "compute_pipeline_fingerprint",
    "LEGACY_FINGERPRINT",
]
