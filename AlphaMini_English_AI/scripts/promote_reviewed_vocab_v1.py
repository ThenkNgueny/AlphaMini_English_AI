"""Stage and promote independently reviewed Vietnamese vocabulary meanings.

Default operations are read-only with regard to production. No record is
eligible without a human signoff on the original PDF. Promotions append new
assertions to Canonical/Dataset and a separate Fuseki named graph, never
overwrite OCR SourceBlocks or historical source-graph vocabulary triples.

The only production action is --apply --confirm-production after --plan.
A persistent run manifest/backups allow --rollback-run RUN_ID if a step fails.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

from rdflib import Graph, URIRef
from src.ingestion.reviewed_vocab_promotion_v1 import (
    ROOT, APPROVAL_CSV, SOURCE_GRAPH, REVIEWED_GRAPH, PromotionGateError,
    prepare_review_template, validate_approvals, validate_rdf,
    graph_from_assertions, sha256_file,
)

RUNS = Path("data/working/reviewed_vocab_promotion_v1")
REPORT = Path("data/reports/qa/reviewed_vocab_promotion_v1.json")
ASSERTIONS = "reviewed_vocabulary_assertions"


def _save(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".promotion-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _stage_document(doc: dict, approved: list[dict]) -> tuple[dict, int]:
    if not isinstance(doc, dict):
        raise PromotionGateError("Invalid document")
    output = dict(doc)
    original = doc.get(ASSERTIONS, [])
    if not isinstance(original, list):
        raise PromotionGateError("Existing reviewed assertions are not an array")
    prev = {x.get("assertion_id"): x for x in original}
    if len(prev) != len(original):
        raise PromotionGateError("Duplicate previously promoted assertion")
    added = 0
    for item in approved:
        aid = item["assertion_id"]
        before = prev.get(aid)
        if before is not None:
            if before != item:
                raise PromotionGateError("Existing assertion content has changed")
            continue
        # A later 'correction' with different meaning must be explicitly
        # handled by a future supersede workflow, never silently duplicate.
        conflicting = next((x for x in original
                            if (x.get("source_sha256") == item["source_sha256"]
                                and x.get("unit") == item["unit"]
                                and x.get("word") == item["word"]
                                and x.get("source_block") == item["source_block"]
                                and x.get("meaning_vi") != item["meaning_vi"])), None)
        if conflicting:
            raise PromotionGateError("Conflicting human-reviewed meaning in Dataset")
        original = [*original, item]
        prev[aid] = item
        added += 1
    if added:
        output[ASSERTIONS] = original
    return output, added


def _run_id(records: list[dict]) -> str:
    payload = [(r["assertion_id"], r["source_row_sha256"])
               for r in sorted(records, key=lambda x:x["assertion_id"])]
    return hashlib.sha256(json.dumps(payload).encode("utf8")).hexdigest()[:20]


def _relative_paths(sha: str) -> tuple[Path,Path]:
    return (Path("data/canonical") / ("s-" + sha[:32]) / "canonical.json",
            Path("data/datasets") / ("ds-" + sha[:16]) / "dataset.json")


def stage(*, root: Path = ROOT, approval: Path = APPROVAL_CSV) -> dict:
    rows, total = validate_approvals(root=root, approval_file=approval)
    if not rows:
        result = {
            "schema_version": 1,
            "status": "BLOCKED_NO_INDEPENDENTLY_APPROVED_VOCABULARY",
            "approval_csv": str(approval), "review_rows": total,
            "approved_assertions": 0, "canonical_updated": False,
            "dataset_updated": False, "fuseki_updated": False,
            "no_ocr_source_modified": True, "human_gold_fabricated": False,
        }
        _save(root / REPORT, result)
        return result

    validation = validate_rdf(rows, root=root)
    if not validation["conforms"]:
        raise PromotionGateError("SHACL rejected staged assertions: "
                                 + validation["violations"][:1000])
    source_groups = defaultdict(list)
    for row in rows:
        source_groups[row["source_sha256"]].append(row)
    run_id = _run_id(rows)
    run_dir = root / RUNS / run_id
    previous_file = run_dir / "manifest.json"
    if previous_file.is_file():
        previous = json.loads(previous_file.read_text("utf8"))
        status = previous.get("status", "")
        if status == "COMMITTED":
            if not all(
                sha256_file(root / file["source"]) == file["staged_sha256"]
                for file in previous.get("files", [])
            ):
                raise PromotionGateError("Committed run has since diverged")
            return {**previous, "status": "ALREADY_COMMITTED_IDEMPOTENT"}
        if status in ("APPLYING_RDF_AND_CANONICAL",
                      "ROLLBACK_NEEDS_MANUAL_RECONCILIATION"):
            raise PromotionGateError(
                "Interrupted promotion must be recovered before restaging"
            )
    run_dir.mkdir(parents=True, exist_ok=True)
    files = []
    added = 0
    for sha, group in sorted(source_groups.items()):
        for logical in _relative_paths(sha):
            source_file = root / logical
            document = json.loads(source_file.read_text("utf8"))
            target, count = _stage_document(document, group)
            before_hash = sha256_file(source_file)
            # Use source hash and path in manifest for recovery.
            stage_file = run_dir / "staged" / logical
            backup = run_dir / "backup" / logical
            backup.parent.mkdir(parents=True, exist_ok=True)
            stage_file.parent.mkdir(parents=True, exist_ok=True)
            if not backup.exists():
                shutil.copy2(source_file, backup)
            elif sha256_file(backup) != before_hash:
                raise PromotionGateError("Staged backup differs from current file")
            if count:
                _save(stage_file, target)
            else:
                shutil.copy2(source_file, stage_file)
            files.append({
                "source": str(logical).replace("\\", "/"),
                "original_sha256": before_hash,
                "staged_sha256": sha256_file(stage_file),
                "backup": str(backup.relative_to(root)).replace("\\", "/"),
                "staged": str(stage_file.relative_to(root)).replace("\\", "/"),
                "new_assertions": count,
            })
            if "dataset" in str(logical):
                added += count
        graph = graph_from_assertions(group)
        graph_file = run_dir / ("reviewed-" + sha[:16] + ".ttl")
        graph_file.write_text(graph.serialize(format="turtle"), encoding="utf8")
    manifest = {
        "schema_version": 1,
        "status": "STAGED_SHACL_VALID_NOT_PROMOTED",
        "run_id": run_id,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "approval_csv": str(approval),
        "review_rows": total,
        "approved_assertions": len(rows),
        "source_books": len(source_groups),
        "new_dataset_assertions": added,
        "shacl": validation,
        "files": files,
        "reviewed_graphs": [
            {"uri": REVIEWED_GRAPH + sha,
             "turtle": str((run_dir / ("reviewed-" + sha[:16] + ".ttl"))
                           .relative_to(root)).replace("\\", "/"),
             "added_turtle": None}
            for sha in sorted(source_groups)
        ],
        "canonical_updated": False, "dataset_updated": False,
        "fuseki_updated": False, "no_ocr_source_modified": True,
    }
    _save(run_dir / "manifest.json", manifest)
    _save(root / REPORT, manifest)
    return manifest


def _graph_from_fuseki(client, uri: str) -> Graph:
    # Read only one dedicated reviewed graph, never a 100MB source graph.
    import requests
    response = requests.get(client.data_url, params={"graph": uri},
                            headers={"Accept": "text/turtle"},
                            timeout=30)
    if response.status_code == 404:
        return Graph()
    response.raise_for_status()
    result = Graph()
    if response.content.strip():
        result.parse(data=response.text, format="turtle")
    return result


def _source_block_in_fuseki(client, row: dict) -> bool:
    from src.ingestion.reviewed_vocab_promotion_v1 import EX
    uri = f"urn:alphamini:source:{row['source_sha256'][:16]}:block:{row['source_block']}"
    q = (f"ASK {{ GRAPH <{row['source_graph']}> {{ "
         f"<{uri}> <{EX.sourceBlockId}> "
         f"{json.dumps(row['source_block'], ensure_ascii=False)} }} }}")
    res = client.query(q)
    return bool(res.get("boolean"))


def _lock(root: Path) -> Path:
    lock = root / RUNS / ".promotion.lock"
    lock.parent.mkdir(parents=True,exist_ok=True)
    fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    with os.fdopen(fd,"w",encoding="utf8") as f:
        f.write(str(os.getpid()) + "\n")
    return lock


def _replace_from_staged(root: Path, row: dict) -> None:
    target = root / row["source"]
    if sha256_file(target) != row["original_sha256"]:
        raise PromotionGateError("Concurrent Canonical/Dataset modification detected")
    staged = root / row["staged"]
    if sha256_file(staged) != row["staged_sha256"]:
        raise PromotionGateError("Tampered staged file")
    # Stage in target directory so os.replace remains atomic on Windows.
    fd, tmp = tempfile.mkstemp(prefix=".reviewed-", suffix=".json", dir=target.parent)
    os.close(fd)
    try:
        shutil.copyfile(staged, tmp)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def rollback(*, root: Path, run_id: str, client=None) -> dict:
    from src.kb.fuseki_client import FusekiClient
    run = root / RUNS / run_id
    manifest_file = run / "manifest.json"
    if not manifest_file.is_file():
        raise PromotionGateError("Unknown promotion run")
    manifest = json.loads(manifest_file.read_text("utf8"))
    if manifest.get("status") == "COMMITTED":
        raise PromotionGateError("Committed run needs explicit new correction workflow")
    client = client or FusekiClient()
    problems = []
    # Remove ONLY this run's new RDF triples; pre-existing triples are untouched.
    for graph in manifest["reviewed_graphs"]:
        name = graph.get("added_turtle")
        if not name:
            continue
        rdf_file = root / name
        if not rdf_file.is_file():
            problems.append("Missing RDF recovery record: " + name)
            continue
        g = Graph().parse(str(rdf_file), format="turtle")
        if len(g):
            triples = g.serialize(format="nt")
            try:
                client.update(f"DELETE DATA {{ GRAPH <{graph['uri']}> {{\n"
                              + triples + "\n} }")
            except Exception as exc:
                problems.append("Fuseki rollback failed: " + repr(exc))
    for row in manifest["files"]:
        target, backup = root / row["source"], root / row["backup"]
        if not backup.is_file():
            problems.append("Missing file backup: " + str(backup))
            continue
        current = sha256_file(target)
        if current not in (row["original_sha256"], row["staged_sha256"]):
            problems.append("Concurrent modified file; refused rollback: " + str(target))
            continue
        if current != row["original_sha256"]:
            fd, restore = tempfile.mkstemp(prefix=".rollback-", suffix=".json",
                                           dir=target.parent)
            os.close(fd)
            try:
                shutil.copyfile(backup, restore)
                os.replace(restore, target)
            finally:
                if os.path.exists(restore):
                    os.unlink(restore)
    manifest["status"] = ("ROLLBACK_NEEDS_MANUAL_RECONCILIATION" if problems
                          else "ROLLED_BACK")
    manifest["rollback_errors"] = problems
    _save(manifest_file, manifest)
    _save(root / REPORT, manifest)
    return manifest


def apply(*, root: Path = ROOT, approval: Path = APPROVAL_CSV,
          confirm_production: bool = False, client=None) -> dict:
    if not confirm_production:
        raise PromotionGateError("Explicit --confirm-production required")
    lock = _lock(root)
    try:
        manifest = stage(root=root, approval=approval)
        if not manifest["approved_assertions"]:
            return manifest
        from src.kb.fuseki_client import FusekiClient
        client = client or FusekiClient()
        run = root / RUNS / manifest["run_id"]
        approved, _ = validate_approvals(root=root, approval_file=approval)
        if manifest["status"] == "ALREADY_COMMITTED_IDEMPOTENT":
            grouped = defaultdict(list)
            for item in approved:
                grouped[item["graph"]].append(item)
            for uri, rows in grouped.items():
                expected = graph_from_assertions(rows)
                current = _graph_from_fuseki(client, uri)
                if not set(expected).issubset(set(current)):
                    raise PromotionGateError("Previously committed Fuseki graph is missing triples")
            return manifest
        # Stage exactly approved records and check live immutable source RDF.
        for row in approved:
            if not _source_block_in_fuseki(client, row):
                raise PromotionGateError("Fuseki source RDF block absent; aborted")
        graph_map = defaultdict(list)
        for row in approved:
            graph_map[row["graph"]].append(row)
        # Preflight ALL possible conflicts before any update.
        inserts = {}
        for uri, rows in graph_map.items():
            proposed = graph_from_assertions(rows)
            current = _graph_from_fuseki(client, uri)
            for row in rows:
                subject = URIRef(row["assertion_id"])
                original = set(current.triples((subject, None, None)))
                wanted = set(proposed.triples((subject, None, None)))
                if original and original != wanted:
                    raise PromotionGateError("Conflicting reviewed RDF assertion")
            inserts[uri] = proposed - current
        try:
            manifest["status"] = "APPLYING_RDF_AND_CANONICAL"
            _save(run / "manifest.json", manifest)
            for entry in manifest["reviewed_graphs"]:
                diff = inserts[entry["uri"]]
                if not len(diff):
                    continue
                newfile = run / ("added-" + entry["uri"].rsplit(":",1)[-1][:16] + ".ttl")
                newfile.write_text(diff.serialize(format="turtle"), encoding="utf8")
                entry["added_turtle"] = str(newfile.relative_to(root)).replace("\\", "/")
                # Persist compensation journal BEFORE RDF mutation.
                _save(run / "manifest.json", manifest)
                client.upload_turtle(diff.serialize(format="turtle"),
                                     graph=entry["uri"], replace=False)
                after = _graph_from_fuseki(client, entry["uri"])
                if not set(diff).issubset(set(after)):
                    raise PromotionGateError("Fuseki post-write triple verification failed")
            for file in manifest["files"]:
                if file["new_assertions"]:
                    _replace_from_staged(root, file)
            manifest["status"] = "COMMITTED"
            manifest["canonical_updated"] = any(f["new_assertions"] for f in manifest["files"]
                                                 if "canonical/" in f["source"])
            manifest["dataset_updated"] = any(f["new_assertions"] for f in manifest["files"]
                                               if "datasets/" in f["source"])
            manifest["fuseki_updated"] = any(len(graph) for graph in inserts.values())
            manifest["committed_at_utc"] = datetime.now(timezone.utc).isoformat()
            _save(run / "manifest.json", manifest)
            _save(root / REPORT, manifest)
            return manifest
        except BaseException:
            rollback(root=root, run_id=manifest["run_id"], client=client)
            raise
    finally:
        lock.unlink(missing_ok=True)


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    action = cli.add_mutually_exclusive_group(required=True)
    action.add_argument("--prepare-review", action="store_true")
    action.add_argument("--plan", action="store_true")
    action.add_argument("--apply", action="store_true")
    action.add_argument("--rollback-run", metavar="RUN_ID")
    cli.add_argument("--confirm-production", action="store_true")
    args = cli.parse_args()
    try:
        if args.prepare_review:
            result = prepare_review_template()
        elif args.plan:
            result = stage()
        elif args.apply:
            result = apply(confirm_production=args.confirm_production)
        else:
            result = rollback(root=ROOT, run_id=args.rollback_run)
        print(json.dumps({k:v for k,v in result.items()
                          if k not in ("files","reviewed_graphs")},
                         ensure_ascii=False,indent=2))
    except PromotionGateError as exc:
        raise SystemExit("PROMOTION_REJECTED: " + str(exc)) from None


if __name__ == "__main__":
    main()
