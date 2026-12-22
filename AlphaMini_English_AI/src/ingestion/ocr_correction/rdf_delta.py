"""Exact, idempotent delta for the single learning-annotation graph."""
from rdflib import Graph,URIRef,Literal
from rdflib.plugins.sparql.parser import parseUpdate
URI='urn:alphamini:kb-v3:learning-text'
NS='https://alphamini.edu.vn/ocr-correction/v1#'
PREDICATES={URIRef(NS+x) for x in ('learningText','learningTextOriginal','learningTextStatus','learningTextSourceSha','learningTextBlockId','learningTextPage','learningTextVerified','learningTextModelDigest')}
def plan(old,new):
    a,b=set(old),set(new)
    for s,p,o in a|b:
        if not isinstance(s,URIRef) or not str(s).startswith('urn:alphamini:source:') or p not in PREDICATES or not isinstance(o,Literal):
            raise ValueError('Unexpected annotation term; refusing delta')
    removed=a-b;added=b-a
    def part(op,triples):
        rows='\n'.join(' '.join(t.n3() for t in triple)+' .' for triple in sorted(triples,key=lambda t:tuple(x.n3() for x in t)))
        return op+' DATA { GRAPH <'+URI+'> {\n'+rows+'\n} }'
    q=';\n'.join(part(op,t) for op,t in [('DELETE',removed),('INSERT',added)] if t)
    if q:parseUpdate(q)
    return q,dict(removed=len(removed),added=len(added),unchanged=len(a&b),before=len(a),after=len(b))
