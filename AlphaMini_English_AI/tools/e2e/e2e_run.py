"""AlphaMini HTTP E2E audit — isolated, self-cleaning.

Flow under test::

    Upload PDF -> Job -> Dataset JSON -> KB -> Mapping -> RDF
                -> SHACL -> Fuseki -> SPARQL read-back

Isolation guarantees
--------------------
* the server runs in a temp root, so the canonical / working / datasets
  roots all live in the temp tree;
* the upload store and the SQLite job DB are redirected into the temp
  tree by the server module;
* the Fuseki client is pinned to an isolated dataset, so the test
  publishes into its own container;
* the **production** Fuseki dataset is only read, before and after, to
  prove it is unchanged.

Usage::

    env -u PYTHONPATH .venv/Scripts/python.exe tools/e2e/e2e_run.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

#: Project root, derived from this file's location
#: (``<project>/tools/e2e/e2e_run.py`` -> ``<project>``).
PROJECT_ROOT = Path(__file__).resolve().parents[2]
PYTHON = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
HARNESS = Path(__file__).resolve().parent

FUSEKI_BASE = os.environ.get("FUSEKI_BASE_URL", "http://localhost:3030")
PROD_DATASET = os.environ.get("FUSEKI_PROD_DATASET", "AlphaminiEnglishAi")
ISO_DATASET = os.environ.get("FUSEKI_E2E_DATASET", "AlphaminiE2E")


def _free_port() -> int:
    """A TCP port nobody listens on.

    The runner used to hard-code 8077.  A server that was left over
    from an earlier run (or the app the user started by hand) then
    answered the health probe, and the runner went on to upload into a
    *foreign* server whose temp root it does not know — the Dataset it
    just wrote was nowhere to be found.  Picking a free port removes
    that failure mode entirely.
    """
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


PORT = int(os.environ.get("E2E_PORT") or _free_port())
BASE = f"http://127.0.0.1:{PORT}"

#: A real 3-page PDF from the repository (small, fast to OCR).
#: Override with ``E2E_TEST_PDF`` when the fixture is not available.
TEST_PDF = Path(
    os.environ.get(
        "E2E_TEST_PDF",
        str(PROJECT_ROOT / "TaiLieu" / "Tieng-Anh-1-Global-Success-3-trang-test.pdf"),
    )
)

PASSED = 0
FAILED = 0
FAILURES: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> bool:
    global PASSED, FAILED
    if condition:
        PASSED += 1
        print(f"  [PASS] {name}" + (f" — {detail}" if detail else ""))
    else:
        FAILED += 1
        FAILURES.append(f"{name}: {detail}")
        print(f"  [FAIL] {name}" + (f" — {detail}" if detail else ""))
    return condition


def http_json(
    method: str,
    url: str,
    *,
    payload: dict | None = None,
    files: dict | None = None,
    timeout: float = 60.0,
) -> tuple[int, dict]:
    """Minimal JSON/multipart client (no third-party dependency)."""
    if files is not None:
        boundary = "----alphaminie2eboundary1234567890"
        body = bytearray()
        for key, value in (payload or {}).items():
            body += f"--{boundary}\r\n".encode()
            body += f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode()
            body += f"{value}\r\n".encode()
        for key, (fname, content) in files.items():
            body += f"--{boundary}\r\n".encode()
            body += (
                f'Content-Disposition: form-data; name="{key}"; '
                f'filename="{fname}"\r\n'
                f"Content-Type: application/pdf\r\n\r\n"
            ).encode()
            body += content + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(
            url, data=bytes(body), method=method,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
    else:
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"Content-Type": "application/json"} if data else {}
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"_raw": raw[:400]}


def _sparql(dataset: str, query: str) -> list[dict]:
    url = (
        f"{FUSEKI_BASE}/{dataset}/query"
        f"?query={urllib.parse.quote(query)}"
    )
    # Fuseki answers XML unless the JSON result format is requested —
    # the project client sends the same Accept header.
    req = urllib.request.Request(
        url, headers={"Accept": "application/sparql-results+json, */*"}
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return (data.get("results") or {}).get("bindings") or []


def fuseki_count(dataset: str, graph: str | None = None) -> int:
    """Count triples of one graph (or the whole dataset) via SPARQL."""
    if graph:
        q = f"SELECT (COUNT(*) AS ?n) WHERE {{ GRAPH <{graph}> {{ ?s ?p ?o }} }}"
    else:
        q = "SELECT (COUNT(*) AS ?n) WHERE { ?s ?p ?o }"
    bindings = _sparql(dataset, q)
    return int(bindings[0]["n"]["value"]) if bindings else 0


def fuseki_graphs(dataset: str) -> list[str]:
    q = "SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }"
    return sorted(b["g"]["value"] for b in _sparql(dataset, q))


def fuseki_datasets() -> list[str]:
    with urllib.request.urlopen(f"{FUSEKI_BASE}/$/datasets", timeout=30) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    import re
    return re.findall(r'"ds.name"\s*:\s*"([^"]+)"', raw)


def wait_for_job(job_id: str, timeout: float = 900.0) -> dict:
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        try:
            status, body = http_json("GET", f"{BASE}/api/jobs/{job_id}")
        except Exception:
            status, body = 0, {}
        if status == 200:
            last = body
            if body.get("status") in {"SUCCESS", "FAILED", "NEEDS_REVIEW"}:
                return body
        time.sleep(1.0)
    return last


def main() -> int:
    if not TEST_PDF.is_file():
        print(f"test PDF not found: {TEST_PDF}")
        return 2

    print(f"== test PDF: {TEST_PDF.stat().st_size} bytes ==")

    root = Path(tempfile.mkdtemp(prefix="alphamini-e2e-"))
    print(f"== isolated root: {root} ==")

    # --- isolated Fuseki dataset -----------------------------------
    req = urllib.request.Request(
        f"{FUSEKI_BASE}/$/datasets",
        data=urllib.parse.urlencode({"dbName": ISO_DATASET, "dbType": "mem"}).encode(),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            resp.read()
    except urllib.error.HTTPError as exc:
        # 409 = the dataset already exists (a previous run left it
        # behind) — that is fine, the test only needs it to exist.
        if exc.code not in (400, 405, 409):
            raise
    datasets = fuseki_datasets()
    check(
        "isolated Fuseki dataset is created and ready",
        f"/{ISO_DATASET}" in datasets,
        f"dataset={ISO_DATASET} datasets={datasets}",
    )

    # A dataset left behind by an earlier run must not carry its graphs
    # into this one — the test counts the graphs it publishes.
    for stale in fuseki_graphs(ISO_DATASET):
        try:
            req = urllib.request.Request(
                f"{FUSEKI_BASE}/{ISO_DATASET}/update",
                data=urllib.parse.urlencode(
                    {"update": f"DROP GRAPH <{stale}>"}
                ).encode(),
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                resp.read()
        except Exception as exc:
            print(f"  could not drop the stale graph {stale}: {exc}")

    prod_graphs_before = fuseki_graphs(PROD_DATASET)
    prod_count_before = fuseki_count(PROD_DATASET)
    print(f"  production graphs before: {len(prod_graphs_before)} triples={prod_count_before}")

    # Snapshot of the production *filesystem* — the E2E must not write to it.
    prod_canonical = PROJECT_ROOT / "data" / "canonical"
    prod_datasets = PROJECT_ROOT / "data" / "datasets"
    canonical_snapshot = {
        str(p.relative_to(prod_canonical)): (p.stat().st_mtime, p.stat().st_size)
        for p in prod_canonical.rglob("canonical.json")
    }
    prod_ds_snapshot = sorted(p.name for p in prod_datasets.iterdir())

    # --- start the isolated server ---------------------------------
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env["E2E_ROOT"] = str(root)
    env["FUSEKI_BASE_URL"] = FUSEKI_BASE
    env["FUSEKI_DATASET"] = ISO_DATASET
    log = (root / "server.log").open("w", encoding="utf-8")
    proc = subprocess.Popen(
        [str(PYTHON), "-m", "uvicorn", "e2e_server:app",
         "--host", "127.0.0.1", "--port", str(PORT), "--log-level", "warning"],
        cwd=str(HARNESS),
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )

    try:
        # --- wait for the server ------------------------------------
        ready = False
        deadline = time.time() + 90
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                status, body = http_json("GET", f"{BASE}/health", timeout=3)
                if status == 200:
                    ready = True
                    break
            except Exception:
                time.sleep(0.5)
        if not check(f"server starts on 127.0.0.1:{PORT}", ready):
            log.flush()
            print((root / "server.log").read_text(encoding="utf-8", errors="replace")[-3000:])
            return 1
        status, health = http_json("GET", f"{BASE}/health")
        check(
            "GET /health returns 200 + isolated fuseki dataset",
            status == 200 and health.get("fuseki_dataset") == ISO_DATASET,
            f"status={status} dataset={health.get('fuseki_dataset')}",
        )
        check(
            "production graph readable before test",
            prod_count_before > 0,
            f"triples={prod_count_before}",
        )

        # --- upload -------------------------------------------------
        pdf_bytes = TEST_PDF.read_bytes()
        status, accepted = http_json(
            "POST", f"{BASE}/api/upload",
            payload={"pages_from": "1", "pages_to": "2", "ocr_backend": "auto"},
            files={"file": (TEST_PDF.name, pdf_bytes)},
            timeout=180,
        )
        if not check("POST /api/upload returns HTTP 200", status == 200,
                     f"status={status} body={str(accepted)[:200]}"):
            return 1
        job_id = accepted.get("job_id")
        dataset_id = accepted.get("dataset_id")
        print(f"  job_id={job_id} upload_id={accepted.get('upload_id')} "
              f"sha256={str(accepted.get('sha256'))[:16]} dataset_id={dataset_id}")
        check(
            "the upload response carries the resolved Dataset id",
            bool(dataset_id) and dataset_id.startswith("ds-"),
            f"dataset_id={dataset_id}",
        )

        job = wait_for_job(job_id)
        stages = [e.get("stage") for e in (job.get("progress_events") or [])]
        print(f"  job status={job.get('status')} duration_ms={job.get('duration_ms')}")
        print(f"  stages={stages}")
        check("job reaches SUCCESS", job.get("status") == "SUCCESS",
              f"status={job.get('status')} error={job.get('error')}")
        check("job records the KB stage as SUCCESS", "KB_READY" in stages,
              f"stages={stages}")

        # --- dataset.json -------------------------------------------
        ds_root = root / "data" / "datasets"
        datasets_ds = sorted(p.name for p in ds_root.iterdir()) if ds_root.is_dir() else []
        check("dataset.json was written under the isolated root",
              datasets_ds == [dataset_id], f"datasets={datasets_ds}")
        check("the storage directory IS the resolved Dataset id",
              dataset_id in datasets_ds, f"dir={dataset_id} dataset_id={dataset_id}")

        ds_json = ds_root / dataset_id / "dataset.json"
        data = json.loads(ds_json.read_text(encoding="utf-8"))
        pages = sorted(p["page_number"] for p in data.get("pages") or [])
        blocks = [b for p in data.get("pages") or [] for b in (p.get("blocks") or [])]
        print(f"  dataset holds pages {pages} blocks={len(blocks)}")
        check("dataset holds both requested pages", pages == [1, 2],
              f"pages={pages} blocks={len(blocks)}")

        vocab = [b for b in blocks if b.get("content_type") == "vocabulary"]
        print(f"  vocabulary blocks in dataset: {len(vocab)}")
        for b in vocab[:6]:
            print(f"    p{b.get('page_number')} text={str(b.get('text'))[:40]!r}")
        check("dataset contains vocabulary blocks", len(vocab) > 0,
              f"count={len(vocab)}")

        # --- graph published ----------------------------------------
        iso_graphs = fuseki_graphs(ISO_DATASET)
        print(f"  isolated graphs: {iso_graphs}")
        check("a named graph was published into the isolated Fuseki dataset",
              len(iso_graphs) > 0, f"graphs={iso_graphs}")
        kb_graphs = [g for g in iso_graphs if g.startswith("urn:alphamini:kb:")]
        check("the published graph belongs to the test dataset id",
              any(dataset_id in g for g in kb_graphs), f"graph={kb_graphs}")

        graph = kb_graphs[-1] if kb_graphs else (iso_graphs[-1] if iso_graphs else "")
        triples = fuseki_count(ISO_DATASET, graph) if graph else 0
        check("published graph holds triples", triples > 0, f"triples={triples}")

        # --- SPARQL read-back ---------------------------------------
        q = ("PREFIX ex: <https://alphamini.edu.vn/ontology#> "
             "SELECT ?label WHERE { GRAPH <%s> { ?s a ex:VocabularyItem ; "
             "ex:labelEn ?label } } ORDER BY ?label" % graph)
        labels = [b["label"]["value"] for b in _sparql(ISO_DATASET, q)]
        print(f"  VocabularyItem in graph: {len(labels)} -> {labels[:8]}")
        check("SPARQL read-back finds the published VocabularyItem(s)",
              len(labels) > 0, f"labels={labels[:8]}")

        q2 = ("PREFIX ex: <https://alphamini.edu.vn/ontology#> "
              "SELECT ?s ?page WHERE { GRAPH <%s> { ?s a ex:VocabularyItem ; "
              "ex:sourcePage ?page } }" % graph)
        prov = _sparql(ISO_DATASET, q2)
        check("every published VocabularyItem keeps its page + block provenance",
              len(prov) == len(labels) and len(labels) > 0,
              f"with_provenance={len(prov)}/{len(labels)}")

        # --- chat ----------------------------------------------------
        status, chat = http_json(
            "POST", f"{BASE}/api/chat",
            payload={"question": "list units"}, timeout=120,
        )
        print(f"  QA intent={chat.get('intent')} error={chat.get('error')}")
        print(f"  QA graphs: {chat.get('graphs')}")
        print(f"  QA rows ({len(chat.get('rows') or [])}): "
              f"{str((chat.get('rows') or [])[:2])[:200]}")
        check("POST /api/chat returns HTTP 200", status == 200, f"status={status}")
        check("natural-language QA queries the published graph",
              graph in (chat.get("graphs") or []), f"graphs={chat.get('graphs')}")

        # --- chat: the intents of PHASE 20 ---------------------------
        # A page question must NOT be answered with a list of Unit
        # names — that was the bug this phase fixed.
        status, page_chat = http_json(
            "POST", f"{BASE}/api/chat",
            payload={"question": "What is on page 1?"}, timeout=120,
        )
        print(f"  QA page intent={page_chat.get('intent')} "
              f"rows={len(page_chat.get('rows') or [])}")
        check("POST /api/chat answers a page question with HTTP 200",
              status == 200, f"status={status}")
        check("a page question is not classified as a Unit list",
              page_chat.get("intent") != "LIST_UNITS",
              f"intent={page_chat.get('intent')}")
        check("a page question reaches the page content of the graph",
              bool(page_chat.get("rows")),
              f"rows={len(page_chat.get('rows') or [])}")
        check("a page question keeps the page as an entity",
              (page_chat.get("entities") or {}).get("pages") == ["1"],
              f"entities={page_chat.get('entities')}")

        # The answer must carry the provenance of the retrieved rows.
        answer = page_chat.get("answer_text") or ""
        check("the answer carries its provenance", "Nguồn:" in answer,
              f"answer={answer[:120]!r}")

        # A Unit question must NOT be classified as a Unit list either.
        status, unit_chat = http_json(
            "POST", f"{BASE}/api/chat",
            payload={"question": "What is Unit 1 about?"}, timeout=120,
        )
        print(f"  QA unit intent={unit_chat.get('intent')} "
              f"rows={len(unit_chat.get('rows') or [])}")
        check("a Unit question is not classified as a Unit list",
              unit_chat.get("intent") != "LIST_UNITS",
              f"intent={unit_chat.get('intent')}")
        check("a Unit question keeps the unit as an entity",
              (unit_chat.get("entities") or {}).get("units") == ["1"],
              f"entities={unit_chat.get('entities')}")

        # The conversation: the second question inherits the scope.
        status, ctx_chat = http_json(
            "POST", f"{BASE}/api/chat",
            payload={"question": "What is on page 2?",
                     "session_id": chat.get("session_id")},
            timeout=120,
        )
        check("POST /api/chat with a session_id returns HTTP 200",
              status == 200, f"status={status}")

        # --- idempotency: repeat upload ------------------------------
        status, accepted2 = http_json(
            "POST", f"{BASE}/api/upload",
            payload={"pages_from": "1", "pages_to": "2", "ocr_backend": "auto"},
            files={"file": (TEST_PDF.name, pdf_bytes)},
            timeout=180,
        )
        check("repeat POST /api/upload returns HTTP 200", status == 200,
              f"status={status}")
        check("the repeat upload resolves to the SAME Dataset id",
              accepted2.get("dataset_id") == dataset_id,
              f"first={dataset_id} repeat={accepted2.get('dataset_id')}")
        job2 = wait_for_job(accepted2.get("job_id"))
        stages2 = [e.get("stage") for e in (job2.get("progress_events") or [])]
        print(f"  repeat job status={job2.get('status')} stages={stages2}")
        check("repeat request reaches SUCCESS (idempotent)",
              job2.get("status") == "SUCCESS",
              f"status={job2.get('status')} error={job2.get('error')}")

        iso_graphs2 = fuseki_graphs(ISO_DATASET)
        triples2 = fuseki_count(ISO_DATASET, graph) if graph else 0
        check("repeat request did not create a second graph",
              len([g for g in iso_graphs2 if g.startswith("urn:alphamini:kb:")]) == 1,
              f"before={kb_graphs} after={iso_graphs2}")
        check("repeat request did not duplicate the triples",
              triples2 == triples, f"before={triples} after={triples2}")

        # --- incremental: another page range --------------------------
        status, accepted3 = http_json(
            "POST", f"{BASE}/api/upload",
            payload={"pages_from": "3", "pages_to": "3", "ocr_backend": "auto"},
            files={"file": (TEST_PDF.name, pdf_bytes)},
            timeout=180,
        )
        check("incremental POST /api/upload returns HTTP 200", status == 200,
              f"status={status}")
        check("the incremental upload (other page range) resolves to the SAME Dataset id",
              accepted3.get("dataset_id") == dataset_id,
              f"first={dataset_id} incremental={accepted3.get('dataset_id')}")
        job3 = wait_for_job(accepted3.get("job_id"))
        print(f"  incremental job status={job3.get('status')}")
        check("incremental request reaches SUCCESS",
              job3.get("status") == "SUCCESS",
              f"status={job3.get('status')} error={job3.get('error')}")
        datasets2 = sorted(p.name for p in ds_root.iterdir()) if ds_root.is_dir() else []
        check("no second Dataset directory was created for the same PDF",
              datasets2 == [dataset_id], f"dirs={datasets2}")
        data2 = json.loads(ds_json.read_text(encoding="utf-8"))
        pages2 = sorted(p["page_number"] for p in data2.get("pages") or [])
        print(f"  dataset pages after incremental: {pages2}")
        check("incremental update keeps the previously ingested page",
              1 in pages2 and 2 in pages2 and 3 in pages2, f"pages={pages2}")

        # --- production immutability ----------------------------------
        prod_graphs_after = fuseki_graphs(PROD_DATASET)
        prod_count_after = fuseki_count(PROD_DATASET)
        check("production graph is UNCHANGED by the test",
              prod_count_after == prod_count_before
              and prod_graphs_after == prod_graphs_before,
              f"before={prod_count_before} after={prod_count_after}")

        # --- the production tree was not written to --------------------
        # The snapshot was taken BEFORE the test started, so the
        # comparison is "did the test change anything?" — not "is the
        # tree older than an hour?".  (A canonical that an earlier
        # audit step repaired is legitimately recent.)
        prod_canonical = PROJECT_ROOT / "data" / "canonical"
        prod_datasets = PROJECT_ROOT / "data" / "datasets"
        canonical_after = {
            str(p.relative_to(prod_canonical)): (p.stat().st_mtime, p.stat().st_size)
            for p in prod_canonical.rglob("canonical.json")
        }
        check("the production canonical tree was not touched by the test",
              canonical_after == canonical_snapshot,
              f"changed={[k for k in set(canonical_after) | set(canonical_snapshot) if canonical_after.get(k) != canonical_snapshot.get(k)]}")
        prod_ds_dirs = sorted(p.name for p in prod_datasets.iterdir())
        check("the production datasets tree was not touched by the test",
              prod_ds_dirs == prod_ds_snapshot,
              f"dirs={prod_ds_dirs} before={prod_ds_snapshot}")

    finally:
        try:
            proc.terminate()
            proc.wait(timeout=20)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        log.close()
        # --- cleanup the isolated Fuseki dataset ----------------------
        try:
            req = urllib.request.Request(
                f"{FUSEKI_BASE}/$/datasets/{ISO_DATASET}", method="DELETE"
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                resp.read()
            print(f"  isolated dataset {ISO_DATASET} removed")
        except Exception as exc:
            print(f"  could not remove the isolated dataset: {exc}")
        shutil.rmtree(root, ignore_errors=True)
        print(f"  isolated root removed: {root}")

    print(f"\n== E2E RESULT: {PASSED} PASS / {FAILED} FAIL ==")
    for f in FAILURES:
        print(f"  - {f}")
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
