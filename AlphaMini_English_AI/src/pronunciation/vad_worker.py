"""Small stdin float32 protocol to reuse the installed faster-whisper Silero VAD."""
import json,sys
import numpy as np
from faster_whisper.vad import get_speech_timestamps,VadOptions
def main():
    raw=sys.stdin.buffer.read(16000*4*8+1)
    if len(raw)%4 or len(raw)>16000*4*8:raise ValueError("Invalid VAD input")
    x=np.frombuffer(raw,dtype="<f4").copy()
    if not len(x) or not np.isfinite(x).all():raise ValueError("Invalid VAD waveform")
    spans=get_speech_timestamps(x,vad_options=VadOptions(threshold=0.5,min_speech_duration_ms=120,min_silence_duration_ms=200,speech_pad_ms=0,max_speech_duration_s=8),sampling_rate=16000)
    print(json.dumps([{"start":int(v["start"]),"end":int(v["end"])} for v in spans]))
if __name__=="__main__":main()

