"""Regression tests for the content-loss defects found in PHASE 8.

Each test states the defect it guards against, so a failure names the
bug rather than a line number.

The defects were found by auditing the *real* Grade-3 Dataset against
the *real* Fuseki graph:

* a running head in the bottom margin was accepted as a structural
  heading, which duplicated every Lesson and Review of the unit;
* every "Track" heading of the book got the same key, so the linking
  step collapsed 12 track sections into 1;
* a heading was represented twice — once as a ``ClassNode`` and once as
  an ``EntitySuggestion`` with a *different* URI for the same line;
* the mapping counters did not add up, so a silent loss looked like a
  balanced count;
* a job whose worker died stayed ``RUNNING`` forever.

No test hard-codes a book, a unit or a page number of the real data:
the fixtures are synthetic and the expectations are derived from them.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.structure.class_router import route_headings
from src.structure.heading_detector import (
    detect_headings,
    track_stable_key,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _block(
    block_id: str,
    page: int,
    reading_order: int,
    text: str,
    *,
    content_type: str = "",
    bbox: list[float] | None = None,
    confidence: float = 0.95,
    page_height: float | None = None,
) -> dict:
    """A synthetic block with the geometry the detector reads."""
    block: dict = {
        "block_id": block_id,
        "page_number": page,
        "layout": {"reading_order": reading_order},
        "raw_text": text,
        "normalized_text": text,
        "quality": {"confidence": confidence},
    }
    if content_type:
        block["content_type"] = content_type
    if bbox is not None:
        block["layout"]["bbox"] = bbox
    if page_height is not None:
        block["layout"]["page_height"] = page_height
    return block


def _body_bbox(reading_order: int) -> list[float]:
    """A bbox in the body of a 1000 px page."""
    y = 100.0 + reading_order * 30.0
    return [100.0, y, 900.0, y, 900.0, y + 20.0, 100.0, y + 20.0]


def _footer_bbox(reading_order: int) -> list[float]:
    """A bbox in the bottom margin of a 1000 px page."""
    y = 970.0 + reading_order
    return [100.0, y, 900.0, y, 900.0, y + 20.0, 100.0, y + 20.0]


# ---------------------------------------------------------------------------
# Defect 1 — the running head in the bottom margin is not a heading
# ---------------------------------------------------------------------------

class TestRunningHeadIsNotAHeading:
    def test_footer_heading_is_rejected(self):
        """A 'Lesson 3' printed in the bottom margin is a running head."""
        blocks = [
            _block("b1", 10, 1, "LESSON 1", bbox=_body_bbox(1)),
            _block("b2", 10, 2, "Lesson 3", bbox=_footer_bbox(2)),
        ]
        events = detect_headings(blocks)
        assert [e.canonical_label_en for e in events] == ["Lesson 1"]

    def test_footer_heading_does_not_duplicate_a_lesson(self):
        """The footer must not add a second Lesson node to the unit."""
        blocks = [
            _block("b1", 10, 1, "UNIT 10", bbox=_body_bbox(1)),
            _block("b2", 10, 2, "LESSON 1", bbox=_body_bbox(2)),
            _block("b3", 10, 3, "Lesson 1", bbox=_footer_bbox(3)),
        ]
        nodes = route_headings(detect_headings(blocks))
        lessons = [n for n in nodes if n.classification == "lesson"]
        assert len(lessons) == 1, f"expected 1 Lesson node, got {len(lessons)}"

    def test_a_title_glued_to_its_own_page_number_is_rejected(self):
        """'Lesson 1 69' on page 69 is the running head of that page."""
        blocks = [
            _block("b1", 69, 1, "UNIT 10", bbox=_body_bbox(1)),
            _block("b2", 69, 2, "Lesson 1 69", bbox=_body_bbox(2)),
        ]
        events = detect_headings(blocks)
        assert all(e.canonical_label_en != "Lesson 1 69" for e in events)

    def test_a_heading_ending_in_its_own_number_is_kept(self):
        """'Bài học 5' on page 5 is a real heading, not a running head."""
        blocks = [
            _block("b1", 5, 1, "Bài học 5", bbox=_body_bbox(1)),
        ]
        events = detect_headings(blocks)
        assert len(events) == 1
        assert events[0].canonical_label_en == "Unit 5"

    def test_a_unit_number_is_not_mistaken_for_a_page_number(self):
        """'UNIT 10' must stay a Unit even on page 10."""
        blocks = [
            _block("b1", 10, 1, "UNIT 10", bbox=_body_bbox(1)),
        ]
        events = detect_headings(blocks)
        assert len(events) == 1
        assert events[0].classification == "unit"

    def test_a_page_without_a_footer_keeps_its_headings(self):
        """A page whose text stops early must not lose its headings.

        The footer band is measured against the *page* height, not
        against the extent of the content: a page whose last line is at
        60 % of the page would otherwise have that very line classified
        as a running head.
        """
        blocks = [
            _block(
                "b1", 11, 1, "UNIT 10",
                bbox=[100.0, 100.0, 900.0, 100.0, 900.0, 120.0, 100.0, 120.0],
                page_height=1000.0,
            ),
            _block(
                "b2", 11, 2, "LESSON 1",
                bbox=[100.0, 600.0, 900.0, 600.0, 900.0, 620.0, 100.0, 620.0],
                page_height=1000.0,
            ),
        ]
        events = detect_headings(blocks)
        assert len(events) == 2, f"expected 2 headings, got {len(events)}"
        assert {e.classification for e in events} == {"unit", "lesson"}


# ---------------------------------------------------------------------------
# Defect 2 — every Track section must stay a separate instance
# ---------------------------------------------------------------------------

class TestTrackSectionsStaySeparate:
    def test_two_tracks_get_two_keys(self):
        blocks = [
            _block("b1", 12, 1, "Track", bbox=_body_bbox(1)),
            _block("b2", 12, 2, "Track", bbox=_body_bbox(2)),
        ]
        events = detect_headings(blocks)
        assert len(events) == 2
        assert events[0].stable_key != events[1].stable_key

    def test_a_track_key_is_derived_from_its_position(self):
        assert track_stable_key(12, 3) == "GS-TRACK-P0012-R0003"

    def test_the_same_track_yields_the_same_key(self):
        """Re-ingesting the same page must not create a second instance."""
        blocks = [_block("b1", 12, 1, "Track", bbox=_body_bbox(1))]
        first = detect_headings(blocks)
        second = detect_headings(blocks)
        assert first[0].stable_key == second[0].stable_key

    def test_tracks_of_a_book_become_distinct_nodes(self):
        blocks = [
            _block("b1", 12, 1, "Track", bbox=_body_bbox(1)),
            _block("b2", 13, 1, "Track", bbox=_body_bbox(1)),
            _block("b3", 14, 1, "Track", bbox=_body_bbox(1)),
        ]
        nodes = route_headings(detect_headings(blocks))
        tracks = [n for n in nodes if n.classification == "track"]
        assert len(tracks) == 3
        assert len({n.instance_uri for n in tracks}) == 3


# ---------------------------------------------------------------------------
# Defect 3 — a heading is structure, not learning material
# ---------------------------------------------------------------------------

class TestHeadingIsNotAnEntity:
    def test_a_heading_record_yields_no_entity(self):
        from src.mapping.entity_extractor import extract_entities_with_stats

        blocks = [
            _block("b1", 12, 1, "Track", content_type="heading", bbox=_body_bbox(1)),
        ]
        entities, stats = extract_entities_with_stats(blocks)
        assert entities == []
        assert stats["skipped"] == 1
        # The heading detector already consumed this block, so the
        # mapping stage reports *that* — the record is structure, and
        # the structure node carries it.
        assert "consumed_by_heading" in stats["skip_reasons"]

    def test_a_heading_yields_exactly_one_node_and_no_entity(self):
        from src.mapping.entity_extractor import extract_entities_with_stats

        blocks = [
            _block("b1", 12, 1, "Track", content_type="heading", bbox=_body_bbox(1)),
        ]
        nodes = route_headings(detect_headings(blocks))
        entities, _stats = extract_entities_with_stats(blocks)
        assert len(nodes) == 1
        assert entities == [], "the same line must not have two identities"

    def test_no_entity_points_at_itself(self):
        """An entity must never be its own 'related to' target."""
        from src.mapping.entity_extractor import extract_entities_with_stats
        from src.mapping.linking import link

        blocks = [
            _block("b1", 12, 1, "UNIT 10", content_type="heading", bbox=_body_bbox(1)),
            _block("b2", 12, 2, "Track", content_type="heading", bbox=_body_bbox(2)),
            _block("b3", 12, 3, "What do you do at break time?",
                   content_type="sentence_pattern", bbox=_body_bbox(3)),
            _block("b4", 12, 4, "I play.", content_type="example_sentence",
                   bbox=_body_bbox(4)),
        ]
        nodes = route_headings(detect_headings(blocks))
        entities, _stats = extract_entities_with_stats(blocks)
        _nodes, linked = link(nodes, entities)
        assert all(e.related_node_uri != e.instance_uri for e in linked)


# ---------------------------------------------------------------------------
# Defect 4 — the stage counters must add up
# ---------------------------------------------------------------------------

class TestStageCountersBalance:
    def test_mapping_counters_account_for_every_record(self):
        from src.kb.pipeline import run_pipeline

        blocks = [
            _block("b1", 1, 1, "UNIT 10", content_type="heading"),
            _block("b2", 1, 2, "Look, listen and repeat.",
                   content_type="instruction"),
            _block("b3", 1, 3, "apple (n). quả táo", content_type="vocabulary"),
            _block("b4", 1, 4, "What do you do at break time?",
                   content_type="sentence_pattern"),
            _block("b5", 1, 5, "I play.", content_type="example_sentence"),
        ]
        result = run_pipeline(blocks, run_shacl=False)
        mapping = result["stage_counts"]["mapping"]
        accounted = (
            mapping["output"]
            + mapping["skipped"]
            + mapping.get("deduplicated", 0)
            + mapping.get("unplaced_entity_count", 0)
        )
        assert accounted == mapping["input"], (
            "every record must be accounted for: "
            f"input={mapping['input']} output={mapping['output']} "
            f"skipped={mapping['skipped']} "
            f"deduplicated={mapping.get('deduplicated', 0)} "
            f"unplaced={mapping.get('unplaced_entity_count', 0)}"
        )

    def test_deduplicated_entities_are_reported(self):
        from src.kb.pipeline import run_pipeline

        blocks = [
            _block("b1", 1, 1, "UNIT 10", content_type="heading"),
            _block("b2", 1, 2, "What do you do at break time?",
                   content_type="sentence_pattern"),
            _block("b3", 1, 3, "I play.", content_type="example_sentence"),
        ]
        result = run_pipeline(blocks, run_shacl=False)
        mapping = result["stage_counts"]["mapping"]
        assert "deduplicated" in mapping
        assert mapping["deduplicated"] >= 0


# ---------------------------------------------------------------------------
# Defect 5 — a job whose worker died must not stay RUNNING forever
# ---------------------------------------------------------------------------

class TestOrphanedJobReaper:
    @staticmethod
    def _job(db_path):
        """A job attached to a real upload row (the FK requires one)."""
        from src.web import db as webdb

        upload_id = webdb.insert_upload(
            filename="book.pdf",
            sha256="a" * 64,
            size_bytes=10,
            stored_path="/tmp/book.pdf",
            db_path=db_path,
        )
        return webdb.insert_job(upload_id, db_path=db_path)

    def test_a_stale_running_job_is_reaped(self, tmp_path: Path):
        from src.web import db as webdb

        db_path = tmp_path / "app.db"
        webdb.init_db(db_path)
        job_id = self._job(db_path)
        webdb.update_job(job_id, status="RUNNING", started=True, db_path=db_path)

        # Nothing happened for two hours.
        stale = "2020-01-01T00:00:00Z"
        with webdb.connect(db_path) as con:
            con.execute(
                "UPDATE ingest_job SET updated_at = ?, created_at = ? WHERE id = ?",
                (stale, stale, job_id),
            )

        reaped = webdb.reap_orphaned_jobs(
            db_path=db_path, now="2020-01-01T02:00:00Z"
        )
        assert job_id in reaped
        job = webdb.get_job(job_id, db_path=db_path)
        assert job.status == "FAILED"
        assert "orphaned" in (job.error or "")
        assert job.finished_at is not None

    def test_a_fresh_running_job_is_not_reaped(self, tmp_path: Path):
        from src.web import db as webdb

        db_path = tmp_path / "app.db"
        webdb.init_db(db_path)
        job_id = self._job(db_path)
        webdb.update_job(job_id, status="RUNNING", started=True, db_path=db_path)

        reaped = webdb.reap_orphaned_jobs(
            db_path=db_path, now="2020-01-01T00:05:00Z"
        )
        assert job_id not in reaped
        assert webdb.get_job(job_id, db_path=db_path).status == "RUNNING"

    def test_a_finished_job_is_never_reaped(self, tmp_path: Path):
        from src.web import db as webdb

        db_path = tmp_path / "app.db"
        webdb.init_db(db_path)
        job_id = self._job(db_path)
        webdb.update_job(job_id, status="SUCCESS", finished=True, db_path=db_path)

        stale = "2020-01-01T00:00:00Z"
        with webdb.connect(db_path) as con:
            con.execute(
                "UPDATE ingest_job SET updated_at = ? WHERE id = ?", (stale, job_id)
            )

        reaped = webdb.reap_orphaned_jobs(
            db_path=db_path, now="2020-01-01T02:00:00Z"
        )
        assert job_id not in reaped
        assert webdb.get_job(job_id, db_path=db_path).status == "SUCCESS"

    def test_the_timestamp_shift_is_timezone_independent(self):
        from src.web.db import _shift_iso

        assert _shift_iso("2026-10-24T04:50:35Z", -1800) == "2026-10-24T04:20:35Z"
        assert _shift_iso("2026-10-24T04:50:35Z", 1800) == "2026-10-24T05:20:35Z"

    # ------------------------------------------------------------------
    # Defect 6 — a job that died during the KB publish stayed
    # ``KB_PROCESSING`` forever.
    #
    # ``_run_job`` used to set ``finished_at`` *before* the KB stage, so
    # a worker that died mid-publish left a row with a status that says
    # "in flight" AND a ``finished_at``.  The reaper filtered on
    # ``finished_at IS NULL`` and therefore never touched it: the job
    # stayed ``KB_PROCESSING`` forever and the UI polled a job that could
    # never finish.  Two rows from 2026-09-29 were still stuck that way.
    # ------------------------------------------------------------------

    def test_a_stale_kb_processing_job_is_reaped(self, tmp_path: Path):
        from src.web import db as webdb

        db_path = tmp_path / "app.db"
        webdb.init_db(db_path)
        job_id = self._job(db_path)
        webdb.update_job(
            job_id, status="KB_PROCESSING", started=True, db_path=db_path
        )

        stale = "2020-01-01T00:00:00Z"
        with webdb.connect(db_path) as con:
            con.execute(
                "UPDATE ingest_job SET updated_at = ?, created_at = ? WHERE id = ?",
                (stale, stale, job_id),
            )

        reaped = webdb.reap_orphaned_jobs(
            db_path=db_path, now="2020-01-01T02:00:00Z"
        )
        assert job_id in reaped
        job = webdb.get_job(job_id, db_path=db_path)
        assert job.status == "FAILED"
        assert "orphaned" in (job.error or "")
        assert job.finished_at is not None

    def test_a_kb_processing_job_with_a_finished_at_is_still_reaped(
        self, tmp_path: Path
    ):
        """The contradictory row — status says in-flight, finished_at set.

        This is the exact shape the two stuck 2026-09-29 jobs had.
        """
        from src.web import db as webdb

        db_path = tmp_path / "app.db"
        webdb.init_db(db_path)
        job_id = self._job(db_path)
        webdb.update_job(
            job_id,
            status="KB_PROCESSING",
            started=True,
            finished=True,
            db_path=db_path,
        )

        stale = "2020-01-01T00:00:00Z"
        with webdb.connect(db_path) as con:
            con.execute(
                "UPDATE ingest_job SET updated_at = ? WHERE id = ?", (stale, job_id)
            )

        reaped = webdb.reap_orphaned_jobs(
            db_path=db_path, now="2020-01-01T02:00:00Z"
        )
        assert job_id in reaped, (
            "job KB_PROCESSING đã set finished_at nhưng process chết "
            "giữa chừng phải được reap, nếu không nó treo vĩnh viễn"
        )
        assert webdb.get_job(job_id, db_path=db_path).status == "FAILED"

    def test_a_fresh_kb_processing_job_is_not_reaped(self, tmp_path: Path):
        from src.web import db as webdb

        db_path = tmp_path / "app.db"
        webdb.init_db(db_path)
        job_id = self._job(db_path)
        webdb.update_job(
            job_id, status="KB_PROCESSING", started=True, db_path=db_path
        )

        reaped = webdb.reap_orphaned_jobs(
            db_path=db_path, now="2020-01-01T00:05:00Z"
        )
        assert job_id not in reaped
        assert webdb.get_job(job_id, db_path=db_path).status == "KB_PROCESSING"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
