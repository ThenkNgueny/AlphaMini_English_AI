from scripts.benchmark_three_arm_source_corrected_v4 import evidence_rows

def test_rag_arm_never_uses_kb_rows_even_if_returned(monkeypatch):
    import scripts.benchmark_three_arm_source_corrected_v4 as module
    monkeypatch.setattr(module, "verified_rag_rows", lambda response: (
        [{"graph":"g","page":1,"block":"r"}],{"rejected_rag_citations":[]}))
    rows,meta=evidence_rows({"rows":[{"graph":"g","page":1,"block":"k"}]}, "rag")
    assert len(rows)==1 and rows[0]["block"]=="r"
    assert meta["kb_rows"]==0

def test_kb_arm_ignores_rag_citations(monkeypatch):
    import scripts.benchmark_three_arm_source_corrected_v4 as module
    monkeypatch.setattr(module, "verified_rag_rows", lambda r: (_ for _ in ()).throw(AssertionError()))
    rows,meta=evidence_rows({"rows":[{"graph":"g","page":1,"block":"k"}]}, "kb")
    assert rows[0]["block"]=="k" and meta["rag_cited_sourceblocks"]==0

def test_hybrid_both_grounded_sources(monkeypatch):
    import scripts.benchmark_three_arm_source_corrected_v4 as module
    monkeypatch.setattr(module, "verified_rag_rows", lambda response: (
        [{"graph":"g","page":1,"block":"r"}],{"rejected_rag_citations":[]}))
    rows,meta=evidence_rows({"rows":[{"graph":"g","page":1,"block":"k"}]}, "hybrid")
    assert [r["block"] for r in rows]==["k","r"]
    assert meta["rag_cited_sourceblocks"]==1
