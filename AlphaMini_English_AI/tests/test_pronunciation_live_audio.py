import os,io,json,soundfile as sf,numpy as np
from fastapi.testclient import TestClient
from src.pronunciation.api import app

def test_real_audio():
    x,sr=sf.read(os.environ['TEST_WAV']); b=io.BytesIO(); sf.write(b,x[:int(sr*1.5)],sr,format='WAV',subtype='PCM_16')
    with TestClient(app) as c:
        for word,variant in [('zero',1),('think',0)]:
            r=c.post('/api/assess',data={'word':word,'variant':variant},files={'audio':('sample.wav',b.getvalue(),'audio/wav')}); print(word,r.status_code,json.dumps(r.json(),ensure_ascii=True),flush=True); assert r.status_code==200,r.text; assert r.json()['phone_alignment']; score=r.json()['score_0_100']; assert score is None or 0<=score<=100; assert score is None or r.json().get('score_validation',{}).get('dataset','').startswith('SpeechOcean762')
