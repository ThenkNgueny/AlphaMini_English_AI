"""Validate mapping identifiers before compiling read-only SPARQL.

No untrusted tokens are interpolated into a query except a verified absolute
IRI or a JSON-escaped regex literal. Globs are bounded and regex-escaped.
"""
from __future__ import annotations
import json
import re
from urllib.parse import urlsplit
from fastapi import HTTPException

CLASSES = {
    "book": "<https://alphamini.edu.vn/ontology#Book>",
    "chunk": "<https://alphamini.edu.vn/ontology#Chunk>",
    "block": "<https://alphamini.edu.vn/ontology#SourceBlock>",
    "page": "<https://alphamini.edu.vn/ontology#SourcePage>",
    "entity": None,
}
_VALID_LOCAL = re.compile(r"^#?[a-zA-Z0-9][a-zA-Z0-9_.*:-]{0,127}$")
_INVALID_IRI = re.compile(r'[<>"{}|^\x60\\\s\x00-\x1f]')


def build_mapping_sparql(kind: str, identifier: str) -> str:
    cls = CLASSES.get(kind, ...)
    if cls is ...:
        raise HTTPException(400, "Unknown mapping kind")
    text = (identifier or "").strip()
    if not text or len(text) > 512:
        raise HTTPException(422, "Invalid identifier length")
    if text.startswith(("https://", "http://")):
        uri = urlsplit(text)
        if (not uri.netloc or uri.username is not None or uri.password is not None
                or _INVALID_IRI.search(text) or "*" in text):
            raise HTTPException(422, "Invalid absolute mapping IRI")
        condition = f"?s = <{text}>"
    else:
        if not _VALID_LOCAL.fullmatch(text) or text.count("*") > 3:
            raise HTTPException(422, "Invalid mapping local identifier or glob")
        escaped = re.escape(text.lstrip("#")).replace(r"\*", ".*")
        # Literal #/ delimiter ensures one fragment/local identifier, not
        # a partial match somewhere in a lengthy URI.
        pattern = f"[#/]({escaped})$"
        condition = f"REGEX(STR(?s), {json.dumps(pattern, ensure_ascii=True)})"
    pattern = "?s ?p ?o ." if cls is None else f"?s a {cls} ; ?p ?o ."
    return (
        "SELECT ?s ?p ?o WHERE {\n"
        # Published source records live in named graphs, not the default graph.
        f"  GRAPH ?g {{ {pattern} }}\n"
        '  FILTER(STRSTARTS(STR(?g), "urn:alphamini:kb-v3:source:") ||\n'
        '         ?g = <urn:alphamini:kb-v3:grade-catalogue>)\n'
        f"  FILTER({condition})\n"
        "}\nLIMIT 200"
    )
