"""Read-only diagnostic of one source-anchored RAG-only CQ."""
import json
import traceback
from scripts.competency_gold_v1 import CANDIDATES, select_bilingual_cases
from src.rag.pipeline_adapter import run_rag_from_kb
fixture=json.loads(CANDIDATES.read_text("utf8"))
question=next(c["question"] for c in select_bilingual_cases(fixture["cases"],28) if c["cq_id"]=="CQ01")
try:
    output=run_rag_from_kb(question,top_k=5,generation_mode="deterministic")
    print({"status":output.status,"retrieved":len(output.sources),"warnings":output.warnings})
except Exception:
    traceback.print_exc()
    raise SystemExit(1)
