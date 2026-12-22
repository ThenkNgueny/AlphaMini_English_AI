"""Evidence-bound text-only routing for OCR recovery.
No inferred correction is promoted to verified source text. Indexes use immutable
OCR comparisons and source-bound curriculum profiles, never earlier AI proposals.
"""
from collections import defaultdict,Counter
from difflib import SequenceMatcher
import re
from .pipeline import ROOT,REPORT,load,digest

def signature(s):return re.sub(r'\s+','',s)
def spaces(s):
    n=0;out=set()
    for c in s:
        if c.isspace():out.add(n)
        else:n+=1
    return out
def words(s):return set(re.findall(r"[A-Za-z]+",s.lower()))
def protected(s):
    return re.findall(r'\d+|[^\w\s]',s)
class HybridContext:
    def __init__(self):
        import json
        self.exact=defaultdict(list);self.lexicon=defaultdict(dict);self.comp={};self.profiles={}
        p=REPORT/'block_comparison.jsonl';self.evidence_sha=digest(p)
        with p.open(encoding='utf8') as stream:
            for line in stream:
                r=json.loads(line);self.comp[r['source_sha256'],r['block']]=r
                if r['status']=='EXACT_MACHINE_AGREEMENT' and not r.get('flagged') and r['original']==r['second'] and r['original'].strip():
                    self.exact[r['content_type'],r['original']].append(r)
                    for word in re.findall(r"[A-Za-z]+",r['original']):
                        if word.islower() or word=='I':
                            pages=self.lexicon[word]
                            if len(pages)<4:pages.setdefault((r['source_sha256'],r['page']),r['block'])
        for p in (ROOT/'data/working/unit_profiles_v1').glob('*/unit-*.json'):
            d=load(p);sha=p.parent.name
            if d.get('source_graph')!='urn:alphamini:kb-v3:source:'+sha:continue
            bounds=d.get('pdf_pages',{});start=bounds.get('start');stop=bounds.get('exclusive_end')
            if not isinstance(start,int) or not isinstance(stop,int):continue
            if stop>2000:stop=int(bounds.get('last_with_text') or 0)+1
            if not 1<=start<stop<=2000:continue
            examples=[]
            for entry in d.get('language_examples',[])+d.get('learning_activities',[]):
                val=entry.get('text') or entry.get('instruction')
                for ev in entry.get('evidence',[]):
                    ref=self.comp.get((sha,ev.get('block')))
                    if ref and ev.get('graph')==d['source_graph'] and ev.get('page')==ref['page'] and start<=ref['page']<stop and ref['status']=='EXACT_MACHINE_AGREEMENT' and not ref.get('flagged') and ref['original']==val==ref['second']:
                        examples.append((ref['block'],val))
            for page in range(start,stop):
                k=sha,page
                if k in self.profiles:
                    self.profiles[k]=None
                else:self.profiles[k]=(d.get('unit'),d.get('title'),examples)
    def route(self,r):
        from .text_reconstruction import validate
        a,b=r['original'],r['second']
        if not b or not validate(a,b):return None
        if r['comparison_status'] not in ('WHITESPACE_ONLY_DIFFERENCE','TEXT_DIFFERENCE'):return None
        # Only repeated exact OCR agreements with at least two distinct source pages.
        refs=[x for x in self.exact.get((r['content_type'],b),[]) if (x['source_sha256'],x['page'])!=(r['source_sha256'],r['page'])]
        refs=sorted(refs,key=lambda x:(x['source_sha256']!=r['source_sha256'],x['page']))
        distinct={}
        for x in refs:distinct.setdefault((x['source_sha256'],x['page']),x)
        if len(distinct)<2:
            return self.lexical_spacing(r)

        if signature(a)==signature(b) and spaces(a)<=spaces(b) and a.isascii() and b.isascii():
            method='REPEATED_OCR_WHITESPACE'
        elif r['content_type']=='instruction' and len(a)>=12 and protected(a)==protected(b) and SequenceMatcher(None,a,b,autojunk=False).ratio()>=.90:
            # Character repairs only for repeated instructional formulas. Do not
            # normalize learner sentences, names, exercise answers or IPA.
            method='REPEATED_OCR_INSTRUCTION'
        else:return None
        return dict(proposal=b,method=method,evidence=[dict(source_sha256=x['source_sha256'],page=x['page'],block=x['block'],text=x['original']) for x in list(distinct.values())[:3]],evidence_sha=self.evidence_sha)
    def lexical_spacing(self,r):
        # Insert spaces only, using a second OCR reading plus a corpus-derived
        # lexicon. Existing word boundaries and all other characters survive.
        a,b=r['original'],r['second']
        if r['comparison_status']!='WHITESPACE_ONLY_DIFFERENCE' or r['content_type'] not in ('instruction','heading','other'):return None
        if not (a.isascii() and b.isascii() and signature(a)==signature(b) and spaces(a)<spaces(b)):return None
        from .text_reconstruction import validate
        if not validate(a,b):return None
        old=list(re.finditer(r'[A-Za-z]+',a));new=list(re.finditer(r'[A-Za-z]+',b))
        # Map every new token onto its original compact character span.
        def spans(s,ms):
            return [(len(signature(s[:m.start()])),len(signature(s[:m.end()])),m.group()) for m in ms]
        before,after=spans(a,old),spans(b,new)
        evidence=[];splits=0
        for start,end,word in before:
            pieces=[(x,y,w) for x,y,w in after if start<=x<y<=end]
            if len(pieces)<=1:continue
            if ''.join(w for _,_,w in pieces)!=word or len(pieces)>5 or word in self.lexicon or not word.islower():return None
            for _,_,w in pieces:
                if len(w)<2 and w!='a':return None
                refs=self.lexicon.get(w,{})
                refs={k:v for k,v in refs.items() if k!=(r['source_sha256'],r['page'])}
                if len(refs)<3:return None
                evidence.extend(dict(source_sha256=sha,page=page,block=bid,token=w) for (sha,page),bid in list(refs.items())[:3])
            splits+=1
        if not splits:return None
        # Require that every inserted boundary is inside a corroborated split.
        inserted=spaces(b)-spaces(a)
        supported={x for start,end,word in before for x,y,w in after if start<x<end}
        if not inserted<=supported:return None
        return dict(proposal=b,method='CORPUS_LEXICON_OCR_WHITESPACE',evidence=evidence,evidence_sha=self.evidence_sha)
    def hints(self,r):
        p=self.profiles.get((r['source_sha256'],r['page']))
        if not p:return []
        _,_,examples=p
        tokens=words(r['original']+' '+r['second'])
        ranked=[]
        for bid,val in examples:
            if bid==r['block'] or len(val)>160:continue
            overlap=len(tokens&words(val))
            if overlap<2:continue
            ranked.append((overlap,bid,val))
        return [dict(block=bid,text=val) for _,bid,val in sorted(ranked,reverse=True)[:2]]
    def assess(self,r,b):
        from .text_reconstruction import validate
        if not validate(r['original'],b):return False
        a=r['original']
        # Preserve punctuation and exercise markers on ambiguous learner text.
        if r['content_type'] in ('exercise','dialogue','example_sentence','sentence_pattern','grammar','vocabulary') and protected(a)!=protected(b):
            return False
        if r['content_type'] in ('exercise','grammar','sentence_pattern') and signature(a)!=signature(b):
            # Require an actual second reading before changing learner/grammar text.
            # Never use LLM fluency alone to correct a possible exercise error.
            if b!=r.get('second'):return False
        if r['content_type'] in ('exercise','grammar','sentence_pattern') and re.search(r'_{1,}|\.{2,}|\(\s*\)',a) and signature(a)!=signature(b):
            return False
        return True
