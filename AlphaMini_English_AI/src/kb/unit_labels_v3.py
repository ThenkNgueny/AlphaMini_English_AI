"""Only normalize Unit labels once all extracted headings are assembled.

Unit N is a trustworthy bilingual *number*, not a topic translation.
Never replace a real Vietnamese topic by a synthetic number and never
erase two conflicting real translations to game SHACL.
"""
from __future__ import annotations
import re
from rdflib import Graph, Literal, Namespace
from rdflib.namespace import RDF

EX=Namespace("https://alphamini.edu.vn/ontology#")


def complete_numeric_unit_labels(graph:Graph)->dict:
    supplied=0
    conflicts=[]
    for node in list(graph.subjects(RDF.type,EX.Unit)):
        values=set(graph.objects(node,EX.labelVi))
        nums=set(graph.objects(node,EX.unitNumber))
        if len(values)>1:
            conflicts.append({"unit":str(node),"values":sorted(map(str,values))})
            continue
        if values:
            continue
        if len(nums)!=1:
            conflicts.append({"unit":str(node),"error":"missing or ambiguous unitNumber"})
            continue
        num=next(iter(nums))
        if not re.fullmatch(r"\d{1,3}",str(num)):
            conflicts.append({"unit":str(node),"error":"invalid unitNumber"})
            continue
        graph.add((node,EX.labelVi,Literal(f"Bài {num}")))
        graph.add((node,EX.labelViTranslationStatus,Literal("UNIT_NUMBER_ONLY")))
        supplied+=1
    if conflicts:
        raise ValueError("Conflicting or unnumbered Unit labels: "+str(conflicts[:8]))
    return {"numeric_unit_label_fallbacks":supplied,
            "meaning":"numeric marker only; no inferred Vietnamese topic"}
