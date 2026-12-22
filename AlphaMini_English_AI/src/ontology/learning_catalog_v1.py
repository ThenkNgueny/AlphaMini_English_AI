"""Read-only candidate registry. Never promotes a candidate to production."""
import json
from pathlib import Path
import re
from .learning_v1 import ROOT, BASE, OUT, _sha

_SHA=re.compile(r"[a-f0-9]{64}\Z")
_RUN=re.compile(r"[a-f0-9]{32}\Z")
_FILES={"schema_proposal.json","ontology_extension.ttl","extension_shapes.ttl","source.ttl","validation_report.json"}

def _load(p):
    return json.loads(p.read_text(encoding="utf8"))

def detail(sha,run,*,root=OUT,datasets_root=ROOT/"data/datasets"):
    if not _SHA.fullmatch(sha) or not _RUN.fullmatch(run):
        raise ValueError("Invalid candidate identifier")
    root=Path(root).resolve()
    folder=(root/sha/run).resolve()
    if not folder.is_relative_to(root):raise ValueError("Candidate path outside store")
    manifest=_load(folder/"manifest.json")
    if manifest.get("source_sha256")!=sha or manifest.get("published") is not False:
        raise ValueError("Candidate manifest mismatch")
    files=manifest.get("files",{})
    if set(files)!=_FILES:raise ValueError("Candidate artifact inventory mismatch")
    for n,h in files.items():
        path=(folder/n).resolve()
        if path.parent!=folder or not path.is_file() or _sha(path)!=h:
            raise ValueError("Candidate artifact hash mismatch: "+n)
    report=_load(folder/"validation_report.json")
    if report.get("source_sha256")!=sha or report.get("dataset_sha256")!=manifest.get("dataset_sha256") or report.get("published") is not False:
        raise ValueError("Candidate report identity mismatch")
    dataset_id="ds-"+sha[:16]
    dataset=Path(datasets_root)/dataset_id/"dataset.json"
    current=dataset.is_file() and _sha(dataset)==report["dataset_sha256"]
    base_current=all(_sha(BASE/n)==report.get("base_hashes",{}).get(n) for n in ("education.ttl","education_shapes.ttl"))
    proposal=_load(folder/"schema_proposal.json")
    checks=report.get("reasoner",{}).get("checks",{})
    from .source_domains_v1 import domain_for
    return {"domain_name":domain_for(sha,datasets_root=datasets_root),"source_sha256":sha,"run_id":run,"dataset_id":dataset_id,"source_filename":report.get("source_filename",dataset_id),
            "status":report.get("status"),"model":report.get("model"),"new_classes":report.get("new_classes",0),
            "examined_blocks":report.get("examined_blocks",0),"eligible_blocks":report.get("eligible_blocks",0),
            "shacl_conforms":report.get("shacl_conforms"),"reasoner_checks":checks,
            "production_integration_gate":report.get("production_integration_gate","BLOCKED") if current and base_current else "STALE_BLOCKED",
            "dataset_current":current,"base_current":base_current,"published":False,
            "concepts":proposal.get("concepts",[]),"relations":proposal.get("relations",[]),
            "rejected_proposals":report.get("rejected_proposals",0),"alignment":report.get("semantic_alignment",{}),
            "manifest_sha256":_sha(folder/"manifest.json"),"path":str(folder)}

def list_candidates(*,root=OUT,limit=30):
    root=Path(root)
    if not root.exists():return []
    paths=[p for p in root.glob("*/*/manifest.json") if _SHA.fullmatch(p.parent.parent.name) and _RUN.fullmatch(p.parent.name)]
    paths.sort(key=lambda p:p.stat().st_mtime,reverse=True)
    result=[]
    for p in paths[:limit]:
        sha,run=p.parent.parent.name,p.parent.name
        try:
            d=detail(sha,run,root=root)
            result.append({k:v for k,v in d.items() if k not in ("concepts","relations","alignment")})
        except (OSError,ValueError,KeyError,TypeError) as exc:
            result.append({"source_sha256":sha,"run_id":run,"status":"INVALID_MANIFEST","error":str(exc)[:250],"published":False})
    return result
