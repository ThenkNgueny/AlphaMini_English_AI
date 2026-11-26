"""Bounded ontology-driven SPARQL compiler for source lesson evidence.

The query is generated from a SemanticRequest (concepts, operation, scope,
review number, skill); no user sentence is compiled as SPARQL. Each public
RDF type is from the published evidence ontology; source graphs are the
verified PDF-SHA collection, and source identity/page are joined in SPARQL.
No arbitrary predicates, endpoints, data mutation or ungrounded inference.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .semantic_facets_v3 import SemanticRequest
from .source_typed_listing_v3 import _SOURCE_GRAPH_RE

GRAPH_URI = "urn:alphamini:kb-v3:lesson-source-knowledge"
_RESOURCE = "https://alphamini.edu.vn/resource/GS-SOURCE-DATASET-"
_SCHEMA = {
    "exercise": ("SourceExerciseEvidence", "SourceActivityInstructionEvidence"),
    "activity": ("SourceActivityInstructionEvidence",),
    "review": ("SourceReviewSectionEvidence",),
    "test": ("SourceTestSectionEvidence",),
    "grammar": ("SourceGrammarExcerptEvidence",),
    "sentence": ("SourceSentencePatternEvidence",),
    "vocabulary": ("SourceWordlistEntry",),
    "pronunciation": ("SourceWordlistEntry",),
}
_SKILL_PREFIX = {
    "listen": ("listen", "hear"),
    "read": ("read",),
    "write": ("write", "let's write"),
    "speak": ("say", "talk", "ask", "speak", "let's talk"),
}
_MAX_BOUNDS = 200


@dataclass(frozen=True)
class SemanticSparqlPlan:
    request: SemanticRequest
    sparql: str
    source_graphs: tuple[str, ...]
    query_families: tuple[str, ...]


def compile_query(
    request: SemanticRequest,
    ranges: list[tuple[str, int, int]],
    *,
    limit: int = 3750,
) -> SemanticSparqlPlan:
    if not ranges or len(ranges) > _MAX_BOUNDS:
        raise ValueError("Source evidence bounds required")
    if not 1 <= limit <= 5000:
        raise ValueError("Unsafe retrieval limit")
    if not request.facets or any(x not in _SCHEMA for x in request.facets):
        raise ValueError("Unsupported ontology facet: schema absent")
    for uri, start, end in ranges:
        if not _SOURCE_GRAPH_RE.fullmatch(uri) or not 1 <= start < end <= 100000:
            raise ValueError("Invalid physical PDF SHA source or page bounds")
    # This is a type-to-concept registry, not a set of question-specific
    # templates; the same compiler supports arbitrary combinations of types.
    pairs = []
    for facet in dict.fromkeys(request.facets):
        for cls in _SCHEMA[facet]:
            pairs.append(f'("{facet}" ex:{cls})')
    source_graphs = tuple(sorted({uri for uri, _, _ in ranges}))
    filters = " || ".join(
        f"(?src = <{src}> && ?book = <{_RESOURCE}{src.rsplit(':', 1)[-1]}> "
        f"&& ?page >= {start} && ?page < {end})"
        for src, start, end in sorted(set(ranges))
    )
    # SPARQL FILTERs always operate on model-generated constant expressions:
    # only schema-supported facets and static skill regexes reach this point.
    skills = [s for s in request.skills if s in _SKILL_PREFIX]
    if skills and set(request.facets) <= {"exercise", "activity"}:
        skill_filter = " || ".join(
            f'STRSTARTS(LCASE(STR(?text)), "{prefix}")'
            for s in skills for prefix in _SKILL_PREFIX[s]
        )
    else:
        skill_filter = ""
    where = f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
PREFIX owl: <http://www.w3.org/2002/07/owl#>
{("SELECT ?facet (COUNT(DISTINCT ?item) AS ?n)" if request.operation == "count"
   else "SELECT DISTINCT ?facet ?src ?blockId ?grade ?vol ?page ?text ?kind ?ipa ?meaning")} WHERE {{
  VALUES (?facet ?class) {{ {" ".join(pairs)} }}
  VALUES ?src {{ {" ".join(f"<{s}>" for s in source_graphs)} }}
  GRAPH <{GRAPH_URI}> {{
    ?class a owl:Class .
    ?item a ?class ;
          ex:sourceBlock ?block ;
          ex:inSourceDataset ?book ;
          ex:sourceBookGrade ?grade ;
          ex:sourceBookVolume ?vol ;
          ex:sourcePageNumber ?page ;
          ex:evidenceReviewLevel "SOURCE_OCR_UNREVIEWED" .
    OPTIONAL {{ ?item ex:sourceExcerptText ?excerpt . }}
    OPTIONAL {{ ?item ex:sourceWordlistHeadwordOCR ?headword . }}
    OPTIONAL {{ ?item ex:sourceMeaningVietnameseOCR ?meaning . }}
    OPTIONAL {{ ?item ex:sourceActivityKind ?kind . }}
    OPTIONAL {{
      ?item ex:hasSourcePronunciationEvidence ?pron .
      ?pron ex:sourceIPAOriginalOCR ?ipa .
    }}
    BIND(COALESCE(?excerpt, ?headword) AS ?text)
  }}
  GRAPH ?src {{
    ?block a ex:SourceBlock ;
           ex:sourceBlockId ?blockId ;
           ex:partOfPage ?sourcePage .
    ?sourcePage ex:pageNumber ?page .
  }}
  FILTER ({filters})
  {f"FILTER ({skill_filter})" if skill_filter else ""}
}}
{("GROUP BY ?facet ORDER BY ?facet" if request.operation == "count"
   else "ORDER BY ?grade ?vol ?page ?blockId ?facet")}
LIMIT {limit}"""
    return SemanticSparqlPlan(request, where, source_graphs,
                              tuple(dict.fromkeys(request.facets)))
