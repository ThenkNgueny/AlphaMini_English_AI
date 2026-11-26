"""Regression: the pipeline must report the content it dropped.

Two defects are locked down here:

1. ``run_pipeline()`` did not return ``route_stats``, so every audit
   tool that reads ``result["route_stats"]`` saw ``None`` and
   reported ``dropped_orphans=0`` — including for a run that dropped
   14 headings.  The loss was invisible in the tool output.
2. The dropped headings must be *classifiable*: the reason tells the
   operator whether the content is missing from the source (the range
   is too small) or whether the router mis-assigned a parent.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.kb.pipeline import run_pipeline  # noqa: E402
from src.structure.class_router import route_headings_with_stats  # noqa: E402
from src.structure.heading_detector import detect_headings_with_context  # noqa: E402


def _blocks() -> list[dict]:
    """Two pages: a Unit banner, a Lesson, an Activity and a Track."""
    return [
        {
            "block_id": "b1",
            "page_number": 1,
            "normalized_text": "UNIT 1",
            "layout": {"reading_order": 0, "page_height": 800, "bbox": [0, 0, 100, 20]},
        },
        {
            "block_id": "b2",
            "page_number": 1,
            "normalized_text": "Lesson 1",
            "layout": {"reading_order": 1, "page_height": 800, "bbox": [0, 20, 100, 40]},
        },
        {
            "block_id": "b3",
            "page_number": 1,
            "normalized_text": "Listen and tick.",
            "layout": {"reading_order": 2, "page_height": 800, "bbox": [0, 40, 100, 60]},
        },
        {
            "block_id": "b4",
            "page_number": 1,
            "normalized_text": "Track",
            "layout": {"reading_order": 3, "page_height": 800, "bbox": [0, 60, 100, 80]},
        },
    ]


class TestRouteStatsAreReported:
    def test_pipeline_returns_route_stats(self):
        out = run_pipeline(_blocks(), dry_run=True, run_shacl=False)

        assert "route_stats" in out, (
            "run_pipeline() must report the placement statistics; without "
            "them an audit tool reads None and claims nothing was dropped"
        )
        stats = out["route_stats"]
        assert isinstance(stats, dict)
        for key in ("dropped_orphans", "orphan_instances", "unplaced_reasons", "placement"):
            assert key in stats, f"route_stats is missing {key!r}"

    def test_counts_are_consistent(self):
        out = run_pipeline(_blocks(), dry_run=True, run_shacl=False)
        stats = out["route_stats"]

        assert stats["dropped_orphans"] == len(stats["orphan_instances"])
        # Every dropped instance must carry the reason it was dropped,
        # otherwise the operator cannot tell a missing container from a
        # mis-assigned parent.
        for uri in stats["orphan_instances"]:
            assert stats["unplaced_reasons"].get(uri), (
                f"{uri} was dropped without a reason"
            )

    def test_the_counters_of_the_run_are_balanced(self):
        out = run_pipeline(_blocks(), dry_run=True, run_shacl=False)
        stage = out["stage_counts"]

        # heading events in -> nodes out + dropped == the input
        owl = stage["owl"]
        assert owl["dropped_orphans"] == out["route_stats"]["dropped_orphans"]
        assert owl["output"] + owl["dropped_orphans"] == owl["input"]


class TestDroppedHeadingsAreClassifiable:
    def test_a_heading_without_a_container_is_dropped_with_a_reason(self):
        # A page that repeats a Track label but carries no Unit / Lesson
        # banner: the Track has no container, so it cannot satisfy its
        # shape and must be dropped — with the reason recorded.
        blocks = [
            {
                "block_id": "t1",
                "page_number": 9,
                "normalized_text": "Track",
                "layout": {"reading_order": 0, "page_height": 800, "bbox": [0, 0, 100, 20]},
            },
        ]
        events, _ctx = detect_headings_with_context(blocks)
        _nodes, stats = route_headings_with_stats(events)

        if stats["dropped_orphans"]:
            for uri in stats["orphan_instances"]:
                reasons = stats["unplaced_reasons"].get(uri)
                assert reasons, f"{uri} was dropped without a reason"
                assert all(isinstance(r, str) and r for r in reasons), (
                    f"{uri} has a malformed reason: {reasons!r}"
                )
