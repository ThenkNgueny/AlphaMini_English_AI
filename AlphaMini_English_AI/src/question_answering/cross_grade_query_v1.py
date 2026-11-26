"""Read-only, source-grounded cross-grade comparisons for AlphaMini Chat.

Queries only the independently SHACL-validated cross-grade named graph and
the original SHA SourceGraphs. Identical text never proves equal WordSense.
Parsers are intentionally narrow; ordinary single-grade Unit, vocabulary,
and grammar questions keep their established route.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import json
import re
import unicodedata

from .entity_linker import link_entities
from .intent_classifier import IntentDecision
from .service import QAResult
from src.mapping.cross_grade_evidence_v1 import URI

INDEX = "<" + URI + ">"
LEX = "<urn:alphamini:kb-v3:lexical-form-links>"
PREFIX = "PREFIX ex: <https://alphamini.edu.vn/ontology#>\n"


@dataclass(frozen=True)
class CrossGradeRequest:
    kind: str
    value: str = ""


def _fold(text: str) -> str:
    value = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in value if unicodedata.category(c) != "Mn").replace("đ", "d")


def parse_cross_grade_request(question: str) -> CrossGradeRequest | None:
    folded = _fold(question)
    cross = bool(re.search(r"\b(?:lop|grade|khoi|sach|books?|grades?|classes?)\b",folded))
    if cross and re.search(r"\bunits?\b",folded) and re.search(
        r"(?:trung|cung|giong)\s+(?:ten|tua\s+de)|ten\s+giong\s+nhau|same\s+title",
        folded,
    ):
        return CrossGradeRequest("SAME_PRINTED_UNIT_TITLE")
    if cross and re.search(r"\bunits?\b",folded) and re.search(
        r"chu\s+de|topic|theme",folded,
    ) and re.search(r"cung|giong|tuong\s+tu|across|related|similar",folded):
        return CrossGradeRequest("SHARED_PRINTED_TITLE_KEYWORDS")
    if cross and (re.search(r"mau\s+cau|sentence\s+patterns?",folded) or
                  re.search(r"ngu\s+phap|grammar",folded)) and re.search(
                      r"nhieu\s+lop|cac\s+lop|trung|giong|lap\s+lai|across\s+grades|shared",
                      folded):
        return CrossGradeRequest(
            "SAME_PRINTED_SENTENCE_PATTERN"
            if re.search(r"mau\s+cau|sentence\s+patterns?",folded)
            else "SAME_PRINTED_GRAMMAR")
    if cross and re.search(
        r"xuat\s+hien|co\s+o\s+(?:nhung|cac)\s+lop|lop\s+nao|which\s+grades|appear",
        folded,
    ):
        found = re.search(
            r"(?:\btu\b|\bword\b)\s*[:\s]*[\"'“‘]([^\"'”’]{1,75})[\"'”’]",
            folded,
        )
        if found:
            return CrossGradeRequest("WORD_ACROSS_GRADES",found.group(1).strip())
    if re.search(r"(?:lien\s+ket|ket\s+noi|link)\s+(?:du\s+lieu\s+)?",folded) and (
        re.search(r"12\s+lop|toan\s+bo\s+lop|cac\s+lop|12\s+grades",folded)
    ):
        return CrossGradeRequest("LINK_COVERAGE")
    return None


def _grade(uri: str) -> int | None:
    m = re.search(r"/GS-G(1[0-2]|[1-9])\Z",str(uri))
    return int(m.group(1)) if m else None


def _rows(service, sparql: str) -> list[dict]:
    return service._bindings_to_rows(
        service.fuseki.query(sparql).get("results",{}).get("bindings",[]))


def answer_cross_grade(service, question: str, request: CrossGradeRequest) -> QAResult:
    graph_uris = [URI]
    def respond(items, answer, sparql, error=None):
        return QAResult(
            question=question,intent=IntentDecision("COMPARE_CROSS_GRADE",0.99),
            entities=link_entities(question),planned=None,sparql_query=sparql,
            rows=items,graphs=graph_uris,
            answer_text=answer,error=error,context=service.context)
    if request.kind == "LINK_COVERAGE":
        q=PREFIX+f"""SELECT
   (COUNT(DISTINCT ?grade) AS ?gradeCount)
   (COUNT(DISTINCT ?book) AS ?bookCount)
   (COUNT(DISTINCT ?unit) AS ?unitCount)
 WHERE {{
   GRAPH {INDEX} {{
      ?index a ex:CrossGradeEvidenceIndex ;
             ex:indexIncludesGrade ?grade ;
             ex:indexIncludesBook ?book ;
             ex:indexIncludesUnit ?unit .
   }}
 }}"""
        rows=_rows(service,q)
        if len(rows)!=1:
            return respond([],"Không thể kiểm chứng phạm vi liên kết RDF.",q,
                           "missing_cross_grade_graph")
        row=rows[0]
        return respond(rows,
            f"Đồ thị liên kết có {row['gradeCount']} khối lớp, "
            f"{row['bookCount']} đầu sách và {row['unitCount']} Unit có chứng cứ. "
            "Dữ liệu còn truy ngược được đến SourcePage/SourceBlock. "
            "Đây là liên kết cấu trúc; không đồng nghĩa mọi từ trùng cách viết có cùng nghĩa.",q)

    if request.kind == "SHARED_PRINTED_TITLE_KEYWORDS":
        query=PREFIX+f"""SELECT DISTINCT ?key ?text ?u ?title ?grade ?g ?p ?pageNum WHERE {{
 GRAPH {INDEX} {{
  ?key a ex:PrintedTitleKeywordForm ;
       ex:normalizedTitleKeyword ?text ;
       ex:titleKeywordInUnit ?u .
  ?u ex:indexInGrade ?grade ; ex:indexSourceGraph ?g ;
     ex:indexObservedUnitTitle ?title ; ex:indexUnitStartPage ?p .
 }}
 GRAPH ?g {{ ?p ex:pageNumber ?pageNum . }}
}} ORDER BY ?text ?grade LIMIT 1500"""
        rows=_rows(service,query)
        grouped=defaultdict(list)
        for row in rows:
            n=_grade(row.get("grade",""))
            if n is None:continue
            row["grade"]=str(n)
            grouped[row["text"]].append(row)
        candidates=[
            (word,records) for word,records in grouped.items()
            if len({r["grade"] for r in records})>1
        ]
        candidates.sort(key=lambda item:(-len({r["grade"] for r in item[1]}),
                                         item[0]))
        evidence=[]
        lines=[
            f"Phát hiện {len(candidates)} từ khóa được in trong tên Unit "
            "ở nhiều lớp. Đây là ứng viên chủ đề theo chữ viết, "
            "chưa chứng minh các Unit dạy cùng khái niệm hoặc cùng mức độ."
        ]
        for word,group in candidates[:18]:
            lines.append(f"**Từ khóa tên Unit: {word}**")
            for row in group[:8]:
                lines.append(
                    f"- Lớp {row['grade']}: {row['title']} "
                    f"(trang PDF {row['pageNum']})."
                )
                evidence.append({
                    "kind":"printed_title_keyword_candidate",
                    "term":word,"grade":row["grade"],
                    "unit_title":row["title"],"page":row["pageNum"],
                    "graph":row["g"],"unit_uri":row["u"],
                    "semantic_status":"TITLE_TOKEN_ONLY_NOT_SENSE_VALIDATED",
                })
        return respond(evidence,"\n".join(lines),query)

    if request.kind == "SAME_PRINTED_UNIT_TITLE":
        query=PREFIX+f"""SELECT DISTINCT ?form ?title ?u ?grade ?book ?g ?p ?pageNum WHERE {{
 GRAPH {INDEX} {{
  ?form a ex:PrintedUnitTitleForm ; ex:titleFormInUnit ?u ;
        ex:normalizedPrintedTitle ?norm .
  ?u ex:indexInGrade ?grade ; ex:indexInBook ?book ;
     ex:indexSourceGraph ?g ; ex:indexObservedUnitTitle ?title ;
     ex:indexUnitStartPage ?p .
 }}
 GRAPH ?g {{ ?p ex:pageNumber ?pageNum . }}
}} ORDER BY ?norm ?grade ?pageNum LIMIT 500"""
        rows=_rows(service,query)
        grouped=defaultdict(list)
        for row in rows:
            num=_grade(row.get("grade",""))
            if num is not None:
                row["grade"]=str(num)
                grouped[row["form"]].append(row)
        shared={k:v for k,v in grouped.items()
                if len({r["grade"] for r in v})>1}
        evidence=[]
        texts=[f"Tìm thấy {len(shared)} dạng tên Unit xuất hiện ở nhiều lớp "
               "(so trùng văn bản, không khẳng định nội dung hoàn toàn giống nhau):"]
        for group in sorted(shared.values(),key=lambda v:(v[0]["title"].casefold())):
            texts.append(f"**{group[0]['title']}**:")
            for row in group:
                if len(evidence)>=120:break
                texts.append(f"- Lớp {row['grade']} – PDF trang {row['pageNum']}.")
                evidence.append({
                    "kind":"same_printed_title","grade":row["grade"],
                    "title":row["title"],"page":row["pageNum"],
                    "graph":row["g"],"unit_uri":row["u"],
                })
        if not shared:
            texts=["Không phát hiện tên Unit giống nguyên văn giữa các lớp "
                   "theo dữ liệu tiêu đề đã xác thực."]
        return respond(evidence,"\n".join(texts),query)

    if request.kind == "WORD_ACROSS_GRADES":
        term=request.value.casefold()
        if not re.fullmatch(r"[\w\- ']{1,75}",term,re.U):
            return respond([],"Từ khóa so sánh chưa hợp lệ.","", "invalid_word")
        query=PREFIX+f"""SELECT DISTINCT ?form ?e ?g ?grade ?book ?unit ?title ?pageNum ?bId ?label WHERE {{
 GRAPH {LEX} {{
  ?form a ex:LexicalForm ; ex:normalizedLexicalForm {json.dumps(term)} ;
      ex:hasLexicalEvidence ?e .
  ?e ex:lexicalEvidenceSourcePage ?p ; ex:sourceBlock ?b ;
     ex:lexicalEvidenceInGrade ?grade ; ex:lexicalEvidenceInBook ?book .
 }}
 GRAPH {INDEX} {{ ?book ex:indexSourceGraph ?g . }}
 OPTIONAL {{ GRAPH {INDEX} {{
  ?e ex:indexLexicalEvidenceInUnit ?unit .
  ?unit ex:indexObservedUnitTitle ?title .
 }} }}
 GRAPH ?g {{
  ?p ex:pageNumber ?pageNum .
  ?b ex:sourceBlockId ?bId ; ex:labelEn ?label ; ex:partOfPage ?p .
 }}
}} ORDER BY ?grade ?pageNum LIMIT 450"""
        rows=_rows(service,query)
        found=[]
        for row in rows:
            n=_grade(row["grade"])
            if n is None:continue
            found.append({
                "kind":"cross_grade_lexical_evidence", "word":term,
                "grade":str(n),"unit_title":row.get("title",""),
                "page":row["pageNum"],"book":row.get("book",""),
                "block":row["bId"],"graph":row["g"],"label":row["label"],
            })
        grades=sorted({int(r["grade"]) for r in found})
        if not grades:
            return respond([],
                f"Chưa có bằng chứng từ vựng '{term}' bên trong Unit được xác thực "
                "trên các lớp. Dạng từ có thể nằm ở Wordlist ngoài phạm vi Unit; "
                "điều này không chứng minh sách không có từ đó.",query)
        lines=[
            f"'{term}' có {len(found)} bằng chứng từ vựng có nguồn PDF "
            f"ở các lớp: {', '.join(map(str,grades))}.",
            "Các lần xuất hiện chỉ chứng minh cách viết giống nhau, "
            "chưa chứng minh cùng nghĩa hoặc cùng từ loại.",
        ]
        for r in found[:25]:
            lines.append(
                f"- Lớp {r['grade']}, "
                + (f"Unit {r['unit_title']}, " if r['unit_title'] else "Wordlist/ngoài Unit, ")
                + f"trang PDF {r['page']} (SourceBlock {r['block']}).")
        return respond(found, "\n".join(lines),query)

    wanted=("SentencePattern" if request.kind ==
            "SAME_PRINTED_SENTENCE_PATTERN" else "GrammarPoint")
    query=PREFIX+f"""SELECT DISTINCT ?surface ?text ?grade ?g ?pageNum ?blockId ?u WHERE {{
 GRAPH {INDEX} {{
  ?surface a ex:CrossGradeContentSurface ;
    ex:indexContentKind {json.dumps(wanted)} ;
    ex:normalizedEvidenceSurface ?text ;
    ex:hasVerbatimSourceEvidence ?ev .
  ?ev ex:indexContentInUnit ?u ; ex:indexSourceGraph ?g ;
      ex:evidenceSourcePage ?p ; ex:evidenceSourceBlock ?b .
  ?u ex:indexInGrade ?grade .
 }}
 GRAPH ?g {{
  ?p ex:pageNumber ?pageNum .
  ?b ex:sourceBlockId ?blockId ; ex:partOfPage ?p .
 }}
}} ORDER BY ?text ?grade ?pageNum LIMIT 800"""
    rows=_rows(service,query)
    grouped=defaultdict(list)
    for row in rows:
        n=_grade(row["grade"])
        if n is not None:
            row["grade"]=str(n)
            grouped[row["surface"]].append(row)
    shared=[entries for entries in grouped.values()
            if len({e["grade"] for e in entries})>1]
    excerpts=[];evidence=[]
    for entries in sorted(shared,key=lambda x:x[0]["text"])[:15]:
        excerpts.append(f"**{entries[0]['text']}**")
        for row in entries[:5]:
            excerpts.append(f"- Lớp {row['grade']}, trang PDF {row['pageNum']}.")
            evidence.append({"kind":wanted,"grade":row["grade"],
                 "page":row["pageNum"],"block":row["blockId"],
                 "graph":row["g"],"label":row["text"]})
    if excerpts:
        excerpts.append("Đây là đối chiếu văn bản giống nhau có SourceBlock, "
                        "không phải kết luận hai lớp dạy cùng kiến thức ngữ pháp.")
    else:
        excerpts=["Chưa tìm thấy mẫu chữ viết tương ứng ở nhiều lớp "
                  "đủ chứng cứ trong các Unit đã xác minh."]
    return respond(evidence,"\n".join(excerpts),query)
