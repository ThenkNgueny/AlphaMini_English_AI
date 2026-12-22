"""Conservative classroom sentence-quality gate for source-backed English examples.

SourceBlock classification and punctuation are insufficient: OCR may classify
vocabulary chants, headings and slash-choice templates as 'example_sentence'.
This module checks only the *rendered* evidence, never corrects or fabricates
text. A false negative is preferable to presenting a phrase as a full sentence.

It is a high-precision heuristic, not a general English grammar parser.
"""
from __future__ import annotations

import re

_WORDS = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")
# Broad finite verbs and auxiliaries frequently encountered in primary books.
# These are grammar categories, not hardcoded answer words or source examples.
_FINITE = frozenset("""
am is are was were be been being have has had do does did can could may might
must will would shall should need dare
like likes liked love loves loved want wants wanted enjoy enjoys enjoyed
go goes went come comes came get gets got
eat eats ate drink drinks drank cook cooks cooked
play plays played read reads write writes wrote
draw draws drew sing sings sang dance dances danced
watch watches watched see sees saw look looks looked
hear hears heard listen listens listened talk talks talked
say says said speak speaks spoke tell tells told ask asks asked answer answers
run runs ran walk walks walked ride rides rode swim swims swam fly flies flew
make makes made take takes took give gives gave bring brings brought
put puts buy buys bought sell sells sold
live lives lived visit visits visited travel travels travelled traveled
work works worked study studies studied learn learns learned learnt
teach teaches taught help helps helped know knows knew think thinks thought
find finds found feel feels felt
begin begins began start starts started finish finishes finished
open opens opened close closes closed
sit sits sat stand stands stood turn turns turned
have got
wear wears wore wash washes washed brush brushes brushed
clean cleans cleaned
sleep sleeps slept wake wakes woke stay stays stayed
rain rains rained snow snows snowed
there's it's that's here's
""".split())

# Primary-school instructions have an implicit subject ("you"). A finite
# predicate should still be an identifiable verb rather than a vocab label.
_IMPERATIVES = frozenset("""
look listen read write draw say sing count colour color point match circle
tick choose complete fill open close put take get give pass show tell ask
answer describe talk speak play walk run jump sit stand turn spell repeat
find select underline check work touch move make let's please
""".split())

_SUBJECT = frozenset("""
i you he she it we they this that these those there my your his her our their
the a an each every someone somebody everybody everyone
""".split())

# The copula contraction 's also occurs after noun/name subjects in textbooks
# ("My father's a doctor.", "Mary's a student."). It is NOT automatically
# a verb in possessive phrases ("My father's bag."). Require an unambiguous
# predicate starter before accepting it as a finite auxiliary.
_NOUN_COPULA = re.compile(
    r"\b[A-Za-z]+['’]s\s+(?:a|an|the|at|in|on)\b", re.I,
)

_AUX_CONTRACTIONS = re.compile(
    r"\b(?:i['’]m|you['’]re|we['’]re|they['’]re|he['’]s|she['’]s|"
    r"it['’]s|there['’]s|that['’]s|what['’]s|where['’]s|who['’]s|"
    r"i['’]ve|you['’]ve|we['’]ve|they['’]ve|"
    r"i['’]ll|you['’]ll|he['’]ll|she['’]ll|we['’]ll|they['’]ll|"
    r"don['’]t|doesn['’]t|didn['’]t|isn['’]t|aren['’]t|wasn['’]t|"
    r"weren['’]t|can['’]t|won['’]t|haven['’]t|hasn['’]t|"
    r"couldn['’]t|wouldn['’]t|shouldn['’]t)\b", re.I
)

# OCR often joins a high-frequency verb and its following determiner:
# "would you likesome meat?" -> not a valid original English sentence.
_JOINED_FUNCTION_WORD = re.compile(
    r"\b(?:like|want|need|have|take|give|buy|bring|eat|drink|get|make)"
    r"(?:some|any|the|my|your|his|her|our|their)\b", re.I
)

_LIST_MARKER = re.compile(
    r"[/|]|[_□]{2,}|\u2026|\.{2,}|"
    r"\s+\(\s*(?:[a-d]|\d{1,2})\s*\)", re.I
)


def sentence_quality_score(text: str) -> int | None:
    """Return a quality score only for a likely *complete* textbook sentence.

    False positives are intentionally filtered, even when a sentence-looking
    SourceBlock has the right sourceContentType and ends with punctuation.
    """
    if not isinstance(text, str) or not 7 <= len(text) <= 190:
        return None
    s = " ".join(text.split())
    if not s or s[-1] not in ".?!" or s.endswith("..."):
        return None
    if _LIST_MARKER.search(s) or _JOINED_FUNCTION_WORD.search(s):
        return None
    # Caught in source exercise fragments: "I like best." may be the
    # tail of a longer instruction where the object is on another line.
    # A standalone learner example cannot recover that missing object.
    if re.fullmatch(
        r"(?:i|you|he|she|we|they)\s+(?:like[sd]?|love[sd]?|prefer(?:s|red)?)"
        r"\s+(?:(?:the )?(?:best|most|least))[.!?]",
        s, re.I,
    ):
        return None
    if re.search(r"[.!?].+\S", s[:-1]):
        return None  # multiple sentences or embedded fragment delimiters
    if s.count(",") >= 3 or re.search(r"[,;:]\s*[,;:]", s):
        return None
    # Two speech bubbles can be merged without punctuation (e.g. an
    # unfinished time phrase directly followed by a capitalized follow-up).
    if re.search(r"\b(?:at|in|on|to|with|from)\s+(?:What|How)\s+about\s+you\?$", s):
        return None
    tokens = [w.lower().replace("’", "'") for w in _WORDS.findall(s)]
    if len(tokens) < 3 or len(set(tokens)) <= 2:
        return None
    if not tokens[0][0].isalpha():
        return None
    # Alphabet drills can be grammatical on the surface, but "M is for ..."
    # does not demonstrate using the target vocabulary in a real context.
    if re.fullmatch(r"[A-Za-z]\s+(?:is|['’]s)\s+for\s+[A-Za-z-]+[.!?]", s, re.I):
        return None

    # Vocab chanting "sunny, sunny, cloudy." and repeated songs are not
    # complete sentences, regardless of capitalisation or final punctuation.
    if (len(tokens) >= 3 and
            max(tokens.count(t) for t in set(tokens)) / len(tokens) >= 0.66):
        return None
    if len(tokens) <= 4 and "," in s and not any(
        t in _FINITE for t in tokens
    ) and not _AUX_CONTRACTIONS.search(s):
        return None

    has_aux = bool(_AUX_CONTRACTIONS.search(s) or _NOUN_COPULA.search(s))
    has_finite = has_aux or any(t in _FINITE for t in tokens)
    # Allow ordinary regular-past forms ('visited') and third-person -s
    # when paired with a syntactic subject. Reject isolated noun lists.
    if not has_finite:
        subject_start = (tokens[0] in _SUBJECT
                         or (len(tokens) >= 3 and tokens[0][0].isalpha()
                             and tokens[1] in ("and", "or")))
        regular_verb = any(
            t.endswith(("ed", "ies")) and len(t) >= 5 for t in tokens[1:]
        )
        third_person = (
            len(tokens) >= 4
            and any(t.endswith("s") and len(t) >= 5 for t in tokens[1:])
            and tokens[0] in {"he", "she", "it", "this", "that"}
        )
        imperative = tokens[0] in _IMPERATIVES and len(tokens) >= 3
        if not (imperative or (subject_start and (regular_verb or third_person))):
            return None

    # Score only among qualified phrases. Prefer informative 4–12 word
    # sentences over bare frames and comma-heavy lines, with stable ties.
    score = 10 + min(len(tokens), 12)
    if 4 <= len(tokens) <= 12:
        score += 8
    if s.endswith("?"):
        score += 2
    if s.count(","):
        score -= 4 * s.count(",")
    if has_aux:
        score += 2
    return score


def is_complete_english_sentence(text: str) -> bool:
    return sentence_quality_score(text) is not None

def sentence_term_usage_score(text: str, term: str) -> int | None:
    """Score a complete sentence as a genuine use of the target vocabulary.

    A substring in a multiword proper name (e.g. a street or place name)
    is not automatically the common-noun sense of a vocabulary headword.
    """
    score = sentence_quality_score(text)
    if score is None:
        return None
    term = " ".join((term or "").split())
    if not term:
        return score
    if len(term) > 60 or not re.fullmatch(r"[A-Za-z][A-Za-z' -]*", term):
        return None
    pattern = re.compile(r"(?<![A-Za-z])" + re.escape(term) + r"(?![A-Za-z])", re.I)
    for match in pattern.finditer(text):
        matched = match.group(0)
        if match.start() > 0 and matched[:1].isupper() and term.islower():
            # A common headword inside a capitalized multiword name is not
            # automatically a pedagogical example of that headword.
            if (re.match(r"\s+[A-Z][a-zA-Z]+", text[match.end():])
                    or re.search(r"\b[A-Z][a-zA-Z]+\s+$",text[:match.start()])):
                continue
        return score
    return None
