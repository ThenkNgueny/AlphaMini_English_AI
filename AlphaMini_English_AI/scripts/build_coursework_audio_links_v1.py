"""Persist audited coursework links as metadata only; runtime revalidates independently."""
from pathlib import Path
from collections import Counter
from hashlib import sha256
import json
from src.rag.kb_adapter import KBDataReader
from src.ingestion.grade_collections import runtime_collections
from src.question_answering.coursework_index_v1 import book_index
from src.question_answering.coursework_audio_link_v1 import links_for_book,enrich_audio
from src.audio_transcripts.library import CATALOG,COMMIT
from src.audio_transcripts.verified_catalog import PROVENANCE
from src.data_source import source_dataset_path

def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()

def main():
    reader=KBDataReader();counts=Counter();books=[]
    for group in runtime_collections()["collections"]:
        g=group["grade"]
        for child in group["children"]:
            if child.get("status")!="COMPLETE":continue
            v=child["volume"];source=reader.registered_source(g,v)
            graph="urn:alphamini:kb-v3:source:"+source.source_sha256
            rows=book_index(graph)["items"];links=links_for_book(graph)
            valid=[]
            for row in rows:
                if row["block"] in links:
                    valid.extend(enrich_audio(row)["audio_links"])
            assert len(valid)==len(links)
            stats=Counter(audio_flags=sum("audio" in row["missing"] for row in rows),links=len(valid),
                printed=sum(x["printed_track_verified"] for x in valid),
                activity_aligned=sum(not x["printed_track_verified"] for x in valid),
                review=sum(x["section_id"].startswith(("review-","selfcheck-")) for x in valid),
                unresolved=sum("audio" in row["missing"] for row in rows)-len(valid))
            counts+=stats
            books.append(dict(grade=g,volume=v,source_sha256=source.source_sha256,
                dataset_sha256=digest(source_dataset_path(source.source_sha256)),stats=dict(stats),links=valid))
    payload=dict(schema="alphamini-coursework-audio-links-v1",source_commit=COMMIT,
        catalog_sha256=digest(CATALOG),provenance_sha256=digest(PROVENANCE),
        counts=dict(counts),books=books,
        note="Metadata only. Runtime revalidates source and TXT hashes. Original audio and transcript content accuracy not certified.")
    path=Path("data/working/coursework_audio_links_v1.json")
    tmp=path.with_suffix(".tmp");tmp.write_text(json.dumps(payload,indent=2)+"\n",encoding="utf8");tmp.replace(path)
    print("COUNTS",dict(counts),flush=True)
if __name__=="__main__":main()
