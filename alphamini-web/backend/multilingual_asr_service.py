from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import numpy as np
from faster_whisper import WhisperModel
from faster_whisper.vad import VadOptions, get_speech_timestamps

HOST = os.getenv("ALPHA_ASR_HOST", "0.0.0.0")
PORT = int(os.getenv("ALPHA_ASR_PORT", "8798"))
MODEL_NAME = os.getenv("ALPHA_ASR_MODEL", "small").strip() or "small"
FALLBACK_MODEL_NAME = os.getenv("ALPHA_ASR_FALLBACK_MODEL", "base").strip() or "base"
COMPUTE_TYPE = os.getenv("ALPHA_ASR_COMPUTE_TYPE", "int8").strip() or "int8"
CPU_THREADS = max(1, int(os.getenv("ALPHA_ASR_CPU_THREADS", "4")))
TOKEN_TTL = max(90.0, float(os.getenv("ALPHA_ASR_TOKEN_TTL", "180")))
MAX_AUDIO_BYTES = max(65536, int(os.getenv("ALPHA_ASR_MAX_AUDIO_BYTES", str(2 * 1024 * 1024))))
SAMPLE_RATE = int(os.getenv("ALPHA_ASR_SAMPLE_RATE", "32000"))
VOICE_FILTER_ENABLED = os.getenv("ALPHA_ASR_VOICE_FILTER", "true").lower() == "true"
VOICE_VAD_THRESHOLD = float(os.getenv("ALPHA_ASR_VAD_THRESHOLD", "0.50"))
VOICE_VAD_NEG_THRESHOLD = float(os.getenv("ALPHA_ASR_VAD_NEG_THRESHOLD", "0.32"))
VOICE_MIN_SPEECH_MS = int(os.getenv("ALPHA_ASR_MIN_SPEECH_MS", "180"))
VOICE_MIN_SPEECH_RATIO = float(os.getenv("ALPHA_ASR_MIN_SPEECH_RATIO", "0.045"))
VOICE_NOISE_GATE_MULT = float(os.getenv("ALPHA_ASR_NOISE_GATE_MULT", "1.8"))
VOICE_NOISE_GATE_FLOOR = float(os.getenv("ALPHA_ASR_NOISE_GATE_FLOOR", "0.0035"))
# Preserve weak consonants by default. Frame-wise gating can erase quiet syllables
# in a classroom; enable it explicitly when the robot has steady background noise.
VOICE_NOISE_GATE_ENABLED = os.getenv("ALPHA_ASR_NOISE_GATE_ENABLED", "false").lower() == "true"
ASR_PRESERVE_PAUSES = os.getenv("ALPHA_ASR_PRESERVE_PAUSES", "true").lower() == "true"
ASR_HOTWORDS_ENABLED = os.getenv("ALPHA_ASR_HOTWORDS_ENABLED", "false").lower() == "true"
ASR_BEAM_SIZE = max(1, min(5, int(os.getenv("ALPHA_ASR_BEAM_SIZE", "3"))))
# Repeated phrases ("hello hello", language drills) are legitimate speech.
# Rely on post-decode pathological-loop checks rather than prohibiting all
# three-word repetitions in the decoder.
ASR_REPEAT_PENALTY = max(1.0, min(1.25, float(os.getenv("ALPHA_ASR_REPEAT_PENALTY", "1.04"))))
ASR_NO_REPEAT_NGRAM = max(0, min(4, int(os.getenv("ALPHA_ASR_NO_REPEAT_NGRAM", "0"))))
ASR_MAX_NEW_TOKENS = max(64, min(256, int(os.getenv("ALPHA_ASR_MAX_NEW_TOKENS", "128"))))
ASR_LANGUAGE = os.getenv("ALPHA_ASR_LANGUAGE", "auto").strip().lower()
if ASR_LANGUAGE not in {"auto", "vi", "en"}:
    raise ValueError("ALPHA_ASR_LANGUAGE must be auto, vi or en")

logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("alphamini-multilingual-asr")

_jobs_lock = threading.RLock()
_jobs: dict[str, dict] = {}
_transcribe_lock = threading.Lock()

log.info("Loading faster-whisper model=%s compute=%s threads=%s", MODEL_NAME, COMPUTE_TYPE, CPU_THREADS)
_model_started = time.time()
try:
    model = WhisperModel(
        MODEL_NAME,
        device="cpu",
        compute_type=COMPUTE_TYPE,
        cpu_threads=CPU_THREADS,
        num_workers=1,
    )
except Exception:
    if MODEL_NAME == FALLBACK_MODEL_NAME:
        raise
    log.exception("Unable to load %s model; falling back to %s", MODEL_NAME, FALLBACK_MODEL_NAME)
    MODEL_NAME = FALLBACK_MODEL_NAME
    model = WhisperModel(
        MODEL_NAME, device="cpu", compute_type=COMPUTE_TYPE, cpu_threads=CPU_THREADS, num_workers=1
    )
log.info("Whisper model ready in %.2fs", time.time() - _model_started)


def _is_loopback(ip: str) -> bool:
    return ip in {"127.0.0.1", "::1", "::ffff:127.0.0.1"}


def _json(handler: BaseHTTPRequestHandler, status: int, payload: dict) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _cleanup() -> None:
    now = time.time()
    with _jobs_lock:
        expired = [
            token
            for token, job in _jobs.items()
            if now - float(job.get("created_at", now)) > TOKEN_TTL
        ]
        for token in expired:
            _jobs.pop(token, None)


SUPPORTED_ASR_LANGUAGES = {"auto", "en", "vi"}
SUPPORTED_LESSON_MODES = {"general", "alphabet", "vocabulary"}
MAX_CONTEXT_CHARS = 240


def _asr_options(language: str | None = None, lesson_mode: str = "general", hotwords: str = "") -> tuple[str, str, str]:
    """Validate request-level ASR settings before any robot microphone is accessed."""
    selected = str(ASR_LANGUAGE if language is None else language).strip().lower()
    lesson = str(lesson_mode or "general").strip().lower()
    vocabulary = str(hotwords or "").strip()
    if selected not in SUPPORTED_ASR_LANGUAGES:
        raise ValueError("language must be auto, en or vi")
    if lesson not in SUPPORTED_LESSON_MODES:
        raise ValueError("lesson_mode must be general, alphabet or vocabulary")
    if len(vocabulary) > MAX_CONTEXT_CHARS or any(ord(char) < 32 and char not in "\t\n" for char in vocabulary):
        raise ValueError("hotwords must be short, printable text")
    # Avoid passing arbitrary text as an instructional prompt.
    vocabulary = " ".join(vocabulary.split())
    return selected, lesson, vocabulary


def _speech_only_preprocess(audio: np.ndarray, lesson_mode: str = "general") -> tuple[np.ndarray, dict, str]:
    """Light speech-preserving cleanup plus an explicit Silero voice gate.

    This intentionally avoids aggressive spectral denoise: Vietnamese proper
    nouns and short English commands contain quiet consonants that are easy to
    destroy. The gate attenuates steady background noise, while Silero decides
    whether enough human speech exists to justify running Whisper.
    """
    audio = np.asarray(audio, dtype=np.float32).copy()
    stats: dict[str, float | int | bool] = {"voice_filter": bool(VOICE_FILTER_ENABLED)}
    if audio.size == 0:
        return audio, stats, "empty audio"

    # Remove DC offset, then a gentle first-order high-pass around 75 Hz to
    # suppress desk vibration, fan rumble and robot motor low-frequency noise.
    audio -= float(np.mean(audio))
    if audio.size > 1:
        cutoff_hz = 75.0
        dt = 1.0 / 16000.0
        rc = 1.0 / (2.0 * np.pi * cutoff_hz)
        alpha = rc / (rc + dt)
        hp = np.empty_like(audio)
        hp[0] = audio[0]
        prev_x = float(audio[0])
        prev_y = float(hp[0])
        for i in range(1, audio.size):
            x = float(audio[i])
            y = alpha * (prev_y + x - prev_x)
            hp[i] = y
            prev_x, prev_y = x, y
        audio = hp

    # 20 ms frame RMS. The lower-energy quartile is a robust estimate of the
    # current room/robot noise floor for this one command window.
    frame = 320
    usable = (audio.size // frame) * frame
    if usable >= frame * 4:
        framed = audio[:usable].reshape(-1, frame)
        rms = np.sqrt(np.mean(framed * framed, axis=1) + 1e-12)
        noise_floor = float(np.percentile(rms, 25))
        gate = max(VOICE_NOISE_GATE_FLOOR, noise_floor * VOICE_NOISE_GATE_MULT)
        stats["noise_floor"] = round(noise_floor, 6)
        stats["noise_gate"] = round(gate, 6)

        # Soft gate instead of zeroing frames. Quiet frames are attenuated to
        # 35%; preserve weak word onsets in Vietnamese and English.
        gains = np.clip((rms - gate * 0.65) / max(gate * 0.85, 1e-6), 0.0, 1.0)
        gains = 0.35 + 0.65 * gains
        gated = framed * gains[:, None]
        if VOICE_NOISE_GATE_ENABLED:
            audio[:usable] = gated.reshape(-1)
        stats["noise_gate_applied"] = bool(VOICE_NOISE_GATE_ENABLED)

    # Conservative normalization: raise genuinely quiet speech, never hard-clip.
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    rms_all = float(np.sqrt(np.mean(audio * audio) + 1e-12)) if audio.size else 0.0
    stats["peak"] = round(peak, 6)
    stats["rms"] = round(rms_all, 6)
    if peak < 0.0015 or rms_all < 0.0008:
        return audio, stats, "audio below voice energy floor"
    if 0.01 < peak < 0.55:
        gain = min(3.0, 0.72 / peak)
        audio = np.clip(audio * gain, -0.98, 0.98).astype(np.float32)
        stats["normalization_gain"] = round(float(gain), 3)

    if not VOICE_FILTER_ENABLED:
        return audio, stats, ""

    # Spoken letters and digits can be shorter than conversational sentences.
    # Only relax the VAD when the teacher explicitly chooses alphabet practice.
    min_speech_ms = min(VOICE_MIN_SPEECH_MS, 85) if lesson_mode == "alphabet" else VOICE_MIN_SPEECH_MS
    min_speech_ratio = min(VOICE_MIN_SPEECH_RATIO, 0.012) if lesson_mode == "alphabet" else VOICE_MIN_SPEECH_RATIO
    vad_options = VadOptions(
        threshold=VOICE_VAD_THRESHOLD,
        neg_threshold=VOICE_VAD_NEG_THRESHOLD,
        min_speech_duration_ms=min_speech_ms,
        max_speech_duration_s=8.0,
        min_silence_duration_ms=320,
        speech_pad_ms=180,
    )
    timestamps = get_speech_timestamps(audio, vad_options=vad_options, sampling_rate=16000)
    speech_samples = sum(max(0, int(item.get("end", 0)) - int(item.get("start", 0))) for item in timestamps)
    speech_ms = speech_samples * 1000.0 / 16000.0
    speech_ratio = speech_samples / max(1, audio.size)
    stats["speech_segments"] = len(timestamps)
    stats["speech_ms"] = round(speech_ms, 1)
    stats["speech_ratio"] = round(float(speech_ratio), 4)
    stats["vad_threshold"] = VOICE_VAD_THRESHOLD
    stats["min_speech_ms"] = min_speech_ms
    stats["lesson_mode"] = lesson_mode

    if not timestamps:
        return audio, stats, "Silero VAD found no human speech"
    if speech_ms < min_speech_ms:
        return audio, stats, f"speech too short ({speech_ms:.0f} ms)"
    if speech_ratio < min_speech_ratio:
        return audio, stats, f"speech ratio too low ({speech_ratio:.3f})"

    # Preserve the real pauses between sentences/words: replacing each gap with
    # an artificial 80-ms separator damages phrase boundaries and punctuation.
    # Trim only the leading/trailing silence indicated by padded Silero spans.
    if ASR_PRESERVE_PAUSES:
        start = max(0, int(timestamps[0].get("start", 0)))
        end = min(audio.size, int(timestamps[-1].get("end", 0)))
        if end <= start:
            return audio, stats, "no usable VAD speech chunks"
        speech_audio = audio[start:end]
    else:
        # Backwards-compatible option for noisy classrooms with long pauses.
        speech_chunks = []
        separator = np.zeros(1280, dtype=np.float32)
        for item in timestamps:
            start = max(0, int(item.get("start", 0)))
            end = min(audio.size, int(item.get("end", 0)))
            if end > start:
                if speech_chunks:
                    speech_chunks.append(separator)
                speech_chunks.append(audio[start:end])
        if not speech_chunks:
            return audio, stats, "no usable VAD speech chunks"
        speech_audio = np.concatenate(speech_chunks)
    stats["pauses_preserved"] = ASR_PRESERVE_PAUSES
    stats["filtered_samples"] = int(speech_audio.size)
    stats["filtered_seconds"] = round(float(speech_audio.size / 16000.0), 3)
    return speech_audio, stats, ""


def _canonicalize_known_names(text: str, language: str = "") -> str:
    """Fix spelling of familiar names without translating English into Vietnamese.

    The original decoder postprocessor rewrote "Dong Nai Technology University"
    into a Vietnamese name even in otherwise English questions. Text shown to
    the student and sent to the assistant should retain the spoken language.
    """
    value = str(text or "").strip()
    if not value:
        return value
    language = str(language or "").lower()
    replacements = [
        (r"\bdong\s+nai\s+technology\s+university\b", "Dong Nai Technology University"),
        (r"\bdai\s+hoc\s+cong\s+nghe\s+dong\s+nai\b", "Đại học Công nghệ Đồng Nai"),
        (r"\bdong\s+nai\s+city\b", "Dong Nai City"),
    ]
    if language == "en":
        replacements += [
            (r"\bdong\s+nai\b", "Dong Nai"),
            (r"\bbien\s+hoa\b", "Bien Hoa"),
            (r"\bviet\s+nam\b", "Viet Nam"),
        ]
    else:
        replacements += [
            (r"\bdong\s+nai\b", "Đồng Nai"),
            (r"\bbien\s+hoa\b", "Biên Hòa"),
            (r"\bviet\s+nam\b", "Việt Nam"),
            (r"\btrang\s+bom\b", "Trảng Bom"),
            (r"\blong\s+khanh\b", "Long Khánh"),
        ]
    for pattern, replacement in replacements:
        value = re.sub(pattern, replacement, value, flags=re.IGNORECASE)
    return value


def _transcript_quality_reason(text: str, lesson_mode: str = "general") -> str:
    value = str(text or "").strip()
    if not value:
        return ""
    alnum = re.findall(r"[^\W_]+", value, flags=re.UNICODE)
    if len(alnum) == 1 and len(alnum[0]) == 1:
        # Only trust single spoken characters in explicit alphabet practice,
        # and only AFTER VAD has accepted real audio; not during normal chat.
        if lesson_mode == "alphabet" and alnum[0].isalnum():
            return ""
        return "single-character transcript"
    if len(value) <= 1:
        return "transcript too short"
    return ""


def _pathological_repetition_reason(text: str) -> str:
    """Reject Whisper prompt/noise hallucinations without blocking normal speech."""
    tokens = re.findall(r"[^\W_]+", str(text or "").casefold(), flags=re.UNICODE)
    count = len(tokens)
    if count > 45:
        return f"implausibly-long transcript tokens={count}"
    if count < 10:
        return ""
    from collections import Counter
    counts = Counter(tokens)
    unique_ratio = len(counts) / max(1, count)
    top_two = sum(value for _, value in counts.most_common(2)) / max(1, count)
    dominant = counts.most_common(1)[0][1] / max(1, count)
    # Typical failure: "Đồng Đồng, Đồng Đồng..." or "Đồng Nai" repeated
    # across nearly the whole command window.
    if unique_ratio <= 0.25 and top_two >= 0.82:
        return f"low-diversity repetition unique_ratio={unique_ratio:.3f} top2={top_two:.3f}"
    if count >= 16 and dominant >= 0.55:
        return f"dominant-token repetition dominant={dominant:.3f}"
    # Repeated 2/3-token phrase over most of a long transcript.
    for n in (2, 3):
        if count < n * 4:
            continue
        grams = [tuple(tokens[i:i+n]) for i in range(count - n + 1)]
        gram_counts = Counter(grams)
        most = gram_counts.most_common(1)[0][1]
        if most >= 4 and (most * n) / count >= 0.65:
            return f"repeated-{n}gram count={most}"
    return ""


def _transcribe_pcm(
    data: bytes,
    prompt: str,
    language: str | None = None,
    lesson_mode: str = "general",
    hotwords: str = "",
) -> tuple[str, str, float, float, dict, str]:
    selected_language, selected_lesson, vocabulary = _asr_options(language, lesson_mode, hotwords)
    if len(data) < 3200:
        return "", "", 0.0, 0.0, {}, "audio too short"
    if len(data) % 2:
        data = data[:-1]
    audio = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
    if audio.size == 0 or float(np.max(np.abs(audio))) < 0.0015:
        return "", "", 0.0, 0.0, {}, "audio below raw energy floor"
    # Alpha Mini RobotAudioStartRecord produces 32 kHz mono s16le PCM.
    # faster-whisper expects a 16 kHz waveform. Pair-average before decimation
    # to reduce high-frequency aliasing without adding scipy/ffmpeg.
    if SAMPLE_RATE == 32000 and audio.size >= 2:
        if audio.size % 2:
            audio = audio[:-1]
        audio = (audio[0::2] + audio[1::2]) * 0.5
    elif SAMPLE_RATE != 16000:
        ratio = SAMPLE_RATE / 16000.0
        target_len = max(1, int(audio.size / ratio))
        positions = np.linspace(0, audio.size - 1, target_len)
        audio = np.interp(positions, np.arange(audio.size), audio).astype(np.float32)

    audio, voice_stats, reject_reason = _speech_only_preprocess(audio, selected_lesson)
    voice_stats["requested_language"] = selected_language
    voice_stats["context_words_enabled"] = bool(vocabulary and selected_lesson in {"alphabet", "vocabulary"})
    if reject_reason:
        log.info("Speech-only gate rejected audio reason=%s stats=%s", reject_reason, voice_stats)
        return "", "", 0.0, 0.0, voice_stats, reject_reason
    started = time.time()
    with _transcribe_lock:
        segments, info = model.transcribe(
            audio,
            language=None if selected_language == "auto" else selected_language,
            task="transcribe",
            beam_size=ASR_BEAM_SIZE,
            best_of=1,
            temperature=0.0,
            # Already cut padded speech chunks with Silero above; applying it
            # twice can drop short commands and quiet consonants.
            vad_filter=False,
            condition_on_previous_text=False,
            initial_prompt=None,
            # Context words only influence transcription when explicitly
            # selected in the lesson UI; never inject them into output text.
            hotwords=(vocabulary if selected_lesson in {"alphabet", "vocabulary"} and vocabulary
                      else (prompt or None) if ASR_HOTWORDS_ENABLED else None),
            repetition_penalty=ASR_REPEAT_PENALTY,
            no_repeat_ngram_size=ASR_NO_REPEAT_NGRAM,
            max_new_tokens=ASR_MAX_NEW_TOKENS,
            compression_ratio_threshold=2.0,
            no_speech_threshold=0.55,
            log_prob_threshold=-0.9,
            hallucination_silence_threshold=1.0,
            word_timestamps=False,
        )
        text = " ".join(
            segment.text.strip()
            for segment in segments
            if str(segment.text or "").strip()
        ).strip()
        text = _canonicalize_known_names(text, language=str(getattr(info, "language", "") or ""))
        quality_reason = _transcript_quality_reason(text, selected_lesson)
        if quality_reason:
            log.info("Rejected low-quality ASR transcript reason=%s text=%r", quality_reason, text)
            text = ""
            reject_reason = quality_reason
        repetition_reason = _pathological_repetition_reason(text)
        if repetition_reason:
            log.warning("Rejected pathological ASR transcript reason=%s text=%r", repetition_reason, text[:300])
            text = ""
            reject_reason = repetition_reason
    return (
        text,
        str(getattr(info, "language", "") or ""),
        float(getattr(info, "language_probability", 0.0) or 0.0),
        time.time() - started,
        voice_stats,
        reject_reason,
    )


def _run_transcription_job(
    token: str, data: bytes, prompt: str, source_ip: str,
    language: str = "auto", lesson_mode: str = "general", hotwords: str = "",
) -> None:
    """Decode after acknowledging the PCM upload; never block the robot's HTTP sender."""
    try:
        text, language, probability, elapsed, voice_stats, rejected_reason = _transcribe_pcm(
            data, prompt, language=language, lesson_mode=lesson_mode, hotwords=hotwords
        )
        with _jobs_lock:
            if token in _jobs:
                _jobs[token].update({
                    "status": "done",
                    "text": text,
                    "language": language,
                    "language_probability": round(probability, 4),
                    "transcribe_seconds": round(elapsed, 3),
                    "audio_bytes": len(data),
                    "voice_stats": voice_stats,
                    "rejected_reason": rejected_reason or None,
                    "error": None,
                })
        log.info("Transcribed robot=%s bytes=%s lang=%s text=%r in %.2fs",
                 source_ip, len(data), language, text, elapsed)
    except Exception as exc:
        log.exception("Transcription failed")
        with _jobs_lock:
            if token in _jobs:
                _jobs[token].update({"status": "error", "error": str(exc)})


class Handler(BaseHTTPRequestHandler):
    server_version = "AlphaMiniMultilingualASR/1.0"

    def log_message(self, fmt: str, *args) -> None:
        log.info("%s %s", self.client_address[0], fmt % args)

    def do_GET(self) -> None:
        _cleanup()
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            if not _is_loopback(self.client_address[0]):
                return _json(self, 403, {"ok": False, "error": "loopback only"})
            return _json(
                self,
                200,
                {
                    "ok": True,
                    "model": MODEL_NAME,
                    "compute_type": COMPUTE_TYPE,
                    "sample_rate": SAMPLE_RATE,
                    "beam_size": ASR_BEAM_SIZE,
                    "language_mode": ASR_LANGUAGE,
                    "voice_filter": VOICE_FILTER_ENABLED,
                    "vad_threshold": VOICE_VAD_THRESHOLD,
                    "min_speech_ms": VOICE_MIN_SPEECH_MS,
                    "hotwords_enabled": ASR_HOTWORDS_ENABLED,
                    "noise_gate_enabled": VOICE_NOISE_GATE_ENABLED,
                    "pauses_preserved": ASR_PRESERVE_PAUSES,
                    "repetition_penalty": ASR_REPEAT_PENALTY,
                    "no_repeat_ngram_size": ASR_NO_REPEAT_NGRAM,
                    "max_new_tokens": ASR_MAX_NEW_TOKENS,
                    "supported_languages": sorted(SUPPORTED_ASR_LANGUAGES),
                    "supported_lesson_modes": sorted(SUPPORTED_LESSON_MODES),
                    "context_word_limit": MAX_CONTEXT_CHARS,
                },
            )
        if parsed.path.startswith("/result/"):
            if not _is_loopback(self.client_address[0]):
                return _json(self, 403, {"ok": False, "error": "loopback only"})
            token = parsed.path.rsplit("/", 1)[-1]
            with _jobs_lock:
                job = dict(_jobs.get(token) or {})
            if not job:
                return _json(self, 404, {"ok": False, "error": "unknown or expired token"})
            safe = {
                "ok": job.get("status") == "done",
                "status": job.get("status", "pending"),
                "text": job.get("text", ""),
                "language": job.get("language", ""),
                "language_probability": job.get("language_probability", 0.0),
                "transcribe_seconds": job.get("transcribe_seconds", 0.0),
                "audio_bytes": job.get("audio_bytes", 0),
                "voice_stats": job.get("voice_stats") or {},
                "requested_language": job.get("language_mode", ASR_LANGUAGE),
                "lesson_mode": job.get("lesson_mode", "general"),
                "rejected_reason": job.get("rejected_reason"),
                "error": job.get("error"),
            }
            return _json(self, 200, safe)
        return _json(self, 404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:
        _cleanup()
        parsed = urlparse(self.path)

        if parsed.path == "/prepare":
            if not _is_loopback(self.client_address[0]):
                return _json(self, 403, {"ok": False, "error": "loopback only"})
            try:
                length = min(int(self.headers.get("Content-Length", "0") or 0), 65536)
                payload = json.loads(self.rfile.read(length) or b"{}")
            except Exception as exc:
                return _json(self, 400, {"ok": False, "error": str(exc)})
            expected_ip = str(payload.get("expected_ip") or "").strip()
            if not expected_ip:
                return _json(self, 400, {"ok": False, "error": "expected_ip required"})
            token = secrets.token_urlsafe(24)
            prompt = str(payload.get("initial_prompt") or "")[:800]
            try:
                language, lesson_mode, hotwords = _asr_options(
                    payload.get("language"), payload.get("lesson_mode", "general"), payload.get("hotwords", "")
                )
            except ValueError as exc:
                return _json(self, 400, {"ok": False, "error": str(exc)})
            with _jobs_lock:
                _jobs[token] = {
                    "created_at": time.time(),
                    "expected_ip": expected_ip,
                    "initial_prompt": prompt,
                    "language_mode": language,
                    "lesson_mode": lesson_mode,
                    "hotwords": hotwords,
                    "status": "waiting_audio",
                    "text": "",
                    "error": None,
                }
            return _json(self, 200, {"ok": True, "token": token, "ttl_seconds": TOKEN_TTL})

        if parsed.path.startswith("/ingest/"):
            token = parsed.path.rsplit("/", 1)[-1]
            with _jobs_lock:
                job = _jobs.get(token)
                expected_ip = str((job or {}).get("expected_ip") or "")
            if not job:
                return _json(self, 404, {"ok": False, "error": "unknown or expired token"})
            if self.client_address[0] != expected_ip:
                return _json(self, 403, {"ok": False, "error": "source IP mismatch"})
            try:
                length = int(self.headers.get("Content-Length", "0") or 0)
            except ValueError:
                length = 0
            if length <= 0 or length > MAX_AUDIO_BYTES:
                return _json(self, 413, {"ok": False, "error": "invalid audio size"})
            data = self.rfile.read(length)
            with _jobs_lock:
                job = _jobs.get(token)
                if job is None:
                    return _json(self, 404, {"ok": False, "error": "expired token"})
                if job.get("status") != "waiting_audio":
                    return _json(self, 409, {"ok": False, "error": "audio already submitted"})
                # Bound the memory footprint when multiple robots speak together.
                active = sum(item.get("status") == "transcribing" for item in _jobs.values())
                if active >= 8:
                    return _json(self, 503, {"ok": False, "error": "ASR queue full"})
                job["status"] = "transcribing"
                prompt = str(job.get("initial_prompt") or "")
                requested_language = str(job.get("language_mode") or ASR_LANGUAGE)
                lesson_mode = str(job.get("lesson_mode") or "general")
                hotwords = str(job.get("hotwords") or "")
            threading.Thread(
                target=_run_transcription_job,
                args=(token, data, prompt, self.client_address[0], requested_language, lesson_mode, hotwords),
                daemon=True,
                name=f"asr-{token[:8]}",
            ).start()
            # Fast 202 response before Whisper runs: the robot's urllib
            # upload has a 15-second timeout, which previously discarded speech.
            return _json(self, 202, {"ok": True, "status": "transcribing"})

        return _json(self, 404, {"ok": False, "error": "not found"})


if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    log.info("AlphaMini multilingual ASR listening on %s:%s", HOST, PORT)
    server.serve_forever()
