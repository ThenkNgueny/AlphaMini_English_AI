"""Human-reviewed source locators and conservative linking evaluation.

These labels describe lexical sense or referent, never identical source mentions.
The current headword key is a *candidate*, not a verified sense identifier.
"""
import json
from collections import Counter
from pathlib import Path

from src.mapping.entity_extractor import _slug_for_key

ROOT = Path(__file__).resolve().parents[1]
LABELS = Path(__file__).parent / "data" / "cross_grade_linking_labels.json"
EXPECTED = {
    "same_word_same_sense", "same_word_different_sense", "same_word_different_pos",
    "same_entity_across_pages", "same_entity_across_grades",
    "different_entity_same_label", "ambiguous_entity", "no_match_entity",
}


def _load():
    return json.loads(LABELS.read_text(encoding="utf-8"))["pairs"]


def _indexed_blocks():
    ids = {pair[side][0] for pair in _load() for side in ("left", "right")}
    blocks = {}
    for path in (ROOT / "data" / "datasets").glob("*/dataset.json"):
        if path.parent.name not in ids:
            continue
        dataset = json.loads(path.read_text(encoding="utf-8"))
        for page in dataset["pages"]:
            for block in page["blocks"]:
                blocks[(dataset["dataset_id"], block["block_id"])] = block
    return blocks


def test_labels_trace_to_actual_dataset_blocks():
    blocks = _indexed_blocks()
    assert {row["category"] for row in _load()} == EXPECTED
    for row in _load():
        assert row["label"] in {"match", "no_match", "unresolved"}
        assert row["evidence"].strip()
        left, right = tuple(row["left"]), tuple(row["right"])
        assert left != right
        assert left in blocks and right in blocks, (left, right)
        if row["category"] == "same_entity_across_grades":
            assert left[0] != right[0]
        if row["category"] == "same_entity_across_pages":
            assert left[0] == right[0] and left[1].split("-p")[1][:4] != right[1].split("-p")[1][:4]
        if row["surface"]:
            assert row["surface"].casefold() in str(blocks[left].get("normalized_text", "")).casefold()
            assert row["surface"].casefold() in str(blocks[right].get("normalized_text", "")).casefold()


def test_headword_candidate_is_not_semantic_identity():
    rows = _load()
    # Evaluated candidate baseline: both mentions expose the exact surface;
    # a headword-only key would conflate them. This is NOT a production linker.
    blocks = _indexed_blocks()
    outcomes = Counter()
    for row in rows:
        left = blocks[tuple(row["left"])].get("normalized_text", "").casefold()
        right = blocks[tuple(row["right"])].get("normalized_text", "").casefold()
        surface = row["surface"]
        candidate = bool(surface and _slug_for_key(surface) and surface in left and surface in right)
        if row["label"] == "unresolved":
            outcomes["unresolved"] += 1
        else:
            outcomes[("positive" if candidate else "negative", row["label"])] += 1
    assert outcomes == {
        ("positive", "match"): 3, ("positive", "no_match"): 3,
        ("negative", "no_match"): 1, "unresolved": 1,
    }
    # Surface-candidate precision 3/6, recall 3/3 among adjudicated
    # cases. The two 'can' collisions are the lexical-key false merges;
    # the 'Lesson 1' collision is a separate hierarchy-identity hazard.
    # These are NOT production linker metrics. Never publish candidates.


def test_unresolved_never_counts_as_positive_gold():
    for row in _load():
        if row["category"] == "ambiguous_entity":
            assert row["label"] == "unresolved"
        if row["category"] == "different_entity_same_label":
            assert row["label"] == "no_match" and "Unit" in row["evidence"]
