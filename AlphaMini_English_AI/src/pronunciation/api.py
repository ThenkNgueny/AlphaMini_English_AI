"""Loopback-only experimental API for single-word assessment."""
from pathlib import Path
from fastapi import FastAPI,UploadFile,File,Form,HTTPException,Request
from fastapi.responses import HTMLResponse
from .service import assess,health,MAX_BYTES,AudioError
from .reference import reference,ReferenceError

app=FastAPI(title="AlphaMini Pronunciation (experimental)",version="0.1.0")
@app.middleware("http")
async def local_only(request,call_next):
    from fastapi.responses import JSONResponse
    if request.headers.get("host","") not in {"127.0.0.1:8801","localhost:8801","testserver"}:
        return JSONResponse({"detail":"Loopback host only"},status_code=403)
    origin=request.headers.get("origin")
    if origin and origin not in {"http://127.0.0.1:8801","http://localhost:8801","http://testserver"}:
        return JSONResponse({"detail":"Same-origin only"},status_code=403)
    length=request.headers.get("content-length")
    if length:
        try:bad=int(length)>MAX_BYTES+32768
        except ValueError:bad=True
        if bad:return JSONResponse({"detail":"Audio upload too large"},status_code=413)
    return await call_next(request)

@app.get("/",response_class=HTMLResponse)
def index():return Path(__file__).with_name("index.html").read_text(encoding="utf8")
@app.get("/health")
def status():return health()
@app.get("/api/reference")
def get_reference(word:str,variant:int|None=None):
    try:return reference(word,variant)
    except ReferenceError as e:raise HTTPException(422,{"message":str(e),"variants":e.variants}) from e
@app.post("/api/assess")
def evaluate(word:str=Form(...),audio:UploadFile=File(...),variant:int|None=Form(None)):
    try:
        blob=audio.file.read(MAX_BYTES+1)
        if len(blob)>MAX_BYTES:raise HTTPException(413,"Audio upload too large")
        return assess(word,blob,variant)
    except ReferenceError as e:raise HTTPException(422,{"message":str(e),"variants":e.variants}) from e
    except (AudioError,ValueError) as e:raise HTTPException(422,str(e)) from e
    except RuntimeError as e:raise HTTPException(503,str(e)) from e
    finally:audio.file.close()

