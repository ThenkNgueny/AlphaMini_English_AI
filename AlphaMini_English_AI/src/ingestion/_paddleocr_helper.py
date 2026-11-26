"""Subprocess helper that runs PaddleOCR inside the OCR-only venv.

Design mirrors :mod:`src.ingestion._rapidocr_helper`: the process reads one
JSON request from stdin, writes one JSON object to stdout, and exits 0 on
success / 1 on failure. Both helpers speak the *same* wire schema so
:class:`~src.ingestion.ocr_backend.OcrBackend` implementations differ only in
how they spawn the interpreter and which model names they pass.

Why a subprocess? PaddlePaddle wheels are ABI-locked to a specific CPython
minor version. The project venv (``.venv``) is CPython 3.13, but PaddleOCR
only ships cp311 wheels, so importing ``paddle`` in-process fails with
``DLL load failed``. Running here in ``.venv-ocr`` (CPython 3.11) keeps the
host interpreter clean and makes the OCR stack reproducible.

Two operating modes
-------------------
``one-shot`` (default, unchanged)
    Read one request, answer it, exit.  This is what the original helper
    did and what the retry test asserts.

``worker`` (``--worker``)
    Stay alive and answer *many* requests over the same stdin/stdout
    channel, keeping the PaddleOCR engine — and therefore the loaded
    models — warm.

Why the worker mode exists
--------------------------
Loading the detection and recognition models costs ~2.1 s, and with the
one-shot mode that cost was paid **once per page**: a 80-page book paid
it 80 times.  Worse, every page also paid the cost of importing
PaddleOCR and loading the inference libraries again (~1.5 s).  The worker
mode amortises both over the whole book.

The wire protocol is unchanged: one JSON object per line in, one JSON
object per line out.  A request may carry ``"op": "shutdown"``, which
makes the worker exit cleanly.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1


def _bbox_to_flat(bbox_raw: Any) -> list[float] | None:
    """Reduce a PaddleOCR polygon to a flat 8-float list."""

    if bbox_raw is None:
        return None
    data = bbox_raw
    if hasattr(data, "tolist"):
        data = data.tolist()
    if not isinstance(data, list) or not data:
        return None
    points: list[list[float]] = []
    for point in data:
        if hasattr(point, "tolist"):
            point = point.tolist()
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            return None
        try:
            points.append([float(point[0]), float(point[1])])
        except (TypeError, ValueError):
            return None
    if len(points) == 4:
        flat: list[float] = []
        for point in points:
            flat.extend(point)
        return flat
    return None


def _emit(payload: dict[str, Any]) -> None:
    """Write one JSON response.

    The trailing newline is what makes the line-oriented protocol work:
    in worker mode the parent reads the answer with ``readline()``, which
    only returns when a newline arrives.  Without it the parent would
    block forever.  The one-shot mode strips the payload before parsing,
    so the newline is harmless there.
    """

    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _build_config(request: dict[str, Any]) -> dict[str, Any]:
    """Build the PaddleOCR constructor arguments from a request."""

    config: dict[str, Any] = {
        "text_detection_model_name": request.get(
            "text_detection_model", "PP-OCRv6_medium_det"
        ),
        "text_recognition_model_name": request.get(
            "text_recognition_model", "PP-OCRv6_medium_rec"
        ),
        "device": request.get("device", "cpu"),
        "enable_mkldnn": bool(request.get("enable_mkldnn", False)),
        "use_doc_orientation_classify": False,
        "use_doc_unwarping": False,
        "use_textline_orientation": False,
    }
    model_cache_dir = request.get("model_cache_dir")
    if isinstance(model_cache_dir, str) and model_cache_dir:
        config["text_detection_model_dir"] = str(
            Path(model_cache_dir) / config["text_detection_model_name"]
        )
        config["text_recognition_model_dir"] = str(
            Path(model_cache_dir) / config["text_recognition_model_name"]
        )
    return config


def _words_from_result(predicted: Any) -> list[dict[str, Any]]:
    """Extract the word list from a PaddleOCR prediction result.

    Each materialized item exposes ``.json`` (property or method) with a
    ``res`` payload holding ``rec_texts`` / ``rec_scores`` / ``rec_polys``.
    """

    items = predicted if isinstance(predicted, list) else [predicted]
    words: list[dict[str, Any]] = []
    for item in items:
        data = getattr(item, "json", item)
        if callable(data):
            data = data()
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except json.JSONDecodeError:
                continue
        if isinstance(data, dict) and "res" in data:
            data = data["res"]
        if not isinstance(data, dict):
            continue
        rec_texts = data.get("rec_texts") or []
        rec_scores = data.get("rec_scores") or []
        rec_polys = data.get("rec_polys") or data.get("dt_polys") or []
        if not isinstance(rec_texts, list):
            continue
        for index, text in enumerate(rec_texts):
            if not isinstance(text, str) or not text.strip():
                continue
            score = rec_scores[index] if index < len(rec_scores) else None
            poly = rec_polys[index] if index < len(rec_polys) else None
            words.append(
                {
                    "text": text,
                    "bbox": _bbox_to_flat(poly),
                    "score": float(score) if score is not None else None,
                }
            )
    return words


def _validate_request(request: Any) -> str | None:
    """Return an error message when the request is malformed."""

    if not isinstance(request, dict):
        return "Request must be a JSON object"
    schema = request.get("schema_version")
    if schema != SCHEMA_VERSION:
        return f"Unsupported schema_version: {schema!r}"
    image_path = request.get("image_path")
    if not isinstance(image_path, str) or not Path(image_path).is_file():
        return f"image_path missing or not a file: {image_path!r}"
    return None


def _recognize(engine: Any, request: dict[str, Any]) -> dict[str, Any]:
    """Run one inference and return the response payload."""

    started = time.perf_counter()
    try:
        predicted = engine.predict(str(request["image_path"]))
        if isinstance(predicted, (dict, str, list, tuple)):
            materialized = predicted
        else:
            materialized = list(predicted)
    except Exception as exc:
        return {
            "status": "error",
            "error": f"PaddleOCR inference failed: {exc}",
        }
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
    return {
        "status": "ok",
        "schema_version": SCHEMA_VERSION,
        "page_number": int(request.get("page_number", 0) or 0),
        "elapsed_ms": elapsed_ms,
        "words": _words_from_result(materialized),
    }


def _make_engine(request: dict[str, Any]) -> Any:
    """Create the PaddleOCR engine for the given request."""

    from paddleocr import PaddleOCR  # type: ignore[import-not-found]

    return PaddleOCR(**_build_config(request))


def _run_worker() -> int:
    """Serve many requests over one stdin/stdout channel.

    The engine is created lazily on the first request so a worker that
    receives only a shutdown never pays for the model load.
    """

    engine: Any = None
    engine_error: str | None = None
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            request = json.loads(raw)
        except json.JSONDecodeError as exc:
            _emit({"status": "error", "error": f"Malformed JSON request: {exc}"})
            continue
        if isinstance(request, dict) and request.get("op") == "shutdown":
            _emit({"status": "ok", "schema_version": SCHEMA_VERSION, "words": []})
            return 0
        error = _validate_request(request)
        if error:
            _emit({"status": "error", "error": error})
            continue
        if engine is None and engine_error is None:
            try:
                engine = _make_engine(request)
            except Exception as exc:
                engine_error = f"PaddleOCR init failed: {exc}"
        if engine is None:
            _emit({"status": "error", "error": engine_error or "PaddleOCR unavailable"})
            continue
        _emit(_recognize(engine, request))
    return 0


def main() -> int:
    if "--worker" in sys.argv[1:]:
        return _run_worker()

    raw = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
    if not raw:
        _emit({"status": "error", "error": "Empty stdin payload"})
        return 1

    try:
        request = json.loads(raw)
    except json.JSONDecodeError as exc:
        _emit({"status": "error", "error": f"Malformed JSON request: {exc}"})
        return 1

    error = _validate_request(request)
    if error:
        _emit({"status": "error", "error": error})
        return 1

    try:
        engine = _make_engine(request)
    except Exception as exc:  # pragma: no cover - depends on environment
        _emit({"status": "error", "error": f"PaddleOCR init failed: {exc}"})
        return 1

    response = _recognize(engine, request)
    _emit(response)
    return 0 if response.get("status") == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
