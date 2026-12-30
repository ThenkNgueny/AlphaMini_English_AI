from pathlib import Path
import json,re,sys
def checks(d):
    a=d.get("answer") or "";q=a.casefold();i=d["i"];g=d["group"];route=d.get("route");speech=(d.get("speech") or "").casefold()
    has=lambda *xs:all(x.casefold() in q for x in xs)
    if d["target"]=="robot" and (not speech or re.search(r"\b(?:sourceblock|fuseki|sparql|ollama|sdk|pdf)\b",speech)):return False
    if g=="grammar":
        if i==1:return route=="source_bound_grammar_explanation" and has("comparative adjective","comparative adverb","hai cặp ví dụ","lỗi thường gặp") and q.count("**dịch:**")==2 and q.count("**vì sao:**")==2
        if i==2:return route=="local_tutor_conversation" and "___" in a and not has("the answer is")
        if i==3:return route=="local_tutor_conversation" and "more" in q and "more carefully" not in q
        return route=="local_tutor_conversation" and any(x in q for x in ("stopped","stop","dừng","kết thúc"))
    if g=="speech":
        if i==1:return has("life stories we admire","what are his/her achievements?","trang pdf 19") and (d["target"]!="robot" or ("life stories we admire" in speech and "what are his or her achievements?" in speech))
        if i==2:return has("what are his/her achievements?","trang pdf 19") and (d["target"]!="robot" or "what are his or her achievements?" in speech)
        if i==3:return route=="source_bound_unit_title" and has("time and daily routines","18") and not has("từ vựng")
        return has("book","/bʊk/","bike","xe đạp") and not any(x in q for x in ("quyển sách","cuốn sách","/baɪk/"))
    if g=="lexical":
        if i==1:return has("ball","quả bóng","book","quyển sách")
        if i==2:return has("ball","/bɔːl/") and "book" not in q and "quả bóng" not in q
        if i==3:return has("ball","quả bóng","**dịch:**") and "bóng đá" not in q and (d["target"]!="robot" or "quả bóng" in speech)
        if i==4:return has("bike","xe đạp") and "/baɪk/" not in q
        return has("bike","/baɪk/") and not any(x in q for x in ("what","about","xe đạp"))
    if g=="scope":
        if i==1:return route=="learning_scope_selected" and d["grade"]==7
        if i==2:return route=="learning_grade_conflict" and d["grade"]==7 and d["sources"]==0
        if i==3:return route=="learning_grade_retained" and d["grade"]==7
        if i==4:return route=="learning_scope_selected" and d["grade"]==4 and d["unit"]==2
        if i==5:return d["grade"]==4 and d["unit"]==2 and has("what time is it?","to be") and d["sources"]==1
        return route=="learning_scope_status" and d["grade"]==4 and d["unit"]==2 and has("lớp 4","unit 2") and d["sources"]==0
    if g=="personal":
        if i==1:return has("minh") and not re.search(r"\byou (?:like|love|enjoy) swimming\b",q) and d["sources"]==0
        if i==2:return has("da nang") and d["sources"]==0
        if i==3:return has("da nang","swimming") and not has("chưa")
        if i==4:return has("last week i ate lunch at school, but he didn't bring his lunch.","eat → ate","doesn't → didn't") and q.count("?")==1 and (d["target"]!="robot" or "?" in speech)
        return "school" in q and q.count("?")==1 and not re.search(r"main purpose|and why|and how|during your speaking test",q)

def main():
    rows=[json.loads(line[5:]) for line in Path(sys.argv[1]).read_text(encoding="utf-16").splitlines() if line.startswith("CASE ")]
    fails=[(r["target"],r["group"],r["i"]) for r in rows if not checks(r)]
    print("PASS",len(rows)-len(fails),"/",len(rows),"FAIL",fails)
    print("INTERFACES",[(t,sum(checks(r) for r in rows if r["target"]==t),sum(r["target"]==t for r in rows)) for t in ("nlp","robot")])
    return 0 if len(rows)==48 and not fails else 1
if __name__=="__main__":raise SystemExit(main())

