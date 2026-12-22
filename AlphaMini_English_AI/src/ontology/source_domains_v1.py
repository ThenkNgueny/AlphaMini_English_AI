"""Organizational source categories, separate from Dataset identity."""
import json
import os
import re
import threading
import unicodedata
import uuid
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
DEFAULT_DATASETS=ROOT/"data/datasets"
UNCLASSIFIED="Chưa phân loại"
OFFICIAL="Tiếng Anh"
_OFFICIAL_ALIAS="Global Success"
_LOCK=threading.RLock()
_SHA=re.compile(r"[a-f0-9]{64}")

def normalize_name(value):
    if value is None:return ""
    if not isinstance(value,str):raise ValueError("Tên lĩnh vực không hợp lệ.")
    if any(unicodedata.category(c).startswith("C") for c in value):
        raise ValueError("Tên lĩnh vực không được chứa ký tự điều khiển.")
    name=" ".join(unicodedata.normalize("NFC",value).split())
    if len(name)>80:raise ValueError("Tên lĩnh vực tối đa 80 ký tự.")
    return name

def _key(name):return unicodedata.normalize("NFKC",name).casefold()

def _path(datasets_root):
    return Path(datasets_root).resolve().parent/"collections/source_domains.json"

def _read(datasets_root):
    p=_path(datasets_root)
    if not p.exists():return {}
    d=json.loads(p.read_text("utf8"))
    if not isinstance(d,dict) or d.get("version")!=1 or not isinstance(d.get("sources"),dict):
        raise ValueError("Danh mục lĩnh vực không hợp lệ.")
    out=d["sources"]
    if any(not _SHA.fullmatch(k) or not isinstance(v,str) or not normalize_name(v) for k,v in out.items()):
        raise ValueError("Danh mục lĩnh vực có dữ liệu lỗi.")
    return out

def official_books():
    """Read the existing verified catalogue; no copies or synthetic books."""
    d=json.loads((ROOT/"data/collections/official_sources.json").read_text("utf8"))
    books=[]
    for x in d["sources"]:
        if not isinstance(x,dict) or not _SHA.fullmatch(str(x.get("source_sha256",""))):
            raise ValueError("Danh mục sách gốc không hợp lệ.")
        if not 1<=x["grade"]<=12 or x["volume"] not in (1,2):
            raise ValueError("Phạm vi sách gốc không hợp lệ.")
        books.append({**{k:x[k] for k in ("grade","volume","source_sha256","dataset_id","source_filename")},
                      "title":f"Tiếng Anh {x['grade']} · Tập {x['volume']}",
                      "domain_name":OFFICIAL,"series":"Global Success"})
    return sorted(books,key=lambda x:(x["grade"],x["volume"]))

def _registered(sha):
    try:return any(x["source_sha256"]==sha for x in official_books())
    except (OSError,ValueError,KeyError,TypeError):return False

def _canonical(name):
    return OFFICIAL if _key(name) in {_key(OFFICIAL),_key(_OFFICIAL_ALIAS)} else name

def domain_for(sha,*,datasets_root=DEFAULT_DATASETS):
    if _registered(sha):return OFFICIAL
    return _canonical(_read(datasets_root).get(sha,UNCLASSIFIED))

def set_domain(sha,name,*,datasets_root=DEFAULT_DATASETS):
    if not _SHA.fullmatch(sha):raise ValueError("SHA nguồn không hợp lệ.")
    name=_canonical(normalize_name(name))
    if _registered(sha):
        if name and _key(name)!=_key(OFFICIAL):
            raise ValueError("Sách Global Success đã đăng ký không đổi lĩnh vực.")
        return OFFICIAL
    if not name:return domain_for(sha,datasets_root=datasets_root)
    with _LOCK:
        sources=_read(datasets_root)
        names={_key(_canonical(v)):_canonical(v) for v in sources.values()}
        name=names.get(_key(name),name)
        if sources.get(sha)==name:return name
        sources[sha]=name
        p=_path(datasets_root).resolve();p.parent.mkdir(parents=True,exist_ok=True)
        tmp=p.with_name("."+p.name+"."+uuid.uuid4().hex+".tmp")
        try:
            tmp.write_text(json.dumps({"version":1,"sources":sources},ensure_ascii=False,indent=2),encoding="utf8")
            os.replace(tmp,p)
        finally:tmp.unlink(missing_ok=True)
        return name

def list_domains(*,datasets_root=DEFAULT_DATASETS):
    books=official_books()
    ids={b["source_sha256"] for b in books}
    counts={OFFICIAL:len(ids)}
    for sha,name in _read(datasets_root).items():
        if sha in ids:continue
        name=_canonical(name)
        counts[name]=counts.get(name,0)+1
    return [{"name":k,"sources":v,"official_sources":len(ids) if k==OFFICIAL else 0}
            for k,v in sorted(counts.items(),key=lambda x:(x[0]!=OFFICIAL,x[0].casefold()))]
