"""CMUdict (en-US) to explicit eSpeak phone equivalence groups.
No LLM/G2P guesses. Distinct lexical readings require explicit selection.
"""
import re
from functools import lru_cache
from itertools import product, islice
from src.question_answering.unit_pronunciation_dictionary_v1 import arpabet_to_ipa

# Conservative, deliberately documented broad-phone equivalences. No merging
# /i/ with /ɪ/, /θ/ with /t/, /s/ with /ʃ/, or voiced/unvoiced contrasts.
GROUPS = {
    "AA": ("ɑ","ɑː"), "AE": ("æ",), "AH": ("ʌ",), "AH0": ("ə",),
    "AO": ("ɔ","ɔː"), "AW": ("aʊ",), "AY": ("aɪ",), "EH": ("ɛ",),
    "ER": ("ɚ","ɜːɹ","ɜɹ","ɜː","ɜ"), "EY": ("eɪ",), "IH": ("ɪ","ɪː"),
    "IY": ("i","iː"), "OW": ("oʊ","əʊ"), "OY": ("ɔɪ","oɪ"),
    "UH": ("ʊ",), "UW": ("u","uː"),
    "B": ("b",), "CH": ("tʃ",), "D": ("d",), "DH": ("ð",),
    "F": ("f",), "G": ("ɡ","g"), "HH": ("h",), "JH": ("dʒ",),
    "K": ("k","kʰ"), "L": ("l","ɫ"), "M": ("m",), "N": ("n",),
    "NG": ("ŋ",), "P": ("p","pʰ"), "R": ("ɹ","r","ɻ"), "S": ("s",),
    "SH": ("ʃ",), "T": ("t","tʰ"), "TH": ("θ",), "V": ("v",),
    "W": ("w",), "Y": ("j",), "Z": ("z",), "ZH": ("ʒ",),
}

class ReferenceError(ValueError):
    def __init__(self,message,variants=None):
        super().__init__(message); self.variants=variants or []

@lru_cache(maxsize=1)
def dictionary():
    import cmudict
    return cmudict.dict()

def broad(phone):
    return "AH0" if phone=="AH0" else re.sub(r"[012]$","",phone)

def single_reference(word,variant=None):
    word=str(word).strip().lower()
    if not re.fullmatch(r"[a-z]+(?:'[a-z]+)?",word) or len(word)>35:
        raise ReferenceError("Single English word required")
    variants=[]
    for raw in dictionary().get(word,[]):
        phones=tuple(broad(p) for p in raw)
        ipa=arpabet_to_ipa(raw)
        if ipa and all(p in GROUPS for p in phones):
            item={"arpabet":list(raw),"phones":list(phones),"ipa":ipa}
            if not any(x["phones"]==item["phones"] and x["ipa"]==ipa for x in variants):variants.append(item)
    if not variants:raise ReferenceError("No supported CMUdict pronunciation")
    if variant is None:
        if len(variants)!=1:raise ReferenceError("Choose a pronunciation variant",variants)
        variant=0
    if type(variant)!=int or not 0<=variant<len(variants):raise ReferenceError("Invalid pronunciation variant",variants)
    return {"word":word,"variant":variant,"reference_source":"CMUdict 1.1.3 (en-US)",**variants[variant]}

MAX_WORDS = 12
MAX_TEXT = 160
MAX_VARIANTS = 32

def normalize_text(text):
    text=str(text).lower().replace("’","'").strip()
    # Ordinary punctuation in sentence practice is not a spoken phone.
    text=re.sub(r"[.,!?;:()\-]+"," ",text)
    return " ".join(text.split())

def phrase_options(word):
    word=normalize_text(word)
    words=word.split()
    if not 1<=len(words)<=MAX_WORDS or len(word)>MAX_TEXT or any(not re.fullmatch(r"[a-z]+(?:'[a-z]+)?",w) or len(w)>35 for w in words):
        raise ReferenceError("Enter English text of up to 12 words")
    if len(words)==1:
        try:return word,[single_reference(words[0])]
        except ReferenceError as exc:
            if not exc.variants:raise
            return word,[dict(word=word,variant=i,reference_source="CMUdict 1.1.3 (en-US)",**v) for i,v in enumerate(exc.variants)]
    choices=[]
    for w in words:
        try:items=[single_reference(w)]
        except ReferenceError as exc:
            if not exc.variants:raise ReferenceError("No supported CMUdict pronunciation for "+w) from exc
            items=exc.variants
        choices.append(items)
    # Bound the combinations; include the canonical reading and every single-word
    # alternative first, then combined alternatives. Never multiply an unbounded lattice.
    indices=[tuple(0 for _ in choices)]
    for i,items in enumerate(choices):
        for j in range(1,len(items)):
            choice=[0]*len(choices);choice[i]=j;indices.append(tuple(choice))
    for combo in islice(product(*(range(len(items)) for items in choices)), MAX_VARIANTS):
        if combo not in indices:indices.append(combo)
    variants=[]
    for idxs in indices[:MAX_VARIANTS]:
        phones=[];arpabet=[];boundaries=[]
        for w,items,idx in zip(words,choices,idxs):
            r=items[idx];start=len(phones);phones.extend(r["phones"]);arpabet.extend(r["arpabet"])
            boundaries.append({"word":w,"start_phone":start,"end_phone_exclusive":len(phones),"ipa":r["ipa"]})
        if len(phones)>140:raise ReferenceError("Sentence too long; practise shorter parts")
        item=dict(word=word,variant=len(variants),reference_source="CMUdict 1.1.3 (en-US)",phones=phones,arpabet=arpabet,ipa="/"+ " ".join(r["ipa"].strip("/") for r in boundaries)+"/",word_spans=boundaries)
        if not any(v["phones"]==item["phones"] and v["ipa"]==item["ipa"] for v in variants):variants.append(item)
    return word,variants

def assessment_references(word,variant=None):
    normalized,candidates=phrase_options(word)
    if variant is not None:
        if type(variant)!=int or not 0<=variant<len(candidates):raise ReferenceError("Invalid pronunciation variant",candidates)
        return [candidates[variant]]
    # Single-word heteronyms still require explicit selection (e.g. read).
    if " " not in normalized and len(candidates)!=1:raise ReferenceError("Choose a pronunciation variant",candidates)
    return candidates

VOWEL_PHONES = frozenset("AA AE AH AH0 AO AW AY EH ER EY IH IY OW OY UH UW".split())
FRONT_GLIDE_VOWELS = frozenset("IY IH EY AY OY".split())
BACK_GLIDE_VOWELS = frozenset("UW UH OW AW".split())

def compute_linking_hints(word_spans, phones):
    """Conservative connected-speech linking hints from verified CMUdict phones."""
    if not word_spans or len(word_spans) < 2 or not phones:
        return []
    hints = []
    for i in range(len(word_spans) - 1):
        left = word_spans[i]
        right = word_spans[i + 1]
        l_start, l_end = left.get("start_phone", 0), left.get("end_phone_exclusive", 0)
        r_start, r_end = right.get("start_phone", 0), right.get("end_phone_exclusive", 0)
        if l_end <= l_start or r_end <= r_start:
            continue
        lp = phones[l_end - 1]
        rp = phones[r_start]
        kind = None
        label = "‿"
        tip = ""
        if lp not in VOWEL_PHONES and rp in VOWEL_PHONES:
            kind = "c_to_v"
            tip = "Nối phụ âm cuối sang nguyên âm đầu để đọc liền mạch."
        elif lp not in VOWEL_PHONES and rp == lp:
            kind = "geminate"
            tip = "Hai phụ âm giống nhau gặp nhau: đọc gộp một nhịp giữ hơi nhẹ."
        elif lp in FRONT_GLIDE_VOWELS and rp in VOWEL_PHONES:
            kind = "glide_y"
            label = "‿/j/‿"
            tip = "Thêm âm lướt /j/ nhẹ khi nối hai nguyên âm."
        elif lp in BACK_GLIDE_VOWELS and rp in VOWEL_PHONES:
            kind = "glide_w"
            label = "‿/w/‿"
            tip = "Thêm âm lướt /w/ nhẹ khi nối hai nguyên âm."
        if kind:
            hints.append({
                "left_index": i,
                "right_index": i + 1,
                "left_word": left.get("word", ""),
                "right_word": right.get("word", ""),
                "left_phone": lp,
                "right_phone": rp,
                "kind": kind,
                "label": label,
                "tip": tip,
            })
    return hints

def reference(word,variant=None):
    candidates=assessment_references(word,variant)
    first=dict(candidates[0])
    if first.get("word_spans"):
        hints=compute_linking_hints(first["word_spans"],first.get("phones",[]))
        if hints:
            first["linking_hints"]=hints
    if len(candidates)>1:
        first["auto_variant"]=True
        first["variants"]=[{"ipa":x["ipa"],"variant":x["variant"]} for x in candidates]
    return first

def group_ids(vocab):
    groups={k:tuple(vocab[x] for x in tokens if x in vocab) for k,tokens in GROUPS.items()}
    used=[i for ids in groups.values() for i in ids]
    if len(set(used))!=len(used) or any(i in (0,1,2,3) for i in used):raise ValueError("Overlapping or special-token phone groups")
    return groups

