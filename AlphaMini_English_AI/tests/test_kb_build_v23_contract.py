"""kb-v23 must not reuse RDF generated with kb-v22."""
from src.kb.sync_state import KB_BUILD_VERSION, compute_kb_version, graph_uri_for

def test_mapping_semantic_change_increments_graph_identity():
    assert KB_BUILD_VERSION == "kb-v23"
    fp = "0123456789abcdef" * 4
    old = compute_kb_version(fp, build_version="kb-v22")
    new = compute_kb_version(fp)
    assert old != new
    assert graph_uri_for("ds-example", old) != graph_uri_for("ds-example", new)
