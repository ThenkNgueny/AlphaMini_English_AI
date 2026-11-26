#!/usr/bin/env python3
"""Read-only SHACL audit of every non-KB named graph in live Fuseki.

Why this exists
---------------
The KB graphs (``urn:alphamini:kb:*``) are validated by the ingestion
pipeline, so their SHACL outcome is already covered by the publish path.
The *other* named graphs in the same dataset — the ``canonical:*``,
``web:*`` and ``tonghop:*`` graphs — are **not** produced by that path and
were therefore never validated.  This script measures their SHACL
outcome so the ledger can state the real number instead of inheriting a
number copied from an earlier session.

Read-only guarantee
-------------------
* only ``SELECT`` against the SPARQL endpoint;
* the graphs are rebuilt **in memory** and validated there — the live
  store is never written, dropped or mutated;
* SQLite is opened with ``mode=ro``.

Counting
--------
A violation is one ``sh:ValidationResult`` node in the report graph.  The
``sh:result``-link count is printed next to it so the two readings can be
compared (they are the same thing for pyshacl's report layout).

Scope note: the ``urn:alphamini:shacl:education`` graph holds the *shape
definitions*, not Dataset content.  Validating shapes against shapes
measures the shape file, so it is excluded from the data scope and
reported separately.

Usage
-----
    env -u PYTHONPATH .venv/Scripts/python.exe tools/audit_nonkb_shacl.py
    env -u PYTHONPATH .venv/Scripts/python.exe tools/audit_nonkb_shacl.py \\
        --out data/reports/nonkb_shacl_audit.txt

Exit code: number of failed checks (0 = the audit ran and every
measurement it made was conclusive).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import Graph, Literal, URIRef  # noqa: E402
from rdflib.namespace import RDF, SH  # noqa: E402

from src.kb.fuseki_client import FusekiClient  # noqa: E402
from src.ontology.loader import load_ontology as load_ontology_graph  # noqa: E402
from src.ontology.loader import load_shapes as load_shapes_graph  # noqa: E402

#: The shape-definition graph is not Dataset content.
SHAPES_GRAPH = "urn:alphamini:shacl:education"

#: A named graph is a KB graph when its URI carries the ``:kb:`` segment.
KB_MARKER = ":kb:"


class Checks:
    """Collects PASS/FAIL lines and keeps the failure count."""

    def __init__(self) -> None:
        self.passed = 0
        self.failed = 0
        self.lines: list[str] = []

    def record(self, name: str, ok: bool, detail: str = "") -> bool:
        verdict = "PASS" if ok else "FAIL"
        if ok:
            self.passed += 1
        else:
            self.failed += 1
        self.lines.append(f"{verdict:<4}  {name:<52} {detail}".rstrip())
        return ok


def fetch_graph(client: FusekiClient, graph_uri: str) -> Graph:
    """Rebuild a named graph in memory from SPARQL bindings.

    ``CONSTRUCT`` is not used: the Fuseki client forces
    ``Accept: application/sparql-results+json``, so the response is
    bindings, not Turtle.  The literal datatype and language tag are kept
    — dropping them changes the literal and breaks ``sh:datatype`` and
    ``sh:languageIn`` comparisons.
    """
    query = (
        "SELECT ?s ?p ?o WHERE { GRAPH <"
        + graph_uri
        + "> { ?s ?p ?o } }"
    )
    res = client.query(query)
    graph = Graph()
    for row in res.get("results", {}).get("bindings", []) or []:
        subj = URIRef(row["s"]["value"])
        pred = URIRef(row["p"]["value"])
        obj_row = row["o"]
        if obj_row.get("type") == "uri":
            obj = URIRef(obj_row["value"])
        elif obj_row.get("type") == "bnode":
            obj = URIRef(obj_row["value"])
        else:
            obj = Literal(
                obj_row["value"],
                datatype=URIRef(obj_row["datatype"]) if obj_row.get("datatype") else None,
                lang=obj_row.get("xml:lang"),
            )
        graph.add((subj, pred, obj))
    return graph


def validate_graph(graph: Graph, shapes: Graph, ontology: Graph) -> tuple[int, int]:
    """Return ``(validation_results, sh_result_links)`` for one graph."""
    from pyshacl import validate

    conforms, results_graph, _text = validate(
        graph,
        shacl_graph=shapes,
        ont_graph=ontology,
        inference="none",
        meta_shacl=False,
        debug=False,
        serialize_report_graph=False,
    )
    n_results = len(list(results_graph.subjects(RDF.type, SH.ValidationResult)))
    n_links = len(list(results_graph.subjects(predicate=SH.result)))
    return n_results, n_links


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        default=None,
        help="write the report to this path as well as to stdout",
    )
    args = parser.parse_args(argv)

    client = FusekiClient()
    checks = Checks()

    # ---------------------------------------------------------------
    # 1. inventory
    # ---------------------------------------------------------------
    graphs = client.list_graphs()
    checks.record(
        "named graphs listed from live Fuseki",
        bool(graphs),
        f"({len(graphs)})",
    )

    kb_graphs = [g for g in graphs if KB_MARKER in g]
    nonkb_graphs = [g for g in graphs if KB_MARKER not in g and g != SHAPES_GRAPH]
    shapes_graphs = [g for g in graphs if g == SHAPES_GRAPH]

    checks.record(
        "KB graphs classified (uri carries ':kb:')",
        bool(kb_graphs),
        f"({len(kb_graphs)})",
    )
    checks.record(
        "non-KB data graphs classified (shapes graph excluded)",
        bool(nonkb_graphs),
        f"({len(nonkb_graphs)})",
    )
    checks.record(
        "shape-definition graph identified and excluded",
        len(shapes_graphs) == 1,
        f"({len(shapes_graphs)})",
    )

    shapes = load_shapes_graph()
    ontology = load_ontology_graph()
    checks.record(
        "SHACL shapes loaded from ontology/education_shapes.ttl",
        len(shapes) > 0,
        f"({len(shapes)} triples)",
    )

    # ---------------------------------------------------------------
    # 2. non-KB data graphs — the measurement this script exists for
    # ---------------------------------------------------------------
    total_violations = 0
    per_graph: list[tuple[str, int, int]] = []
    for uri in sorted(nonkb_graphs):
        try:
            graph = fetch_graph(client, uri)
            n_results, n_links = validate_graph(graph, shapes, ontology)
        except Exception as exc:  # noqa: BLE001
            checks.record(
                f"non-KB graph measured: {uri}",
                False,
                f"ERROR {type(exc).__name__}: {exc}",
            )
            continue
        total_violations += n_results
        per_graph.append((uri, n_results, n_links))
        # A non-KB graph with violations is a *finding*, not a tool
        # failure: the check passes when the measurement was conclusive.
        checks.record(
            f"non-KB graph measured: {uri}",
            True,
            f"triples={len(graph)} violations={n_results} (sh:result links={n_links})",
        )

    checks.record(
        "non-KB violation total summed from per-graph counts",
        True,
        f"({total_violations})",
    )

    # ---------------------------------------------------------------
    # 3. control: the KB graphs must stay clean
    # ---------------------------------------------------------------
    for uri in sorted(kb_graphs):
        try:
            graph = fetch_graph(client, uri)
            n_results, _ = validate_graph(graph, shapes, ontology)
        except Exception as exc:  # noqa: BLE001
            checks.record(
                f"KB control graph conforms: {uri}",
                False,
                f"ERROR {type(exc).__name__}: {exc}",
            )
            continue
        checks.record(
            f"KB control graph conforms: {uri}",
            n_results == 0,
            f"(violations={n_results})",
        )

    # ---------------------------------------------------------------
    # report
    # ---------------------------------------------------------------
    report: list[str] = []
    report.append("=" * 78)
    report.append("Non-KB SHACL audit — live Fuseki (read-only)")
    report.append("=" * 78)
    report.append(f"endpoint dataset : {client.base}")
    report.append(f"named graphs    : {len(graphs)}")
    report.append(f"KB graphs       : {len(kb_graphs)}")
    report.append(f"non-KB data     : {len(nonkb_graphs)}")
    report.append(f"shape graph     : {', '.join(shapes_graphs) or 'none'}")
    report.append("")
    report.extend(checks.lines)
    report.append("")
    report.append("-" * 78)
    report.append("non-KB violation breakdown")
    report.append("-" * 78)
    for uri, n_results, n_links in per_graph:
        report.append(f"  {n_results:>6}  (sh:result links={n_links})  {uri}")
    report.append(f"  {total_violations:>6}  TOTAL non-KB SHACL violations")
    report.append("")
    report.append(f"RESULT: {checks.passed} PASS / {checks.failed} FAIL")
    report.append("")

    text = "\n".join(report)
    print(text)

    if args.out:
        out_path = Path(args.out)
        if not out_path.is_absolute():
            out_path = ROOT / out_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
        print(f"report written to {out_path}")

    return checks.failed


if __name__ == "__main__":
    raise SystemExit(main())
