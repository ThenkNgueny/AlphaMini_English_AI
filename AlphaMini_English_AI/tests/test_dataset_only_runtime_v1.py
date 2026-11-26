"""Production runtime must work when the entire TaiLieu/ directory is gone.

These tests set ALPHAMINI_SOURCE_PDF_ROOT to a nonexistent path and forbid
opening any original PDFs. They never rename, delete or mutate the real
TaiLieu, Canonical JSON, Fuseki graphs or E5 indices.
"""
from __future__ import annotations

from pathlib import Path
from hashlib import sha256
import json
import tempfile
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.ingestion.grade_collections import build_collections
from src.web.app import app
from src.web import db as webdb


def test_12_grades_16_books_survive_without_any_source_pdf(monkeypatch, tmp_path):
    missing = tmp_path / "deleted-TaiLieu"
    assert not missing.exists()
    monkeypatch.setenv("ALPHAMINI_SOURCE_PDF_ROOT", str(missing))
    with patch("pymupdf.open", side_effect=AssertionError("QA must not open PDF")):
        catalogue = build_collections()
    books = [book for group in catalogue["collections"] for book in group["children"]]
    assert len(catalogue["collections"]) == 12
    assert len(books) == 16
    assert sum(len(book["processed_pages"]) for book in books) == 1624
    assert all(book["physical_dataset_present"] and not book["missing_pages"]
               and not book["source_pdf_available"] for book in books)
    official = json.loads(Path("data/collections/official_sources.json").read_text("utf8"))
    assert {row["source_sha256"] for row in official["sources"]} == {
        row["source_sha256"] for row in books
    }


def test_chat_titles_rag_status_and_source_citations_without_pdf(monkeypatch, tmp_path):
    missing = tmp_path / "already-deleted-pdf-folder"
    monkeypatch.setenv("ALPHAMINI_SOURCE_PDF_ROOT", str(missing))
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "chat-sources.db")
    with patch("pymupdf.open", side_effect=AssertionError("Chat must not open PDF")):
        with TestClient(app) as client:
            assert client.get("/health").status_code == 200
            assert client.get("/api/rag/status").status_code == 200
            response = client.post("/api/chat", json={
                "question": "Tên Unit 7 của 12 lớp là gì?",
                "kb_enabled": True, "rag_enabled": False,
                "ollama_enabled": False,
            })
            assert response.status_code == 200
            data = response.json()
            rows = data["rows"]
            assert len(rows) == 12
            assert {int(row["grade"]) for row in rows} == set(range(1, 13))
            assert all(row.get("graph") and row.get("block") and row.get("page")
                       for row in rows)
            assert data["intent"] == "LIST_UNITS"


def test_e5_finds_registered_source_without_pdf(monkeypatch, tmp_path):
    monkeypatch.setenv("ALPHAMINI_SOURCE_PDF_ROOT", str(tmp_path / "absent"))
    from src.rag.kb_service import KBBackedRagService
    from src.rag.e5_embedder import E5SmallEmbedder
    with patch("pymupdf.open", side_effect=AssertionError("RAG must not open PDF")):
        hits = KBBackedRagService(embedder=E5SmallEmbedder()).search(
            "go green", grade=6, volume=2, unit=11, top_k=3
        )
    assert hits and all(hit.grade == 6 and hit.volume == 2
                        and hit.unit == 11 for hit in hits)


def test_missing_official_json_or_wrong_source_sha_fails_closed(tmp_path):
    from src.ingestion.grade_collections import build_collections
    fake = tmp_path / "datasets" / ("ds-" + "a"*16)
    fake.mkdir(parents=True)
    (fake / "dataset.json").write_text(json.dumps({
        "dataset_id": "ds-" + "a"*16,
        "source_sha256": "a"*64,
        "source_filename": "Tieng-anh-3-Global-Success-Tap-1.pdf",
        "total_pages": 1,
        "pages": [{"page_number": 1, "blocks": []}],
    }), "utf8")
    locked = tmp_path / "collections" / "official_sources.json"
    locked.parent.mkdir()
    locked.write_text(json.dumps({
        "schema_version": 1, "series": "GlobalSuccess",
        "sources": [{
            "grade": 3, "volume": 1,
            "source_sha256": "b"*64,
            "dataset_id": "ds-" + "b"*16,
            "source_filename": "Tieng-anh-3-Global-Success-Tap-1.pdf"
        }]
    }), "utf8")
    import pytest
    with pytest.raises(ValueError, match="Official source inventory"):
        build_collections(source_root=tmp_path/"missing",
                          datasets_root=tmp_path/"datasets")
