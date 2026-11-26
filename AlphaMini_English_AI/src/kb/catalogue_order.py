"""Unit ordering inside a Book — read from the catalogue of the series.

Why this module exists
----------------------
``ex:orderInBook`` states **where a Unit sits inside its Book**: the
ontology declares ``rdfs:domain ex:Unit`` and the comment *"Thứ tự Unit
trong Book (1-based)"*.

The mapping layer used to derive that number from the position of the
Unit among the siblings it could *see*, i.e. among the headings of the
ingested page range.  A Dataset that covers only part of a book
therefore numbered its Units ``1, 2, ...`` — the position inside the
*subset* — while the catalogue of the series numbers them ``5, 10,
...`` — the position inside the *Book*.  A consumer that joins the
dataset graph with the catalogue graph on ``ex:orderInBook`` silently
gets the wrong rows.

The catalogue graph is the authority: it carries one ``ex:Unit`` per
Unit of the whole series, each with ``ex:partOfBook`` +
``ex:unitNumber`` + ``ex:orderInBook``.  This module reads it.

Nothing is invented here.  When the catalogue has no entry for a Unit
(catalogue offline, a brand-new book that is not in the catalogue yet,
a unit that is not part of any published volume), the caller keeps its
own local ordering — the best information available — instead of
failing the publication.

The join key is ``(ex:partOfBook, ex:unitNumber)``, **not** the Unit
IRI: the catalogue and a Dataset describe the same Unit with
different IRIs (``res:GS-G3-B1-U05`` vs ``res:GS-UNIT-5``).
"""

from __future__ import annotations

__version__ = "1.0.0"

import logging
from typing import Any

from src.ontology.loader import ONTOLOGY_NS

log = logging.getLogger(__name__)

#: The named graph that holds the catalogue of the series.
CATALOGUE_GRAPH = "urn:alphamini:tonghop:global-success"

#: ``(partOfBook URI, unitNumber) -> orderInBook``.
UnitOrder = dict[tuple[str, int], int]


def fetch_unit_order_in_book(client: Any) -> UnitOrder:
    """Read the Book ordering of every catalogued Unit.

    Args:
        client: anything with a ``query(sparql) -> dict`` method (the
            :class:`src.kb.fuseki_client.FusekiClient` in production).

    Returns:
        A mapping ``(partOfBook URI, unitNumber) -> orderInBook``.
        An **empty mapping** when the catalogue cannot be read — the
        caller then falls back to its local ordering.
    """
    sparql = f"""
    SELECT ?book ?num ?ord WHERE {{
      GRAPH <{CATALOGUE_GRAPH}> {{
        ?unit a <{ONTOLOGY_NS}Unit> ;
              <{ONTOLOGY_NS}partOfBook> ?book ;
              <{ONTOLOGY_NS}unitNumber> ?num ;
              <{ONTOLOGY_NS}orderInBook> ?ord .
      }}
    }}
    """
    try:
        res = client.query(sparql)
        bindings = (res or {}).get("results", {}).get("bindings", []) or []
    except Exception as exc:  # noqa: BLE001 - catalogue is optional
        log.warning(
            "catalogue_order: cannot read the catalogue (%s) — "
            "keeping the local Unit ordering",
            exc,
        )
        return {}

    out: UnitOrder = {}
    for row in bindings:
        try:
            book = (row.get("book") or {}).get("value")
            num = int((row.get("num") or {}).get("value"))
            order = int((row.get("ord") or {}).get("value"))
        except (TypeError, ValueError):
            continue
        if not book:
            continue
        out[(str(book), num)] = order
    if not out:
        log.warning(
            "catalogue_order: the catalogue graph %s holds no Unit "
            "ordering — keeping the local Unit ordering",
            CATALOGUE_GRAPH,
        )
    return out


__all__ = [
    "CATALOGUE_GRAPH",
    "UnitOrder",
    "fetch_unit_order_in_book",
]
