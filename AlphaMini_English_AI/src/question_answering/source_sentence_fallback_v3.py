"""Conservative source-only retrieval of complete sentences inside OCR text blocks.

Real Global Success PDF sentences can be labelled as sentence_pattern or other,
and one OCR SourceBlock may contain several sentences. Never invent words,
concatenate separate blocks, repair OCR, or retype a worksheet answer.
"""
from __future__ import annotations

import json
import re

from .source_usage_examples_v3 import _source_sentence

_GRAPH = re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")
_WORD = re.compile(r"[A-Za-z][A-Za-z' -]{0,59}\Z")
_BLOCK = re.compile(r"d[0-9a-z-]{10,100}\Z")
_LEAD = re.compile(r"^\s*(?:[0-9]{1,2}|[a-d])[.)]\s+", re.I)


def verified_sentence_spans(original: str, matching: re.Pattern[str]) -> list[str]:
    """Return only verbatim, complete sentence substrings of ONE source block.

    Shared by both example retrievers. Never combine source blocks or fix OCR.
    """
    if not isinstance(original, str) or not 7 <= len(original) <= 700:
        return []
    entire = _source_sentence(original, matching)
    if entire is not None and entire in original:
        return [entire]
    normalized = " ".join(original.split())
    spans = []
    for part in re.split(r"(?<=[.!?])\s+", normalized):
        part = _LEAD.sub("", part).strip()
        if (not part or part not in original or
                not part.endswith((".", "?", "!"))):
            continue
        sentence = _source_sentence(part, matching)
        if sentence is not None and sentence in original and sentence not in spans:
            spans.append(sentence)
    return spans


def source_candidate_fragments(service, graph_uris: list[str], word: str) -> list[dict]:
    """Read supplementary RDF SourceBlocks and extract exact sentence spans.

    Only graphs already enumerated in QA's validated physical book index are
    allowed. Each returned row has the original source label and a verbatim
    substring for the sentence, both bound to the same RDF SourceBlock ID.
    """
    if (not _WORD.fullmatch(word or "")
            or not graph_uris or not all(_GRAPH.fullmatch(g) for g in graph_uris)):
        raise ValueError("Invalid source graph or lexical query")
    values = " ".join(f"<{g}>" for g in graph_uris)
    query = f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT ?g ?blockId ?pageNum ?label ?kind WHERE {{
  VALUES ?g {{ {values} }}
  GRAPH ?g {{
    ?b a ex:SourceBlock ;
       ex:sourceBlockId ?blockId ;
       ex:sourceContentType ?kind ;
       ex:partOfPage ?page ;
       ex:labelEn ?label .
    ?page ex:pageNumber ?pageNum .
    FILTER(STR(?kind) IN (
      "other", "sentence_pattern", "exercise", "grammar",
      "dialogue", "example_sentence"))
    FILTER(CONTAINS(LCASE(STR(?label)), {json.dumps(word, ensure_ascii=True)}))
  }}
}}
LIMIT 240"""
    bindings = service.fuseki.query(query).get("results", {}).get("bindings", [])
    raw_rows = service._bindings_to_rows(bindings)
    matching = re.compile(r"(?<![A-Za-z])" + re.escape(word) + r"(?![A-Za-z])", re.I)
    allowed = set(graph_uris)
    result = []
    for row in raw_rows:
        graph = row.get("g", "")
        block = row.get("blockId", "")
        original = row.get("label", "")
        if (graph not in allowed or not _BLOCK.fullmatch(str(block))
                or not isinstance(original, str) or not 8 <= len(original) <= 700):
            continue
        # Shared conservative exact-span reader with the Chat executor.
        for sentence in verified_sentence_spans(original, matching):
            result.append(dict(
                row, label=sentence, source_label=original,
                source_fragment_of_block=(sentence != original),
            ))
    return result
