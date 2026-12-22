"""Offline CMU Pronouncing Dictionary (ARPABET) adapter, en-US.

No HTTP, no guessed IPA, no package dependency. A small licensed
CMUdict en-US subset is bundled (with Carnegie Mellon University license);
a verified full copy may be supplied via ALPHAMINI_CMUDICT_PATH or
data/reference/cmudict-0.7b. The subset does not prove British readings.

Ambiguous entries (READ/RECORD) are not picked arbitrarily. IPA is derived
from a documented phoneme alphabet, not inferred by an LLM.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import os
import re

ROOT = Path(__file__).resolve().parents[2]
LOCAL_REFERENCE = ROOT / "data/reference/cmudict-0.7b"
BUNDLED_REFERENCE = Path(__file__).with_name("reference") / "cmudict-0.7b"
DEFAULT = LOCAL_REFERENCE if LOCAL_REFERENCE.is_file() else BUNDLED_REFERENCE
PHONES = {
    "AA":"ɑ","AE":"æ","AH":"ʌ","AO":"ɔ","AW":"aʊ","AY":"aɪ",
    "EH":"ɛ","ER":"ɝ","EY":"eɪ","IH":"ɪ","IY":"i","OW":"oʊ",
    "OY":"ɔɪ","UH":"ʊ","UW":"u",
    "B":"b","CH":"tʃ","D":"d","DH":"ð","F":"f","G":"ɡ",
    "HH":"h","JH":"dʒ","K":"k","L":"l","M":"m","N":"n",
    "NG":"ŋ","P":"p","R":"ɹ","S":"s","SH":"ʃ","T":"t",
    "TH":"θ","V":"v","W":"w","Y":"j","Z":"z","ZH":"ʒ",
}
VOWELS = frozenset(["AA","AE","AH","AO","AW","AY","EH","ER","EY",
                    "IH","IY","OW","OY","UH","UW"])
TOKEN = re.compile(r"^([A-Z]+)([012]?)$")
HEAD = re.compile(r"^[a-z][a-z '-]{0,54}$",re.I)
TERM = re.compile(r"^([A-Za-z][A-Za-z'_-]*?)(?:\(\d+\))?$")


def arpabet_to_ipa(phones: list[str]) -> str | None:
    parsed=[]
    for value in phones:
        match=TOKEN.fullmatch(value)
        if not match or match[1] not in PHONES:
            return None
        name,stress=match.groups()
        if (name in VOWELS) != bool(stress):
            return None
        symbol=("ə" if name=="AH" and stress=="0" else
                "ɚ" if name=="ER" and stress=="0" else PHONES[name])
        parsed.append((name,stress,symbol))
    if not parsed or not any(x[0] in VOWELS for x in parsed):
        return None
    num_vowels=sum(x[0] in VOWELS for x in parsed)
    out=[]
    for i,(name,stress,symbol) in enumerate(parsed):
        if num_vowels>1 and stress in ("1","2"):
            # Place stress ahead of consonant onset since last vowel.
            onset=i
            while onset>0 and parsed[onset-1][0] not in VOWELS:
                onset-=1
            out.append((onset,"ˈ" if stress=="1" else "ˌ"))
    # Convert onset insertion positions while preserving source phonemes.
    markers={}
    for index,marker in out:
        markers[index]=marker
    return "/"+"".join(markers.get(i,"")+phone[2] for i,phone in enumerate(parsed))+"/"


@lru_cache(maxsize=4)
def _dictionary(path: str, size: int, mtime: int) -> dict[str, tuple[str,...]]:
    # CMUdict must have its standard uppercase headwords, comment headers,
    # multi-space delimiter and multiple numbered pronunciation variants.
    values={}
    with Path(path).open(encoding="latin-1") as stream:
        for line in stream:
            line=line.strip()
            if not line or line.startswith((";;;","#")):
                continue
            match=re.fullmatch(r"([A-Za-z][A-Za-z'_-]*(?:\(\d+\))?)\s{2,}(.+)",line)
            if match is None:
                continue
            head=TERM.fullmatch(match[1])
            if head is None:
                continue
            word=head[1].lower()
            ipa=arpabet_to_ipa(match[2].split())
            if ipa:
                values.setdefault(word,set()).add(ipa)
    return {word:tuple(sorted(pronunciations))
            for word,pronunciations in values.items()}


def cmudict_ipa(word: str, *, path: Path | None = None) -> dict:
    if path is None:
        path=Path(os.environ.get("ALPHAMINI_CMUDICT_PATH",str(DEFAULT)))
    if not path.is_file() or not HEAD.fullmatch(str(word).strip()):
        return {}
    try:
        stat=path.stat()
        words=_dictionary(str(path.resolve()),stat.st_size,stat.st_mtime_ns)
    except (OSError,UnicodeError):
        return {}
    tokens=[x.lower() for x in re.split(r"[ -]+",str(word).strip()) if x]
    if not tokens:
        return {}
    readings=[words.get(token) or () for token in tokens]
    if not all(len(variants)==1 for variants in readings):
        return {"ambiguous":True} if any(len(v)>1 for v in readings) else {}
    ipa="/"+ " ".join(variants[0].strip("/") for variants in readings) +"/"
    return {"ipa":ipa, "ipa_provenance":"cmudict_0_7b_en_us",
            "dictionary_path":str(path)}
