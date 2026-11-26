#!/usr/bin/env python
"""Compare the published graph's labels with the glossary headwords.

Read-only: queries the live Fuseki (read endpoint) and compares the
``ex:labelEn`` literals with the headwords the glossary table really
carries.
"""
from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

EX = "https://alphamini.edu.vn/ontology#"
GRAPH = "urn:alphamini:kb:ds-16c56ba97ee9c2a2:kb-v11:0efe8f914433e2dd:20261031T031202Z"
ENDPOINT = "http://localhost:3030/AlphaminiEnglishAi/sparql"

#: the headwords the glossary table of the corpus really carries
#: (measured from the Dataset, see tools/measure_glossary_headwords_v2.py)
GLOSSARY_HEADWORDS = [
    "apple", "bag", "ball", "banana", "bell", "bike", "book", "bus",
    "cake", "can", "car", "cat", "chicken", "chips", "clock", "cup",
    "desk", "dog", "door", "duck", "eight", "face", "father", "fish",
    "fish and chips", "five", "foot", "football", "four", "garden",
    "gate", "girl", "hair", "hand", "hat", "head", "horse", "lake",
    "leaf", "lemon", "lock", "milk", "mango", "monkey", "mop",
    "mother", "mouse", "nine", "noodles", "nut", "one", "pen",
    "pencil", "pot", "red", "run", "seven", "six", "sun",
    "teddy bear", "ten", "three", "tiger", "top", "truck", "turtle",
    "two", "wash", "water",
]


def query(sparql: str) -> list[dict]:
    url = ENDPOINT + "?" + urllib.parse.urlencode({"query": sparql})
    req = urllib.request.Request(url, headers={"Accept": "application/sparql-results+json"})
    with urllib.request.urlopen(req, timeout=60) as fh:
        data = json.load(fh)
    return data["results"]["bindings"]


def main() -> int:
    rows = query(
        f"SELECT ?l WHERE {{ GRAPH <{GRAPH}> {{ ?s <{EX}labelEn> ?l }} }}"
    )
    published = {r["l"]["value"] for r in rows}
    print(f"published ex:labelEn literals : {len(published)}")

    headwords = set(GLOSSARY_HEADWORDS)
    print(f"glossary headwords (measured) : {len(headwords)}")
    present = sorted(headwords & published)
    missing = sorted(headwords - published)
    print(f"headwords ALREADY published   : {len(present)}")
    print(f"headwords MISSING             : {len(missing)}")
    for m in missing:
        print(f"    {m!r}")

    # how many of the published labels come from the glossary pages?
    per_page = query(
        f"SELECT ?p (COUNT(*) AS ?n) WHERE {{ GRAPH <{GRAPH}> {{ "
        f"?s a <{EX}VocabularyItem> ; <{EX}sourcePage> ?p }} }} GROUP BY ?p"
    )
    glossary_pages = [r for r in per_page if r["p"]["value"].endswith(("0074", "0075"))]
    print()
    for r in glossary_pages:
        print(f"  VocabularyItem on {r['p']['value']}: {r['n']['value']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
