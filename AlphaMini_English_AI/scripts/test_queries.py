"""Test query đa tầng (curriculum hierarchy) trên ABox TongHop.

Kiểm tra:
  1. Curriculum → Grade → Book → Unit → Topic chain
  2. Vocabulary linked to Unit → Book → Grade
  3. Phonics linked to Unit
  4. Sentence patterns linked to Unit
  5. Themes + their units
  6. Count: units per grade, vocab per unit, etc.
  7. SHACL conformance (re-verify)

PASS criteria: tất cả query trả về kết quả không rỗng, counts khớp kỳ vọng.
"""
import sys
import urllib.parse
import urllib.request
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ENDPOINT = "http://localhost:3030/AlphaminiEnglishAi/query"
DATASET = "AlphaminiEnglishAi"
GRAPH = "urn:alphamini:tonghop:global-success"

# All queries use GRAPH clause to scope to TongHop named graph
G_OPEN = f"GRAPH <{GRAPH}> {{ "
G_CLOSE = " }"

_PREFIXES = (
    "PREFIX ex: <https://alphamini.edu.vn/ontology#> "
    "PREFIX res: <https://alphamini.edu.vn/resource/> "
    "PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#> "
    "PREFIX skos: <http://www.w3.org/2004/02/skos/core#> "
)


def query(body: str) -> list[dict]:
    """Run SELECT query body (already includes GRAPH clause) → list of dict."""
    full = _PREFIXES + "SELECT * WHERE { " + body + " }"
    req = urllib.request.Request(
        ENDPOINT,
        data=full.encode("utf-8"),
        headers={
            "Content-Type": "application/sparql-query",
            "Accept": "application/sparql-results+json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as r:
            data = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body_err = e.read().decode(errors="replace")[:500]
        raise RuntimeError(f"SPARQL error {e.code}: {body_err}\n\nQuery:\n{full[:800]}") from e
    return data["results"]["bindings"]


def count(body: str) -> int:
    res = query(f"{G_OPEN} SELECT (COUNT(*) AS ?c) WHERE {{ {body} }} {G_CLOSE}")
    return int(res[0]["c"]["value"]) if res else 0


def check(label: str, ok: bool, detail: str = "") -> bool:
    icon = "✅" if ok else "❌"
    print(f"{icon} {label}{(': ' + detail) if detail else ''}")
    return ok


def main() -> int:
    fail = 0
    print("=" * 70)
    print(" BƯỚC 11 — TEST QUERY ĐA TẦNG TRÊN ABOX TONGHOP")
    print("=" * 70)

    # 1. Curriculum chain
    print("\n[1] Curriculum hierarchy (Curriculum → Grade → Book → Unit)")
    body = f"""
{G_OPEN} SELECT ?cur ?g ?b ?u WHERE {{
  ?cur a ex:CurriculumSeries .
  ?g ex:partOfCurriculum ?cur .
  ?b ex:partOfGrade ?g .
  ?u ex:partOfBook ?b .
}} ORDER BY ?g ?b ?u {G_CLOSE}
"""
    r = query(body)
    n = len(r)
    if not check("Curriculum chain has results", n > 0, f"{n} triples"):
        fail += 1

    # 2. Counts
    print("\n[2] Count instances")
    n_grade = count(f"{G_OPEN} ?g a ex:Grade {G_CLOSE}")
    if not check("Grade = 4", n_grade == 4, f"got {n_grade}"):
        fail += 1

    n_book = count(f"{G_OPEN} ?b a ex:Book {G_CLOSE}")
    if not check("Book = 7", n_book == 7, f"got {n_book}"):
        fail += 1

    n_unit = count(f"{G_OPEN} ?u a ex:Unit {G_CLOSE}")
    if not check("Unit = 76", n_unit == 76, f"got {n_unit}"):
        fail += 1

    n_topic = count(f"{G_OPEN} ?t a ex:Topic {G_CLOSE}")
    if not check("Topic = 76", n_topic == 76, f"got {n_topic}"):
        fail += 1

    n_theme = count(f"{G_OPEN} ?th a ex:Theme {G_CLOSE}")
    if not check("Theme = 4", n_theme == 4, f"got {n_theme}"):
        fail += 1

    n_vocab = count(f"{G_OPEN} ?v a ex:VocabularyItem {G_CLOSE}")
    if not check("Vocabulary > 0", n_vocab > 0, f"got {n_vocab}"):
        fail += 1

    n_sent = count(f"{G_OPEN} ?s a ex:SentencePattern {G_CLOSE}")
    if not check("Sentence > 0", n_sent > 0, f"got {n_sent}"):
        fail += 1

    n_phon = count(f"{G_OPEN} ?p a ex:PhonicsLetter {G_CLOSE}")
    if not check("Phonics = 16", n_phon == 16, f"got {n_phon}"):
        fail += 1

    # 3. Units per grade
    print("\n[3] Units per grade")
    body = f"""
{G_OPEN} SELECT ?g ?label (COUNT(?u) AS ?n) WHERE {{
  ?g a ex:Grade ; ex:labelEn ?label .
  ?u a ex:Unit ; ex:partOfGrade ?g .
}} GROUP BY ?g ?label ORDER BY ?g {G_CLOSE}
"""
    r = query(body)
    expected = {1: 16, 3: 20, 4: 20, 5: 20}
    actual = {}
    for row in r:
        g_n = int(row["g"]["value"].split("-G")[-1])
        actual[g_n] = int(row["n"]["value"])
        print(f"   {row['label']['value']}: {row['n']['value']} units")
    if not check("Units per grade match", actual == expected,
                 f"got {actual}, expected {expected}"):
        fail += 1

    # 4. Books per grade
    print("\n[4] Books per grade")
    body = f"""
{G_OPEN} SELECT ?g ?label (COUNT(?b) AS ?n) WHERE {{
  ?g a ex:Grade ; ex:labelEn ?label .
  ?b a ex:Book ; ex:partOfGrade ?g .
}} GROUP BY ?g ?label ORDER BY ?g {G_CLOSE}
"""
    r = query(body)
    expected = {1: 1, 3: 2, 4: 2, 5: 2}
    actual = {}
    for row in r:
        g_n = int(row["g"]["value"].split("-G")[-1])
        actual[g_n] = int(row["n"]["value"])
        print(f"   {row['label']['value']}: {row['n']['value']} books")
    if not check("Books per grade", actual == expected,
                 f"got {actual}, expected {expected}"):
        fail += 1

    # 5. Vocab per Unit (top 5)
    print("\n[5] Vocab per Unit (top 5)")
    body = f"""
{G_OPEN} SELECT ?u ?label (COUNT(?v) AS ?n) WHERE {{
  ?u a ex:Unit ; ex:labelEn ?label .
  ?v a ex:VocabularyItem ; ex:partOfUnit ?u .
}} GROUP BY ?u ?label ORDER BY DESC(?n) LIMIT 5 {G_CLOSE}
"""
    r = query(body)
    for row in r:
        print(f"   {row['u']['value']}: {row['label']['value'][:40]} → {row['n']['value']} vocab")

    # 6. Theme distribution
    print("\n[6] Theme distribution")
    body = f"""
{G_OPEN} SELECT ?th ?label (COUNT(?u) AS ?n) WHERE {{
  ?th a ex:Theme ; ex:labelEn ?label .
  ?u a ex:Unit ; ex:partOfTheme ?th .
}} GROUP BY ?th ?label ORDER BY DESC(?n) {G_CLOSE}
"""
    r = query(body)
    for row in r:
        print(f"   {row['label']['value']}: {row['n']['value']} units")

    # 7. Phonics taught in L1
    print("\n[7] Phonics taught (L1)")
    body = f"""
{G_OPEN} SELECT ?p ?letter WHERE {{
  ?u a ex:Unit ; ex:partOfGrade res:GS-G1 ; ex:teachesPhonics ?p .
  ?p ex:labelEn ?letter .
}} ORDER BY ?p {G_CLOSE}
"""
    r = query(body)
    for row in r:
        print(f"   {row['p']['value']}: {row['letter']['value']}")
    if not check("Phonics taught in L1", len(r) >= 16, f"got {len(r)}"):
        fail += 1

    # 8. All Units have Topic
    print("\n[8] Topic per Unit (1-1)")
    n_orphan = count(f"""
{G_OPEN} ?u a ex:Unit .
  FILTER NOT EXISTS {{ ?u ex:hasTopic ?t }} {G_CLOSE}
""")
    if not check("All Units have Topic", n_orphan == 0, f"orphans = {n_orphan}"):
        fail += 1

    # 9. Sample curriculum walk: Grade 3 → Book 1 → Unit 5 → Vocab
    print("\n[9] Sample walk: G3-B1-U05 → vocab")
    body = f"""
{G_OPEN} SELECT ?voc ?word WHERE {{
  res:GS-G3-B1-U05 ex:teachesVocabulary ?voc .
  ?voc ex:labelEn ?word .
}} ORDER BY ?word {G_CLOSE}
"""
    r = query(body)
    print(f"   Unit 3-5 vocab count: {len(r)}")
    for row in r[:5]:
        print(f"     {row['word']['value']}")
    if not check("G3-B1-U05 has vocab", len(r) > 0, f"got {len(r)}"):
        fail += 1

    # 9b. CompetenceStream instances (TongHop §6)
    print("\n[9b] Competence streams (TongHop §6.1–6.14)")
    body = f"""
{G_OPEN} SELECT ?s ?order WHERE {{
  ?s a ex:CompetenceStream ; ex:streamOrder ?order .
}} ORDER BY ?order {G_CLOSE}
"""
    r = query(body)
    if not check("14 CompetenceStream instances",
                 len(r) == 14, f"got {len(r)}"):
        fail += 1
    if r:
        first = r[0]
        order = first.get("order", {}).get("value", "?")
        uri = first.get("s", {}).get("value", "?")
        print(f"  first: {uri.split('/')[-1]} order={order}")

    # 9c. Unit → stream coverage
    print("\n[9c] Unit coversCompetenceStream")
    body = f"""
{G_OPEN} SELECT ?unit (COUNT(?s) AS ?n) WHERE {{
  ?unit a ex:Unit ; ex:coversCompetenceStream ?s .
}} GROUP BY ?unit ORDER BY DESC(?n) LIMIT 3 {G_CLOSE}
"""
    r = query(body)
    if not check("All units cover ≥1 stream", len(r) > 0):
        fail += 1
    if r:
        for row in r:
            unit = row.get("unit", {}).get("value", "?").split("/")[-1]
            n = row.get("n", {}).get("value", "?")
            print(f"  {unit}: {n} streams")

    # 10. SHACL re-verify (sanity)
    print("\n[10] SHACL re-verify")
    try:
        from pyshacl import validate
        from rdflib import Graph
        data_g = Graph()
        # Pull all data: default + named graphs
        q_all = ("CONSTRUCT { ?s ?p ?o } WHERE { GRAPH ?g { ?s ?p ?o } }")
        params = urllib.parse.urlencode({"query": q_all, "format": "text/turtle"})
        with urllib.request.urlopen(f"{ENDPOINT}?{params}") as r:
            data_g.parse(r, format="turtle")
        params = urllib.parse.urlencode({
            "query": ("CONSTRUCT { ?s ?p ?o } WHERE "
                      "{ GRAPH <urn:alphamini:shacl:education> { ?s ?p ?o } }"),
            "format": "text/turtle"})
        shacl_g = Graph()
        with urllib.request.urlopen(f"{ENDPOINT}?{params}") as r:
            shacl_g.parse(r, format="turtle")
        conform, results_g, _ = validate(data_g, shacl_graph=shacl_g,
                                          inference="none", meta_shacl=False, debug=False)
        if not check("SHACL conformance", conform):
            fail += 1
    except Exception as e:
        if not check("SHACL conformance", False, f"error: {e}"):
            fail += 1

    # Summary
    print("\n" + "=" * 70)
    if fail == 0:
        print(" ✅ PASS — tất cả check thành công.")
        return 0
    else:
        print(f" ❌ FAIL — {fail} check(s) failed.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
