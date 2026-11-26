"""Deterministic project acceptance on a fresh, isolated in-memory Fuseki.

Two evidence chains run without touching production:
  A) Tiny selectable-text PDF -> REST upload -> real canonical -> Dataset
     -> RDF/SHACL -> disposable Fuseki -> source SPARQL readback.
  B) Official PDF -> REST upload -> verified existing SHA/canonical/Dataset
     -> validated full RDF -> SAME disposable Fuseki -> Chat KB/RAG API
     (and E5 retrieval against the SAME original source SHA).

Chain B REUSES precomputed OCR/canonical; it does not re-OCR the large book.
Do not confuse this with a fresh full-book re-ingestion acceptance.

Run: .venv/Scripts/python.exe -m scripts.acceptance_e2e_isolated
Requires local Java 21 + Apache Jena Fuseki jar, E5 weights, and a read-only
copy of Grade 3 volume 1 source. Never target production port 3030 for writes.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
from unittest.mock import patch

from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from src.ingestion.canonical_pipeline import InputCanonicalPipeline
from src.ingestion.dataset_writer import read_dataset, write_dataset
from src.ingestion.grade_collections import build_collections
from src.kb.fuseki_client import FusekiClient
from src.kb.pipeline import run_pipeline
from src.kb.staging_guard import require_isolated_staging
from src.kb.sync_state import KB_BUILD_VERSION, compute_dataset_fingerprint, compute_kb_version
from src.web.app import app
from src.web import db as webdb, upload_store

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "data/reports/acceptance/e2e_isolated_v1.json"
DATASET_NAME = "AlphaminiTestAcceptance"


class NeverOCR:
    fingerprint = {"backend": "acceptance-native-text-only", "version": 1}

    def recognize(self, *_args, **_kwargs):
        raise AssertionError("Native PDF fixture must not invoke OCR")


def make_fixture_pdf(path: Path) -> None:
    """Small, VALID PDF with selectable English text, no downloaded generator."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=595, height=842)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({
            NameObject("/F1"): writer._add_object(font)
        })
    })
    lines = [
        "Unit 1 My School. Vocabulary red blue yellow green.",
        "The red pencil and the blue book are in the classroom.",
        "Hello students. This is an English classroom sentence.",
    ] * 15
    safe = [text.replace("(", "").replace(")", "") for text in lines]
    stream = DecodedStreamObject()
    stream.set_data(("BT /F1 11 Tf 35 795 Td 13 TL "
                     + " ".join(f"({line}) Tj T*" for line in safe)
                     + " ET").encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    with path.open("wb") as out:
        writer.write(out)


def _jar() -> Path:
    override = os.getenv("ALPHAMINI_TEST_FUSEKI_JAR")
    options = [
        Path(override) if override else ROOT.parent / "apache-jena-fuseki-6.1.0" / "fuseki-server.jar",
    ]
    for candidate in options:
        if candidate.is_file() and candidate.name == "fuseki-server.jar":
            return candidate.resolve()
    raise FileNotFoundError(
        "Missing test Fuseki jar; set ALPHAMINI_TEST_FUSEKI_JAR to fuseki-server.jar"
    )


@contextmanager
def temporary_fuseki(tmp: Path):
    """Child JVM only; bounded port, ephemeral in-memory DB, verified ownership."""
    jar = _jar()
    # On Windows, the Oracle 'javapath/java.exe' shim can spawn a child JVM
    # and return, orphaning a test process that holds the temporary log open.
    # Prefer the ACTUAL Java 21 binary so Popen owns the correct lifetime.
    jdk21 = Path(r"C:\Program Files\Java\jdk-21\bin\java.exe")
    java = str(jdk21) if jdk21.is_file() else shutil.which("java")
    if not java:
        raise RuntimeError("Java required for isolated Fuseki acceptance")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    if port in (3030, 8000, 11434):
        raise RuntimeError("Refuse port reserved by production services")
    url = f"http://127.0.0.1:{port}"
    output = tmp / "isolated-fuseki.log"
    # The installed Fuseki distribution contains production "run/configuration"
    # and TDB2 files. NEVER start another JVM from that working directory:
    # it will try to lock the live production database. Isolate all Fuseki
    # home/base/run folders in this temporary acceptance workspace.
    fuseki_base = tmp / "fuseki-runtime"
    fuseki_base.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ)
    env["FUSEKI_BASE"] = str(fuseki_base)
    env["FUSEKI_RUN"] = str(fuseki_base)
    env["FUSEKI_HOME"] = str(jar.parent)
    with output.open("w", encoding="utf8") as log:
        proc = subprocess.Popen([
            java, "-Xmx768m", "-jar", str(jar), "--localhost",
            "--mem", "--update", "--ping", "--port", str(port),
            "/" + DATASET_NAME,
        ], cwd=str(tmp), env=env, stdout=log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            client = FusekiClient(endpoint=url, dataset=DATASET_NAME, timeout=20)
            for _ in range(70):
                if proc.poll() is not None:
                    break
                try:
                    if client.ping():
                        break
                except Exception:
                    pass
                time.sleep(0.5)
            else:
                raise RuntimeError("Disposable Fuseki startup timeout")
            if not client.ping():
                tail = output.read_text(encoding="utf8", errors="replace")[-1700:]
                raise RuntimeError("Disposable Fuseki exited before readiness: " + tail)
            inventory = client.query("SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }")
            if inventory["results"]["bindings"]:
                raise RuntimeError("Disposable Fuseki is unexpectedly nonempty")
            if client.query("ASK { ?s ?p ?o }").get("boolean"):
                raise RuntimeError("Disposable Fuseki default graph is not empty")
            yield client
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)


def _upload(client: TestClient, pdf: Path, filename: str | None = None) -> dict:
    with pdf.open("rb") as handle:
        response = client.post("/api/upload", files={
            "file": (filename or pdf.name, handle, "application/pdf")
        })
    if response.status_code != 200:
        raise AssertionError(f"Upload HTTP {response.status_code}: {response.text[:350]}")
    result = response.json()
    if result["sha256"] != sha256(pdf.read_bytes()).hexdigest():
        raise AssertionError("Upload stored the wrong PDF identity")
    return result


def _assert_source_readback(client: FusekiClient, graph_uri: str,
                            block_uris: dict[str, str]) -> int:
    from rdflib import URIRef
    count = client.count_triples(graph_uri)
    if count < len(block_uris):
        raise AssertionError("RDF source readback too small")
    # The legacy provenance builder encodes block identity in its stable IRI
    # (not in the optional ex:sourceBlockId literal of the v3 builder).
    # Validate exact generated SourceBlock IRI plus required source label.
    sample_uri = next(iter(block_uris.values()))
    query = (
        "PREFIX ex: <https://alphamini.edu.vn/ontology#> "
        f"ASK {{ GRAPH <{graph_uri}> {{ "
        f"<{sample_uri}> a ex:SourceBlock ; ex:labelEn ?label . }} }}"
    )
    if not client.query(query).get("boolean"):
        raise AssertionError("Stable SourceBlock IRI/label lost in RDF readback")
    return count


def run() -> dict:
    workdir = ROOT / ".runtime/acceptance"
    workdir.mkdir(parents=True, exist_ok=True)
    report = {
        "schema": 1, "run_utc": datetime.now(timezone.utc).isoformat(),
        "fuseki_production_touched": False,
        "mode": "DISPOSABLE_FUSEKI_ONLY",
        "fresh_pdf_ocr": "NOT_APPLICABLE_SELECTABLE_TEXT",
        "large_original_book_ocr": "REUSED_EXISTING_VERIFIED_DATASET",
        "gates": {},
        "status": "FAILED",
    }
    try:
        with tempfile.TemporaryDirectory(
            prefix="acceptance-", dir=workdir, ignore_cleanup_errors=True
        ) as t:
            tmp = Path(t)
            mini = tmp / "Tieng-anh-3-Global-Success-Tap-1-test.pdf"
            make_fixture_pdf(mini)
            collections = build_collections()["collections"]
            book = next(s for g in collections if g["grade"] == 3
                        for s in g["children"] if s["volume"] == 1)
            original = ROOT / "TaiLieu" / book["source_filename"]
            if not original.is_file():
                # This E2E verifies HTTP upload of a real registered source.
                # Use the preserved canonical copy if TaiLieu was archived.
                original = (ROOT / "data/canonical" /
                            ("s-" + book["source_sha256"][:32]) /
                            "sources/original.pdf")
            if not original.is_file():
                raise FileNotFoundError(
                    "No physical source PDF retained for the upload acceptance "
                    "test. Normal KB/QA/RAG do not require it: " + str(original))
            original_sha = sha256(original.read_bytes()).hexdigest()
            if original_sha != book["source_sha256"]:
                raise RuntimeError("Source PDF SHA differs from registered KB book")
            report["original_source_sha256"] = original_sha

            old_db = webdb.DEFAULT_DB_PATH
            webdb.DEFAULT_DB_PATH = tmp / "web-acceptance.db"
            try:
                # Actual Upload API; only its asynchronous scheduling is paused
                # and replaced by deterministic pipeline execution below.
                with (patch.object(upload_store, "UPLOAD_ROOT", tmp / "uploads"),
                      patch("src.web.routes_upload.ingest_runner.schedule",
                            return_value=True)):
                    with TestClient(app) as http:
                        first = _upload(http, mini)
                        second = _upload(http, original, book["source_filename"])
                report["gates"]["http_upload"] = {
                    "status": "PASS", "fixture_sha256": first["sha256"],
                    "registered_sha256": second["sha256"],
                    "note": "background scheduling intercepted; ingestion invoked explicitly",
                }
            finally:
                webdb.DEFAULT_DB_PATH = old_db

            ingested = InputCanonicalPipeline(ocr_backend=NeverOCR()).process(
                mini, output_root=tmp / "canonical"
            )
            if ingested.book.get("status") != "SUCCESS" or not ingested.pages:
                raise AssertionError("Fresh PDF ingestion did not succeed")
            dsid, dsroot, _ = write_dataset(
                mini, ingested.pages, ingested.book, datasets_root=tmp / "datasets"
            )
            dataset = read_dataset(dsroot)
            if len(dataset["pages"]) != 1 or not dataset["pages"][0]["blocks"]:
                raise AssertionError("Canonical -> physical Dataset lost blocks")
            report["gates"]["fresh_canonical_dataset"] = {
                "status": "PASS", "dataset_id": dsid,
                "page_count": len(dataset["pages"]),
                "block_count": len(dataset["pages"][0]["blocks"]),
            }

            kb = run_pipeline(
                dataset["pages"][0]["blocks"], pdf_filename=mini.name,
                total_pages=1, dry_run=True, run_shacl=True
            )
            if not kb["shacl_report"]["conforms"] or len(kb["graph"]) < 1:
                raise AssertionError("RDF/SHACL failed")
            source_ids = [b["block_id"] for b in dataset["pages"][0]["blocks"]]
            if not all(block in kb["provenance"].block_uri_by_id
                       for block in source_ids):
                raise AssertionError("RDF lacks exact source provenance")
            report["gates"]["rdf_shacl"] = {
                "status": "PASS", "triples": len(kb["graph"]),
                "violations": kb["shacl_report"]["violation_count"],
            }

            # Verify registered original source from SHA, never copy upload
            # fixture over an official Dataset or re-OCR a large textbook.
            official_dir = ROOT / "data/datasets" / book["dataset_id"]
            official_json = json.loads((official_dir / "dataset.json").read_text("utf8"))
            if official_json["source_sha256"] != original_sha:
                raise AssertionError("Official Dataset SHA mismatch")
            source_dir = ROOT / "data/rdf/v3/sources" / original_sha
            ttl = source_dir / "source.ttl"
            state = json.loads((source_dir / "state.json").read_text("utf8"))
            if (not ttl.is_file() or state.get("shacl_conforms") is not True
                    or state.get("dataset_sha256") !=
                    sha256((official_dir / "dataset.json").read_bytes()).hexdigest()):
                raise AssertionError("Existing full-book RDF is missing or stale")

            with temporary_fuseki(tmp) as isolated:
                url = isolated.endpoint
                staging = f"urn:alphamini:test:staging:{first['sha256']}"
                fingerprint = compute_dataset_fingerprint(dataset)
                require_isolated_staging(
                    endpoint=url, dataset=DATASET_NAME,
                    production_endpoint="http://127.0.0.1:3030",
                    production_dataset="AlphaminiEnglishAi",
                    graph_uri=staging, existing_graphs=[],
                    kb_version=compute_kb_version(fingerprint),
                    rollback_ready=True, shacl_conforms=True,
                    semantic_validated=True,
                )
                isolated.upload_turtle(kb["graph"].serialize(format="turtle"),
                                       graph=staging, replace=True)
                count = _assert_source_readback(
                    isolated, staging, kb["provenance"].block_uri_by_id
                )
                # A second upload into a DISPOSABLE server only, retaining the
                # production-shaped graph URI for the real QA/SPARQL compiler.
                official_graph = "urn:alphamini:kb-v3:source:" + original_sha
                isolated.upload_turtle(ttl.read_text("utf8"),
                                       graph=official_graph, replace=True)
                official_count = isolated.count_triples(official_graph)
                if official_count != int(state.get("rdf_triples") or 0):
                    raise AssertionError("Full source RDF readback count differs")
                report["gates"]["isolated_fuseki"] = {
                    "status": "PASS", "ephemeral_endpoint": url,
                    "staging_triples": count,
                    "registered_source_triples": official_count,
                }

                # Actual read-only QA on the disposable server with registered
                # source SHA. This is the KB side of the HTTP Chat pipeline.
                from src.question_answering.service import ConversationContext
                from src.question_answering.semantic_qa_v3 import SourceBackedV3QA
                from src.question_answering.grade_collection_scope import build_v3_graph_index
                from src.web.qa_backend_v3 import QASelection
                from src.web import routes_chat
                context = ConversationContext()
                qa = SourceBackedV3QA(fuseki_client=isolated, context=context)
                qa._index = build_v3_graph_index(build_collections())
                q = 'Từ "red" xuất hiện ở các Unit nào trong lớp 3 tập 1?'
                direct = qa.ask(q)
                if direct.error or not direct.rows:
                    raise AssertionError("Isolated SPARQL QA did not return source rows")
                source_rows = [r for r in direct.rows if r.get("graph")]
                if (not source_rows or any(r["graph"] != official_graph
                                           for r in source_rows)):
                    raise AssertionError(
                        f"QA source graph mismatch: {set(str(r.get('graph')) for r in direct.rows)}"
                    )
                report["gates"]["isolated_kb_qa"] = {
                    "status": "PASS", "intent": direct.intent.intent,
                    "rows": len(direct.rows),
                }

                # RAG reads the exact same original PDF's SHA-bound E5 index.
                from src.rag.e5_embedder import E5SmallEmbedder
                from src.rag.kb_service import KBBackedRagService
                rag = KBBackedRagService(embedder=E5SmallEmbedder())
                hits = rag.search("Colours red and yellow", grade=3,
                                  volume=1, unit=9, top_k=3)
                if not hits or any(x.source_sha256 != original_sha for x in hits):
                    raise AssertionError("RAG did not retrieve same-source E5 evidence")
                report["gates"]["rag_same_source"] = {
                    "status": "PASS", "model": "E5SmallEmbedder",
                    "hits": len(hits),
                }

                with (patch.object(webdb, "DEFAULT_DB_PATH", tmp / "chat-acceptance.db"),
                      patch.object(routes_chat, "create_web_qa",
                          lambda ctx, **kwargs: QASelection(
                              service=_qa_with_context(isolated, ctx),
                              backend="v3_isolated_test", dataset=DATASET_NAME
                          ))):
                    with TestClient(app) as http:
                        response = http.post("/api/chat", json={
                            "question": q, "kb_enabled": True,
                            "rag_enabled": True, "ollama_enabled": False,
                        })
                data = response.json()
                evidence = data.get("evidence") or []
                rows = data.get("rows") or []
                if (response.status_code != 200 or data.get("error")
                        or not rows or not evidence or not data.get("answer_text")):
                    raise AssertionError(
                        f"Chat API source-anchored acceptance failed: "
                        f"HTTP={response.status_code}; {str(data)[:300]}"
                    )
                report["gates"]["http_chat_kb_rag"] = {
                    "status": "PASS", "http_status": response.status_code,
                    "source_mode": data.get("source_mode"),
                    "intent": data.get("intent"), "kb_rows": len(rows),
                    "evidence": len(evidence),
                    "rag_telemetry": (data.get("rag_telemetry") or {}).get("status"),
                }
                report["status"] = "PASS"
        return report
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        return report
    finally:
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf8")
        print("E2E_ACCEPTANCE", report["status"], REPORT, flush=True)
        for key, value in report["gates"].items():
            print("GATE", key, value.get("status"), flush=True)
        if "error" in report:
            print("ERROR", report["error"], flush=True)


def _qa_with_context(isolated: FusekiClient, context):
    from src.question_answering.semantic_qa_v3 import SourceBackedV3QA
    from src.question_answering.grade_collection_scope import build_v3_graph_index
    qa = SourceBackedV3QA(fuseki_client=isolated, context=context)
    qa._index = build_v3_graph_index(build_collections())
    return qa


if __name__ == "__main__":
    state = run()
    raise SystemExit(0 if state["status"] == "PASS" else 1)
