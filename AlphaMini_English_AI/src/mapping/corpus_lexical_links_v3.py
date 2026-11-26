"""Cross-grade lexical linking from ALL source-backed vocabulary evidence.

Links the *same written form* across PDFs without pretending same spelling
implies same meaning. POS/Word Sense matches require an approved annotation.
Existing text-instruction blocks classified as vocabulary are retained with
their provenance, and doubtful forms are queued for semantic review.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

from rdflib import Graph, Literal, Namespace, RDF, RDFS, URIRef
from rdflib.namespace import XSD

from src.kb.identity_keys_v3 import validate_disk_dataset
from src.kb.book_identity import parse_book_identity
from src.kb.incremental_v3 import file_sha256, mapping_build_sha256

EX=Namespace("https://alphamini.edu.vn/ontology#")
RES=Namespace("https://alphamini.edu.vn/resource/")
WORD_RE=re.compile(r"^(?=.*[^\W\d_])[\w][\w'’\- ]{0,79}$", re.UNICODE)


def normalize_form(value:str)->str:
    return " ".join(unicodedata.normalize("NFKC",str(value or "")).casefold().split()).strip(" ,;:!?.。")


def extract_forms(block:dict)->tuple[list[str],str]:
    head=block.get("vocabulary_headword")
    raw=str(head or block.get("normalized_text") or "").strip()
    if not raw:
        return [],"EMPTY"
    if "/" in raw or "?" in raw or "\n" in raw:
        return [raw],"NEEDS_REVIEW"
    separated=raw.split(",") if "," in raw else [raw]
    forms=[]
    for part in separated:
        item=part.strip(" ,;:.")
        if not item:
            continue
        if len(item)>80 or len(item.split())>6 or not WORD_RE.fullmatch(item):
            return [raw],"NEEDS_REVIEW"
        forms.append(item)
    return list(dict.fromkeys(forms)),"FORM_ONLY"


def authoritative_source_sha_inventory(datasets_root: Path) -> set[str] | None:
    """Select source PDF SHA keys verified by official curriculum catalogue.

    The local workspace can include OCR pilot/sample Datasets that must not
    collide with an authoritative book's grade/volume in the lexical graph.
    For synthetic test roots we do not impose this workstation inventory.
    """
    if Path(datasets_root).resolve() != Path("data/datasets").resolve():
        return None
    if not Path("TaiLieu").is_dir():
        return None
    from src.ingestion.grade_collections import build_collections
    catalogue = build_collections(datasets_root=datasets_root)
    return {
        child["source_sha256"]
        for grade in catalogue["collections"]
        for child in grade["children"]
        if child["physical_dataset_present"]
    }


def build_lexical_links(
    *,
    datasets_root:Path=Path("data/datasets"),
    rdf_root:Path=Path("data/rdf/v3/sources"),
    shapes:Path=Path("ontology/education_shapes.ttl"),
) -> tuple[Graph,dict]:
    current_shapes_sha=file_sha256(Path(shapes))
    graph=Graph()
    graph.bind("ex",EX)
    graph.bind("res",RES)
    forms=defaultdict(list)
    total_block_vocabulary=0
    unresolved=0
    unlinked_review_occurrences=[]
    source_index=[]
    authoritative = authoritative_source_sha_inventory(datasets_root)
    excluded_preview_shas = []
    for folder in sorted(datasets_root.glob("ds-*")):
        if not (folder/"dataset.json").exists():
            continue
        key=validate_disk_dataset(folder)
        if authoritative is not None and key.sha256 not in authoritative:
            # Preserve the pilot Dataset on disk, never count it as the
            # official Grade/Volume or claim cross-book semantic identity.
            excluded_preview_shas.append(key.sha256)
            continue
        d=json.loads((folder/"dataset.json").read_text(encoding="utf-8"))
        identity=parse_book_identity(d["source_filename"])
        if authoritative is not None and not identity.is_known:
            raise ValueError(f"Official PDF has no verified grade/book identity: {key.dataset_id}")
        root=rdf_root/key.sha256
        state_path=root/"state.json"
        source_graph=root/"source.ttl"
        if not state_path.exists() or not source_graph.exists():
            raise ValueError(f"Missing validated v3 RDF for {key.dataset_id}")
        state=json.loads(state_path.read_text(encoding="utf-8"))
        if (state.get("dataset_sha256")!=file_sha256(folder/"dataset.json")
                or state.get("shapes_sha256")!=current_shapes_sha
                or state.get("mapping_builder_sha256")!=mapping_build_sha256()
                or state.get("rdf_sha256")!=file_sha256(source_graph)
                or state.get("shacl_conforms") is not True):
            raise ValueError(f"Stale source graph for {key.dataset_id}")
        individual=Graph().parse(source_graph,format="turtle")
        lookup={str(lit):subject for subject,_,lit
                in individual.triples((None,EX.sourceBlockId,None))}
        # Evidence-specific SourcePage follows the existing, verified RDF FK.
        # Both sides are IRIs from the authoritative Source Graph, never
        # guessed from OCR headings or a user's chat grade.
        block_page={}
        for bid,subject in lookup.items():
            matches=list(individual.objects(subject,EX.partOfPage))
            if len(matches)!=1 or (matches[0],RDF.type,EX.SourcePage) not in individual:
                raise ValueError(f"Missing/ambiguous SourcePage for lexical block {bid}")
            block_page[bid]=matches[0]
        if len(lookup)!=len(key.seen_blocks):
            raise ValueError(f"Missing or duplicated SourceBlock RDF keys: {key.dataset_id}")
        source_index.append(key.sha256)
        for page in d["pages"]:
            for block in page["blocks"]:
                if block.get("content_type")!="vocabulary":
                    continue
                total_block_vocabulary+=1
                block_id=str(block["block_id"])
                if block_id not in lookup:
                    raise ValueError(f"Dangling vocabulary sourceBlock: {block_id}")
                variants,status=extract_forms(block)
                if status=="NEEDS_REVIEW":
                    unresolved+=1
                    unlinked_review_occurrences.append({
                        "status":"UNRESOLVED_SOURCE_FORM",
                        "source_sha256":key.sha256,
                        "dataset_id":key.dataset_id,
                        "page":int(page["page_number"]),
                        "block_id":block_id,
                        "raw_text":str(block.get("normalized_text") or "")[:600],
                        "confidence":(block.get("quality") or {}).get("confidence"),
                        "reason":"Malformed/ambiguous OCR surface form: do NOT create LexicalForm or WordSense without review.",
                    })
                    continue
                for i,form in enumerate(variants):
                    normal=normalize_form(form)
                    if not normal:
                        continue
                    code=hashlib.sha256(normal.encode("utf-8")).hexdigest()[:32]
                    lexical=RES[f"GS-LEXICAL-FORM-{code}"]
                    eid=hashlib.sha256((key.sha256+"|"+block_id+"|"+str(i)).encode("utf-8")).hexdigest()[:32]
                    evidence=RES[f"GS-LEXICAL-EVIDENCE-{eid}"]
                    graph.add((lexical,RDF.type,EX.LexicalForm))
                    graph.add((lexical,EX.normalizedLexicalForm,Literal(normal)))
                    graph.add((lexical,EX.hasLexicalEvidence,evidence))
                    graph.add((evidence,RDF.type,EX.LexicalEvidence))
                    graph.add((evidence,EX.lexicalEvidenceId,Literal(eid)))
                    graph.add((evidence,EX.evidenceOfLexicalForm,lexical))
                    graph.add((evidence,EX.sourceBlock,lookup[block_id]))
                    graph.add((evidence,EX.inSourceDataset,RES[f"GS-SOURCE-DATASET-{key.sha256}"]))
                    graph.add((evidence,EX.lexicalEvidenceSourcePage,block_page[block_id]))
                    if identity.is_known:
                        graph.add((evidence,EX.lexicalEvidenceInGrade,URIRef(identity.grade_uri)))
                        graph.add((evidence,EX.lexicalEvidenceInBook,URIRef(identity.book_uri)))
                    graph.add((evidence,EX.lexicalReviewStatus,Literal(status)))
                    graph.add((evidence,RDFS.label,Literal(form)))
                    forms[normal].append({
                        "source_sha256":key.sha256,
                        "dataset_id":key.dataset_id,
                        "page":int(page["page_number"]),
                        "block_id":block_id,
                        "evidence_uri":str(evidence),
                    })
    shared={form:values for form,values in forms.items()
            if len({row["source_sha256"] for row in values})>1}
    report={
        "source_datasets":len(source_index),
        "cross_graph_lexical_page_links_verified":True,
        "lexical_grade_book_links_verified":bool(authoritative is not None),
        "source_sha_inventory":sorted(source_index),
        "excluded_unregistered_preview_sha_inventory":sorted(excluded_preview_shas),
        "vocabulary_source_blocks":total_block_vocabulary,
        "distinct_lexical_forms":len(forms),
        "lexical_evidence_occurrences":sum(len(v) for v in forms.values()),
        "cross_dataset_shared_forms":len(shared),
        "ambiguous_block_evidence_count":unresolved,
        "unlinked_review_occurrences":unlinked_review_occurrences,
        "suppressed_unverified_surface_forms":len(unlinked_review_occurrences),
        "full_word_sense_verified":False,
        "semantic_sense_unresolved":sum(len(x) for x in shared.values()),
        "unresolved_candidates":[
            {"form":f,"datasets":sorted({x["dataset_id"] for x in occ}),
             "occurrences":len(occ),"evidence":occ}
            for f,occ in sorted(shared.items())
        ],
        "shared_form_preview":[
            {"form":f,"datasets":sorted({x["dataset_id"] for x in occ}),
             "occurrences":len(occ)}
            for f,occ in sorted(shared.items())[:80]
        ],
        "linking_level":"LEXICAL_FORM_ONLY_POS_SENSE_NOT_ASSERTED",
        "note":"LexicalForm shared does NOT imply owl:sameAs or a shared WordSense.",
    }
    return graph,report
