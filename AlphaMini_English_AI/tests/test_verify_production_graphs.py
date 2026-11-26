"""Regression tests for the production-graph audit helper.

The audit tool used to hard-code the graph URI of every dataset.  After a
republish the URI changes (``kb-vNN`` + fingerprint + timestamp), so the
tool reported ``graph exists=False`` even though the graph was live and
populated.  ``resolve_graphs`` now derives the URI from the live
named-graph list.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.verify_production_graphs import (  # noqa: E402
    DATASET_IDS,
    resolve_graphs,
)

DS = "ds-0d20233d637d6d93"
OTHER = "ds-16c56ba97ee9c2a2"
G5_T2 = "ds-1d6dbee9a76bcd48"


def _uri(dataset: str, build: int, stamp: str) -> str:
    return f"urn:alphamini:kb:{dataset}:kb-v{build}:4a90b08578cc2d6b:{stamp}"


def test_resolve_picks_the_graph_of_the_requested_dataset():
    live = {_uri(DS, 11, "20261030T182917Z")}
    resolved = resolve_graphs(DATASET_IDS, live)
    assert resolved[f"Tap-1 ({DS})"] == _uri(DS, 11, "20261030T182917Z")


def test_resolve_prefers_the_newest_build_version():
    live = {
        _uri(DS, 11, "20261030T182917Z"),
        _uri(DS, 12, "20261103T121500Z"),
    }
    resolved = resolve_graphs(DATASET_IDS, live)
    assert "kb-v12" in resolved[f"Tap-1 ({DS})"]


def test_resolve_prefers_the_newest_timestamp_within_one_build():
    live = {
        _uri(DS, 12, "20261103T121500Z"),
        _uri(DS, 12, "20261105T090000Z"),
    }
    resolved = resolve_graphs(DATASET_IDS, live)
    assert resolved[f"Tap-1 ({DS})"].endswith("20261105T090000Z")


def test_resolve_ignores_graphs_of_other_namespaces():
    live = {
        "urn:alphamini:canonical:G4-Tap-1",
        "urn:alphamini:web:9d116add",
        "urn:alphamini:tonghop:global-success",
        "urn:alphamini:shacl:education",
    }
    assert resolve_graphs(DATASET_IDS, live) == {}


def test_resolve_keeps_datasets_apart():
    live = {
        _uri(DS, 11, "20261030T182917Z"),
        _uri(OTHER, 11, "20261031T031202Z"),
    }
    resolved = resolve_graphs(DATASET_IDS, live)
    assert resolved[f"Tap-1 ({DS})"] == _uri(DS, 11, "20261030T182917Z")
    assert resolved[f"Global 1 ({OTHER})"] == _uri(OTHER, 11, "20261031T031202Z")


def test_resolve_omits_a_dataset_without_any_live_graph():
    live = {_uri(OTHER, 11, "20261031T031202Z")}
    resolved = resolve_graphs(DATASET_IDS, live)
    assert f"Tap-1 ({DS})" not in resolved
    assert len(resolved) == 1


def test_resolve_includes_the_live_grade_5_volume_2_dataset():
    live = {_uri(G5_T2, 12, "20261103T121500Z")}
    resolved = resolve_graphs(DATASET_IDS, live)
    assert resolved[f"Global 5 Tap-2 ({G5_T2})"] == _uri(
        G5_T2, 12, "20261103T121500Z"
    )
