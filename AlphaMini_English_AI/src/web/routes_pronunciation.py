"""Same-origin, loopback-only pronunciation bridge for the shared chat UI."""
from pathlib import Path
from urllib.request import Request as UpstreamRequest, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from starlette.concurrency import run_in_threadpool

from .pronunciation_sample import sample_wav

router=APIRouter()
BASE="http://127.0.0.1:8801"
MAX_UPLOAD=4_032_768
ORIGINS={"http://127.0.0.1:8000","http://localhost:8000"}

def local(request):
    if not request.client or request.client.host not in {"127.0.0.1","::1"} or request.headers.get("host") not in {"127.0.0.1:8000","localhost:8000"}:
        raise HTTPException(403,"Chỉ hỗ trợ máy tính cục bộ.")
    if request.headers.get("origin") not in ORIGINS|{None} or request.headers.get("sec-fetch-site") in {"cross-site","same-site"}:
        raise HTTPException(403,"Origin không hợp lệ.")

def upstream(path,body=None,ctype=None):
    headers={"Content-Type":ctype} if ctype else {}
    req=UpstreamRequest(BASE+path,data=body,headers=headers)
    try:
        with urlopen(req,timeout=90 if body is not None else 5) as f:
            data=f.read(2_000_001); code=f.status
    except HTTPError as e:
        data=e.read(2_000_001); code=e.code
    except (URLError,TimeoutError,OSError) as exc:
        raise HTTPException(503,"Dịch vụ kiểm tra phát âm chưa sẵn sàng.") from exc
    if len(data)>2_000_000: raise HTTPException(502,"Phản hồi quá lớn.")
    return Response(data,status_code=code,media_type="application/json",headers={"Cache-Control":"no-store"})

@router.get("/pronunciation",response_class=HTMLResponse)
def practice(request:Request):
    local(request)
    is_embed = (
        request.query_params.get("embed") == "1"
        or request.headers.get("sec-fetch-dest") == "iframe"
    )
    headers={"Cache-Control":"no-store","X-Frame-Options":"SAMEORIGIN","Permissions-Policy":"microphone=(self)"}
    if is_embed:
        html=(Path(__file__).resolve().parents[1]/"pronunciation/index.html").read_text(encoding="utf8")
        return HTMLResponse(html,headers=headers)
    from .routes_pages import _page
    page=_page("pronunciation.html",nav_active="pronunciation",title="Luyện phát âm")
    for k,v in headers.items():
        page.headers[k]=v
    return page

@router.get("/api/pronunciation/health")
def health(request:Request):
    local(request); return upstream("/health")

@router.get("/api/pronunciation/reference")
def reference(request:Request,word:str,variant:int|None=None):
    local(request)
    if len(word)>160: raise HTTPException(422,"Nhập câu tiếng Anh tối đa 12 từ.")
    params={"word":word}
    if variant is not None: params["variant"]=variant
    return upstream("/api/reference?"+urlencode(params))

@router.get("/api/pronunciation/sample")
def sample(request:Request,word:str):
    local(request)
    try: audio=sample_wav(word)
    except ValueError as exc: raise HTTPException(422,str(exc)) from exc
    except RuntimeError as exc: raise HTTPException(503,str(exc)) from exc
    return Response(audio,media_type="audio/wav",headers={"Cache-Control":"no-store"})

@router.post("/api/pronunciation/assess")
async def assess(request:Request):
    local(request)
    ctype=request.headers.get("content-type","")
    if not ctype.lower().startswith("multipart/form-data;"): raise HTTPException(415,"Cần tải audio WAV.")
    try:
        if int(request.headers.get("content-length","0"))>MAX_UPLOAD: raise HTTPException(413,"Audio quá lớn.")
    except ValueError: raise HTTPException(400,"Content-Length không hợp lệ.")
    blob=bytearray()
    async for chunk in request.stream():
        if len(blob)+len(chunk)>MAX_UPLOAD: raise HTTPException(413,"Audio quá lớn.")
        blob.extend(chunk)
    return await run_in_threadpool(upstream,"/api/assess",bytes(blob),ctype)
