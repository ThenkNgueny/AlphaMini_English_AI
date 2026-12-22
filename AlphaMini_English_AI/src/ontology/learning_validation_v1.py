"""Offline advisory alignment and isolated OWL-DL gates for learning candidates."""
from pathlib import Path
import os
import re
import subprocess
import tempfile
import zipfile
import shutil
from rdflib import Graph, RDF, RDFS, SKOS, OWL, URIRef

ROOT=Path(__file__).resolve().parents[2]

def semantic_alignment(concepts, base):
    """Ranking is advisory; cosine is not an equivalence proof."""
    if not concepts:
        return {"status":"no_concepts","suggestions":[]}
    try:
        from src.rag.e5_embedder import E5SmallEmbedder
        model=E5SmallEmbedder(ROOT/"data/models/semantic-e5")
        classes=sorted({s for s in base.subjects(RDF.type,OWL.Class)
                        if isinstance(s,URIRef)},key=str)
        labels=[]
        for cls in classes:
            name=str(cls).rsplit("#",1)[-1]
            name=re.sub(r"(?<=[a-z0-9])(?=[A-Z])"," ",name)
            labels.append(" ".join([name,*map(str,base.objects(cls,RDFS.label)),*map(str,base.objects(cls,SKOS.prefLabel))]))
        unique={c["key"]:c["label"] for c in concepts}
        vecs=model.embed(labels)
        qs=model.embed_query(list(unique.values()))
        suggestions=[]
        for (key,label),q in zip(unique.items(),qs):
            ranked=sorted([(sum(a*b for a,b in zip(q,v)),str(c)) for c,v in zip(classes,vecs)],reverse=True)[:3]
            suggestions.append({"key":key,"label":label,"top":[{"uri":u,"cosine":round(float(score),6)} for score,u in ranked]})
        return {"status":"advisory_only","model":model.model_id,"signature":model.model_signature,"suggestions":suggestions}
    except (OSError,RuntimeError,ValueError,ImportError) as exc:
        return {"status":"unavailable","error":str(exc)[:500],"suggestions":[]}


def hermit_check(candidate, merged):
    """Check candidate TBox+ABox and candidate with actual production TBox.
    No network, no imported ontology, no mutation. Baseline failure blocks
    integration; it does not justify silently replacing production ontology.
    """
    home=Path(os.getenv("ALPHAMINI_PROTEGE_HOME",r"D:\DuAn\Protege-5.6.9-win\Protege-5.6.9"))
    owl=home/"bundles/owlapi-osgidistribution.jar"
    hermit=home/"plugins/org.semanticweb.hermit-1.4.3.456.jar"
    java=shutil.which("java");javac=shutil.which("javac")
    if not (java and javac and owl.is_file() and hermit.is_file()):
        return {"status":"unavailable","reason":"Local Java/Protege HermiT dependencies not found"}
    if any(list(g.objects(None,OWL.imports)) for g in (candidate,merged)):
        return {"status":"blocked_imports","reason":"Offline audit forbids owl:imports"}
    try:
        with tempfile.TemporaryDirectory(prefix="alpha-owl-") as tmp:
            tmp=Path(tmp);deps=tmp/"deps";deps.mkdir()
            for jar in (owl,hermit):
                with zipfile.ZipFile(jar) as z:
                    for name in z.namelist():
                        if name.endswith(".jar"):
                            target=deps/Path(name).name
                            payload=z.read(name)
                            if target.exists() and target.read_bytes()!=payload:
                                raise ValueError("Conflicting nested Java dependencies")
                            target.write_bytes(payload)
            cp=os.pathsep.join([str(home/"bundles/*"),str(hermit),str(deps/"*"),str(tmp)])
            env={**os.environ,"JAVA_TOOL_OPTIONS":"","JDK_JAVA_OPTIONS":"","_JAVA_OPTIONS":""}
            result=subprocess.run([javac,"-proc:none","-cp",cp,"-d",str(tmp),str(ROOT/"tools/ProtegeHermitAudit.java")],
                                  capture_output=True,text=True,encoding="utf8",errors="replace",timeout=45,env=env)
            if result.returncode:raise RuntimeError(result.stderr[-1500:])
            files=[]
            for name,g in (("candidate",candidate),("merged",merged)):
                file=tmp/(name+".ttl");g.serialize(destination=str(file),format="turtle");files.append(str(file))
            result=subprocess.run([java,"-Dfile.encoding=UTF-8","-Xmx1g","-cp",cp,"ProtegeHermitAudit",*files],
                                  capture_output=True,text=True,encoding="utf8",errors="replace",timeout=150,env=env)
            checks={}
            for part in re.split(r"(?m)^FILE=",result.stdout)[1:]:
                name=Path(part.splitlines()[0]).stem
                if name not in ("candidate","merged"):continue
                dl=re.search(r"(?m)^OWL2_DL=(true|false) VIOLATIONS=(\d+)",part)
                consistent=re.search(r"(?m)^CONSISTENT=(true|false)",part)
                unsat=re.search(r"(?m)^UNSAT_NAMED=(\d+)",part)
                checks[name]={"owl2_dl":dl[1]=="true" if dl else None,
                              "profile_violations":int(dl[2]) if dl else None,
                              "consistent":consistent[1]=="true" if consistent else None,
                              "unsatisfiable_named":int(unsat[1]) if unsat else None,
                              "pass":bool(dl and dl[1]=="true" and consistent and consistent[1]=="true" and unsat and int(unsat[1])==0 and "REASONER_ERROR=" not in part)}
            if result.returncode or set(checks)!={"candidate","merged"}:
                return {"status":"error","checks":checks,"log":(result.stdout+result.stderr)[-12000:]}
            return {"status":"pass" if all(x["pass"] for x in checks.values()) else "blocked",
                    "checks":checks,"log":result.stdout[-24000:]}
    except (OSError,RuntimeError,ValueError,subprocess.TimeoutExpired) as exc:
        return {"status":"error","reason":str(exc)[:1000]}
