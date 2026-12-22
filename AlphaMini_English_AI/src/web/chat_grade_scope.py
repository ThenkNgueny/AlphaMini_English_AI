"""Chat grade restriction: trusted physical book allowlist, not a UI hint."""
import re
from src.question_answering.entity_linker import link_entities
from src.question_answering.lexical_intent_v3 import normalize_question
from src.rag.kb_adapter import KBDataReader
from src.ingestion.grade_collections import ALL_VOLUMES

def grade_request(question):
    """Use the same grade recognition for preflight guidance and the retrieval guard."""
    from src.robot.spoken_numbers import normalize_education_numbers
    q=normalize_question(question)
    grades=set(link_entities(q).grades)
    # Match written numbers in both languages without changing the user's message.
    canonical=re.sub(r"(?<!\w)(?:lớp|lop|grade|class|khối|khoi)\s*(?:số\s+)?[:#]?\s*(?=\w)", "lớp ", q, flags=re.I)
    canonical,_=normalize_education_numbers(canonical)
    grades.update(link_entities(canonical).grades)
    grades.update(int(n) for n in re.findall(r"\blớp\s+(\d+)\b",canonical,re.I))
    multiple=bool(re.search(r"\b(?:tất cả|toàn bộ|mọi|các|nhiều|all|every|multiple|each)\s+(?:các\s+)?(?:lớp|lop|grades|classes)\b|\b(?:\d+|hai|ba|bốn|năm|two|three|four|five)\s+(?:lớp|lop|grades|classes)\b(?!\s*\d)|\b(?:liên lớp|cross.grade)\b",canonical,re.I))
    return grades, multiple


def scoped_question(question, grade):
    grades,multiple=grade_request(question)
    if any(g!=grade for g in grades):
        raise ValueError("Câu hỏi nằm ngoài lớp đang chọn.")
    if multiple:
        raise ValueError("Câu hỏi nhiều lớp cần chọn Tất cả các lớp.")
    return question if link_entities(normalize_question(question)).grades else question.rstrip(" .?!")+" lớp "+str(grade)

def grade_graphs(grade, selected_graph=None):
    reader=KBDataReader()
    graphs=set()
    for volume in ALL_VOLUMES[grade]:
        try:
            book=reader.registered_source(grade,volume)
        except ValueError:
            continue
        graphs.add("urn:alphamini:kb-v3:source:"+book.source_sha256)
    if selected_graph:
        graphs &= {selected_graph}
    if not graphs:
        raise ValueError("Không có nguồn sách đã đăng ký phù hợp với lớp đang chọn.")
    return graphs

def restrict_kb(service, allowed):
    idx=service._graph_index()
    idx.dataset_graphs=[g for g in idx.dataset_graphs if g in allowed]
    idx.dataset_books={g:b for g,b in idx.dataset_books.items() if g in allowed}
    idx.pages={g:p for g,p in idx.pages.items() if g in allowed}
    idx.books=[b for bs in idx.dataset_books.values() for b in bs]
    uris={b.uri for b in idx.books}
    idx.unit_titles={k:v for k,v in idx.unit_titles.items() if k[0] in uris}
    if not idx.dataset_graphs:
        raise ValueError("Không có graph Fuseki phù hợp với lớp đang chọn.")

def grade_reader(grade, allowed):
    class ScopedReader(KBDataReader):
        def registered_source(self,g,v):
            if g!=grade:
                raise ValueError("outside_selected_grade")
            source=super().registered_source(g,v)
            if "urn:alphamini:kb-v3:source:"+source.source_sha256 not in allowed:
                raise ValueError("outside_selected_graph")
            return source
    return ScopedReader()

def verified_result(rows, graphs, grade, allowed):
    """Reject any returned foreign graph or explicit foreign grade.
    Require source proof for nonempty factual results; never filter already
    composed prose and pretend it came from the remaining rows.
    """
    if any(g not in allowed for g in graphs):
        return False
    for row in rows:
        if not isinstance(row,dict):return False
        for key in ("grade","gradeNum","grade_number","gradeNumber"):
            if row.get(key) not in (None,"") and str(row[key])!=str(grade):
                return False
        for key in ("graph","g","source_graph","sourceGraph","kg"):
            value=row.get(key)
            if value and value not in allowed:return False
        if not any(row.get(k) in allowed for k in ("graph","g","source_graph","sourceGraph","kg")):
            return False
    return bool(rows)
