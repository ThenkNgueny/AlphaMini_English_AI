"""Page classification, text extraction, and canonical blocks — NO image extraction."""

#: Bumped to 2.0.0 when the page became classified by *measured signals*
#: (native chars + page coverage + artwork) instead of a boolean
#: "is the native text non-empty".  The decision decides whether a page
#: is OCR-ed, so it changes the extracted content.
__version__ = "2.0.0"

import hashlib
import json
import math
from pathlib import Path

from .cleaning import clean_text
from .page_classification import (
    PageSignals,
    classify_page,
    ocr_text_quality,
)


def ocr_cache_fingerprint(ocr_backend):
    """Return the cache-relevant fingerprint of an OCR backend.

    Only the parts that can change the *result* belong in the cache
    key: the models, the device, the OneDNN switch and the adapter
    version.  A backend without a fingerprint gets a class-based
    fallback, which is still stable.
    """

    fingerprint = getattr(ocr_backend, "fingerprint", None)
    if callable(fingerprint):
        fingerprint = fingerprint()
    if isinstance(fingerprint, dict):
        return fingerprint
    if fingerprint is None:
        cls = type(ocr_backend)
        return {"class": f"{cls.__module__}.{cls.__qualname__}"}
    return {"fingerprint": str(fingerprint)}


def process_page(
    page,
    *,
    source_hash,
    source_file,
    ocr_backend,
    watermarks=(),
    confidence_threshold=0.85,
    ocr_cache=None,
):
    """Process a single page: extract text (native or OCR), create blocks.

    NO image extraction, NO image storage, NO images.jsonl.
    Image is only used temporarily as an OCR intermediate and is NEVER saved.
    """
    prefix = f"d{source_hash[:24]}-p{page.page_number:04d}"
    provenance = {
        "source_file": source_file,
        "source_sha256": source_hash,
        "page_number": page.page_number,
    }
    blocks = []
    warnings = list(page.warnings)
    raw_sources = {}
    #: Whether this page's OCR came from the per-page cache.
    ocr_cache_hit = False

    # Preserve every native/raw text source before normalization.
    for name, raw in page.text_sources.items():
        path = f"raw/text/{prefix}-{name}.txt"
        raw_sources[name] = {"path": path, "raw_text": raw}

    native = page.text_sources.get("pypdf", page.text_sources.get("utf8", ""))
    native_clean = clean_text(native, watermarks=watermarks)["normalized_text"]

    # --- Page classification -------------------------------------------
    # The old rule was a boolean: "use OCR when the native text is
    # empty".  A page whose native layer holds only a watermark
    # ("SACHHOC.COM") is not empty, so the whole scanned page was
    # classified as a text page and never sent to OCR — the lesson was
    # silently lost.  The classifier below measures what the native
    # layer actually carries (characters + page coverage) and decides
    # from that.
    #
    # For an image input the native layer does not exist at all, so the
    # page is an IMAGE_PAGE by construction.
    has_artwork = bool(getattr(page, "has_artwork", False))
    if page.kind == "image":
        signals = PageSignals(
            native_chars=0,
            native_coverage=0.0,
            has_artwork=True,
            ocr_chars=0,
            ocr_ran=False,
        )
    elif page.kind == "text":
        # A text/Markdown input *is* its text layer: the whole file is
        # the content, so the coverage is 1.0 by definition.
        signals = PageSignals(
            native_chars=len(native_clean),
            native_coverage=1.0,
            has_artwork=has_artwork,
            ocr_chars=0,
            ocr_ran=False,
            is_text_document=True,
        )
    else:
        signals = PageSignals(
            native_chars=int(getattr(page, "native_chars", 0) or 0),
            native_coverage=float(getattr(page, "native_coverage", 0.0) or 0.0),
            has_artwork=has_artwork,
            ocr_chars=0,
            ocr_ran=False,
        )

    # A pre-classification for the decision *before* OCR runs: it answers
    # "does this page need OCR at all?".  After the OCR pass the same
    # classifier is re-evaluated with the measured OCR output, which is
    # what produces the final class.
    pre = classify_page(signals)
    use_ocr = pre.needs_ocr
    text_selected = (
        "markitdown"
        if page.text_sources.get("markitdown", "").strip()
        else ("pypdf" if page.kind == "pdf" else "utf8")
    )
    selected = "ocr" if use_ocr else text_selected
    status = "SUCCESS"

    if use_ocr:
        # Get page render for OCR (temporary only — not saved)
        temp_image_bytes = None
        for image in page.images:
            if image.role in ("page_render", "input_image"):
                temp_image_bytes = image.data
                break
        try:
            if temp_image_bytes is None:
                raise ValueError("No readable image for OCR")
            if ocr_cache is not None:
                # The per-page cache is consulted before the inference.
                # A hit costs no model call at all.
                hits_before = ocr_cache.hits
                result = ocr_cache.resolve(
                    page_number=page.page_number,
                    render_scale=getattr(page, "render_scale", None),
                    ocr_fingerprint=ocr_cache_fingerprint(ocr_backend),
                    recognize=lambda: ocr_backend.recognize(
                        temp_image_bytes, page_number=page.page_number
                    ),
                )
                if ocr_cache.hits > hits_before:
                    # NOT a warning: a cache hit is a normal outcome, and
                    # every warning becomes a review item.  It is
                    # recorded as a page fact instead.
                    ocr_cache_hit = True
            else:
                result = ocr_backend.recognize(
                    temp_image_bytes, page_number=page.page_number
                )
            raw_ocr = {"model": result.model, "words": [vars(word) for word in result.words]}
            path = f"raw/ocr/{prefix}.json"
            ocr_raw_text = "\n".join(word.text for word in result.words)
            raw_sources["ocr"] = {
                "path": path,
                "raw_text": ocr_raw_text,
            }
            for word in result.words:
                blocks.append(
                    make_block(
                        word.text,
                        prefix,
                        len(blocks) + 1,
                        provenance,
                        selected,
                        watermarks,
                        word.confidence,
                        word.bbox,
                        word.reading_order,
                        confidence_threshold,
                        model=result.model,
                        source_file=source_file,
                    )
                )
            # --- Final classification -----------------------------------
            # The same classifier is re-evaluated now that the OCR output
            # is known.  This is what distinguishes "a scanned page whose
            # OCR succeeded" (IMAGE_PAGE) from "a page where neither
            # source produced anything" (LOW_QUALITY_PAGE).
            post = classify_page(
                PageSignals(
                    native_chars=signals.native_chars,
                    native_coverage=signals.native_coverage,
                    has_artwork=signals.has_artwork,
                    ocr_chars=ocr_text_quality(ocr_raw_text),
                    ocr_ran=True,
                )
            )
            classification = post.classification
            if post.classification == "MIXED_PAGE" and native_clean:
                # The native layer carries content the OCR pass may have
                # missed.  Keep it — as a separate block — unless the OCR
                # text already contains it verbatim (then it would be a
                # duplicate, not lost content).
                if native_clean.strip().casefold() not in ocr_raw_text.casefold():
                    blocks.insert(
                        0,
                        make_block(
                            native_clean,
                            prefix,
                            len(blocks) + 1,
                            provenance,
                            text_selected,
                            watermarks,
                            None,
                            None,
                            0,
                            confidence_threshold,
                            source_file=source_file,
                        ),
                    )
                    warnings.append("MIXED_PAGE_NATIVE_TEXT_PRESERVED")
            if post.classification == "LOW_QUALITY_PAGE":
                warnings.append(f"LOW_QUALITY_PAGE:{post.reason}")
            if not blocks:
                if native_clean:
                    selected = text_selected
                    fallback_raw = page.text_sources.get(text_selected, native)
                    blocks.append(
                        make_block(
                            fallback_raw,
                            prefix,
                            1,
                            provenance,
                            selected,
                            watermarks,
                            None,
                            None,
                            1,
                            confidence_threshold,
                            source_file=source_file,
                        )
                    )
                    warnings.append("OCR_EMPTY_FALLBACK_NATIVE_TEXT")
                else:
                    warnings.append("NO_TEXT_DETECTED")
        except Exception as exc:
            classification = "LOW_QUALITY_PAGE"
            if native_clean:
                selected = text_selected
                fallback_raw = page.text_sources.get(text_selected, native)
                blocks.append(
                    make_block(
                        fallback_raw,
                        prefix,
                        1,
                        provenance,
                        selected,
                        watermarks,
                        None,
                        None,
                        1,
                        confidence_threshold,
                        source_file=source_file,
                    )
                )
                warnings.append(
                    f"OCR_FAILED_FALLBACK_NATIVE_TEXT:{type(exc).__name__}:{str(exc)[:240]}"
                )
            else:
                status = "FAILED"
                warnings.append(f"OCR_FAILED:{type(exc).__name__}:{str(exc)[:240]}")
    elif native_clean:
        raw = page.text_sources.get(selected, native)
        blocks.append(
            make_block(
                raw,
                prefix,
                1,
                provenance,
                selected,
                watermarks,
                None,
                None,
                1,
                confidence_threshold,
                source_file=source_file,
            )
        )
        classification = pre.classification
    else:
        warnings.append("EMPTY_TEXT_INPUT")
        classification = pre.classification

    record = {
        "page_id": prefix,
        "document_id": source_hash,
        "page_number": page.page_number,
        "classification": classification,
        "status": status,
        "extraction_method": (
            "OCR" if selected == "ocr" else "TEXT"
        ),
        "selected_source": selected,
        "raw_sources": raw_sources,
        "warnings": warnings,
        "width": page.width,
        "height": page.height,
        "dimension_unit": page.dimension_unit,
        # The scale actually used to render this page.  With adaptive
        # scaling it differs from the requested scale, and the block
        # bboxes are expressed in *this* pixel space — so the value has
        # to travel with the page.
        "render_scale": getattr(page, "render_scale", None) or None,
        # A cache hit is a normal outcome, not a defect — it is a fact
        # about how the page was produced, not a review reason.
        "ocr_cache_hit": ocr_cache_hit,
        "block_ids": [block["block_id"] for block in blocks],
        "blocks": blocks,
        "provenance": provenance,
    }
    return record, blocks


def make_block(
    raw,
    prefix,
    index,
    provenance,
    selected,
    watermarks,
    confidence,
    bbox,
    order,
    threshold,
    *,
    model=None,
    source_file=None,
):
    cleaned = clean_text(raw, watermarks=watermarks)
    reasons = cleaned.pop("review_reasons")
    if confidence is not None:
        if not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError("Invalid OCR confidence")
        if confidence < threshold:
            reasons.append("LOW_OCR_CONFIDENCE")
    elif selected == "ocr":
        reasons.append("OCR_CONFIDENCE_MISSING")
    if selected == "ocr" and bbox is None:
        reasons.append("OCR_LAYOUT_MISSING")

    if selected == "ocr":
        method = "ocr"
    elif source_file and Path(source_file).suffix.lower() == ".pdf":
        method = "markitdown_or_pypdf"
    else:
        method = "text"

    return {
        "block_id": f"{prefix}-b{index:04d}",
        "document_id": provenance["source_sha256"],
        "page_number": provenance["page_number"],
        "block_type": "TextBlock",
        **cleaned,
        "layout": {
            "bbox": bbox,
            "coordinate_space": "cleaned_image_pixel" if bbox is not None else None,
            "reading_order": order,
            "reading_order_source": "backend" if selected == "ocr" else "page_text",
        },
        "quality": {
            "confidence": confidence,
            "needs_review": bool(reasons),
            "review_reasons": reasons,
        },
        "provenance": {
            **provenance,
            "method": method,
            "extractor": "PaddleOCR" if selected == "ocr" else selected,
            "model": model,
        },
    }
