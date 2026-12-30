from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
import ipaddress
import time
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from pathlib import Path
from importlib.metadata import version

import numpy as np
from faster_whisper import WhisperModel
from faster_whisper.vad import VadOptions, get_speech_timestamps

if __package__:
    from . import mixed_asr_candidates as mixed
else:  # existing Windows launcher executes this file directly
    import mixed_asr_candidates as mixed


PROJECT_ROOT = Path(__file__).resolve().parents[2]
ASR_PROFILE = json.loads((PROJECT_ROOT / "config/robot/asr_runtime.json").read_text(encoding="utf8"))
HOST = os.getenv("ALPHA_ASR_HOST", "127.0.0.1")
PORT = int(os.getenv("ALPHA_ASR_PORT", "8798"))
MODEL_NAME = ASR_PROFILE["model"]
COMPUTE_TYPE = ASR_PROFILE["compute_type"]
CPU_THREADS = int(ASR_PROFILE["cpu_threads"])
if MODEL_NAME != "small" or ASR_PROFILE["device"] != "cpu" or COMPUTE_TYPE != "int8":
    raise RuntimeError("Base requires the approved multilingual Whisper Small CPU INT8 profile")
MODEL_DIR = PROJECT_ROOT / ASR_PROFILE["model_dir"]
for name, metadata in ASR_PROFILE["files"].items():
    f = MODEL_DIR / name
    if not f.is_file() or f.stat().st_size != metadata["size"]:
        raise RuntimeError(f"Whisper Small local artifact missing or incomplete: {name}")
if version("faster-whisper") != ASR_PROFILE["package_version"] or version("ctranslate2") != ASR_PROFILE["ctranslate2_version"]:
    raise RuntimeError("ASR package version differs from the Base lock file")
TOKEN_TTL = max(90.0, float(os.getenv("ALPHA_ASR_TOKEN_TTL", "180")))
MAX_AUDIO_BYTES = max(65536, int(os.getenv("ALPHA_ASR_MAX_AUDIO_BYTES", str(2 * 1024 * 1024))))
SAMPLE_RATE = int(ASR_PROFILE["sample_rate"])
VOICE_FILTER_ENABLED = os.getenv("ALPHA_ASR_VOICE_FILTER", "true").lower() == "true"
VOICE_VAD_THRESHOLD = float(os.getenv("ALPHA_ASR_VAD_THRESHOLD", "0.50"))
VOICE_VAD_NEG_THRESHOLD = float(os.getenv("ALPHA_ASR_VAD_NEG_THRESHOLD", "0.32"))
VOICE_MIN_SPEECH_MS = int(os.getenv("ALPHA_ASR_MIN_SPEECH_MS", "180"))
VOICE_MIN_SPEECH_RATIO = float(os.getenv("ALPHA_ASR_MIN_SPEECH_RATIO", "0.045"))
# Silero spans are measured without synthetic padding. Add context once, after acceptance.
VOICE_VAD_PAD_MS = max(200, min(700, int(os.getenv("ALPHA_ASR_VAD_PAD_MS", "500"))))
VOICE_VAD_SILENCE_MS = max(200, min(600, int(os.getenv("ALPHA_ASR_VAD_SILENCE_MS", "320"))))
VOICE_NOISE_GATE_MULT = float(os.getenv("ALPHA_ASR_NOISE_GATE_MULT", "1.8"))
VOICE_NOISE_GATE_FLOOR = float(os.getenv("ALPHA_ASR_NOISE_GATE_FLOOR", "0.0035"))
# Preserve weak consonants by default. Frame-wise gating can erase quiet syllables
# in a classroom; enable it explicitly when the robot has steady background noise.
VOICE_NOISE_GATE_ENABLED = os.getenv("ALPHA_ASR_NOISE_GATE_ENABLED", "false").lower() == "true"
ASR_PRESERVE_PAUSES = os.getenv("ALPHA_ASR_PRESERVE_PAUSES", "true").lower() == "true"
ASR_HOTWORDS_ENABLED = os.getenv("ALPHA_ASR_HOTWORDS_ENABLED", "false").lower() == "true"
ASR_BEAM_SIZE = int(ASR_PROFILE["beam_size"])
# Repeated phrases ("hello hello", language drills) are legitimate speech.
# Rely on post-decode pathological-loop checks rather than prohibiting all
# three-word repetitions in the decoder.
ASR_REPEAT_PENALTY = max(1.0, min(1.25, float(os.getenv("ALPHA_ASR_REPEAT_PENALTY", "1.04"))))
ASR_NO_REPEAT_NGRAM = max(0, min(4, int(os.getenv("ALPHA_ASR_NO_REPEAT_NGRAM", "0"))))
ASR_MAX_NEW_TOKENS = max(64, min(256, int(os.getenv("ALPHA_ASR_MAX_NEW_TOKENS", "128"))))
ASR_LANGUAGE = str(ASR_PROFILE.get("language") or "auto")
if ASR_LANGUAGE not in {"auto", "vi", "en"}:
    raise ValueError("invalid ASR profile language")
PREVIEW_ONLY = os.getenv("ALPHA_ASR_PREVIEW_ONLY") == "1"
ASR_REVIEW_POLICY_VERSION = "speech_boundary_and_lexical_confidence_v2"
_preview_slot = threading.BoundedSemaphore(1)

logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("alphamini-multilingual-asr")

_jobs_lock = threading.RLock()
_jobs: dict[str, dict] = {}
_transcribe_lock = threading.Lock()

log.info("Loading faster-whisper model=%s compute=%s threads=%s", MODEL_NAME, COMPUTE_TYPE, CPU_THREADS)
_model_started = time.time()
# Exact local CTranslate2 artifact. Never download or silently downgrade.
model = WhisperModel(
    str(MODEL_DIR), device="cpu", compute_type=COMPUTE_TYPE,
    cpu_threads=CPU_THREADS, num_workers=1, local_files_only=True,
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


SUPPORTED_ASR_LANGUAGES = {"auto", "vi", "en"}
SUPPORTED_LESSON_MODES = {"general", "alphabet", "vocabulary"}
MAX_CONTEXT_CHARS = 240


def _asr_options(
    language: str | None = None, lesson_mode: str = "general",
    hotwords: str = "", *, wake_only: bool = False,
) -> tuple[str, str, str]:
    """Validate request-level ASR settings before any robot microphone is accessed."""
    selected = str(("en" if wake_only else ASR_LANGUAGE) if language is None else language).strip().lower()
    lesson = str(lesson_mode or "general").strip().lower()
    vocabulary = str(hotwords or "").strip()
    allowed = {"en"} if wake_only else SUPPORTED_ASR_LANGUAGES
    if selected not in allowed:
        raise ValueError("Ngôn ngữ nhận dạng không hợp lệ.")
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
        max_speech_duration_s=15.0,
        min_silence_duration_ms=VOICE_VAD_SILENCE_MS,
        speech_pad_ms=0,
    )
    timestamps = get_speech_timestamps(audio, vad_options=vad_options, sampling_rate=16000)
    # Quiet pupils and distant Alpha Mini microphones can miss Silero's
    # default threshold. Retry VAD on the SAME PCM only when a measurable voice
    # envelope exists; never bypass VAD or hand raw room noise to Whisper.
    if (not timestamps and VOICE_FILTER_ENABLED
            and rms_all >= 0.0035 and peak >= 0.018):
        retry_threshold = max(0.30, min(0.38, VOICE_VAD_THRESHOLD - 0.12))
        retry_options = VadOptions(
            threshold=retry_threshold,
            neg_threshold=min(0.25, retry_threshold * 0.65),
            min_speech_duration_ms=max(240, min_speech_ms),
            max_speech_duration_s=15.0,
            min_silence_duration_ms=VOICE_VAD_SILENCE_MS,
            speech_pad_ms=0,
        )
        retry = get_speech_timestamps(audio, vad_options=retry_options,
                                      sampling_rate=16000)
        retry_samples = sum(max(0, int(v.get("end", 0)) - int(v.get("start", 0)))
                            for v in retry)
        if retry_samples >= 16000 * 0.30 and retry_samples / audio.size >= min(0.075, 4800 / audio.size):
            timestamps = retry
            stats["vad_retry_used"] = True
            stats["vad_retry_threshold"] = round(retry_threshold, 3)
    speech_samples = sum(max(0, int(item.get("end", 0)) - int(item.get("start", 0))) for item in timestamps)
    speech_ms = speech_samples * 1000.0 / 16000.0
    speech_ratio = speech_samples / max(1, audio.size)
    # A 12-15 second question window may legitimately contain a single
    # 200-300 ms spoken digit. Do not reject it merely because the rest of
    # the fixed recording window is silence. Keep VAD and the absolute
    # minimum speech duration as the safeguards against background noise.
    duration_seconds = max(0.001, audio.size / 16000.0)
    applied_min_ratio = min(min_speech_ratio, min_speech_ms / 1000.0 / duration_seconds)
    stats["min_speech_ratio_applied"] = round(applied_min_ratio, 5)
    stats["speech_segments"] = len(timestamps)
    stats["vad_pad_ms"] = VOICE_VAD_PAD_MS
    stats["vad_silence_ms"] = VOICE_VAD_SILENCE_MS
    if timestamps:
        stats["vad_start_gap_ms"] = round(int(timestamps[0]["start"]) / 16, 1)
        stats["vad_end_gap_ms"] = round(max(0, audio.size - int(timestamps[-1]["end"])) / 16, 1)
    stats["speech_ms"] = round(speech_ms, 1)
    stats["speech_ratio"] = round(float(speech_ratio), 4)
    stats["vad_threshold"] = VOICE_VAD_THRESHOLD
    stats["min_speech_ms"] = min_speech_ms
    stats["lesson_mode"] = lesson_mode

    if not timestamps:
        return audio, stats, "Silero VAD found no human speech"
    if speech_ms < min_speech_ms:
        return audio, stats, f"speech too short ({speech_ms:.0f} ms)"
    if speech_ratio + 1e-9 < applied_min_ratio:
        return audio, stats, f"speech ratio too low ({speech_ratio:.3f})"

    # Preserve the real pauses between sentences/words: replacing each gap with
    # an artificial 80-ms separator damages phrase boundaries and punctuation.
    # Trim once around the unpadded Silero spans. Count only detected speech above.
    pad = int(VOICE_VAD_PAD_MS * 16)
    if ASR_PRESERVE_PAUSES:
        start = max(0, int(timestamps[0].get("start", 0)) - pad)
        end = min(audio.size, int(timestamps[-1].get("end", 0)) + pad)
        if end <= start:
            return audio, stats, "no usable VAD speech chunks"
        speech_audio = audio[start:end]
    else:
        # Backwards-compatible option for noisy classrooms with long pauses.
        speech_chunks = []
        separator = np.zeros(1280, dtype=np.float32)
        for i, item in enumerate(timestamps):
            start = max(0, int(item.get("start", 0)) - pad)
            end = min(audio.size, int(item.get("end", 0)) + pad)
            # Do not duplicate overlapping context from adjacent spans.
            if i:
                start = max(start, (int(timestamps[i-1]["end"]) + int(item["start"])) // 2)
            if i + 1 < len(timestamps):
                end = min(end, (int(item["end"]) + int(timestamps[i+1]["start"])) // 2)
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
    if "\ufffd" in value or any(c.isalpha() and not unicodedata.name(c, "").startswith("LATIN ") for c in value):
        return "unsupported script in Vietnamese/English transcript"
    alnum = re.findall(r"[^\W_]+", value, flags=re.UNICODE)
    if len(alnum) == 1 and len(alnum[0]) == 1:
        # Only trust single spoken characters in explicit alphabet practice,
        # and only AFTER VAD has accepted real audio; not during normal chat.
        if alnum[0].isdigit() or (lesson_mode == "alphabet" and alnum[0].isalnum()):
            return ""
        return "single-character transcript"
    if len(value) <= 1 and not value.isdigit():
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


def _resample_robot_pcm_32k_to_16k(audio: np.ndarray) -> np.ndarray:
    """Low-pass before 2:1 decimation to avoid aliasing room/high-frequency noise.

    The previous adjacent-pair average is only a two-tap anti-alias filter,
    and 8-16 kHz noise can fold directly into the speech band at 16 kHz.
    This 41-tap windowed-sinc FIR has no external audio dependencies and
    operates entirely on the in-memory Alpha Mini PCM, never on a PC mic.
    """
    taps = 41
    positions = np.arange(taps, dtype=np.float64) - taps // 2
    normalized_cutoff = 7200.0 / 32000.0
    kernel = (2.0 * normalized_cutoff
              * np.sinc(2.0 * normalized_cutoff * positions)
              * np.hamming(taps))
    kernel /= kernel.sum()
    filtered = np.convolve(np.asarray(audio, dtype=np.float32), kernel, mode="same")
    return filtered[::2].astype(np.float32)


def _implausible_speech_rate_reason(text: str, voice_stats: dict) -> str:
    """Reject decoder hallucinations that cannot fit the recorded speech span.

    Silero supplies the duration of detected *speech* (not the full fixed
    recording window). A long fluent transcript for <1 second of speech is a
    hallmark of Whisper interpreting background noise as invented words.
    Use a deliberately generous 9 tokens/s + 4-token grace for fast speakers,
    Vietnamese syllable tokens, short English commands and VAD uncertainty.
    Do not edit, invent or auto-correct any recognition.
    """
    duration_ms = float((voice_stats or {}).get("speech_ms") or 0.0)
    if duration_ms <= 0:
        return ""
    tokens = re.findall(r"[^\W_]+", str(text or ""), flags=re.UNICODE)
    allowed = 9.0 * duration_ms / 1000.0 + 4.0
    if len(tokens) > allowed:
        return (
            f"transcript exceeds detected speech duration: "
            f"tokens={len(tokens)} allowed={allowed:.1f} speech_ms={duration_ms:.0f}"
        )
    return ""


def _partial_auto_frame_gap_ms(decoded, info, stats) -> int:
    """Flag possible omitted speech, never infer what the omitted words were.

    Whisper's timestamp envelope and Silero's unpadded speech bounds are
    independent evidence. Compare them only when real pauses were preserved.
    Ordinary brief silence, single-span commands and high-confidence complete
    speech must not be downgraded.
    """
    if (not stats.get("pauses_preserved")
            or int(stats.get("speech_segments", 0) or 0) < 2
            or float(stats.get("speech_ms", 0) or 0) < 450):
        return 0
    words = [w for seg in decoded for w in (getattr(seg, "words", None) or ())]
    if not words:
        return 0
    try:
        language_probability = float(getattr(info, "language_probability", 1.0))
        logprobs = [float(getattr(seg, "avg_logprob", 0.0)) for seg in decoded]
        # Do not flag strong-language, strong-word-confidence utterances
        # merely for pausing. An uncertain boundary word is additional proof.
        weakest = min(float(getattr(w, "probability", 1.0)) for w in words)
        uncertain = (language_probability < .85 or
                     (bool(logprobs) and min(logprobs) < -.65) or weakest < .35)
        if not uncertain:
            return 0
        duration = float(stats["filtered_seconds"]) * 1000.0
        pad = float(stats["vad_pad_ms"])
        start = min(float(stats["vad_start_gap_ms"]), pad)
        end = duration - min(float(stats["vad_end_gap_ms"]), pad)
        first = float(words[0].start) * 1000.0
        last = float(words[-1].end) * 1000.0
        if (not all(np.isfinite(x) for x in (duration, pad, start, end, first, last))
                or not 0 <= start < end <= duration
                or not 0 <= first < last <= duration + 100.0):
            return 0
        gap = max(0.0, first - start, end - last)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return 0
    return int(round(gap)) if gap >= 450.0 else 0


def _unconfirmed_lexical_head(decoded, text: str) -> bool:
    """Never trust a weak English slot just because its alternate retries failed."""
    try:
        from . import mixed_asr_raw_retry as raw_retry
    except ImportError:
        import mixed_asr_raw_retry as raw_retry
    cue = raw_retry.question_tail(text)
    if not cue:
        return False
    # Require actual recognized lexical framing. A normal EN sentence
    # and a well-heard VI statement are not interpreted as a lexical slot.
    try:
        weak = raw_retry.heard_head(decoded, text, probability_floor=0.0)
        if weak is not None:
            return (weak.score < .57 or
                    raw_retry.heard_head(decoded, text, probability_floor=.35) is None)
    except (AttributeError, TypeError, ValueError):
        return False
    return bool(cue[1] == 0 or mixed.missing_lexical_target(text))


def _transcribe_pcm(
    data: bytes,
    prompt: str,
    language: str | None = None,
    lesson_mode: str = "general",
    hotwords: str = "",
    wake_only: bool = False,
) -> tuple[str, str, float, float, dict, str]:
    selected_language, selected_lesson, vocabulary = _asr_options(
        language, lesson_mode, hotwords, wake_only=wake_only,
    )
    if wake_only:
        selected_lesson, vocabulary = "general", ""
    if len(data) < 3200:
        return "", "", 0.0, 0.0, {}, "audio too short"
    if len(data) % 2:
        data = data[:-1]
    audio = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
    if audio.size == 0 or float(np.max(np.abs(audio))) < 0.0015:
        return "", "", 0.0, 0.0, {}, "audio below raw energy floor"
    # Alpha Mini RobotAudioStartRecord produces 32 kHz mono s16le PCM.
    # faster-whisper expects 16 kHz. Filter above Nyquist before decimation:
    # the old two-tap pair average allowed ultrasonic/robot-motor aliasing.
    if SAMPLE_RATE == 32000 and audio.size >= 2:
        audio = _resample_robot_pcm_32k_to_16k(audio)
    elif SAMPLE_RATE != 16000:
        ratio = SAMPLE_RATE / 16000.0
        target_len = max(1, int(audio.size / ratio))
        positions = np.linspace(0, audio.size - 1, target_len)
        audio = np.interp(positions, np.arange(audio.size), audio).astype(np.float32)

    raw_seconds = audio.size / 16000.0
    # Only browser preview consumes the alternate. Native mic, explicit
    # language, wake word and the rejected-VAD path are not changed.
    raw_preview = (audio if PREVIEW_ONLY and VOICE_FILTER_ENABLED and selected_language == "auto"
                   and not wake_only and raw_seconds <= 6 else None)
    vad_started = time.perf_counter()
    audio, voice_stats, reject_reason = _speech_only_preprocess(audio, selected_lesson)
    voice_stats["preprocess_seconds"] = round(time.perf_counter() - vad_started, 3)
    voice_stats["raw_seconds"] = round(raw_seconds, 3)
    voice_stats["requested_language"] = selected_language
    voice_stats["wake_only"] = bool(wake_only)
    voice_stats["decoder_beam_size"] = 1 if wake_only else ASR_BEAM_SIZE
    voice_stats["context_words_enabled"] = bool(vocabulary and selected_lesson in {"alphabet", "vocabulary"})
    if reject_reason:
        log.info("Speech-only gate rejected audio reason=%s stats=%s", reject_reason, voice_stats)
        return "", "", 0.0, 0.0, voice_stats, reject_reason
    started = time.time()
    with _transcribe_lock:
        terms = mixed.scoped_terms(vocabulary) if selected_lesson == "vocabulary" else frozenset()
        mixed_retry = (selected_language == "auto" and not wake_only
                       and raw_seconds <= 15 and audio.size <= 160000)
        context_bias = (vocabulary if selected_lesson in {"alphabet", "vocabulary"} and vocabulary
                        else (prompt or None) if ASR_HOTWORDS_ENABLED else None)
        decode_options = dict(
            task="transcribe",
            beam_size=1 if wake_only else ASR_BEAM_SIZE,
            best_of=1,
            temperature=0.0,
            # Already cut padded speech chunks with Silero above.
            vad_filter=False,
            condition_on_previous_text=False,
            repetition_penalty=ASR_REPEAT_PENALTY,
            no_repeat_ngram_size=ASR_NO_REPEAT_NGRAM,
            max_new_tokens=min(32, ASR_MAX_NEW_TOKENS) if wake_only else ASR_MAX_NEW_TOKENS,
            compression_ratio_threshold=2.0,
            no_speech_threshold=0.55,
            log_prob_threshold=-0.9,
            hallucination_silence_threshold=1.0,
        )

        def decode(buffer, language_option, *, times=False, hints=None, initial=None, beam=None, acoustic_retry=False):
            opts = dict(decode_options)
            if beam is not None:
                opts["beam_size"] = beam
            if acoustic_retry:
                # For the alternate only, use independent decoding
                # settings; strict token and repetition checks still apply.
                opts["repetition_penalty"] = 1.
                opts["max_new_tokens"] = min(64,opts["max_new_tokens"])
            segments, detected = model.transcribe(
                buffer, language=None if language_option == "auto" else language_option,
                multilingual=language_option == "auto", hotwords=hints,
                initial_prompt=initial, word_timestamps=times, **opts,
            )
            rows = [seg for seg in segments if str(getattr(seg, "text", "") or "").strip()]
            return rows, detected, " ".join(str(seg.text).strip() for seg in rows).strip()

        def decode_english_candidate(chunk, beam):
            crop_rows,_,_=decode(chunk,"en",times=True,beam=beam)
            found=mixed.alternate_cropped_term(crop_rows,terms)
            if found:
                return found
            tentative=mixed.tentative_cropped_term(crop_rows)
            if tentative:
                # Padding adds no speech and lets the English decoder see
                # the ending consonant without supplying a vocabulary hint.
                other,_,_=decode(np.pad(chunk,(640,3200)),"en",times=True,beam=3)
                if tentative==mixed.tentative_cropped_term(other):
                    return tentative
            return ""

        decoded, info, text = decode(
            audio, selected_language, times=mixed_retry, hints=context_bias,
            initial=(str(prompt).strip() or None) if selected_language == "vi" and not wake_only else None,
        )
        if mixed_retry and text:
            original_language = str(getattr(info, "language", "") or "")
            original_probability = float(getattr(info, "language_probability", 0.0) or 0.0)
            # This interface supports VI and EN. If multilingual detection
            # guesses a third language at low confidence, only accept a VI
            # retry that acoustically produced an intact textbook question.
            if (original_language not in {"vi","en"} and original_probability < .70
                    and not mixed.vietnamese_evidence(text)):
                alt, alt_info, alt_text = decode(audio, "vi", times=True, beam=3)
                if (alt and mixed.vietnamese_shape(alt_text)
                        and min(float(seg.avg_logprob) for seg in alt) >= -1.05):
                    voice_stats["mixed_original"] = text[:380]
                    decoded,info,text = alt,alt_info,alt_text
                    original_language = "vi"
                    voice_stats["mixed_candidate"] = "vi_scaffold_needs_review"
            if (original_language != "vi" and (original_language != "en" or original_probability < .85)
                    and mixed.recognized_term_variant(text, terms)
                    and not mixed.english_sentence(text) and not mixed.vietnamese_evidence(text)):
                # Only choose the full retry if both decodes heard the same term.
                # A prompt is never substituted for any recognized words.
                alt, alt_info, alt_text = decode(audio, "vi", hints=context_bias,
                                                    initial="Câu hỏi tiếng Việt có từ vựng tiếng Anh.")
                if (alt and mixed.choose_vietnamese_retry(text, alt_text, terms)
                        and min(float(seg.avg_logprob) for seg in alt) >= -1.12):
                    decoded, info, text = alt, alt_info, alt_text
                    voice_stats["mixed_candidate"] = "corroborated_vi_decode"
            elif mixed.vietnamese_evidence(text):
                words = [w for seg in decoded for w in (getattr(seg, "words", None) or ())]
                local_target = mixed.localized_lexical_target(text)
                slot = mixed.timed_localized_target(words) if local_target else None
                if slot:
                    first, stop, lo, hi = slot
                    chunk = audio[round(lo * 16000):round(hi * 16000)]
                    if chunk.size >= 2560 and float(np.sqrt(np.mean(chunk ** 2))) >= .012:
                        found = decode_english_candidate(chunk,3)
                        if found:
                            voice_stats["mixed_original"] = text[:380]
                            text = mixed.replace_decoded_target(words, first, stop, found)
                            voice_stats["mixed_candidate"] = "acoustic_english_slot"
                gap = (mixed.timed_target_gap(words) if not local_target
                       and (terms or mixed.missing_lexical_target(text))
                       and not mixed.heard_terms(text, terms) else None)
                if mixed.lexical_review_needed(text) and voice_stats.get("mixed_candidate") != "acoustic_english_slot":
                    voice_stats["mixed_candidate"] = "lexical_slot_needs_review"
                if voice_stats.get("mixed_candidate") == "lexical_slot_needs_review" and not gap:
                    # Small Whisper can transliterate an English word and
                    # consume adjacent Vietnamese cues. Independently recover
                    # the Vietnamese frame, then check the *same* timed word
                    # in a separate, unprompted English decode. No target
                    # word/example or class vocabulary is supplied to either.
                    vi_rows, vi_info, vi_text = decode(
                        audio, "vi", times=True, beam=3,
                        initial="Câu hỏi tiếng Việt có từ vựng tiếng Anh.",
                    )
                    vi_words = [w for seg in vi_rows for w in (getattr(seg, "words", None) or ())]
                    vi_slot = mixed.timed_ascii_head(vi_words, vi_text)
                    if (mixed.missing_lexical_target(text) and mixed.missing_lexical_target(vi_text)
                            and mixed.folded(text) == mixed.folded(vi_text)):
                        # Both transcripts heard the same surrounding words.
                        # The unhinted pass can align the missing interval
                        # more confidently without changing any vocabulary.
                        retried_gap = mixed.timed_target_gap(vi_words)
                        if retried_gap:
                            words, gap = vi_words, retried_gap
                    if vi_slot and min(float(seg.avg_logprob) for seg in vi_rows) >= -.95:
                        en_rows, _, _ = decode(audio, "en", times=True, beam=3)
                        if mixed.corroborated_english_head(vi_slot, en_rows):
                            voice_stats["mixed_original"] = text[:380]
                            decoded, info, text = vi_rows, vi_info, vi_text
                            voice_stats["mixed_candidate"] = "corroborated_timed_english_slot"
                if gap:
                    idx, lo, hi = gap
                    # Whisper can align the next VI word early, swallowing a
                    # short English syllable inside it. Allow a bounded right
                    # expansion only if the audio has a unique, separated
                    # speech island flanked by real quiet margins.
                    start = round(lo * 16000)
                    stop = min(audio.size, round((hi + min(.30, max(0., float(words[idx+1].end)-hi)*.75)) * 16000))
                    frame=320
                    levels = [float(np.sqrt(np.mean(audio[i:i+frame]**2)))
                              for i in range(start,stop-frame+1,frame)]
                    island = mixed.isolated_voice_window(levels,start/16000)
                    chosen_lo,chosen_hi=island or (lo,hi)
                    chunk = audio[round(chosen_lo * 16000):round(chosen_hi * 16000)]
                    if chunk.size >= 2560 and float(np.sqrt(np.mean(chunk ** 2))) >= .012:
                        found = decode_english_candidate(chunk,3 if island else 2)
                        if found:
                            voice_stats["mixed_original"] = text[:380]
                            text = mixed.insert_decoded_crop(words, idx, found)
                            voice_stats["mixed_candidate"] = "acoustically_verified_gap"
        if (raw_preview is not None and text and mixed.vietnamese_evidence(text)
                and voice_stats.get("mixed_candidate") in (None,"lexical_slot_needs_review")):
            try:
                from . import mixed_asr_raw_retry as raw_retry
            except ImportError:
                import mixed_asr_raw_retry as raw_retry
            cue=raw_retry.question_tail(text)
            main_head=raw_retry.heard_head(decoded,text)
            weak_head=raw_retry.heard_head(decoded,text,probability_floor=0.)
            tail_only = bool(cue and cue[1] == 0)
            missing = mixed.missing_lexical_target(text)
            if cue and (tail_only or missing or (weak_head and (not main_head or main_head.score < .57))):
                aligned = ASR_PRESERVE_PAUSES and raw_preview.size == audio.size
                # Keep the exact pass when VAD moved time boundaries.
                # With aligned audio, two gentler filter views can retain
                # consonants removed by the normal preprocessing.
                first_view = .65*raw_preview+.35*audio if aligned else raw_preview
                second_view = .80*raw_preview+.20*audio if aligned else raw_preview*.90
                raw_rows,raw_info,raw_text=decode(first_view,"vi",times=True,beam=3,acoustic_retry=True)
                head=raw_retry.heard_head(raw_rows,raw_text)
                if head and head.role==cue[0] and (not weak_head or head.term!=weak_head.term):
                    # Corroborate actual words and timestamps from a second
                    # unprompted view of the same PCM; no lesson term input.
                    other,_,other_text=decode(second_view,"vi",times=True,beam=3 if aligned else 2,acoustic_retry=True)
                    alt=raw_retry.heard_head(other,other_text)
                    if alt and raw_retry.corroborated(head,alt) and not _pathological_repetition_reason(raw_text):
                        voice_stats["mixed_original"]=text[:380]
                        voice_stats["mixed_candidate"]="corroborated_acoustic_views"
                        decoded,info,text=raw_rows,raw_info,raw_text
        # Neither browser nor native audio should auto-send a plausibly
        # clipped language frame or a weak lexical head without confirmation.
        # These are review flags only: never invent/replace a heard word,
        # never run another model pass just to satisfy the detector.
        voice_stats["review_policy"] = ASR_REVIEW_POLICY_VERSION
        if mixed_retry and text and not voice_stats.get("mixed_candidate"):
            gap_ms = _partial_auto_frame_gap_ms(decoded, info, voice_stats)
            if gap_ms:
                voice_stats["uncovered_speech_boundary_ms"] = gap_ms
                voice_stats["mixed_candidate"] = "partial_frame_needs_review"
            elif mixed.vietnamese_evidence(text) and _unconfirmed_lexical_head(decoded, text):
                voice_stats["mixed_candidate"] = "lexical_slot_needs_review"
        # Observability only: decoder confidence is not a proof of what was
        # actually spoken, so never fabricate or auto-correct heard words.
        if decoded:
            voice_stats["mean_segment_logprob"] = round(
                sum(float(getattr(seg, "avg_logprob", 0.0) or 0.0) for seg in decoded)
                / len(decoded), 4)
            voice_stats["max_no_speech_probability"] = round(
                max(float(getattr(seg, "no_speech_prob", 0.0) or 0.0) for seg in decoded), 4)
        text = _canonicalize_known_names(text, language=str(getattr(info, "language", "") or ""))
        quality_reason = _transcript_quality_reason(text, selected_lesson)
        if quality_reason:
            log.info("Rejected low-quality ASR transcript reason=%s chars=%s", quality_reason, len(text))
            text = ""
            reject_reason = quality_reason
        repetition_reason = _pathological_repetition_reason(text)
        if repetition_reason:
            log.warning("Rejected pathological ASR transcript reason=%s chars=%s", repetition_reason, len(text))
            text = ""
            reject_reason = repetition_reason
        if (text and selected_language == "auto" and not wake_only
                and str(getattr(info, "language", "")) not in {"vi","en"}
                and not mixed.vietnamese_evidence(text)
                and not (text.isascii() and mixed.english_sentence(text))):
            text = ""
            reject_reason = "auto speech language not verified as Vietnamese or English"
        if text:
            rate_reason = _implausible_speech_rate_reason(text, voice_stats)
            if rate_reason:
                log.warning("Rejected ASR duration mismatch: %s", rate_reason)
                text = ""
                reject_reason = rate_reason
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
    wake_only: bool = False,
) -> None:
    """Decode only a PCM recording uploaded by its authenticated robot peer."""
    try:
        text, language, probability, elapsed, voice_stats, rejected_reason = _transcribe_pcm(
            data, prompt, language=language, lesson_mode=lesson_mode,
            hotwords=hotwords, wake_only=wake_only,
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
                    "audio_source": "robot_mic_pcm",
                    "source_robot_ip": source_ip,
                    "source_verified": True,
                    "rejected_reason": rejected_reason or None,
                    "error": None,
                })
        log.info("Transcribed robot=%s bytes=%s lang=%s chars=%d in %.2fs",
                 source_ip, len(data), language, len(text), elapsed)
    except Exception as exc:
        log.exception("Transcription failed")
        with _jobs_lock:
            if token in _jobs:
                _jobs[token].update({"status": "error", "error": str(exc)})


def _authorized_audio_peer(address):
    """Use the registered robot inventory, not a fixed single-device ACL."""
    # A local HTTP client may initiate recognition, but it cannot impersonate
    # an Alpha Mini microphone: PCM uploads must come from a registered robot.
    if _is_loopback(address):
        return False
    try:
        ip=ipaddress.ip_address(address)
        if ip.version!=4 or not ip.is_private or ip.is_unspecified or ip.is_link_local:return False
        from pathlib import Path
        inventory=Path(__file__).resolve().parents[2]/".runtime"/"robot"/"runtime"/"known_robots.json"
        rows=json.loads(inventory.read_text(encoding="utf8")).get("robots",[])
        return any(isinstance(r,dict) and r.get("address")==address for r in rows)
    except (OSError,ValueError,TypeError,AttributeError):
        return False


class Handler(BaseHTTPRequestHandler):
    server_version = "AlphaMiniMultilingualASR/1.0"

    def log_message(self, fmt: str, *args) -> None:
        log.info("ASR HTTP request from %s", self.client_address[0])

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
                    "runtime": "alphamini-native",
                    "lan_ip": os.getenv("ALPHA_ASR_LAN_IP","").strip(),
                    "model": MODEL_NAME,
                    "model_repository": ASR_PROFILE["repository"],
                    "model_revision": ASR_PROFILE["revision"],
                    "package_version": ASR_PROFILE["package_version"],
                    "device": "cpu",
                    "offline": True,
                    "preview_only": PREVIEW_ONLY,
                    "compute_type": COMPUTE_TYPE,
                    "cpu_threads": CPU_THREADS,
                    "sample_rate": SAMPLE_RATE,
                    "beam_size": ASR_BEAM_SIZE,
                    "wake_beam_size": 1,
                    "wake_language": "en",
                    "audio_source_policy": "registered_robot_pcm_only",
                    "language_mode": ASR_LANGUAGE,
                    "mixed_lexical_review": "timed-english-slot-v5",
                    "review_policy": ASR_REVIEW_POLICY_VERSION,
                    "english_word_preview": PREVIEW_ONLY,
                    "acoustic_views_preview": PREVIEW_ONLY,
                    "voice_filter": VOICE_FILTER_ENABLED,
                    "vad_threshold": VOICE_VAD_THRESHOLD,
                    "vad_pad_ms": VOICE_VAD_PAD_MS,
                    "vad_silence_ms": VOICE_VAD_SILENCE_MS,
                    "vad_span_policy": "unpadded_duration_single_context_v2",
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
                "audio_source": job.get("audio_source") or "",
                "source_robot_ip": job.get("source_robot_ip") or "",
                "source_verified": job.get("source_verified") is True,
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

        if PREVIEW_ONLY:
            if parsed.path != "/preview-transcript":
                return _json(self, 404, {"ok": False, "error": "not found"})
            if (not _is_loopback(self.client_address[0]) or self.headers.get("Origin")
                    or self.headers.get("Content-Type") != "application/x-alphamini-pcm"):
                return _json(self, 403, {"ok": False, "error": "invalid local caller"})
            try:
                size = int(self.headers.get("Content-Length", ""))
            except ValueError:
                size = 0
            if not 6400 <= size <= 15 * SAMPLE_RATE * 2 or size % 2:
                return _json(self, 413, {"ok": False, "error": "invalid audio size"})
            if not _preview_slot.acquire(blocking=False):
                return _json(self, 429, {"ok": False, "error": "preview is busy"})
            try:
                self.connection.settimeout(4)
                data = self.rfile.read(size)
                if len(data) != size:
                    return _json(self, 400, {"ok": False, "error": "incomplete audio"})
                hints = self.headers.get("X-AlphaMini-Hotwords", "")
                if len(hints) > MAX_CONTEXT_CHARS or not re.fullmatch(r"[a-z ,\x27-]*", hints):
                    return _json(self, 400, {"ok": False, "error": "invalid decoder hints"})
                preview_mode = self.headers.get("X-AlphaMini-Preview-Mode", "sentence")
                if preview_mode not in {"sentence", "english-word"}:
                    return _json(self, 400, {"ok": False, "error": "invalid preview mode"})
                word_only = preview_mode == "english-word"
                if word_only and (hints or size > 6 * SAMPLE_RATE * 2):
                    return _json(self, 400, {"ok": False, "error": "invalid English word preview"})
                text, language, language_probability, elapsed, stats, rejected = _transcribe_pcm(
                    data, "", language="en" if word_only else "auto",
                    lesson_mode="vocabulary" if hints else "general", hotwords=hints,
                )
                if word_only:
                    # Reject paragraph/sentence-shaped output; only pass a
                    # bounded phrase to the editable draft. No retrieval.
                    token = text.strip(" .!?,").strip().casefold()
                    if (language != "en" or len(token) > 60 or not re.fullmatch(
                            r"[a-z][a-z'-]*(?: [a-z][a-z'-]*){0,4}", token)
                            or token in {"thank you", "thanks for watching", "you", "the", "okay", "um", "uh"}):
                        text, rejected = "", "no clear English word"
                    else:
                        text = token
                return _json(self, 200, {
                    "ok": True, "text": text, "language": language,
                    "transcribe_seconds": round(elapsed, 3),
                    "rejected": bool(rejected or not text),
                    "language_probability": round(language_probability, 4),
                    "mean_segment_logprob": stats.get("mean_segment_logprob"),
                    "max_no_speech_probability": stats.get("max_no_speech_probability"),
                    "mixed_candidate": str(stats.get("mixed_candidate") or "") if text else "",
                    "mixed_original": str(stats.get("mixed_original") or "") if text else "",
                })
            except (TimeoutError, OSError):
                return _json(self, 400, {"ok": False, "error": "audio read failed"})
            except Exception:
                log.exception("Preview ASR failed")
                return _json(self, 502, {"ok": False, "error": "preview ASR failed"})
            finally:
                _preview_slot.release()

        if parsed.path == "/prepare":
            if not _is_loopback(self.client_address[0]):
                return _json(self, 403, {"ok": False, "error": "loopback only"})
            try:
                length = min(int(self.headers.get("Content-Length", "0") or 0), 65536)
                payload = json.loads(self.rfile.read(length) or b"{}")
            except Exception as exc:
                return _json(self, 400, {"ok": False, "error": str(exc)})
            expected_ip = str(payload.get("expected_ip") or "").strip()
            if not _authorized_audio_peer(expected_ip):
                return _json(self, 403, {"ok": False, "error": "robot IP not registered"})
            token = secrets.token_urlsafe(24)
            prompt = str(payload.get("initial_prompt") or "")[:800]
            wake_only = payload.get("wake_only", False)
            if type(wake_only) is not bool:
                return _json(self, 400, {"ok": False, "error": "wake_only must be boolean"})
            try:
                language, lesson_mode, hotwords = _asr_options(
                    payload.get("language"), payload.get("lesson_mode", "general"), payload.get("hotwords", ""),
                    wake_only=wake_only,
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
                    "wake_only": wake_only,
                    "status": "waiting_audio",
                    "text": "",
                    "error": None,
                }
            return _json(self, 200, {"ok": True, "token": token, "ttl_seconds": TOKEN_TTL})

        if parsed.path.startswith("/ingest/"):
            if not _authorized_audio_peer(self.client_address[0]):
                return _json(self,403,{"ok":False,"error":"robot IP not authorized"})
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
                job["audio_source"] = "robot_mic_pcm"
                job["source_robot_ip"] = self.client_address[0]
                job["source_verified"] = True
                prompt = str(job.get("initial_prompt") or "")
                requested_language = str(job.get("language_mode") or ASR_LANGUAGE)
                lesson_mode = str(job.get("lesson_mode") or "general")
                hotwords = str(job.get("hotwords") or "")
                wake_only = bool(job.get("wake_only"))
            threading.Thread(
                target=_run_transcription_job,
                args=(token, data, prompt, self.client_address[0], requested_language, lesson_mode, hotwords, wake_only),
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
    lan_ip=os.getenv("ALPHA_ASR_LAN_IP","").strip()
    if not PREVIEW_ONLY and lan_ip and lan_ip!=HOST:
        ip=ipaddress.ip_address(lan_ip)
        if ip.version!=4 or not ip.is_private or ip.is_loopback or ip.is_unspecified:
            raise ValueError("ASR LAN IP must be a private IPv4 address")
        lan_server=ThreadingHTTPServer((lan_ip,PORT),Handler)
        threading.Thread(target=lan_server.serve_forever,daemon=True,name="asr-lan-ingest").start()
        log.info("ASR token/IP-bound audio ingest on %s:%s",lan_ip,PORT)
    server.serve_forever()
