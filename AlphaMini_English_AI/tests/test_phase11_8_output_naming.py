"""Test Phase 11.8: dat ten output theo pages range."""
from __future__ import annotations

from src.canonical.service import _slugify
from src.ingestion.storage import _RUN_ID, _build_run_id


def test_build_run_id_with_pages_range() -> None:
    ts = "20260916T072802858066Z-f9a6885125a44877b9ee480dfd7f084b"
    run = _build_run_id(ts, 1, 3)
    assert run == f"pages-1-3__{ts}"
    assert _RUN_ID.fullmatch(run)


def test_build_run_id_with_pages_to_zero_uses_all() -> None:
    ts = "20260916T072802858066Z-f9a6885125a44877b9ee480dfd7f084b"
    run = _build_run_id(ts, 1, 0)
    assert run == f"pages-1-all__{ts}"
    assert _RUN_ID.fullmatch(run)


def test_build_run_id_without_pages_uses_legacy() -> None:
    ts = "20260916T072802858066Z-f9a6885125a44877b9ee480dfd7f084b"
    run = _build_run_id(ts, None, None)
    assert run == ts
    assert _RUN_ID.fullmatch(run)


def test_build_run_id_partial_pages_falls_back_to_legacy() -> None:
    ts = "20260916T072802858066Z-f9a6885125a44877b9ee480dfd7f084b"
    assert _build_run_id(ts, 1, None) == ts
    assert _build_run_id(ts, None, 3) == ts


def test_run_id_regex_matches_legacy_format() -> None:
    legacy = "20260916T072802858066Z-f9a6885125a44877b9ee480dfd7f084b"
    assert _RUN_ID.fullmatch(legacy)


def test_run_id_regex_matches_new_format() -> None:
    new = "pages-1-3__20260916T072802858066Z-f9a6885125a44877b9ee480dfd7f084b"
    assert _RUN_ID.fullmatch(new)


def test_run_id_regex_matches_all_label() -> None:
    new = "pages-1-all__20260916T072802858066Z-f9a6885125a44877b9ee480dfd7f084b"
    assert _RUN_ID.fullmatch(new)


def test_run_id_regex_rejects_bad_format() -> None:
    assert not _RUN_ID.fullmatch("garbage")
    assert not _RUN_ID.fullmatch("pages-abc-def__" + "x" * 32)
    assert not _RUN_ID.fullmatch("pages-1-X__" + "x" * 32)


def test_slugify_returns_string() -> None:
    assert isinstance(_slugify("Book A"), str)
    assert _slugify("Book (Global)").startswith("Book")
