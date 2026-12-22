"""Bounded unprompted acoustic comparison for local preview only."""
from __future__ import annotations

import re
from dataclasses import dataclass
try:
    from .mixed_asr_candidates import folded
except ImportError:
    from mixed_asr_candidates import folded

_TAIL = re.compile(r"(?<![A-Za-z])(?:doc +(?:the|ra|nhu)(?: +the)? +(?:nao|sao)|phat am (?:the nao|ra sao)|(?:co )?nghia (?:la )?gi)(?: +(?:a|va|vay|nhe|em)){0,3}$")
_EN = re.compile(r"[a-z][a-z'-]*(?: [a-z][a-z'-]*){0,4}", re.ASCII)
_NON_HEAD = {"i","you","english","thank you","what","come","tu","cum tu","da","no","hi"}


def question_tail(text: str) -> tuple[str, int] | None:
    """Name only a bounded spoken lexical cue; no English word invention."""
    t = folded(text)
    cue = _TAIL.search(t)
    if not cue:
        return None
    return ("pronunciation" if cue.group().startswith(("doc","phat")) else "meaning", cue.start())


@dataclass(frozen=True)
class HeardHead:
    term: str
    role: str
    start: float
    end: float
    score: float


def heard_head(segments, text: str, *, probability_floor: float = .15) -> HeardHead | None:
    if not segments or len(text)>220:
        return None
    frame=question_tail(text)
    if not frame:
        return None
    words=[w for seg in segments for w in (seg.words or ())]
    if len(words)>23:
        return None
    clean=[str(w.word).strip(" ,.:;?!…\"'").casefold() for w in words]
    end=next((i for i in range(len(words))
              if (m:=question_tail(" ".join(clean[i:]))) and m[1]==0),None)
    if end is None:
        return None
    start=end
    while start and re.fullmatch(r"[a-z][a-z'-]*",clean[start-1],re.ASCII):
        start-=1
    ts=clean[start:end]
    term=" ".join(ts)
    if not _EN.fullmatch(term) or term in _NON_HEAD or not 2<=len(term)<=60 or not start:
        return None
    # A separately heard VI cue before the English audio is mandatory,
    # including near-homophones of "từ"; arbitrary mixed conversation is not rewritten.
    left=folded(" ".join(clean[:start]))
    if not re.search(r"(?:^| )(?:tu(?: tieng anh)?|thu|tuong)$",left):
        return None
    score=sum(float(w.probability) for w in words[start:end])/len(ts)
    if min(float(w.probability) for w in words[start:end]) < probability_floor:
        return None
    lo,hi=float(words[start].start),float(words[end-1].end)
    if not .10<=hi-lo<=2.4:
        return None
    return HeardHead(term,frame[0],lo,hi,score)


def corroborated(a: HeardHead, b: HeardHead) -> bool:
    overlap=min(a.end,b.end)-max(a.start,b.start)
    union=max(a.end,b.end)-min(a.start,b.start)
    return (a.term==b.term and a.role==b.role and min(a.score,b.score)>=.36
            and union>0 and overlap>=.55*union)
