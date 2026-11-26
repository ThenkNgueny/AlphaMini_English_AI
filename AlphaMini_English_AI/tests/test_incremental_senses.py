from rdflib import URIRef
from rdflib.namespace import SKOS
from src.mapping.incremental_senses import (
    SenseOccurrence, compare_to_existing, build_reviewed_sense_graph,
)

def rec(ds, block, word="book", pos=None, sense=None):
    return SenseOccurrence(
        ds, block, word, pos, sense,
        source_block_uri=f"urn:alphamini:source-block:{ds}:{block}",
    )

def test_new_data_links_to_existing_only_with_reviewed_word_sense():
    existing=[rec("old", "b1", pos="NOUN", sense="volume")]
    incoming=[rec("new", "b2", pos="NOUN", sense="volume")]
    result=compare_to_existing(existing,incoming)
    assert len(result.matches)==1
    graph=build_reviewed_sense_graph(result)
    assert len(list(graph.triples((None,SKOS.exactMatch,None))))==1
    assert len({str(s) for s in graph.subjects()})==2

def test_homographs_different_pos_sense_never_link():
    existing=[rec("old","b1",pos="NOUN",sense="volume")]
    result=compare_to_existing(existing,[rec("new","b2",pos="VERB",sense="reserve")])
    assert result.matches==[]
    assert len(result.rejected)==1
    assert len(build_reviewed_sense_graph(result))==0

def test_missing_reviewed_evidence_is_not_auto_merged():
    existing=[rec("old","b1",pos="NOUN",sense="volume")]
    result=compare_to_existing(existing,[rec("new","b2")])
    assert result.matches==[]
    assert len(result.unresolved)==1

def test_repeat_ingestion_idempotent_for_same_source_block():
    existing=[rec("old","b1",pos="NOUN",sense="volume")]
    new=rec("new","b2",pos="NOUN",sense="volume")
    result=compare_to_existing([*existing,new],[new,new])
    assert not result.matches and result.duplicates_skipped==2

def test_incremental_multiple_sources_preserve_occurrence_provenance():
    existing=[rec("G1","b1",pos="NOUN",sense="sport-football"),
              rec("G3","b2",pos="NOUN",sense="sport-football")]
    new=rec("G5","b3",pos="NOUN",sense="sport-football")
    result=compare_to_existing(existing,[new])
    assert len(result.matches)==2
    graph=build_reviewed_sense_graph(result)
    assert len(list(graph.triples((None,SKOS.exactMatch,None))))==2

def test_same_label_different_reviewed_sense_remains_rejected():
    old=[rec("old","b1",pos="NOUN",sense="volume")]
    incoming=[rec("new","b2",pos="NOUN",sense="publication")]
    assert len(compare_to_existing(old,incoming).rejected)==1
