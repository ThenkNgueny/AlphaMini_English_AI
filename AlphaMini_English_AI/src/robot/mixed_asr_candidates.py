"""Conservative candidate selection for scoped Vietnamese/English questions.

No lookup may supply words as output. A word recovered from a timed gap must
come from a separate, *unprompted* acoustic decode of exactly that audio.
"""
from __future__ import annotations

import re
import unicodedata

_WORD_RE = re.compile(r"[^\W\d_]+(?:['-][^\W\d_]+)*", re.UNICODE)
_TERM_RE = re.compile(r"[a-z]+(?:[' -][a-z]+)*", re.ASCII)
_VI_FRAMES = re.compile(
    r"\b(la gi|nghia (?:la|gi)|phat am|doc the nao|nhu the nao|co nghia|"
    r"giai thich|dich (?:sang|giup)|dat cau|vi du|tu vung|em muon hoi)\b"
)
_TERM_LEAD = {"từ", "cụm", "chữ", "đọc"}
_CROP_RIGHT = {"nghĩa", "trong", "là", "phát", "đọc", "có", "như"}


def folded(text: str) -> str:
    data = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return " ".join(_WORD_RE.findall("".join(c for c in data if not unicodedata.combining(c))))


def vietnamese_shape(text: str) -> bool:
    return bool(_VI_FRAMES.search(folded(text)))


def scoped_terms(hotwords: str) -> frozenset[str]:
    return frozenset(s for token in hotwords.split(",")
                     if (s := token.strip().casefold()) and _TERM_RE.fullmatch(s))


def heard_terms(text: str, terms: frozenset[str]) -> set[str]:
    # Do not fold Vietnamese diacritics: e.g. "bí" is not English "bi".
    words = " " + " ".join(_WORD_RE.findall(text.casefold())) + " "
    return {term for term in terms if " " + term + " " in words}


def recognized_term_variant(text: str, terms: frozenset[str]) -> set[str]:
    # Exact match first; allow the conventional UK/US -our/-or spelling
    # only when confirming a complete English term in a second transcript.
    hits = heard_terms(text, terms)
    if hits:
        return hits
    words = " " + " ".join(_WORD_RE.findall(text.casefold())) + " "
    return {term for term in terms if re.search(r"\\bour\\b", term) is None
            and "our" in term and len(term) >= 5
            and " " + term.replace("our", "or") + " " in words}


def english_sentence(text: str) -> bool:
    words = _WORD_RE.findall(text.casefold())
    return len(words) >= 5 or bool(words and words[0] in {
        "what", "which", "why", "how", "could", "please", "where", "when", "does",
    })


def vietnamese_evidence(text: str) -> bool:
    # At least two distinct words containing Vietnamese letters/marks also
    # qualify as scaffolding; imperfect accents remain editable, not repaired.
    marked = {word.casefold() for word in _WORD_RE.findall(text)
              if any(ord(c)>127 for c in word) and folded(word) != word.casefold()
              and folded(word).isascii()}
    return vietnamese_shape(text) or len(marked) >= 2


def choose_vietnamese_retry(original: str, alternate: str, terms: frozenset[str]) -> bool:
    """Only use an alternate whole transcript with a corroborated headword."""
    return (not vietnamese_evidence(original) and vietnamese_evidence(alternate)
            and bool(recognized_term_variant(original, terms) & heard_terms(alternate, terms)))


def timed_target_gap(words) -> tuple[int, float, float] | None:
    """Find exactly one untranscribed interval around a headword question."""
    candidates = []
    for idx, (left, right) in enumerate(zip(words, words[1:])):
        before = str(left.word).strip(" ,:;.!?-").casefold()
        after = str(right.word).strip(" ,:;.!?-").casefold()
        lo, hi = float(left.end), float(right.start)
        phrase = folded(" ".join(str(w.word) for w in words[max(0,idx-2):idx+1]))
        lead = before in _TERM_LEAD or phrase.endswith(("tu tieng anh", "cum tu", "tu vung"))
        # Explicit spoken teaching requests can put the cue before the
        # target and a polite request after it. A bare "cua" or "cho"
        # is not enough: require the adjacent lexical request itself.
        directed = bool(re.search(r"\b(?:doc|giai thich|phat am|phien am) tu$|\b(?:nghia|phien am) cua$",phrase))
        bounded = (lead and after in _CROP_RIGHT) or (directed and folded(after) in {"giup","cho","trong","la","the"})
        if (bounded
                and float(left.probability) >= .42 and float(right.probability) >= .42
                and .24 <= hi - lo <= 1.8):
            candidates.append((idx, lo, hi))
    return candidates[0] if len(candidates) == 1 else None


def accepted_crop(segments, terms: frozenset[str]) -> str:
    if len(segments) != 1:
        return ""
    seg = segments[0]
    text = " ".join(_WORD_RE.findall(str(seg.text).casefold()))
    words = list(seg.words or ())
    if (text in terms and words and float(seg.avg_logprob) >= -.75
            and float(seg.no_speech_prob) < .20
            and min(float(w.probability) for w in words) >= .35
            and sum(float(w.probability) for w in words) / len(words) >= .68):
        return text
    return ""


def insert_decoded_crop(words, word_index: int, heard: str) -> str:
    prefix = "".join(str(w.word) for w in words[:word_index + 1]).rstrip(" ,:;")
    suffix = "".join(str(w.word) for w in words[word_index + 1:])
    return prefix.strip() + " " + heard + " " + suffix.lstrip()


# The text around a lexical slot must itself be recognized by Whisper.
# An accented word in this slot might be a valid Vietnamese word; any
# different English decode is a suggestion that still needs confirmation.
_SLOT_TEXT = re.compile(
    r"\b(?:cụm từ|từ vựng|từ)(?:\s+tiếng anh)?\s+[\"'“‘«]?"
    r"(?P<target>[\w’'-]+(?:\s+[\w’'-]+){0,3}?)[\"'”’»]?\s+"
    r"(?:có\s+nghĩa|nghĩa\s+là|nghĩa\s+gì|phát\s+âm|đọc\s+thế\s+nào)\b",re.I
)
_STEREOTYPE = {"the","uh","um","you","i","thanks","thank you","bye","goodbye","so","okay","ok","hmm"}


def localized_lexical_target(text: str) -> str:
    targets = [m["target"] for m in _SLOT_TEXT.finditer(unicodedata.normalize("NFC", text))]
    if (len(targets)==1 and folded(targets[0]) not in {"co","nghia","la","phat","doc","trong"}
            and any(ord(ch)>127 and ch.isalpha() for ch in targets[0])):
        return targets[0]
    return ""


def missing_lexical_target(text: str) -> bool:
    q=folded(text)
    return bool(re.search(r"\b(?:cum tu|tu)(?: tieng anh)? (?:co nghia|nghia la|nghia gi|phat am|doc the nao)\b",q)
                or re.search(r"\b(?:(?:doc|giai thich|phat am|phien am) tu|(?:nghia|phien am) cua) (?:giup|cho|trong|la|the)\b",q))


def timed_localized_target(words):
    """Find the unique accented word/phrase between confident lexical cues."""
    text = "".join(str(w.word) for w in words)
    target = localized_lexical_target(text)
    if not target:
        return None
    cleaned = [re.sub(r'^[^\w]+|[^\w]+$', "", str(w.word).strip().casefold()) for w in words]
    target_parts = target.casefold().split()
    size = len(target_parts)
    candidates = []
    for i in range(1,len(cleaned)-size):
        j=i+size
        if cleaned[i:j]!=target_parts or cleaned[j] not in _CROP_RIGHT:
            continue
        left = folded(" ".join(cleaned[max(0,i-3):i]))
        if not left.endswith(("tu", "tu tieng anh", "tu vung")):
            continue
        if min(float(words[i-1].probability),float(words[j].probability)) < .38:
            continue
        lo,hi=float(words[i].start),float(words[j-1].end)
        if .09 <= hi-lo <= 1.8:
            # Stay close to neighbouring timestamps. Small boundaries
            # preserve plosives Whisper sometimes aligns to the next word.
            lo=max(float(words[i-1].end)-.045,lo-.08,0.)
            hi=min(float(words[j].start)+.045,hi+.08)
            if hi>lo:candidates.append((i,j,lo,hi))
    return candidates[0] if len(candidates)==1 else None


def alternate_cropped_term(segments, terms=frozenset()):
    """Accept only text acoustically decoded from a short, unprompted crop."""
    if len(segments)!=1:return ""
    seg=segments[0]
    term=" ".join(_WORD_RE.findall(str(seg.text).casefold()))
    words=list(seg.words or ())
    if (not _TERM_RE.fullmatch(term) or not 2<=len(term)<=48
            or len(term.split())>4 or term in _STEREOTYPE or not words):
        return ""
    prob=[float(w.probability) for w in words]
    if term in terms:
        return accepted_crop(segments,terms)
    # Unlisted learner words are allowed as editable suggestions at a
    # stronger acoustic threshold; never force a hotword from another Unit.
    if (float(seg.avg_logprob)>=-.68 and float(seg.no_speech_prob)<.15
            and min(prob)>=.48 and sum(prob)/len(prob)>=.71):
        return term
    return ""


def replace_decoded_target(words, first, stop, heard):
    prefix="".join(str(w.word) for w in words[:first]).strip()
    suffix="".join(str(w.word) for w in words[stop:]).strip()
    return f"{prefix} {heard} {suffix}"


def tentative_cropped_term(segments):
    """A low-duration word can score lower than a full sentence.
    This candidate is not accepted until a second unprompted decode agrees.
    """
    if len(segments)!=1:return ""
    seg=segments[0]
    text=" ".join(_WORD_RE.findall(str(seg.text).casefold()))
    if (not _TERM_RE.fullmatch(text) or not 2<=len(text)<=48
            or len(text.split())>4 or text in _STEREOTYPE):
        return ""
    scores=[float(w.probability) for w in (seg.words or ())]
    if (scores and min(scores)>=.40 and sum(scores)/len(scores)>=.55
            and float(seg.no_speech_prob)<.25 and float(seg.avg_logprob)>=-.90):
        return text
    return ""


def uncertain_lexical_scaffold(text: str) -> bool:
    # Hold, don't rewrite, a near-cue or missing “có nghĩa” around a
    # Vietnamese-looking term. A correctly heard English head stays intact.
    query = re.search(r"(?:^|[.!?]\s*|\bhỏi\s+)(?:từ|tử|tự|tư)\s+"
                      r"(?P<head>\w+(?:\s+\w+){0,2}?)\s+(?:có\s+nghĩa|nghĩa\s+là|là\s+gì)\b",
                      unicodedata.normalize("NFC",text).casefold())
    return bool(query and any(c.isalpha() and ord(c)>127 for c in query["head"]))


# Detect a lexical question without predicting any term. The broader left cue
# is used to flag uncertainty, not to rewrite a Vietnamese homophone.
def lexical_review_needed(text: str) -> bool:
    if localized_lexical_target(text) or missing_lexical_target(text) or uncertain_lexical_scaffold(text):
        return True
    return bool(re.search(r"^(?:(?:cho )?em (?:muon )?hoi )?(?:tu|cum tu) .{1,55} "
                          r"(?:co nghia|nghia (?:la|gi)|la gi)\b", folded(text))
                and not english_lexical_slot(text))


def english_lexical_slot(text: str):
    """Return an ASCII head only if the recognizer also heard a VI query frame."""
    m = _SLOT_TEXT.search(unicodedata.normalize("NFC", text))
    if not m:
        return ""
    term = m["target"].casefold()
    if (_TERM_RE.fullmatch(term) and 2 <= len(term) <= 48
            and term not in _STEREOTYPE and term not in {
                "co", "nghia", "la", "gi", "phat", "doc", "trong", "tieng anh",
            }):
        return term
    return ""


def timed_ascii_head(words, text: str):
    expected = english_lexical_slot(text)
    if not expected:
        return None
    tokens = [re.sub(r"^[^\w]+|[^\w]+$", "", str(w.word).strip().casefold()) for w in words]
    lookup=expected.split()
    candidates=[]
    for i in range(1, len(tokens)-len(lookup)):
        stop=i+len(lookup)
        if tokens[i:stop]!=lookup or tokens[stop] not in _CROP_RIGHT:
            continue
        left=folded(" ".join(tokens[max(0,i-3):i]))
        if left.endswith(("tu","tu tieng anh","tu vung")):
            candidates.append((expected,float(words[i].start),float(words[stop-1].end)))
    return candidates[0] if len(candidates)==1 else None


def corroborated_english_head(span, segments) -> bool:
    """Require independent, unprompted English audio evidence in same interval.

    The VI prompted retry by itself may translate an ambiguous short sound.
    English words elsewhere in the sentence must not validate the headword.
    """
    term, lo, hi = span
    ts = term.split()
    if hi <= lo:
        return False
    for seg in segments:
        if float(seg.avg_logprob) < -1.12 or float(seg.no_speech_prob) > .30:
            continue
        words = list(seg.words or ())
        observed = [" ".join(_WORD_RE.findall(str(w.word).casefold())) for w in words]
        for i in range(len(words)-len(ts)+1):
            hits=words[i:i+len(ts)]
            if observed[i:i+len(ts)]!=ts or not hits:
                continue
            start,end=float(hits[0].start),float(hits[-1].end)
            overlap=min(hi,end)-max(lo,start)
            scores=[float(w.probability) for w in hits]
            if overlap >= max(.035, .30*min(hi-lo,end-start)) and min(scores)>=.50 and sum(scores)/len(scores)>=.65:
                return True
    return False


def isolated_voice_window(levels, offset: float, frame: float = .02):
    """One bounded voiced island with quiet boundaries, not any peak in a word.

    A timed gap can begin or end inside a breath or adjacent syllable. Use
    only a genuinely isolated island whose surrounding margins both exist.
    """
    voiced=[i for i,value in enumerate(levels) if value >= .013]
    if not voiced:
        return None
    groups=[[voiced[0]]]
    for i in voiced[1:]:
        if i-groups[-1][-1] <= round(.045/frame)+1:
            groups[-1].append(i)
        else:
            groups.append([i])
    candidates=[]
    for group in groups:
        i, j=group[0],group[-1]+1
        if (not .13 <= (j-i)*frame <= 1.05 or i*frame < .06
                or (len(levels)-j)*frame < .055):
            continue
        if any(levels[idx]>=.013 for idx in range(max(0,i-3),i)):
            continue
        if any(levels[idx]>=.013 for idx in range(j,min(len(levels),j+3))):
            continue
        lo=offset+(i-3)*frame
        hi=offset+min(len(levels),j+5)*frame
        candidates.append((lo,hi))
    return candidates[0] if len(candidates)==1 else None
