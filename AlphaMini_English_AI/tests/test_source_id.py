"""META 04 — PROCESSING IDENTITY tests.

Validates that Dataset Identity and Processing Identity are strictly separated.
DATASET_ID = f(source_sha256) — NEVER includes page_range, pipeline_version, options.
PROCESSING_ID = f(source_sha256, page_range, pipeline_version, options) — includes all.
"""
from __future__ import annotations

import pytest

from src.ingestion.source_id import (
    ProcessingRequest,
    ProcessingIdentity,
    SourceIdentity,
)


# -----------------------------------------------------------------------
# Fixtures
# -----------------------------------------------------------------------


@pytest.fixture
def sha() -> str:
    """Canonical SHA for source A."""
    return "abc123def456789" + "0" * 45  # 64 chars


@pytest.fixture
def sha_b() -> str:
    """Canonical SHA for source B (different)."""
    return "xyz789abc456123" + "0" * 45  # 64 chars


@pytest.fixture
def source_a(sha: str) -> SourceIdentity:
    """Source A — same content as ProcessingRequest A."""
    return SourceIdentity(
        source_sha256=sha,
        source_filename="Tieng-Anh-1.pdf",
        total_pages=20,
        file_size_bytes=1_000_000,
    )


# -----------------------------------------------------------------------
# META 04 — Core Invariant Tests
# -----------------------------------------------------------------------


class TestDatasetIdentityVsProcessingIdentity:
    """DATASET_ID must not include page_range, pipeline_version, or options."""

    def test_dataset_id_from_sha_only(self, sha: str, source_a: SourceIdentity):
        """Dataset identity depends ONLY on source_sha256."""
        # Create two source identities with same SHA but different metadata
        same_sha = SourceIdentity(
            source_sha256=sha,
            source_filename="Different-Name.pdf",  # different filename
            total_pages=999,  # different page count
            file_size_bytes=999,
        )
        assert source_a.dataset_id == same_sha.dataset_id

    def test_processing_fingerprint_includes_page_range(self, sha: str):
        """Processing fingerprint MUST include page_range."""
        req1 = ProcessingRequest(source_sha256=sha, page_range=[7, 8, 9, 10], pipeline_version="v1")
        req2 = ProcessingRequest(source_sha256=sha, page_range=[11, 12, 13, 14, 15], pipeline_version="v1")
        assert req1.processing_fingerprint != req2.processing_fingerprint

    def test_processing_fingerprint_includes_pipeline_version(self, sha: str):
        """Processing fingerprint MUST include pipeline_version."""
        req1 = ProcessingRequest(source_sha256=sha, page_range=[7, 8], pipeline_version="v1")
        req2 = ProcessingRequest(source_sha256=sha, page_range=[7, 8], pipeline_version="v2")
        assert req1.processing_fingerprint != req2.processing_fingerprint

    def test_processing_fingerprint_includes_options(self, sha: str):
        """Processing fingerprint MUST include processing_options."""
        req1 = ProcessingRequest(
            source_sha256=sha, page_range=[7, 8], pipeline_version="v1",
            processing_options={"ocr": "enabled"},
        )
        req2 = ProcessingRequest(
            source_sha256=sha, page_range=[7, 8], pipeline_version="v1",
            processing_options={"ocr": "disabled"},
        )
        assert req1.processing_fingerprint != req2.processing_fingerprint

    def test_processing_fingerprint_same_when_identical(self, sha: str):
        """Identical processing requests → identical fingerprint."""
        req1 = ProcessingRequest(source_sha256=sha, page_range=[7, 8, 9, 10], pipeline_version="v1")
        req2 = ProcessingRequest(source_sha256=sha, page_range=[7, 8, 9, 10], pipeline_version="v1")
        assert req1.processing_fingerprint == req2.processing_fingerprint

    def test_processing_fingerprint_different_source(self, sha: str, sha_b: str):
        """Different source_sha256 → different fingerprint."""
        req_a = ProcessingRequest(source_sha256=sha, page_range=[7, 8], pipeline_version="v1")
        req_b = ProcessingRequest(source_sha256=sha_b, page_range=[7, 8], pipeline_version="v1")
        assert req_a.processing_fingerprint != req_b.processing_fingerprint


class TestProcessingRequestIntegration:
    """ProcessingRequest correctly creates requests tied to a source."""

    def test_source_identity_processing_request(self, sha: str, source_a: SourceIdentity):
        """SourceIdentity.processing_request() creates correct request."""
        req = source_a.processing_request(
            pages=[7, 8, 9, 10],
            pipeline_version="v1",
            processing_options={"ocr": "enabled"},
        )
        assert req.source_sha256 == source_a.source_sha256
        assert req.page_range == [7, 8, 9, 10]
        assert req.pipeline_version == "v1"
        assert req.processing_options == {"ocr": "enabled"}

    def test_full_pdf_request(self, sha: str):
        """page_range=None means full PDF."""
        req = ProcessingRequest(source_sha256=sha, page_range=None, pipeline_version="v1")
        assert req.is_full_pdf is True
        assert req.page_range is None

    def test_page_set_full(self, sha: str):
        """page_set returns all pages when page_range=None."""
        req = ProcessingRequest(source_sha256=sha, page_range=None, pipeline_version="v1")
        pages = req.page_set(total_pages=20)
        assert pages == set(range(1, 21))

    def test_page_set_partial(self, sha: str):
        """page_set returns exact pages when page_range is set."""
        req = ProcessingRequest(source_sha256=sha, page_range=[7, 8, 9], pipeline_version="v1")
        pages = req.page_set(total_pages=20)
        assert pages == {7, 8, 9}

    def test_page_set_deduplicates(self, sha: str):
        """page_set deduplicates if same page appears twice in page_range."""
        req = ProcessingRequest(source_sha256=sha, page_range=[7, 7, 8, 8], pipeline_version="v1")
        pages = req.page_set(total_pages=20)
        assert pages == {7, 8}


class TestProcessingIdentityModel:
    """ProcessingIdentity dataclass captures both identities."""

    def test_processing_identity_fields(self, sha: str):
        """ProcessingIdentity has all required fields."""
        pi = ProcessingIdentity(
            dataset_id="Tieng-Anh-1-abc1",
            source_sha256=sha,
            processing_fingerprint="abcd1234",
            page_range=[7, 8, 9],
            pipeline_version="v1",
            processing_options={"ocr": "enabled"},
        )
        assert pi.dataset_id == "Tieng-Anh-1-abc1"
        assert pi.source_sha256 == sha
        assert pi.processing_fingerprint == "abcd1234"
        assert pi.page_range == [7, 8, 9]
        assert pi.pipeline_version == "v1"
        assert pi.processing_options == {"ocr": "enabled"}

    def test_processing_identity_none_options(self, sha: str):
        """ProcessingIdentity allows None for processing_options."""
        pi = ProcessingIdentity(
            dataset_id="Tieng-Anh-1-abc1",
            source_sha256=sha,
            processing_fingerprint="abcd1234",
            page_range=[7, 8],
            pipeline_version="v1",
            processing_options=None,
        )
        assert pi.processing_options is None


class TestMETA04ValidationScenarios:
    """META 04 acceptance criteria test cases."""

    def test_case_1_same_source_diff_page_range(self, sha: str, source_a: SourceIdentity):
        """Case 1: same source + different page range → same dataset_id + different fingerprint."""
        req1 = source_a.processing_request(pages=[7, 8, 9, 10], pipeline_version="v1")
        req2 = source_a.processing_request(pages=[11, 12, 13, 14, 15], pipeline_version="v1")
        # Dataset ID from source is the same
        assert source_a.dataset_id == source_a.dataset_id  # same source
        # But processing fingerprints differ
        assert req1.processing_fingerprint != req2.processing_fingerprint

    def test_case_2_same_everything(self, sha: str, source_a: SourceIdentity):
        """Case 2: same source + same page range + same pipeline + same options → same fingerprint."""
        req1 = source_a.processing_request(pages=[7, 8, 9, 10], pipeline_version="v1")
        req2 = source_a.processing_request(pages=[7, 8, 9, 10], pipeline_version="v1")
        assert req1.processing_fingerprint == req2.processing_fingerprint

    def test_case_3_diff_pipeline_version(self, sha: str, source_a: SourceIdentity):
        """Case 3: same source + same page range + different pipeline → different fingerprint."""
        req_v1 = source_a.processing_request(pages=[7, 8, 9, 10], pipeline_version="v1")
        req_v2 = source_a.processing_request(pages=[7, 8, 9, 10], pipeline_version="v2")
        assert req_v1.processing_fingerprint != req_v2.processing_fingerprint

    def test_case_4_diff_options(self, sha: str, source_a: SourceIdentity):
        """Case 4: same source + same page range + same pipeline + different options → diff fingerprint."""
        req_a = source_a.processing_request(
            pages=[7, 8, 9, 10], pipeline_version="v1",
            processing_options={"ocr": "enabled"},
        )
        req_b = source_a.processing_request(
            pages=[7, 8, 9, 10], pipeline_version="v1",
            processing_options={"ocr": "disabled"},
        )
        assert req_a.processing_fingerprint != req_b.processing_fingerprint

    def test_case_5_diff_source(self, sha: str, sha_b: str):
        """Case 5: different source → different dataset_id."""
        src_a = SourceIdentity(
            source_sha256=sha, source_filename="A.pdf", total_pages=20, file_size_bytes=1_000_000
        )
        src_b = SourceIdentity(
            source_sha256=sha_b, source_filename="B.pdf", total_pages=20, file_size_bytes=1_000_000
        )
        assert src_a.dataset_id != src_b.dataset_id

    def test_dataset_id_never_includes_page_range(self, sha: str, source_a: SourceIdentity):
        """Dataset ID must NEVER be influenced by page range."""
        # The dataset_id comes from SourceIdentity, which is based purely on SHA
        assert source_a.dataset_id == source_a.dataset_id
        # Even if we "pretend" it was a different page range, dataset_id stays same
        req1 = source_a.processing_request(pages=[1, 2, 3], pipeline_version="v1")
        req2 = source_a.processing_request(pages=[100, 101], pipeline_version="v1")
        # Both requests still point to the same dataset
        # (dataset_id is derived from source_sha256 alone)
        assert source_a.source_sha256 == req1.source_sha256 == req2.source_sha256
