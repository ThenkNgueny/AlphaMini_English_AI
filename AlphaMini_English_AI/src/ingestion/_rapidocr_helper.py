"""Standalone helper executed by :class:`RapidOcrBackend`.

Run via subprocess inside the sibling ``.venv-ocr`` so that
``rapidocr_onnxruntime`` and its C-extension dependencies
(numpy cp313, onnxruntime cp313, opencv) load against the Python
3.13 ABI that actually supports them. The project venv (``.venv``)
still runs on Python 3.13 but ships a mix of ``cp311``/``cp313``
wheels, so we keep OCR isolated.

Protocol
========

Input (stdin): UTF-8 encoded JSON object with these fields:

* ``schema_version`` (int, currently ``1``)
* ``image_path`` (str) - path to a PNG/JPEG file on disk
* ``page_number`` (int)
* ``text_detection_model`` (str)
* ``text_recognition_model`` (str)
* ``use_angle_cls`` (bool)
* ``lang`` (str)

Output (stdout): UTF-8 encoded JSON. Success::

    {
      "status": "ok",
      "schema_version": 1,
      "page_number": <int>,
      "elapsed_ms": <float>,
      "words": [
        {"text": "...", "bbox": [[x1,y1], [x2,y2], ...], "score": 0.93}
      ]
    }

Failure::

    {"status": "error", "error": "<message>"}

Exit codes: ``0`` on success, ``1`` on failure.
"""

from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path
from typing import Any


SCHEMA_VERSION = 1


def _coerce_float(value: Any) -> float | None:
    """Match the host ``_coerce_float`` semantics without importing the package."""

    if value is None:
        return None
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, str):
        try:
            number = float(value)
        except ValueError:
            return None
        return number if math.isfinite(number) else None
    return None


def _bbox_to_flat(raw: Any) -> list[float] | None:
    """Convert RapidOCR bbox into 8-float polygon ``[x1,y1,...,x4,y4]`` or ``None``."""

    if not isinstance(raw, list) or len(raw) != 4:
        return None
    if not all(isinstance(point, list) and len(point) == 2 for point in raw):
        return None
    flat: list[float] = []
    for point in raw:
        x = _coerce_float(point[0])
        y = _coerce_float(point[1])
        if x is None or y is None:
            return None
        flat.extend((x, y))
    return flat


def _normalise_word(raw: Any) -> dict[str, Any] | None:
    """Drop non-conforming entries early to keep caller data clean."""

    if not isinstance(raw, list) or len(raw) < 2:
        return None
    bbox_raw = raw[0]
    text = raw[1]
    score_raw = raw[2] if len(raw) >= 3 else None
    text_str = text if isinstance(text, str) else None
    if text_str is None:
        return None
    return {
        "text": text_str,
        "bbox": _bbox_to_flat(bbox_raw),
        "score": _coerce_float(score_raw),
    }


def _emit(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))
    sys.stdout.flush()


def main() -> int:
    raw = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
    if not raw:
        _emit({"status": "error", "error": "Empty stdin payload"})
        return 1

    try:
        request = json.loads(raw)
    except json.JSONDecodeError as exc:
        _emit({"status": "error", "error": f"Malformed JSON request: {exc}"})
        return 1

    if not isinstance(request, dict):
        _emit({"status": "error", "error": "Request must be a JSON object"})
        return 1

    schema = request.get("schema_version")
    if schema != SCHEMA_VERSION:
        _emit(
            {
                "status": "error",
                "error": f"Unsupported schema_version: {schema!r}",
            }
        )
        return 1

    image_path = request.get("image_path")
    if not isinstance(image_path, str) or not Path(image_path).is_file():
        _emit(
            {
                "status": "error",
                "error": f"image_path missing or not a file: {image_path!r}",
            }
        )
        return 1

    try:
        # Heavy native imports happen here — that is the whole point of
        # isolating this script in ``.venv-ocr``.
        from rapidocr_onnxruntime import RapidOCR  # type: ignore[import-not-found]
    except Exception as exc:  # pragma: no cover - depends on environment
        _emit({"status": "error", "error": f"rapidocr_onnxruntime import failed: {exc}"})
        return 1

    try:
        engine = RapidOCR(
            text_detection_model_name=request.get(
                "text_detection_model", "ch_PP-OCRv4_det"
            ),
            text_recognition_model_name=request.get(
                "text_recognition_model", "ch_PP-OCRv4_rec"
            ),
            use_angle_cls=bool(request.get("use_angle_cls", True)),
            lang=request.get("lang", "en"),
        )
    except TypeError:
        # Older rapidocr_onnxruntime builds accept only a subset of kwargs.
        engine = RapidOCR(
            text_detection_model_name=request.get(
                "text_detection_model", "ch_PP-OCRv4_det"
            ),
            text_recognition_model_name=request.get(
                "text_recognition_model", "ch_PP-OCRv4_rec"
            ),
            use_angle_cls=bool(request.get("use_angle_cls", True)),
        )

    started = time.perf_counter()
    try:
        result, _elapsed = engine(image_path)
    except Exception as exc:
        _emit({"status": "error", "error": f"RapidOCR inference failed: {exc}"})
        return 1
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)

    raw_words = result if isinstance(result, list) else None
    words: list[dict[str, Any]] = []
    if raw_words:
        for entry in raw_words:
            normalised = _normalise_word(entry)
            if normalised is not None:
                words.append(normalised)

    _emit(
        {
            "status": "ok",
            "schema_version": SCHEMA_VERSION,
            "page_number": int(request.get("page_number", 0) or 0),
            "elapsed_ms": elapsed_ms,
            "words": words,
        }
    )
    return 0


def _worker_main() -> int:
    """Persistent JSONL OCR worker: one ONNX model load per textbook.

    Each line carries one full image path. No image bytes are retained after
    the request, and stdout remains a strict one-JSON-object-per-line channel.
    The original one-shot entry point is unaffected.
    """
    try:
        from rapidocr_onnxruntime import RapidOCR
    except Exception as exc:
        sys.stdout.write(json.dumps({"status": "error", "error": f"Import failed: {exc}"}) + "\n")
        sys.stdout.flush()
        return 1
    engine = None
    model_params = None
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            req = json.loads(line)
            if not isinstance(req, dict):
                raise ValueError("Expected a JSON object")
            if req.get("op") == "shutdown":
                return 0
            if req.get("schema_version") != SCHEMA_VERSION:
                raise ValueError("Unsupported RapidOCR schema")
            image = req.get("image_path")
            if not isinstance(image, str) or not Path(image).is_file():
                raise FileNotFoundError("OCR image is missing")
            params = (
                req.get("text_detection_model", "ch_PP-OCRv4_det"),
                req.get("text_recognition_model", "ch_PP-OCRv4_rec"),
                bool(req.get("use_angle_cls", True)),
                req.get("lang", "en"),
            )
            if engine is None or params != model_params:
                try:
                    engine = RapidOCR(
                        text_detection_model_name=params[0],
                        text_recognition_model_name=params[1],
                        use_angle_cls=params[2], lang=params[3],
                    )
                except TypeError:
                    engine = RapidOCR(
                        text_detection_model_name=params[0],
                        text_recognition_model_name=params[1],
                        use_angle_cls=params[2],
                    )
                model_params = params
            started = time.perf_counter()
            raw_words, _ = engine(image)
            words = [normal for normal in
                (_normalise_word(item) for item in (raw_words or []))
                if normal is not None]
            payload = {
                "status": "ok", "schema_version": SCHEMA_VERSION,
                "page_number": int(req.get("page_number") or 0),
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
                "words": words,
            }
        except Exception as exc:
            payload = {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(_worker_main() if "--worker" in sys.argv[1:] else main())
