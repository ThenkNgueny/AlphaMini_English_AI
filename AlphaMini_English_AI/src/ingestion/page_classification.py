"""Page classification for scanned / mixed / born-digital inputs.

Why this module exists
----------------------
Before this module the decision "does this page need OCR?" was a single
boolean::

    use_ocr = page.kind == "image" or (page.kind == "pdf" and not native_clean)

That rule reads the *native text layer* as all-or-nothing.  A page whose
text layer holds nothing but a watermark (``SACHHOC.COM``) is "not empty",
so the page was classified ``TEXT_LAYER`` and **never sent to OCR** — the
entire scanned page was silently dropped even though it carried the whole
lesson.  That is content loss, not a rounding error.

The classifier below replaces the boolean with a measurement of what the
text layer actually contains, and it always answers the same question:
*given the text we can extract without OCR, what is the best source of
truth for this page?*  OCR is added — never skipped — whenever the native
layer cannot be trusted to carry the page's content.

The four classes
----------------
``TEXT_PAGE``
    The native text layer carries the page: enough characters, spread over
    enough of the page area.  Native extraction is authoritative; OCR is
    not needed.

``IMAGE_PAGE``
    The native text layer carries no usable content (a scan).  OCR is the
    only source of truth.

``MIXED_PAGE``
    The native text layer carries *some* real content but covers only a
    part of the page, and the page also carries raster artwork.  Both
    sources are needed: native text is kept, OCR adds what the layer
    misses.

``LOW_QUALITY_PAGE``
    Neither source yields usable text (a blank page, a pure illustration,
    a page whose OCR produced nothing).  The page is recorded, flagged,
    and never silently treated as "done".

Thresholds are *measured*, not guessed: they are expressed as ratios and
were calibrated against the real corpus (see ``tests/test_page_classification.py``
and the ledger entry for this change).
"""

from __future__ import annotations

__version__ = "1.1.0"

import math
import re
from dataclasses import dataclass, field

#: A native text layer with at least this many content-bearing characters
#: is considered to carry real content.
#:
#: Calibrated against the corpus: the only native text found on the
#: scanned pages was a 10-character watermark (``SACHHOC.COM`` → 10
#: content characters) and a 14-character URL (``www.minh-pham.info``).
#: Both are far below this bound, while the smallest *real* text page
#: measured 29 characters.  20 sits between the two populations.
MIN_NATIVE_CHARS = 20

#: A native text layer is considered to *cover* the page when the area of
#: its text boxes covers at least this fraction of the page area.
#:
#: The bound must sit **above** the coverage a watermark produces, or a
#: watermark would count as "covering the page".  Measured on the
#: corpus: the largest watermark measured 1.26 % of the sheet (it is
#: drawn in a 48 pt font), while a real text page covers 30 %.  5 %
#: separates the two populations with a wide margin.
#:
#: A page whose layer covers less than this is *not* answered by the
#: layer alone: it is classified MIXED_PAGE and OCR adds the rest.
MIN_NATIVE_COVERAGE = 0.05

#: Below this many characters the OCR output is treated as "nothing was
#: recognised" rather than "a short page".
#:
#: The OCR reads the *picture*, so whatever it returns is content that
#: really is on the page — the recogniser's mean confidence on the
#: corpus was 0.965.  The bound therefore only has to separate "text"
#: from "noise": 3 content characters is the shortest real label
#: ("a", "1.") and far above a stray mark.
MIN_OCR_CHARS = 3

#: Characters that are pure decoration: they carry no linguistic content
#: and must not make a page look like it has a text layer.  Whitespace is
#: decoration too — a layer of spaces is not content.
_DECORATION_CHARS = re.compile(r"[^0-9A-Za-zÀ-ỹ]+")


def classifier_identity() -> dict:
    """Return the identity of the classifier's decision rules.

    This is the *single source of truth* for "does the classifier still
    behave the same?".  It carries the module version **and** the
    calibrated thresholds, because a threshold change alters which
    pages are classified as text pages exactly as a version change does.

    Two independent cache layers must include this dict in their cache
    key, or a retuned threshold would silently keep serving results
    that were produced under the old rules:

    * the canonical run cache (:class:`src.ingestion.canonical_pipeline.
      InputCanonicalPipeline`), whose key is the SHA-256 of
      :meth:`configuration`;
    * the web upload dedup fingerprint
      (:func:`src.web.pipeline_fingerprint.compute_pipeline_fingerprint`),
      whose key is the SHA-256 of the module versions.

    The thresholds are floats, so they are rounded to a stable
    precision: an unchanged threshold must produce a byte-identical
    key.
    """

    return {
        "module": "src.ingestion.page_classification",
        "version": __version__,
        "min_native_chars": MIN_NATIVE_CHARS,
        "min_native_coverage": round(float(MIN_NATIVE_COVERAGE), 6),
        "min_ocr_chars": MIN_OCR_CHARS,
    }


def _effective_chars(text: str) -> int:
    """Count characters that could carry content.

    Punctuation and whitespace are decoration and are excluded, so a page
    covered in dots — or a layer that holds only spaces — is not mistaken
    for a text page.
    """

    if not text:
        return 0
    return len(_DECORATION_CHARS.sub("", text))


@dataclass(frozen=True)
class PageSignals:
    """Everything the classifier is allowed to look at.

    The classifier is deliberately a *pure function of signals*: it never
    reads a file, never opens a PDF and never knows a page number.  That
    keeps it testable and keeps the thresholds auditable.
    """

    #: Number of characters in the native (embedded) text layer.
    native_chars: int = 0
    #: Fraction of the page area covered by native text boxes (0.0 – 1.0).
    native_coverage: float = 0.0
    #: Whether the page carries raster artwork (an illustration or a
    #: scanned picture).  Artwork can carry text of its own — a label
    #: printed inside a picture — so a page with artwork is never
    #: answered by the native text layer alone.
    has_artwork: bool = False
    #: Number of characters the OCR pass returned.
    ocr_chars: int = 0
    #: Whether the OCR pass ran at all.
    ocr_ran: bool = False
    #: Whether the source is a plain text/Markdown document.  Such a
    #: document *is* its text layer — the whole file is the content —
    #: so the "does the layer cover the page" test does not apply to
    #: it.
    is_text_document: bool = False

    def to_dict(self) -> dict:
        return {
            "native_chars": self.native_chars,
            "native_coverage": round(self.native_coverage, 6),
            "has_artwork": self.has_artwork,
            "ocr_chars": self.ocr_chars,
            "ocr_ran": self.ocr_ran,
            "is_text_document": self.is_text_document,
        }


@dataclass(frozen=True)
class PageClassification:
    """The verdict plus the reason it was reached."""

    classification: str
    #: Whether OCR is required to obtain the page's content.
    needs_ocr: bool
    #: Whether the native text layer is trustworthy on its own.
    native_authoritative: bool
    #: Human-readable justification, stored with the page record.
    reason: str
    #: Extra machine-readable facts about the decision.
    signals: dict = field(default_factory=dict)


#: The four classes this module can return.
CLASSIFICATIONS = ("TEXT_PAGE", "IMAGE_PAGE", "MIXED_PAGE", "LOW_QUALITY_PAGE")


def classify_page(signals: PageSignals) -> PageClassification:
    """Classify one page from its measured signals.

    The rules, in order:

    1. **No usable text anywhere.**  Either the native layer is empty and
       OCR found nothing, or OCR never ran and the native layer is empty.
       -> ``LOW_QUALITY_PAGE``.  The page is recorded and flagged; it is
       never reported as successfully extracted.
    2. **Native layer carries the page.**  Enough characters *and* enough
       page coverage, and no artwork that could hide text of its own.
       -> ``TEXT_PAGE``; native text is authoritative.
    3. **Native layer carries some content but the page also holds
       artwork** (or the native layer covers only a part of the page).
       -> ``MIXED_PAGE``; native text is kept *and* OCR adds the rest.
    4. **Native layer is empty but OCR produced text.**
       -> ``IMAGE_PAGE``; OCR is the only source of truth.
    """

    native_chars = max(0, int(signals.native_chars))
    native_coverage = max(0.0, float(signals.native_coverage))
    ocr_chars = max(0, int(signals.ocr_chars))

    native_has_content = native_chars >= MIN_NATIVE_CHARS
    native_covers_page = native_coverage >= MIN_NATIVE_COVERAGE
    # A plain text/Markdown document *is* its own text layer: there is
    # no page to cover, so the coverage test does not apply to it.
    # Such a document is also trusted as soon as it holds anything at
    # all — it was authored, not scanned.
    if signals.is_text_document:
        native_covers_page = True
        native_has_content = native_chars > 0

    if native_has_content and native_covers_page and not signals.has_artwork:
        return PageClassification(
            classification="TEXT_PAGE",
            needs_ocr=False,
            native_authoritative=True,
            reason=(
                f"native layer carries {native_chars} chars over "
                f"{native_coverage:.2%} of the page"
            ),
            signals=signals.to_dict(),
        )

    if native_has_content:
        return PageClassification(
            classification="MIXED_PAGE",
            needs_ocr=True,
            native_authoritative=False,
            reason=(
                f"native layer carries {native_chars} chars over "
                f"{native_coverage:.2%} of the page; artwork present={signals.has_artwork}"
            ),
            signals=signals.to_dict(),
        )

    if ocr_chars >= MIN_OCR_CHARS:
        return PageClassification(
            classification="IMAGE_PAGE",
            needs_ocr=True,
            native_authoritative=False,
            reason=(
                f"no usable native text ({native_chars} chars); OCR produced "
                f"{ocr_chars} chars"
            ),
            signals=signals.to_dict(),
        )

    # Nothing usable from either source.
    if not signals.ocr_ran:
        reason = (
            f"no usable native text ({native_chars} chars) and OCR did not run"
        )
    else:
        reason = (
            f"no usable text: native {native_chars} chars, OCR {ocr_chars} chars"
        )
    return PageClassification(
        classification="LOW_QUALITY_PAGE",
        needs_ocr=True,
        native_authoritative=False,
        reason=reason,
        signals=signals.to_dict(),
    )


def native_text_quality(text: str) -> int:
    """Return the number of content-bearing characters in a native layer."""

    return _effective_chars(text or "")


def ocr_text_quality(text: str) -> int:
    """Return the number of content-bearing characters in an OCR result."""

    return _effective_chars(text or "")


def coverage_ratio(boxes: list[tuple[float, float, float, float]], page_area: float) -> float:
    """Return the fraction of the page covered by the given text boxes.

    ``boxes`` are ``(x0, y0, x1, y1)`` rectangles in page coordinates.
    Overlapping boxes are counted once (union area approximated by a
    sweep over a grid of the box edges), so a text page covered by many
    overlapping fragments is not reported as covered several times.
    """

    if not boxes or page_area <= 0:
        return 0.0
    xs = sorted({b[0] for b in boxes} | {b[2] for b in boxes})
    ys = sorted({b[1] for b in boxes} | {b[3] for b in boxes})
    if len(xs) < 2 or len(ys) < 2:
        return 0.0
    covered = 0.0
    for i in range(len(xs) - 1):
        x0, x1 = xs[i], xs[i + 1]
        if x1 <= x0:
            continue
        for j in range(len(ys) - 1):
            y0, y1 = ys[j], ys[j + 1]
            if y1 <= y0:
                continue
            mid_x = (x0 + x1) / 2.0
            mid_y = (y0 + y1) / 2.0
            if any(b[0] <= mid_x <= b[2] and b[1] <= mid_y <= b[3] for b in boxes):
                covered += (x1 - x0) * (y1 - y0)
    ratio = covered / page_area
    return max(0.0, min(1.0, ratio)) if math.isfinite(ratio) else 0.0


__all__ = [
    "CLASSIFICATIONS",
    "MIN_NATIVE_CHARS",
    "MIN_NATIVE_COVERAGE",
    "MIN_OCR_CHARS",
    "PageClassification",
    "PageSignals",
    "classify_page",
    "coverage_ratio",
    "native_text_quality",
    "ocr_text_quality",
]
