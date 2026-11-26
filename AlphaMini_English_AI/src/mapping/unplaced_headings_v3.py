"""Preserve unplaceable headings without inventing Unit or Lesson parents.

The legacy class router drops headings it cannot safely place. This adapter
keeps each dropped occurrence as a provenance-backed UnplacedHeading. It
is NOT a guessed Unit/Lesson mapping and will remain visible at acceptance.
"""
from __future__ import annotations

import hashlib

from rdflib import Graph, Literal, Namespace, RDF, RDFS, URIRef

EX=Namespace("https://alphamini.edu.vn/ontology#")
RES=Namespace("https://alphamini.edu.vn/resource/")


def preserve_unplaced_headings(
    route_stats:dict,
    *,
    source_sha256:str,
    book_uri:str,
    provenance,
    source_zones:dict[str,set[int]]|None=None,
    unambiguous_unit_for_page:dict[int,str]|None=None,
) -> tuple[Graph,dict]:
    graph=Graph()
    source_zones=source_zones or {}
    unambiguous_unit_for_page=unambiguous_unit_for_page or {}
    gaps={gap["instance_uri"]:gap
          for gap in (route_stats.get("parent_status") or {}).get("gaps",[])}
    preserved=[]
    incomplete=[]
    for heading in route_stats.get("unplaced_heading_nodes") or []:
        block_id=str(heading["block_id"])
        page=int(heading["page_number"])
        # Heading detection may split one OCR block into virtual /fragN
        # events. All fragments retain the ORIGINAL physical SourceBlock FK.
        source_block=provenance.block_uri_by_id.get(block_id)
        if source_block is None and "/frag" in block_id:
            physical_block_id=block_id.rsplit("/frag",1)[0]
            source_block=provenance.block_uri_by_id.get(physical_block_id)
        source_page=provenance.page_uri_by_number.get(page)
        if source_block is None or source_page is None:
            raise ValueError(f"Unplaced heading missing source provenance: {block_id}")
        gap=gaps.get(heading["instance"])
        if gap is None:
            raise ValueError(f"Unplaced heading omitted from route report: {heading['instance']}")
        verdict=gap["verdict"]
        if verdict not in {"no_parent_in_source","partial_page_range","algorithm_error",
                           "standalone_by_design","missing_source_data"}:
            raise ValueError(f"Unknown heading scope verdict: {verdict}")
        stable=hashlib.sha256(
            (source_sha256+"|"+block_id).encode("utf-8")
        ).hexdigest()[:32]
        node=RES[f"GS-UNPLACED-HEADING-{stable}"]
        graph.add((node,RDF.type,EX.UnplacedHeading))
        graph.add((node,EX.headingSourceBook,URIRef(book_uri)))
        graph.add((node,EX.sourcePage,URIRef(str(source_page))))
        graph.add((node,EX.sourceBlock,URIRef(str(source_block))))
        # A Wordlist/Glossary banner at the end of a PDF is a BOOK-level
        # appendix by definition, not a missing Unit. Keep the original
        # classification diagnostics while attaching only to the real Book.
        standalone_book_appendix=(
            heading.get("classification") in {"wordlist","glossary"}
            and (verdict in {"missing_source_data","no_parent_in_source"}
                 or page in source_zones.get("book_wordlist_pages",set()))
        )
        standalone_book_starter=(
            page in source_zones.get("book_starter_pages",set())
            and heading.get("classification") in {"track","activity","section","fun_time"}
            and verdict in {"missing_source_data","no_parent_in_source","algorithm_error"}
        )
        standalone_foreword=(
            page in source_zones.get("book_foreword_pages",set())
            and str(heading.get("canonical_label_en","")).casefold()=="foreword"
        )
        unit_uri=unambiguous_unit_for_page.get(page)
        unit_track_with_unknown_lesson=(
            heading.get("classification")=="track"
            and verdict=="algorithm_error"
            and "Lesson" in (gap.get("missing_targets") or [])
            and bool(unit_uri)
        )
        if standalone_book_appendix:
            graph.add((node,RDF.type,EX.BookWordlist))
            graph.add((node,EX.partOfBook,URIRef(book_uri)))
            graph.add((node,EX.originalHeadingScopeStatus,Literal(verdict)))
            graph.add((node,EX.headingScopeStatus,Literal("standalone_by_design")))
        elif unit_track_with_unknown_lesson:
            # Unit identity is verified by a unique real Unit node on this
            # page. No Lesson is invented; the source does not prove one.
            graph.add((node,RDF.type,EX.UnitDirectTrack))
            graph.add((node,EX.partOfUnit,URIRef(unit_uri)))
            graph.add((node,EX.originalHeadingScopeStatus,Literal(verdict)))
            graph.add((node,EX.headingScopeStatus,Literal("UNIT_KNOWN_LESSON_UNSPECIFIED")))
        elif standalone_book_starter or standalone_foreword:
            graph.add((node,RDF.type,EX.BookStarterElement if standalone_book_starter else EX.BookFrontMatter))
            graph.add((node,EX.partOfBook,URIRef(book_uri)))
            graph.add((node,EX.originalHeadingScopeStatus,Literal(verdict)))
            graph.add((node,EX.headingScopeStatus,Literal("standalone_by_design")))
        else:
            graph.add((node,EX.headingScopeStatus,Literal(verdict)))
        graph.add((node,RDFS.label,Literal(str(heading["canonical_label_en"]))))
        graph.add((node,EX.originalHeadingType,Literal(str(heading["classification"]))))
        preserved.append(str(node))
        if (not (standalone_book_appendix or standalone_book_starter or standalone_foreword
                 or unit_track_with_unknown_lesson) and
                verdict in ("algorithm_error","partial_page_range","missing_source_data")):
            incomplete.append({"block_id":block_id,"page_number":page,
                               "reason":verdict,"required_parents":gap.get("missing_targets",[])})
    return graph,{
        "source_headings_preserved":len(preserved),
        "remaining_hierarchy_issues":len(incomplete),
        "unresolved_items":incomplete,
        "rule":"never_guess_Unit_or_Lesson",
    }
