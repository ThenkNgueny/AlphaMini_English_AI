"""Read-only routing of Web NLP QA to the validated v3 source graphs.

The previous Chat endpoint read only the legacy catalogue and web-upload
graph table. Those do not include the eight Grade 1-5 SHA-256 Dataset graphs.
This adapter queries the ONE project Dataset /AlphaminiEnglishAi on Fuseki :3030.
It refuses to say 'no data' if the migrated v3 graph is not available.

ALPHAMINI_QA_BACKEND:
  auto (default): use v3 when present; fail explicitly if v3 is unavailable
  v3: require verified v3 source graphs in the primary Dataset
  legacy: disabled to avoid silently reading a second graph mapping
No writes to production Fuseki occur here.
"""
from __future__ import annotations

import os
from urllib.parse import urlsplit
from dataclasses import dataclass

from src.ingestion.grade_collections import runtime_collections
from src.kb.fuseki_client import FusekiClient
from src.kb.publication_guard import PRODUCTION_DATASET
from src.question_answering.grade_collection_scope import build_v3_graph_index
from src.question_answering.service import ConversationContext, QAService
from src.question_answering.semantic_qa_v3 import SourceBackedV3QA


@dataclass(frozen=True)
class QASelection:
    service: QAService
    backend: str
    dataset: str


def create_web_qa(
    context: ConversationContext,
    *,
    legacy_graphs: list[str] | None = None,
) -> QASelection:
    mode = os.environ.get("ALPHAMINI_QA_BACKEND", "auto").strip().lower()
    if mode not in {"auto", "v3", "legacy"}:
        raise ValueError("ALPHAMINI_QA_BACKEND must be auto/v3/legacy")
    if mode == "legacy":
        raise RuntimeError(
            "Legacy QA is disabled: Chat NLP must query only /AlphaminiEnglishAi."
        )

    endpoint = os.environ.get("ALPHAMINI_QA_V3_URL", "http://127.0.0.1:3030")
    # Always use the one project Dataset. The obsolete
    # ALPHAMINI_QA_V3_DATASET variable is intentionally ignored, even if a
    # user's terminal still contains 'AlphaminiTestV3'.
    dataset = PRODUCTION_DATASET
    address = urlsplit(endpoint)
    if (address.scheme != "http" or address.hostname not in
            ("localhost", "127.0.0.1") or address.port != 3030 or
            address.path not in ("", "/") or address.query or address.fragment):
        raise PermissionError(
            "Chat NLP must use the existing local Fuseki http://127.0.0.1:3030 "
            "Dataset /AlphaminiEnglishAi; no 3033 or alternate server allowed."
        )

    catalogue = runtime_collections()
    # Retain strict checks for the historical eight PDF baselines, while
    # optional Grade 6 sources can be uploaded one volume at a time.
    baseline_children = [
        child for group in catalogue["collections"] if group["grade"] <= 5
        for child in group["children"]
    ]
    if len(baseline_children) != 8 or any(
        not child["physical_dataset_present"] or child["missing_pages"]
        for child in baseline_children
    ):
        raise RuntimeError(
            "Bộ nguồn cơ sở lớp 1–5 chưa đầy đủ 8 PDF; QA v3 chưa sẵn sàng."
        )
    idx = build_v3_graph_index(catalogue)
    fc = FusekiClient(endpoint=endpoint, dataset=dataset, timeout=30)
    try:
        if not fc.ping():
            raise RuntimeError("FUSEKI_V3_NOT_RUNNING")
        # Enumerate named graphs without scanning all source triples. The
        # old triple-pattern DISTINCT query could stall the /api/chat/source
        # status poll and cause intermittent 503 under Fuseki load.
        query = "SELECT DISTINCT ?g WHERE { GRAPH ?g {} } LIMIT 400"
        response = fc.query(query)
        present = {x["g"]["value"] for x in response.get("results", {}).get("bindings", [])}
    except Exception as exc:
        raise RuntimeError(
            "QA v3 chưa kết nối được Dataset /AlphaminiEnglishAi trên Fuseki :3030; "
            "không thể coi 0 kết quả của KB cũ là 'không có dữ liệu'. "
            f"Nguyên nhân: {type(exc).__name__}: {exc}"
        ) from exc
    missing = set(idx.dataset_graphs) - present
    required_baseline = {
        graph for graph, books in idx.dataset_books.items()
        if any(book.grade <= 5 for book in books)
    }
    if missing & required_baseline:
        raise RuntimeError(
            f"Fuseki chính thiếu {len(missing & required_baseline)} graph PDF lớp 1–5. "
            "Cần sao chép có sao lưu và xác minh graph vào /AlphaminiEnglishAi."
        )
    # Grade 6 can be ingested but not yet SHACL-validated and published.
    # Do not poison old QA or show it as searchable before verification.
    idx.dataset_graphs = [g for g in idx.dataset_graphs if g in present]
    idx.dataset_books = {g: books for g, books in idx.dataset_books.items() if g in present}
    idx.pages = {g: values for g, values in idx.pages.items() if g in present}
    idx.books = [book for books in idx.dataset_books.values() for book in books]
    if idx.catalogue_graph not in present:
        raise RuntimeError("Fuseki v3 chưa có graph danh mục lớp/tập.")
    service = SourceBackedV3QA(fuseki_client=fc, graphs=[], context=context)
    # The v3 source graph names use SHA-256 rather than legacy kb-vXX URIs.
    service._index = idx
    return QASelection(service=service, backend="v3-read-only", dataset=dataset)
