"""Publish ONLY metadata of source-commit audio transcript TXT files to Fuseki.

The 1419 actual transcripts stay in src/audio_transcripts; the isolated RDF
named graph includes grade, Unit/Review, track, filename, relative path,
SHA256 and Git commit only. NEVER include text content or claim MP3 exists.
"""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
import json

from rdflib import Graph, Literal, Namespace, RDF, URIRef, XSD

from src.audio_transcripts.library import COMMIT, catalog, verified_transcript
from src.audio_transcripts.verified_catalog import provenance, SUPPORTED_ANCHORS

GRAPH = f"urn:alphamini:audio-transcript-index:v1:{COMMIT}"
ENDPOINT = "http://127.0.0.1:3030/AlphaminiEnglishAi"
AM = Namespace("urn:alphamini:audio:metadata#")
HERE=Path(__file__).resolve().parents[1]
TTL=HERE/"data/derived/audio_transcript_index_v1.ttl"


def build() -> Graph:
    graph=Graph(identifier=URIRef(GRAPH))
    graph.bind("audio",AM)
    for row in catalog():
        verified_transcript(row)
        subject=URIRef("urn:alphamini:audio:transcript:"+row["id"])
        graph.add((subject,RDF.type,AM.TranscriptReference))
        graph.add((subject,AM.sourceCommit,Literal(COMMIT)))
        graph.add((subject,AM.filename,Literal(Path(row["relative_path"]).name)))
        graph.add((subject,AM.relativePath,Literal(row["relative_path"])))
        graph.add((subject,AM.grade,Literal(row["grade"],datatype=XSD.integer)))
        graph.add((subject,AM.sectionKind,Literal(row["section_kind"])))
        if row["section_number"] is not None:
            graph.add((subject,AM.sectionNumber,Literal(row["section_number"],datatype=XSD.integer)))
        graph.add((subject,AM.trackNumber,Literal(row["track_number"],datatype=XSD.integer)))
        graph.add((subject,AM.sourceSHA256,Literal(row["sha256"])))
        graph.add((subject,AM.sourceType,Literal("Git transcript TXT, not PDF/audio verified")))
        graph.add((subject,AM.audioAvailable,Literal(False,datatype=XSD.boolean)))
        proof=provenance(row)
        graph.add((subject,AM.pdfVerificationStatus,Literal(proof["status"])))
        graph.add((subject,AM.transcriptContentVerified,Literal(False,datatype=XSD.boolean)))
        if proof["status"] in SUPPORTED_ANCHORS:
            # A verified SourceBlock anchor is metadata, not the transcript.
            # A shared activity-text match NEVER becomes a claim that Track
            # number or original recording has been independently validated.
            graph.add((subject,AM.volume,Literal(proof["volume"],datatype=XSD.integer)))
            graph.add((subject,AM.pdfPage,Literal(proof["pdf_page"],datatype=XSD.integer)))
            graph.add((subject,AM.sourceBlockId,Literal(proof["source_block_id"])))
            graph.add((subject,AM.sourceBookSHA,Literal(proof["source_sha256"])))
            graph.add((subject,AM.sourceGraph,URIRef(proof["source_graph"])))
    return graph


def query(sparql: str) -> dict:
    url=ENDPOINT+"/sparql"
    req=Request(url+"?query="+quote(sparql),headers={"Accept":"application/sparql-results+json"})
    with urlopen(req,timeout=25) as response:
        return json.load(response)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--publish",action="store_true")
    args=parser.parse_args()
    graph=build()
    target=len(catalog())
    assert target==1419
    actual=sum(1 for _ in graph.subjects(RDF.type,AM.TranscriptReference))
    assert actual==target,(actual,target)
    for subject,predicate,obj in graph:
        # Prohibit accidental transcript text or binary insertion by predicate.
        assert predicate in {
            RDF.type,AM.sourceCommit,AM.filename,AM.relativePath,
            AM.grade,AM.sectionKind,AM.sectionNumber,AM.trackNumber,
            AM.sourceSHA256,AM.sourceType,AM.audioAvailable,
            AM.pdfVerificationStatus,AM.transcriptContentVerified,
            AM.volume,AM.pdfPage,AM.sourceBlockId,AM.sourceBookSHA,AM.sourceGraph,
        }
    text=graph.serialize(format="turtle")
    TTL.parent.mkdir(parents=True,exist_ok=True)
    TTL.write_text(text,encoding="utf8")
    print("METADATA_ONLY",actual,"TRIPLES",len(graph),"TURTLE",TTL,
          "SIZE",TTL.stat().st_size,"SHA256",sha256(TTL.read_bytes()).hexdigest())
    if not args.publish:
        print("DRY_RUN: Fuseki not modified. Use --publish.")
        return
    # Guard exact project endpoint; no request to /data without named graph.
    ping=Request("http://127.0.0.1:3030/$/ping")
    with urlopen(ping,timeout=8) as resp:
        assert resp.status==200
    url=ENDPOINT+"/data?graph="+quote(GRAPH,safe="")
    body=text.encode("utf8")
    req=Request(url,data=body,method="PUT",
                headers={"Content-Type":"text/turtle; charset=utf-8"})
    with urlopen(req,timeout=60) as resp:
        print("PUBLISHED",resp.status,GRAPH)
    result=query(
        "SELECT (COUNT(?s) AS ?count) WHERE { GRAPH <"+GRAPH+"> "
        "{ ?s a <"+str(AM.TranscriptReference)+"> } }"
    )
    got=int(result["results"]["bindings"][0]["count"]["value"])
    assert got==target,(got,target)
    print("FUSEKI_VERIFIED",got,"REFERENCES","NO_TRANSCRIPT_CONTENT")
    print("BREAKDOWN",dict(Counter(x["grade"] for x in catalog())))


if __name__=="__main__":
    main()
