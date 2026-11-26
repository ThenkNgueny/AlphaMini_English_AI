from __future__ import annotations

#: Bumped to 2.0.0 when the PaddleOCR backend learned to keep a
#: *persistent* worker process alive across pages instead of paying the
#: model start-up on every page.  The recognised text is unchanged, but
#: the backend's behaviour (and its latency) changed.
__version__ = "2.0.0"

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
from typing import Protocol


# ---------------------------------------------------------------------------
# Subprocess isolation note.
#
# The project venv (.venv, Python 3.13) cannot load PaddlePaddle at all: the
# published 3.3.1 wheel is cp311, so ``import paddle`` dies with
# "DLL load failed" and paddleocr drags in a matching cp311 paddlex.
#
# To keep OCR execution reproducible we isolate it in a sibling venv
# ``.venv-ocr`` built from CPython 3.11 with the PaddlePaddle/PaddleOCR
# wheels. Both helpers are spawned with that interpreter and
# ``PYTHONPATH=""`` to defeat any global PYTHONPATH injection that would
# otherwise pull unrelated site-packages from the host environment.
# ---------------------------------------------------------------------------

_DEFAULT_OCR_VENV = Path(__file__).resolve().parents[2] / ".venv-ocr"
_HELPER_MODULE = "src.ingestion._rapidocr_helper"


# Markers in subprocess stderr that signal a transient PaddlePaddle error
# worth retrying once. PaddlePaddle 3.3.1 + OneDNN intermittently raises the
# ArrayAttribute<pir::DoubleAttribute> conversion error on cold start, and
# re-running inside a fresh subprocess almost always succeeds. We deliberately
# keep the list narrow so permanent failures (image missing, bad request)
# still surface immediately.
_TRANSIENT_PADDLE_MARKERS: tuple[str, ...] = (
    "ConvertPirAttribute2RuntimeAttribute",
    "Could not find files for the given pattern",
    "PaddleOCR init failed",
)


def _should_retry_stderr(stderr: str) -> bool:
    """Return True when stderr looks like a known-transient Paddle hiccup."""

    return any(marker in stderr for marker in _TRANSIENT_PADDLE_MARKERS)


def _run_ocr_subprocess(
    *,
    python: str,
    helper_module: str,
    request_payload: dict,
    project_root: Path,
    timeout: float,
    label: str,
    max_attempts: int = 2,
) -> subprocess.CompletedProcess:
    """Spawn the OCR helper subprocess, retrying once on transient failures.

    Returns the ``CompletedProcess`` from the final (possibly retried) attempt.
    Raises the last ``RuntimeError`` if every attempt failed.
    """

    payload = json.dumps(request_payload, ensure_ascii=False).encode("utf-8")
    env = {**os.environ, "PYTHONPATH": ""}
    cmd = [python, "-m", helper_module]
    last_error: RuntimeError | None = None
    for attempt in range(1, max_attempts + 1):
        completed = subprocess.run(
            cmd,
            cwd=str(project_root),
            input=payload,
            capture_output=True,
            env=env,
            timeout=timeout,
            check=False,
        )
        if completed.returncode == 0:
            return completed
        stderr_text = completed.stderr.decode("utf-8", errors="replace").strip()
        stdout_text = completed.stdout.decode("utf-8", errors="replace").strip()
        last_error = RuntimeError(
            f"{label} helper exited with code {completed.returncode}: "
            f"{stderr_text or stdout_text or '(no output)'}"
        )
        if attempt < max_attempts and _should_retry_stderr(stderr_text):
            continue
        raise last_error
    # Defensive: loop body always raises or returns, but keep the type-checker
    # happy by surfacing the last error if we somehow exit the loop.
    assert last_error is not None  # pragma: no cover - defensive
    raise last_error


def _ocr_venv_python() -> str:
    """Locate the Python interpreter inside the OCR-only venv.

    Resolution order:
      1. ``ALPHAMINI_OCR_PYTHON`` environment variable (explicit override).
      2. ``.venv-ocr\\Scripts\\python.exe`` next to the project root.
      3. ``.venv-ocr/bin/python`` (POSIX fallback for tests/CI).
    """

    override = os.environ.get("ALPHAMINI_OCR_PYTHON")
    if override:
        return override
    candidates = (
        _DEFAULT_OCR_VENV / "Scripts" / "python.exe",
        _DEFAULT_OCR_VENV / "bin" / "python",
    )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise FileNotFoundError(
        "OCR helper venv not found at "
        f"{_DEFAULT_OCR_VENV}. Create it from CPython 3.11 via "
        "`.venv-ocr/Scripts/python.exe -m pip install paddlepaddle==3.3.1 "
        "paddleocr==3.7.0 rapidocr-onnxruntime Pillow numpy opencv-python "
        "PyYAML onnxruntime pyclipper shapely`."
    )


def _probe_ocr_venv(statement: str, *, timeout: float = 180.0) -> bool:
    """Run ``statement`` inside the OCR venv and report whether it succeeded.

    Used for availability checks: importing PaddlePaddle into the project
    interpreter is meaningless (and fails) because its wheels target a
    different CPython ABI.
    """

    try:
        python = _ocr_venv_python()
    except FileNotFoundError:
        return False
    try:
        completed = subprocess.run(
            [python, "-c", statement],
            cwd=str(_DEFAULT_OCR_VENV.parent),
            capture_output=True,
            env={**os.environ, "PYTHONPATH": ""},
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0


@dataclass(frozen=True)
class OcrWord:
    text: str
    bbox: list[float] | None
    confidence: float | None
    reading_order: int


@dataclass(frozen=True)
class OcrResult:
    words: list[OcrWord]
    model: str


class OcrBackend(Protocol):
    def recognize(self, image_bytes: bytes, *, page_number: int) -> OcrResult:
        """Recognize one cleaned page image."""


class PaddleOcrBackend:
    """Subprocess adapter for PaddleOCR 3.x running in the OCR-only venv.

    Construction and fingerprint calculation never import Paddle/PaddleOCR —
    inference is delegated to ``src.ingestion._paddleocr_helper`` spawned with
    the ``.venv-ocr`` interpreter, because PaddlePaddle wheels are ABI-locked
    to CPython 3.11 while the project venv runs 3.13.
    """

    REQUIRED_MODEL_FILES = ("inference.json", "inference.pdiparams", "inference.yml")
    HELPER_MODULE = "src.ingestion._paddleocr_helper"
    SCHEMA_VERSION = 1

    def __init__(
        self,
        *,
        text_detection_model: str = "PP-OCRv6_medium_det",
        text_recognition_model: str = "PP-OCRv6_medium_rec",
        device: str = "cpu",
        enable_mkldnn: bool = False,
        model_cache_dir: str | Path | None = None,
        ocr_venv_python: str | None = None,
        timeout: float = 600.0,
        persistent: bool = True,
    ):
        self.model_name = f"paddleocr::{text_detection_model}/{text_recognition_model}"
        self.model_cache_dir = Path(model_cache_dir) if model_cache_dir is not None else (
            Path.home() / ".paddlex" / "official_models"
        )
        self._config = {
            "text_detection_model_name": text_detection_model,
            "text_recognition_model_name": text_recognition_model,
            "device": device,
            "enable_mkldnn": enable_mkldnn,
            "use_doc_orientation_classify": False,
            "use_doc_unwarping": False,
            "use_textline_orientation": False,
        }
        self._python = ocr_venv_python or _ocr_venv_python()
        self._timeout = timeout
        # A persistent worker keeps the models warm across pages.  It can
        # be switched off (tests, one-off CLI calls) without changing the
        # result — only the wall time.
        self._persistent = bool(persistent)
        self._worker: _PersistentOcrWorker | None = None

    @property
    def fingerprint(self) -> dict:
        """Return a new serializable cache identity on every call."""
        from importlib.metadata import PackageNotFoundError, version

        versions = {}
        for package in ("paddleocr", "paddlepaddle", "paddlex"):
            try:
                versions[package] = version(package)
            except PackageNotFoundError:
                versions[package] = None
        return {
            "adapter_version": 4,
            **dict(self._config),
            "model_cache_dir": str(self.model_cache_dir),
            "versions": dict(versions),
        }

    def close(self) -> None:
        """Release the persistent worker, if one was started."""
        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.close()

    def __enter__(self) -> "PaddleOcrBackend":
        return self

    def __exit__(self, *_):
        self.close()

    def _model_dirs(self) -> tuple[Path, Path]:
        detection = self.model_cache_dir / self._config["text_detection_model_name"]
        recognition = self.model_cache_dir / self._config["text_recognition_model_name"]
        for directory in (detection, recognition):
            # PaddleX will populate the directory on first PaddleOCR() call
            # when inference.json is absent (download path).
            if not (directory / "inference.json").is_file():
                directory.mkdir(parents=True, exist_ok=True)
                continue
            missing = [name for name in self.REQUIRED_MODEL_FILES if not (directory / name).is_file()]
            if missing:
                raise FileNotFoundError(
                    f"OCR model cache incomplete: {directory} missing {', '.join(missing)}"
                )
        return detection, recognition

    def recognize(self, image_bytes: bytes, *, page_number: int) -> OcrResult:
        with tempfile.NamedTemporaryFile(
            suffix=".png", delete=False, dir=tempfile.gettempdir()
        ) as handle:
            handle.write(image_bytes)
            image_path = Path(handle.name)
        try:
            request = {
                "schema_version": self.SCHEMA_VERSION,
                "image_path": str(image_path),
                "page_number": page_number,
                "model_cache_dir": str(self.model_cache_dir),
                **self._config,
            }
            project_root = _DEFAULT_OCR_VENV.parent
            if self._persistent:
                # Warm worker: the models stay loaded across pages, so the
                # PaddleOCR start-up cost is paid once per book instead of
                # once per page.
                try:
                    payload_obj = self._worker_request(request, project_root)
                except RuntimeError:
                    # The worker is unusable (crash, unusable channel).
                    # Fall back to the one-shot helper, which is slower
                    # but independent of any previous state.
                    payload_obj = self._oneshot_request(request, project_root)
            else:
                payload_obj = self._oneshot_request(request, project_root)
        finally:
            image_path.unlink(missing_ok=True)

        # Both helpers share the same wire schema, so reuse the normaliser.
        return _normalize_rapid_result(payload_obj, self.model_name)

    # -- transport ---------------------------------------------------------

    def _worker_request(self, request: dict, project_root: Path) -> dict:
        """Send the request to the persistent worker."""
        worker = self._worker
        if worker is None:
            worker = _PersistentOcrWorker(
                python=self._python,
                helper_module=self.HELPER_MODULE,
                project_root=project_root,
                timeout=self._timeout,
                label="PaddleOCR",
            )
            self._worker = worker
        return worker.request(request)

    def _oneshot_request(self, request: dict, project_root: Path) -> dict:
        """Send the request through a fresh helper process."""
        completed = _run_ocr_subprocess(
            python=self._python,
            helper_module=self.HELPER_MODULE,
            request_payload=request,
            project_root=project_root,
            timeout=self._timeout,
            label="PaddleOCR",
        )

        stdout_text = completed.stdout.decode("utf-8", errors="replace").strip()
        stderr_text = completed.stderr.decode("utf-8", errors="replace").strip()

        if completed.returncode != 0:
            raise RuntimeError(
                f"PaddleOCR helper exited with code {completed.returncode}: "
                f"{stderr_text or stdout_text or '(no output)'}"
            )

        if not stdout_text:
            raise RuntimeError(
                "PaddleOCR helper produced empty stdout; stderr="
                f"{stderr_text or '(empty)'}"
            )

        try:
            payload_obj = json.loads(stdout_text)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                "PaddleOCR helper returned malformed JSON; raw="
                f"{stdout_text[:200]!r}"
            ) from exc

        if not isinstance(payload_obj, dict):
            raise RuntimeError("PaddleOCR helper JSON must be an object")

        if payload_obj.get("status") != "ok":
            raise RuntimeError(
                "PaddleOCR helper reported failure: "
                f"{payload_obj.get('error') or payload_obj}"
            )
        return payload_obj



# ---------------------------------------------------------------------------
# RapidOCR subprocess backend.
# ---------------------------------------------------------------------------


_RAPIDOCR_RESULT_SCHEMA_VERSION = 1


class RapidOcrBackend:
    """OCR backend that delegates to ``rapidocr_onnxruntime`` in ``.venv-ocr``.

    The companion helper module (``src.ingestion._rapidocr_helper``) is
    executed in the sibling OCR-only venv so that the heavy native
    dependencies (numpy cp313, onnxruntime cp313, opencv) load against a
    Python 3.13 ABI they actually support. Communication is JSON over
    stdin/stdout; the helper writes a single JSON object to stdout and
    exits with code 0 on success, 1 on failure.
    """

    def __init__(
        self,
        *,
        text_detection_model: str = "ch_PP-OCRv4_det",
        text_recognition_model: str = "ch_PP-OCRv4_rec",
        use_angle_cls: bool = True,
        lang: str = "en",
        ocr_venv_python: str | None = None,
        timeout: float = 300.0,
    ):
        # ``model_name`` is reported as part of OcrResult so caches key off it.
        self.model_name = (
            f"rapidocr::{text_detection_model}/{text_recognition_model}"
        )
        self._text_detection_model = text_detection_model
        self._text_recognition_model = text_recognition_model
        self._use_angle_cls = use_angle_cls
        self._lang = lang
        self._python = ocr_venv_python or _ocr_venv_python()
        self._timeout = timeout

    @property
    def fingerprint(self) -> dict:
        return {
            "adapter_version": _RAPIDOCR_RESULT_SCHEMA_VERSION,
            "backend": "rapidocr_subprocess",
            "text_detection_model": self._text_detection_model,
            "text_recognition_model": self._text_recognition_model,
            "use_angle_cls": self._use_angle_cls,
            "lang": self._lang,
            "python": self._python,
        }

    def recognize(self, image_bytes: bytes, *, page_number: int) -> OcrResult:
        with tempfile.NamedTemporaryFile(
            suffix=".png", delete=False, dir=tempfile.gettempdir()
        ) as handle:
            handle.write(image_bytes)
            image_path = Path(handle.name)
        try:
            request = {
                "schema_version": _RAPIDOCR_RESULT_SCHEMA_VERSION,
                "image_path": str(image_path),
                "page_number": page_number,
                "text_detection_model": self._text_detection_model,
                "text_recognition_model": self._text_recognition_model,
                "use_angle_cls": self._use_angle_cls,
                "lang": self._lang,
            }
            project_root = _DEFAULT_OCR_VENV.parent
            completed = _run_ocr_subprocess(
                python=self._python,
                helper_module=_HELPER_MODULE,
                request_payload=request,
                project_root=project_root,
                timeout=self._timeout,
                label="RapidOCR",
            )
        finally:
            image_path.unlink(missing_ok=True)

        stdout_text = completed.stdout.decode("utf-8", errors="replace").strip()
        stderr_text = completed.stderr.decode("utf-8", errors="replace").strip()

        if completed.returncode != 0:
            raise RuntimeError(
                f"RapidOCR helper exited with code {completed.returncode}: "
                f"{stderr_text or stdout_text or '(no output)'}"
            )

        if not stdout_text:
            raise RuntimeError(
                "RapidOCR helper produced empty stdout; stderr="
                f"{stderr_text or '(empty)'}"
            )

        try:
            payload_obj = json.loads(stdout_text)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                "RapidOCR helper returned malformed JSON; raw="
                f"{stdout_text[:200]!r}"
            ) from exc

        if not isinstance(payload_obj, dict):
            raise RuntimeError("RapidOCR helper JSON must be an object")

        if payload_obj.get("status") != "ok":
            raise RuntimeError(
                "RapidOCR helper reported failure: "
                f"{payload_obj.get('error') or payload_obj}"
            )

        return _normalize_rapid_result(payload_obj, self.model_name)


def _coerce_float(value: object) -> float | None:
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


def _normalize_rapid_result(payload: dict, model: str) -> OcrResult:
    """Translate RapidOCR helper output into ``OcrResult``.

    Helper shape (success)::

        {
            "status": "ok",
            "schema_version": 1,
            "words": [
                {"text": "...", "bbox": [[x1,y1], [x2,y2], ...], "score": 0.93}
            ]
        }
    """

    raw_words = payload.get("words", [])
    if not isinstance(raw_words, list):
        raise RuntimeError("RapidOCR helper 'words' must be a list")

    words: list[OcrWord] = []
    for order, raw in enumerate(raw_words, start=1):
        if not isinstance(raw, dict):
            continue
        text = raw.get("text")
        if not isinstance(text, str):
            continue
        bbox: list[float] | None = _flatten_bbox(raw.get("bbox"))
        confidence = _coerce_float(raw.get("score"))
        words.append(
            OcrWord(text=text, bbox=bbox, confidence=confidence, reading_order=order)
        )
    return OcrResult(words=words, model=model)


def _flatten_bbox(value: object) -> list[float] | None:
    """Reduce RapidOCR ``bbox`` payload to a flat 8-float polygon.

    Accepts either ``[[x1,y1], [x2,y2], [x3,y3], [x4,y4]]`` or the flat
    ``[x1, y1, x2, y2, x3, y3, x4, y4]`` form emitted by the helper. Any
    malformed entry becomes ``None`` so the caller can skip the box without
    crashing.
    """

    if not isinstance(value, list):
        return None
    if len(value) == 4 and all(
        isinstance(point, list) and len(point) == 2 for point in value
    ):
        nested = value
    elif len(value) == 8:
        nested = [
            [value[0], value[1]],
            [value[2], value[3]],
            [value[4], value[5]],
            [value[6], value[7]],
        ]
    else:
        return None
    flat: list[float] = []
    for point in nested:
        x = _coerce_float(point[0])
        y = _coerce_float(point[1])
        if x is None or y is None:
            return None
        flat.extend((x, y))
    return flat


def build_ocr_backend(
    prefer: str = "paddle",
    *,
    text_detection_model: str | None = None,
    text_recognition_model: str | None = None,
    model_cache_dir: str | Path | None = None,
) -> OcrBackend:
    """Factory: pick a working OCR backend by preference.

    ``prefer="paddle"`` (default) selects the PaddleOCR subprocess backend,
    which is the production OCR stack. ``prefer="rapidocr"`` keeps the
    lightweight ONNX path available for environments without PaddlePaddle.
    Either way inference runs inside ``.venv-ocr`` so a broken or partial
    Paddle install in the project venv can never break a real OCR run.
    """

    prefer_normalised = (prefer or "paddle").strip().lower()
    if prefer_normalised not in {"rapidocr", "rapidocr_persistent", "paddle"}:
        raise ValueError(
            f"Unknown OCR backend preference: {prefer!r}. "
            "Expected 'rapidocr', 'rapidocr_persistent' or 'paddle'."
        )
    if prefer_normalised == "paddle":
        kwargs: dict = {}
        if text_detection_model:
            kwargs["text_detection_model"] = text_detection_model
        if text_recognition_model:
            kwargs["text_recognition_model"] = text_recognition_model
        if model_cache_dir is not None:
            kwargs["model_cache_dir"] = model_cache_dir
        return PaddleOcrBackend(**kwargs)
    try:
        kwargs = {}
        if text_detection_model:
            kwargs["text_detection_model"] = text_detection_model
        if text_recognition_model:
            kwargs["text_recognition_model"] = text_recognition_model
        if prefer_normalised == "rapidocr_persistent":
            return RapidOcrPersistentBackend(**kwargs)
        return RapidOcrBackend(**kwargs)
    except FileNotFoundError:
        # Fall back to Paddle only when explicitly available; otherwise
        # surface the missing venv so callers can fix their environment.
        return PaddleOcrBackend()




class RapidOcrPersistentBackend(RapidOcrBackend):
    """Warm ONNX OCR worker across pages in a single source PDF.

    The one-shot RapidOcrBackend remains available and unchanged. Reusing
    the engine avoids repeated model imports that cost seconds per scan.
    The existing _PersistentOcrWorker manages process death and deadlines.
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._worker = _PersistentOcrWorker(
            python=self._python,
            helper_module=_HELPER_MODULE,
            project_root=_DEFAULT_OCR_VENV.parent,
            timeout=self._timeout,
            label="RapidOCR",
        )

    @property
    def fingerprint(self) -> dict:
        return {**super().fingerprint, "backend": "rapidocr_persistent",
                "worker_version": 1}

    def recognize(self, image_bytes: bytes, *, page_number: int) -> OcrResult:
        with tempfile.NamedTemporaryFile(
            suffix=".png", delete=False, dir=tempfile.gettempdir()
        ) as handle:
            handle.write(image_bytes)
            image_path = Path(handle.name)
        try:
            payload = self._worker.request({
                "schema_version": _RAPIDOCR_RESULT_SCHEMA_VERSION,
                "image_path": str(image_path),
                "page_number": page_number,
                "text_detection_model": self._text_detection_model,
                "text_recognition_model": self._text_recognition_model,
                "use_angle_cls": self._use_angle_cls,
                "lang": self._lang,
            })
        finally:
            image_path.unlink(missing_ok=True)
        return _normalize_rapid_result(payload, self.model_name)

    def close(self) -> None:
        self._worker.close()



class _PersistentOcrWorker:
    """A long-lived PaddleOCR helper process with a warm engine.

    Why this exists
    ---------------
    The one-shot helper pays the whole PaddleOCR start-up cost *per
    page*: importing PaddleOCR and loading the two models measured
    ~3.6 s before the first inference started.  For an 80-page book
    that is ~5 minutes of pure start-up, and none of it produces text.

    A worker keeps the process — and therefore the loaded models — alive
    and answers many requests over the same stdin/stdout channel, so
    only the *first* page pays the start-up.

    Robustness contract
    -------------------
    * A worker that dies (crash, OOM, timeout) is transparently
      respawned on the next request; the caller never sees the failure
      as long as one-shot fallback also fails.
    * Every request has its own timeout, so one slow page cannot hang
      the worker forever.
    * ``close()`` shuts the worker down; the process is never leaked.

    The class is intentionally private: the public contract is
    :class:`OcrBackend`.
    """

    def __init__(
        self,
        *,
        python: str,
        helper_module: str,
        project_root: Path,
        timeout: float,
        label: str = "PaddleOCR",
    ):
        self._python = python
        self._helper_module = helper_module
        self._project_root = project_root
        self._timeout = timeout
        self._label = label
        self._process: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._answers: "queue.Queue[str | None]" = queue.Queue()
        self._reader: threading.Thread | None = None

    # -- process lifecycle -------------------------------------------------

    def _spawn(self) -> subprocess.Popen:
        env = {**os.environ, "PYTHONPATH": ""}
        process = subprocess.Popen(
            [self._python, "-m", self._helper_module, "--worker"],
            cwd=str(self._project_root),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        self._reader = threading.Thread(
            target=self._pump_stdout,
            args=(process,),
            daemon=True,
        )
        self._reader.start()
        return process

    def _pump_stdout(self, process: subprocess.Popen) -> None:
        """Read the helper's answers into a queue.

        A dedicated thread is what makes the per-request timeout
        possible: ``readline()`` on the main thread would block forever
        if the helper hung.  Reading in a thread lets the main thread
        wait with a deadline and then treat the request as failed.
        """
        stream = process.stdout
        if stream is None:
            return
        try:
            for line in stream:
                self._answers.put(line)
        except (OSError, ValueError):
            pass
        finally:
            self._answers.put(None)

    def _ensure_process(self) -> subprocess.Popen:
        process = self._process
        if process is not None and process.poll() is None:
            return process
        # The previous worker is gone.  Its reader thread may have left a
        # stale answer (or the end-of-stream marker) in the queue; drain it
        # so the new worker's answer is not confused with the old one's.
        self._drain_answers()
        self._process = self._spawn()
        return self._process

    def _drain_answers(self) -> None:
        """Discard every answer left over from a previous worker."""
        while True:
            try:
                self._answers.get_nowait()
            except queue.Empty:
                return

    def _kill(self) -> None:
        process = self._process
        self._process = None
        if process is None:
            return
        try:
            if process.stdin is not None:
                process.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            process.kill()
        except (OSError, ValueError):
            pass
        try:
            process.wait(timeout=10)
        except (subprocess.TimeoutExpired, OSError):
            pass
        # The reader thread of the killed worker may still push the
        # end-of-stream marker into the queue.  Drop it now so the next
        # request is not answered by a dead worker.
        self._drain_answers()

    def close(self) -> None:
        """Shut the worker down; safe to call more than once."""
        with self._lock:
            process = self._process
            if process is None:
                return
            try:
                if process.stdin is not None:
                    process.stdin.write(
                        json.dumps({"op": "shutdown"}) + "\n"
                    )
                    process.stdin.flush()
                    process.wait(timeout=15)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
            self._kill()

    # -- request/response --------------------------------------------------

    def request(self, payload: dict) -> dict:
        """Send one request and return the parsed response.

        Raises ``RuntimeError`` when the worker cannot answer.
        """
        with self._lock:
            last_error: RuntimeError | None = None
            for attempt in (1, 2):
                try:
                    process = self._ensure_process()
                except (OSError, ValueError) as exc:
                    # The worker could not even be started (missing
                    # interpreter, permissions).  The caller falls back to
                    # the one-shot helper, which reports the real cause.
                    last_error = RuntimeError(
                        f"{self._label} worker could not start: {exc}"
                    )
                    self._kill()
                    continue
                try:
                    process.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                    process.stdin.flush()
                except (OSError, ValueError) as exc:
                    last_error = RuntimeError(
                        f"{self._label} worker I/O failed: {exc}"
                    )
                    self._kill()
                    continue
                try:
                    line = self._answers.get(timeout=self._timeout)
                except queue.Empty:
                    last_error = RuntimeError(
                        f"{self._label} worker timed out after {self._timeout:g}s"
                    )
                    self._kill()
                    continue
                if line is None:
                    last_error = RuntimeError(
                        f"{self._label} worker closed the channel"
                    )
                    self._kill()
                    continue
                try:
                    response = json.loads(line.strip())
                except json.JSONDecodeError as exc:
                    last_error = RuntimeError(
                        f"{self._label} worker returned malformed JSON: {exc}"
                    )
                    self._kill()
                    continue
                if not isinstance(response, dict):
                    last_error = RuntimeError(
                        f"{self._label} worker response must be an object"
                    )
                    self._kill()
                    continue
                if response.get("status") != "ok":
                    error = response.get("error") or response
                    raise RuntimeError(
                        f"{self._label} worker reported failure: {error}"
                    )
                return response
            raise last_error or RuntimeError(f"{self._label} worker unavailable")

    def __enter__(self) -> "_PersistentOcrWorker":
        return self

    def __exit__(self, *_):
        self.close()


def list_available_backends() -> dict[str, bool]:
    """Return which backends are currently usable in this environment.

    Paddle is probed inside the OCR venv (its wheels are ABI-locked to a
    different CPython), never by importing into the project interpreter.
    """

    rapidocr_ok = False
    paddle_ok = False
    try:
        RapidOcrBackend()
        rapidocr_ok = True
    except Exception:
        rapidocr_ok = False
    paddle_ok = _probe_ocr_venv("import paddleocr, paddle; print(paddle.__version__)")
    return {"rapidocr": rapidocr_ok, "paddle": paddle_ok}
