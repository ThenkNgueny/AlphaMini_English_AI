"""Build provenance-backed WordSense/WordOccurrence RDF only from reviewed POS+sense.

The shared written form is a CANDIDATE for the same sense, never proof.
Every human-reviewed occurrence must join an existing LexicalEvidence and its
original SourceBlock/SourceDataset. Missing or conflicting FKs fail closed.
No owl:sameAs, no automatic sense inference, no production Fuseki writes.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from rdflib import BNode, Graph, Literal, Namespace, RDF, RDFS
from rdflib.namespace import SKOS, PROV, SH, XSD

EX=Namespace("https://alphamini.edu.vn/ontology#")
RES=Namespace("https://alphamini.edu.vn/resource/")


def build_reviewed_word_senses(reviewed:dict[str,dict],lexical:Graph)->tuple[Graph,dict]:
    result=Graph()
    group_members=defaultdict(list)
    occurrences=set()
    if not reviewed:
        raise ValueError("No human-reviewed Word Sense occurrences")
    for evidence_id,item in sorted(reviewed.items()):
        if evidence_id!=item.get("evidence_id"):
            raise ValueError(f"Occurrence evidence key changed: {evidence_id}")
        if not all(item.get(k) for k in ("normalized_form","pos","sense_id",
                                           "source_sha256","block_id")):
            raise ValueError(f"Missing POS, Word Sense or provenance for {evidence_id}")
        evidence=RES[f"GS-LEXICAL-EVIDENCE-{evidence_id}"]
        if (evidence,RDF.type,EX.LexicalEvidence) not in lexical:
            raise ValueError(f"Lexical evidence absent: {evidence_id}")
        block_refs=set(lexical.objects(evidence,EX.sourceBlock))
        expected_source=RES[f"GS-SOURCE-DATASET-{item['source_sha256']}"]
        sources=set(lexical.objects(evidence,EX.inSourceDataset))
        if len(block_refs)!=1 or sources!={expected_source}:
            raise ValueError(f"Ambiguous or cross-source evidence FK: {evidence_id}")
        lexical_forms=set(lexical.objects(evidence,EX.evidenceOfLexicalForm))
        forms={
            str(x) for lexical_form in lexical_forms
            for x in lexical.objects(lexical_form,EX.normalizedLexicalForm)
        }
        if forms!={item["normalized_form"]}:
            raise ValueError(f"Reviewed form does not match LexicalEvidence: {evidence_id}")
        # FK closure: Evidence ID is derived from (source SHA, block ID, form index),
        # and not merely from the spelling. A same-spelling unrelated occurrence
        # can never reuse the same WordOccurrence URI.
        expected_id=hashlib.sha256(
            (item["source_sha256"]+"|"+item["block_id"]+"|"+item["form_index"]).encode("utf-8")
        ).hexdigest()[:32]
        if expected_id!=evidence_id:
            raise ValueError(f"Altered SourceBlock/form index identity: {evidence_id}")
        key=(item["normalized_form"],item["pos"].casefold(),item["sense_id"])
        group_members[key].append((item,evidence,next(iter(block_refs)),expected_source))
        if evidence_id in occurrences:
            raise ValueError("Duplicate occurrence "+evidence_id)
        occurrences.add(evidence_id)

    for (form,pos,sense),members in group_members.items():
        word_id=hashlib.sha256((form+"|"+pos+"|"+sense).encode("utf-8")).hexdigest()[:32]
        form_id=hashlib.sha256(form.encode("utf-8")).hexdigest()[:32]
        word_sense=RES[f"GS-REVIEWED-SENSE-{word_id}"]
        entry=RES[f"GS-LEXICAL-ENTRY-{form_id}"]
        result.add((entry,RDF.type,EX.LexicalEntry))
        result.add((entry,SKOS.prefLabel,Literal(form)))
        result.add((entry,EX.hasWordSense,word_sense))
        result.add((word_sense,RDF.type,EX.WordSense))
        result.add((word_sense,RDF.type,SKOS.Concept))
        result.add((word_sense,SKOS.prefLabel,Literal(form)))
        result.add((word_sense,RDFS.label,Literal(form)))
        result.add((word_sense,EX.reviewedSenseId,Literal(sense)))
        result.add((word_sense,EX.partOfSpeech,Literal(pos)))
        result.add((word_sense,EX.hasLexicalEntry,entry))
        for item,evidence,source_block,source_dataset in members:
            occurrence=RES["GS-WORD-OCCURRENCE-"+item["evidence_id"]]
            result.add((occurrence,RDF.type,EX.WordOccurrence))
            result.add((occurrence,EX.wordOccurrenceId,Literal(item["evidence_id"])))
            result.add((occurrence,EX.sourceBlock,source_block))
            result.add((occurrence,EX.inSourceDataset,source_dataset))
            result.add((occurrence,EX.occurrenceOfSense,word_sense))
            result.add((occurrence,EX.semanticReviewStatus,Literal("APPROVED")))
            result.add((occurrence,PROV.wasDerivedFrom,evidence))
            result.add((word_sense,EX.hasOccurrence,occurrence))
    if any(True for _ in result.triples((None,Namespace("http://www.w3.org/2002/07/owl#").sameAs,None))):
        raise AssertionError("An explicit owl:sameAs link is forbidden")
    return result,{
        "word_senses":len(group_members),
        "word_occurrences":len(occurrences),
        "lexical_entries":len({key[0] for key in group_members}),
        "false_merge_prevention":"POS+sense_id+form+source_evidence",
        "evidence_fk_validated":True,
    }

def validate_reviewed_semantic_graph(graph:Graph)->dict:
    """Validate WordSense and WordOccurrence keys with local SHACL.

    SourceBlock lives in separately named source graphs. For that external FK
    this local shape requires an IRI, while build_reviewed_word_senses and
    candidate_reviewed_graph enforce actual SHA-specific SourceBlock existence.
    """
    from src.ontology.shacl_validator import validate_graph

    shapes=Graph()
    contracts=(
        (EX.LexicalEntry,((EX.hasWordSense,1,None,EX.WordSense),)),
        (EX.WordSense,(
            (EX.reviewedSenseId,1,1,XSD.string),
            (EX.partOfSpeech,1,1,XSD.string),
            (EX.hasLexicalEntry,1,1,EX.LexicalEntry),
            (EX.hasOccurrence,1,None,EX.WordOccurrence),
        )),
        (EX.WordOccurrence,(
            (EX.wordOccurrenceId,1,1,XSD.string),
            (EX.sourceBlock,1,1,SH.IRI),
            (EX.inSourceDataset,1,1,SH.IRI),
            (EX.occurrenceOfSense,1,1,EX.WordSense),
            (PROV.wasDerivedFrom,1,1,SH.IRI),
        )),
    )
    for cls,rules in contracts:
        target=RES["SHAPE-REVIEWED-"+str(cls).split("#")[-1]]
        shapes.add((target,RDF.type,SH.NodeShape))
        shapes.add((target,SH.targetClass,cls))
        for predicate,minimum,maximum,kind in rules:
            constraint=BNode()
            shapes.add((target,SH.property,constraint))
            shapes.add((constraint,SH.path,predicate))
            shapes.add((constraint,SH.minCount,Literal(minimum)))
            if maximum is not None:
                shapes.add((constraint,SH.maxCount,Literal(maximum)))
            if kind==SH.IRI:
                shapes.add((constraint,SH.nodeKind,SH.IRI))
            elif kind==XSD.string:
                shapes.add((constraint,SH.datatype,XSD.string))
            else:
                shapes.add((constraint,SH["class"],kind))
    result=validate_graph(graph,shapes_graph=shapes)
    if not result.conforms:
        raise ValueError("Reviewed WordSense SHACL violation: "+result.violations_text[:1000])
    return {"shacl_conforms":True,"shacl_contracts":"WordSense+LexicalEntry+WordOccurrence",
            "sourceblock_fk_requires_cross_graph_validation":True}

