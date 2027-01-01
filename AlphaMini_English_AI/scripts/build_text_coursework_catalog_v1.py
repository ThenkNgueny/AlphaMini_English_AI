"""Build an auditable, text-only coursework manifest; source texts stay in the canonical data."""
from __future__ import annotations
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from src.question_answering.coursework_index_v1 import GRAPH,book_index
from src.question_answering.coursework_content_enrichment_v1 import is_section_heading,is_learning_outcome,enrich_content,PATH as CONTENT_OVERLAY
from src.question_answering.coursework_answer_key_v1 import answer_key,classify_text_answer,KEY_PATH
from src.question_answering.coursework_student_layout_v1 import apply_student_layout, PATH as STUDENT_LAYOUT
from src.question_answering.coursework_machine_spacing_v1 import PATH as MACHINE_SPACING
from src.question_answering.coursework_visual_line_review_v1 import PATH as VISUAL_LINES
from src.question_answering.coursework_enrichment_v1 import text_candidate_row,_TEXT_DEPENDENCIES
from src.data_source import source_dataset_path
from src.rag.kb_adapter import KBDataReader
from src.ingestion.grade_collections import runtime_collections
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"data/working/coursework_text_catalog_v1.json"
def digest(p):return sha256(Path(p).read_bytes()).hexdigest()
def main():
    reader=KBDataReader()
    adjpath=ROOT/"data/reviewed/coursework_text_scope_adjudication_20261230.json"
    adjudicated=json.loads(adjpath.read_text(encoding="utf8"))["records"] if adjpath.exists() else {}
    books=[];totals=Counter()
    for g in runtime_collections()["collections"]:
        for c in g["children"]:
            if c.get("status")!="COMPLETE":continue
            grade,volume=int(g["grade"]),int(c["volume"])
            src=reader.registered_source(grade,volume)
            graph=GRAPH+src.source_sha256
            raw=book_index(graph)["items"];items=[];stat=Counter();by_printed={}
            for row in raw:
                if is_section_heading(row) or is_learning_outcome(row):continue
                stat["candidate_activity_rows"]+=1
                if set(row.get("missing",[]))&(_TEXT_DEPENDENCIES-{"task_content","source_readback_gap"}):
                    stat["excluded_dependent"]+=1;continue
                stat["text_scope_candidates"]+=1
                effective=enrich_content(row,peers=raw)
                if "task_content" in effective.get("missing",[]) or not (effective.get("content_lines") or effective.get("open_prompt_verified")):
                    stat["missing_written_body"]+=1
                    decision=adjudicated.get(row["block"],{})
                    if all(decision.get(k)==row.get(k) for k in ("graph","grade","volume","unit","page","section","section_id")) and decision.get("instruction_blocks")==row.get("instruction_blocks"):
                        stat["adjudicated_"+str(decision["category"]).lower()]+=1
                    else:stat["missing_unadjudicated"]+=1
                    continue
                stat["written_content_available"]+=1
                key=answer_key(effective)
                if key:stat["source_derived_key_records"]+=1;stat["source_derived_answers"]+=len(key.get("answers",[]))
                selected=text_candidate_row(effective)
                if selected is None:continue
                decision=classify_text_answer(selected) or {}
                visible=apply_student_layout(effective,None)
                record={"graph":graph,"grade":grade,"volume":volume,"unit":row.get("unit"),"section_id":row.get("section_id"),
                    "page":row["page"],"exercise_block":row["block"],"number":row.get("number"),
                    "source_instruction_blocks":[b["block"] for b in visible["instruction_blocks"]],
                    "source_content_blocks":[b["block"] for b in visible["content_blocks"]],
                    "content_provenance":"MODEL_VISUAL_STUDENT_LAYOUT_NOT_HUMAN_GOLD" if visible.get("student_layout_reviewed") else effective.get("content_provenance",effective.get("source")),
                    "answer_status":key["status"] if key else ("open_written_response" if effective.get("open_prompt_verified") else decision.get("status","not_verified")),
                    "answer_items":len(key.get("answers",[])) if key else 0,
                    "source_alias_of":(key or {}).get("source_alias_of")}
                identity=record["source_alias_of"] or record["exercise_block"]
                old=by_printed.get(identity)
                if not old or (record["content_provenance"]=="MODEL_VISUAL_LAYOUT_NOT_HUMAN_GOLD" and old["content_provenance"]!="MODEL_VISUAL_LAYOUT_NOT_HUMAN_GOLD"):by_printed[identity]=record
            items=list(by_printed.values())
            stat["selected_text_only_candidates"]=len(items)
            totals.update(stat)
            books.append({"grade":grade,"volume":volume,"source_sha256":src.source_sha256,
                          "dataset_sha256":digest(source_dataset_path(src.source_sha256)),"counts":dict(stat),"items":items})
    result={"schema":"alphamini-text-only-coursework-candidates-v1","human_gold":False,
            "content_overlay_sha256":digest(CONTENT_OVERLAY),"student_layout_sha256":digest(STUDENT_LAYOUT),"machine_spacing_sha256":digest(MACHINE_SPACING),"visual_line_review_sha256":digest(VISUAL_LINES),"derived_keys_sha256":digest(KEY_PATH),
            "counts":dict(totals),"books":books,
            "note":"Metadata index only; not a declaration that all printed exercises are complete. No audio/image-dependent items. Open-response tasks do not receive fixed keys."}
    OUT.parent.mkdir(parents=True,exist_ok=True)
    tmp=OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8");tmp.replace(OUT)
    print(json.dumps(result["counts"],ensure_ascii=False),flush=True)
if __name__=="__main__":main()
