import wave, time, json
from pathlib import Path
src=Path(r'D:\KB\tools\alphamini_record_probe.pcm')
wav=Path(r'D:\KB\tools\alphamini_record_probe.wav')
data=src.read_bytes()
with wave.open(str(wav),'wb') as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(data)
print('wav',wav,'bytes',wav.stat().st_size,'seconds',round(len(data)/2/16000,3))
from faster_whisper import WhisperModel
t0=time.time()
model=WhisperModel('tiny',device='cpu',compute_type='int8',cpu_threads=4,num_workers=1)
print('load_s',round(time.time()-t0,2))
t1=time.time()
segments,info=model.transcribe(str(wav),beam_size=1,best_of=1,vad_filter=True,condition_on_previous_text=False,initial_prompt='Dong Nai City, Đồng Nai, DNTU, Biên Hòa, Vietnam, Việt Nam')
text=' '.join(s.text.strip() for s in segments if s.text.strip()).strip()
print(json.dumps({'transcribe_s':round(time.time()-t1,2),'language':info.language,'language_probability':round(info.language_probability,3),'text':text},ensure_ascii=False))
