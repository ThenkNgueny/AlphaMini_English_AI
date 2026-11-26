"""Check the catalogue join of a published graph (read-only).

The catalogue join key is ``(ex:partOfBook, ex:unitNumber)``.  Two Units of
*different* Books may therefore carry the same ``ex:orderInBook`` — that
is correct, because the position is Book-local.  This script proves that
the published values agree with the catalogue, per Book.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.kb.fuseki_client import FusekiClient  # noqa: E402

EX = "https://alphamini.edu.vn/ontology#"

CATALOGUE = "urn:alphamini:tonghop:global-success"

DATASET_GRAPHS = [
    "urn:alphamini:kb:ds-0d20233d637d6d93:kb-v11:4a90b08578cc2d6b:20261030T182917Z",
    "urn:alphamini:kb:ds-16c56ba97ee9c2a2:kb-v11:0efe8f914433e2dd:20261031T031202Z",
    "urn:alphamini:kb:ds-8181c9225c20091d:kb-v11:e63837ed6176482e:20261031T012301Z",
]

client = FusekiClient()

# --- catalogue: (book, unitNumber) -> orderInBook ------------------------
q = (
    "SELECT ?unit ?book ?num ?ord WHERE { GRAPH <" + CATALOGUE + "> { "
    "?unit a <" + EX + "Unit> ; <" + EX + "partOfBook> ?book ; "
    "<" + EX + "unitNumber> ?num ; <" + EX + "orderInBook> ?ord . } }"
)
catalogue: dict[tuple[str, int], int] = {}
for row in client.query(q)["results"]["bindings"]:
    catalogue[(row["book"]["value"], int(row["num"]["value"]))] = int(
        row["ord"]["value"]
    )
print(f"catalogue entries: {len(catalogue)}")

failures = 0
checked = 0
for graph in DATASET_GRAPHS:
    label = graph.split(":")[2] if graph.count(":") > 2 else graph
    print(f"\n=== {label} ===")
    q = (
        "SELECT ?unit ?book ?num ?ord WHERE { GRAPH <" + graph + "> { "
        "?unit a <" + EX + "Unit> ; <" + EX + "partOfBook> ?book ; "
        "<" + EX + "unitNumber> ?num ; <" + EX + "orderInBook> ?ord . } }"
    )
    rows = client.query(q)["results"]["bindings"]
    if not rows:
        print("  (no Unit with a book in this graph)")
        continue
    for row in rows:
        book = row["book"]["value"]
        num = int(row["num"]["value"])
        published = int(row["ord"]["value"])
        expected = catalogue.get((book, num))
        ok = expected is not None and expected == published
        checked += 1
        if not ok:
            failures += 1
        print(
            f"  [{'OK ' if ok else 'BAD'}] {row['unit']['value'].rsplit('/', 1)[-1]:16}"
            f" book={book.rsplit('/', 1)[-1]:12} unitNumber={num:<3}"
            f" published={published:<3} catalogue={expected}"
        )

print(f"\nchecked {checked} Unit(s), {failures} mismatch(es)")
sys.exit(1 if failures else 0)
