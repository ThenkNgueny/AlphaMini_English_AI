"""Provenance-backed answer for a verified non-lesson page.

An intentionally decorative page is not a missing page. The result is
emitted only if the selected v3 source graph explicitly contains the
SHA-verified EX.pageContentStatus triple created by the reviewed ingest.
"""
from __future__ import annotations

import re
from typing import Any

from src.kb.fuseki_client import FusekiClient

_SOURCE_GRAPH = re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")


def lookup_verified_nonlesson(
    fuseki: FusekiClient,
    *,
    graph_uris: list[str],
    page: int,
) -> dict | None:
    if type(page) is not int or page < 1 or page > 10000:
        return None
    validated = sorted({g for g in graph_uris if _SOURCE_GRAPH.fullmatch(g)})
    if not validated:
        return None
    graph_values = " ".join(f"<{g}>" for g in validated)
    query = f"""
PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT DISTINCT ?graph ?file ?proof WHERE {{
  VALUES ?graph {{ {graph_values} }}
  GRAPH ?graph {{
    ?page a ex:SourcePage ;
          ex:pageNumber {page} ;
          ex:pageContentStatus "VERIFIED_NONLESSON" ;
          ex:pageRenderSha256 ?proof ;
          ex:pdfFilename ?file .
  }}
}}
LIMIT 2
"""
    raw=fuseki.query(query)
    rows=raw.get("results",{}).get("bindings",[])
    if len(rows)!=1:
        # If the book has not been uniquely resolved, do not guess.
        return None
    row=rows[0]
    sha_value=str(row.get("proof",{}).get("value",""))
    if not re.fullmatch(r"[0-9a-f]{64}",sha_value):
        return None
    source_graph=row["graph"]["value"]
    if source_graph not in validated:
        return None
    return {
        "source_graph":source_graph,
        "page":page,
        "source_filename":row["file"]["value"],
        "render_sha256":sha_value,
        "evidence_status":"VERIFIED_NONLESSON",
    }
