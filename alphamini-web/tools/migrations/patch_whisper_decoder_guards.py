from pathlib import Path
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\multilingual_asr_service.py')
s=p.read_text(encoding='utf-8-sig')
old='''            repetition_penalty=1.12,\n            no_repeat_ngram_size=3,\n            hallucination_silence_threshold=1.0,\n            word_timestamps=False,\n'''
new='''            repetition_penalty=1.12,\n            no_repeat_ngram_size=3,\n            max_new_tokens=64,\n            compression_ratio_threshold=2.0,\n            no_speech_threshold=0.55,\n            log_prob_threshold=-0.9,\n            hallucination_silence_threshold=1.0,\n            word_timestamps=False,\n'''
if old not in s: raise SystemExit('decoder guard marker missing')
s=s.replace(old,new,1)
p.write_text(s,encoding='utf-8',newline='\n')
print('DECODER_GUARDS_PATCHED')
