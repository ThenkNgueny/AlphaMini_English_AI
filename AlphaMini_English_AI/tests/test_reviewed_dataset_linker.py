"""Ground reviewed cross-dataset links against real Global Success source blocks."""
from pathlib import Path
import json

import pytest
from rdflib.namespace import SKOS

from src.kb.pipeline import run_pipeline
from src.mapping.incremental_senses import SenseOccurrence
from src.mapping.reviewed_dataset_linker import (
    InvalidSenseEvidence, validate_reviewed_dataset, propose_reviewed_dataset_links,
)

ROOT = Path(__file__).resolve().parents[1]


def reviewed_pair():
    fixture = json.loads((ROOT / "tests/data/cross_grade_linking_labels.json").read_text(encoding="utf-8"))
    gold = next(p for p in fixture["pairs"] if p["category"] == "same_word_same_sense")
    sources = []
    for dataset_id, block_id in (gold["left"], gold["right"]):
        folder = ROOT / "data/datasets" / dataset_id
        data = json.loads((folder / "dataset.json").read_text(encoding="utf-8"))
        page = next(p for p in data["pages"] if any(b["block_id"] == block_id for b in p["blocks"]))
        result = run_pipeline(page["blocks"], pdf_filename=data["source_filename"],
                              total_pages=data.get("total_pages"), dry_run=True, run_shacl=False)
        mapping = result["provenance"].block_uri_by_id
        assert block_id in mapping
        claim = SenseOccurrence(
            dataset_id=dataset_id, block_id=block_id, label=gold["surface"],
            pos="NOUN", sense_id="football-sport",
            source_block_uri=str(mapping[block_id]),
        )
        sources.append((folder, claim, mapping))
    return sources


def test_real_reviewed_new_dataset_proposal_has_provenance_and_is_idempotent():
    old, new = reviewed_pair()
    kw = dict(existing_dataset_dir=old[0], existing_claims=[old[1]],
              existing_block_uris=old[2], new_dataset_dir=new[0],
              new_claims=[new[1]], new_block_uris=new[2])
    first = propose_reviewed_dataset_links(**kw)
    second = propose_reviewed_dataset_links(**kw)
    assert len(first.decisions.matches) == 1
    assert len(first.graph) == len(second.graph)
    assert set(first.graph) == set(second.graph)
    assert len(list(first.graph.triples((None, SKOS.exactMatch, None)))) == 1
    assert len(list(first.graph.triples((None, SKOS.prefLabel, None)))) == 2


@pytest.mark.parametrize("mutation", ["wrong_dataset", "wrong_block", "wrong_label", "wrong_uri", "missing_sense"])
def test_forged_or_ungrounded_annotation_must_not_be_linked(mutation):
    from dataclasses import replace
    old, new = reviewed_pair()
    claim = new[1]
    updates = {
        "wrong_dataset": {"dataset_id": "ds-nonexistent"},
        "wrong_block": {"block_id": "invented-block"},
        "wrong_label": {"label": "not-in-the-original-source"},
        "wrong_uri": {"source_block_uri": "urn:alphamini:fake:block"},
        "missing_sense": {"sense_id": None},
    }
    claim = replace(claim, **updates[mutation])
    with pytest.raises(InvalidSenseEvidence):
        validate_reviewed_dataset(new[0], [claim], block_uri_by_id=new[2])


def test_repeated_existing_block_never_creates_a_new_link():
    old, new = reviewed_pair()
    result = propose_reviewed_dataset_links(
        existing_dataset_dir=old[0], existing_claims=[old[1]], existing_block_uris=old[2],
        new_dataset_dir=old[0], new_claims=[old[1]], new_block_uris=old[2]
    )
    assert not result.decisions.matches
    assert result.decisions.duplicates_skipped == 1
    assert len(result.graph) == 0
