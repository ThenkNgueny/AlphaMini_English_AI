"""Independent local CPU service. Never reads or modifies KB/RAG."""
import os,io,json,subprocess,math,time
from pathlib import Path
from functools import lru_cache
from threading import Lock
import numpy as np
import soundfile as sf
from scipy.signal import resample_poly
from .reference import reference,assessment_references,group_ids,ReferenceError
from .scoring import assess_logits,select_reference
from .calibration import enrich,load as load_calibration

ROOT=Path(__file__).resolve().parents[2]
WORKSPACE=ROOT.parents[1]
MODEL=Path(os.getenv("ALPHAMINI_PRONUNCIATION_MODEL",str(WORKSPACE/"models/pronunciation/wav2vec2-base-phones-en")))
VAD_PYTHON=Path(os.getenv("ALPHAMINI_VAD_PYTHON",str(ROOT/".runtime/robot/.asr-venv/Scripts/python.exe")))
MAX_BYTES=4_000_000
MODEL_ID="OpenPronounce/wav2vec2-base-phones-en"
REVISION="2e12ec2f203c8bf6019647add921482fa593da21"
os.environ["HF_HUB_OFFLINE"]="1";os.environ["TRANSFORMERS_OFFLINE"]="1"
LOCK=Lock()
class AudioError(ValueError):pass

def decode_wav(blob):
    if not blob or len(blob)>MAX_BYTES or blob[:4]!=b"RIFF" or blob[8:12]!=b"WAVE":raise AudioError("Use a PCM WAV file (max 4 MB, 20 seconds)")
    try:
        with sf.SoundFile(io.BytesIO(blob)) as f:
            sr=int(f.samplerate)
            if not 8000<=sr<=96000 or not 1<=f.channels<=2 or not 0.18<=f.frames/sr<=20:raise AudioError("Record a word or short phrase, 0.18–20 seconds, mono/stereo")
            x=f.read(dtype="float32",always_2d=True).mean(axis=1)
    except (RuntimeError,sf.LibsndfileError) as exc:raise AudioError("Invalid WAV") from exc
    if not np.isfinite(x).all():raise AudioError("Invalid waveform")
    peak=float(np.max(np.abs(x)));rms=float(np.sqrt(np.mean(x*x)))
    if rms<0.001 or peak<0.008:raise AudioError("Recording silent or too quiet")
    if float(np.mean(np.abs(x)>=0.999))>0.02:raise AudioError("Recording clipped; reduce microphone gain")
    gcd=math.gcd(sr,16000)
    if sr!=16000:x=resample_poly(x,16000//gcd,sr//gcd).astype(np.float32)
    return x,{"original_rate":sr,"duration_s":round(len(x)/16000,4),"rms":round(rms,5),"peak":round(peak,5)}

def vad_trim(x):
    if not VAD_PYTHON.is_file():raise RuntimeError("Existing Silero VAD runtime missing")
    p=subprocess.run([str(VAD_PYTHON),str(Path(__file__).with_name("vad_worker.py"))],input=x.astype("<f4").tobytes(),capture_output=True,timeout=35,check=False)
    if p.returncode:raise RuntimeError("Silero VAD worker failed")
    spans=json.loads(p.stdout)
    if not spans:raise AudioError("No speech detected by Silero VAD")
    for s in spans:
        if not 0<=s["start"]<s["end"]<=len(x):raise RuntimeError("Invalid VAD span")
    # VAD is a gate, not a phone detector: do not cut initial /th/, /sh/
    # or final stops. For short recordings preserve the whole signal.
    if len(x)<=40000:
        first,last=0,len(x)
    else:
        first=max(0,min(s["start"] for s in spans)-4800);last=min(len(x),max(s["end"] for s in spans)+4800)
    # Keep internal pauses; trim only boundaries, preserving fricatives.
    if last-first<3200:raise AudioError("Speech segment too short")
    return x[first:last],first/16000,{"silero_speech_segments":len(spans),"trim_start_s":round(first/16000,4),"trim_end_s":round(last/16000,4)}

@lru_cache(maxsize=1)
def load_model():
    import torch
    from transformers import Wav2Vec2ForCTC,Wav2Vec2FeatureExtractor
    meta=json.loads((MODEL/"source.json").read_text(encoding="utf8"))
    if meta.get("repo_id")!=MODEL_ID or meta.get("revision")!=REVISION:raise RuntimeError("Unexpected local model revision")
    vocab=json.loads((MODEL/"vocab.json").read_text(encoding="utf8"));groups=group_ids(vocab)
    torch.set_num_threads(4)
    extractor=Wav2Vec2FeatureExtractor.from_pretrained(str(MODEL),local_files_only=True)
    model=Wav2Vec2ForCTC.from_pretrained(str(MODEL),local_files_only=True).eval().to("cpu")
    if model.config.vocab_size!=len(vocab) or model.config.pad_token_id!=vocab["<pad>"]:raise RuntimeError("Model/vocabulary mismatch")
    return model,extractor,vocab,groups

def assess(word,blob,variant=None):
    t=time.perf_counter()
    candidates=assessment_references(word,variant)
    x,audio=decode_wav(blob)
    if not LOCK.acquire(blocking=False):raise RuntimeError("Pronunciation evaluator busy")
    try:
        x,offset,vad=vad_trim(x)
        model,extractor,vocab,groups=load_model()
        import torch
        inp=extractor(x,sampling_rate=16000,return_tensors="pt")
        with torch.inference_mode():logits=model(**inp).logits[0].cpu().numpy()
        ref=select_reference(logits,vocab,groups,candidates)
        spans=ref.get("word_spans") or [{"word":ref["word"],"ipa":ref["ipa"],"start_phone":0,"end_phone_exclusive":len(ref["phones"])}]
        result=assess_logits(logits,vocab,groups,ref["phones"],offset,audio["duration_s"],spans)
        for item in result["phone_alignment"]:
            item["word"]=next((w["word"] for w in spans if w["start_phone"]<=item["index"]<w["end_phone_exclusive"]),None)
        return enrich({"status":"experimental_assessment","reference":ref,"audio":{**audio,**vad},"model":MODEL_ID,"revision":REVISION,"elapsed_s":round(time.perf_counter()-t,3),**result,"limitations":["Pilot pronunciation accuracy estimate; not a certified or Vietnamese-speaker-validated score.","American-English CMUdict reference with bounded dialect/allophone tolerance; uncertain evidence is not a definite error.","Bounded sentence (12 words/20 seconds); no fluency, stress or prosody score."]})
    finally:LOCK.release()

def health():
    return {"status":"ready" if MODEL.is_dir() and VAD_PYTHON.is_file() else "missing_dependencies","model":MODEL_ID,"model_files_present":all((MODEL/n).is_file() for n in ("model.safetensors","config.json","vocab.json","source.json")),"vad_runtime_present":VAD_PYTHON.is_file(),"model_loaded":load_model.cache_info().currsize>0,"calibrated":bool((load_calibration() or {}).get("sentence",{}).get("validated")),"calibration_available":load_calibration() is not None,"calibration_scope":"SpeechOcean762 pilot; not validated for Vietnamese speakers","mode":"pc_word_or_sentence_offline"}

