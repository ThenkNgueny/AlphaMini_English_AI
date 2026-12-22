"""Bound learner IPA from a read original PDF or a labelled study reference."""
from collections import Counter
import re

from .unit_source_glossary_v2 import ROOT, _cached_verified_pdf
from .unit_vocab_display_v1 import valid_ipa
from .unit_wordlist_image_meanings_v1 import _read_ledger
from .unit_wordlist_source_meanings_v1 import _image_sha, row_identity

DIR = ROOT / "data/reviewed/unit_wordlist_ipa_final_v1"
GRAPH = "urn:alphamini:kb-v3:source:"
SCHEMA = "alphamini-wordlist-ipa-final-v1"
REFERENCE = "espeak_ng_en_gb_rp_reviewed_reference_not_gold"
PRINTED = "pdf_wordlist_visual_transcription_not_teacher_gold"
LABEL = "Phiên âm tham khảo Anh-Anh"
REFERENCE_NOTE = ("Phiên âm tham khảo Anh-Anh được đối chiếu với bộ phát âm "
                  "eSpeak NG; không phải phiên âm in trong sách.")
ENGINE = "eSpeak-NG/en-gb-x-rp @echogarden/espeak-ng-emscripten 0.3.5"


def apply_final_ipa(profile, rows, reader):
    from .unit_wordlist_p4_source_guard_v1 import learner_ipa
    try:
        grade, volume, unit = (int(profile[k]) for k in ("grade", "volume", "unit"))
        graph = profile["source_graph"]
        sha = graph.removeprefix(GRAPH)
        if graph != GRAPH + sha or not re.fullmatch(r"[0-9a-f]{64}", sha):
            return rows
        path = DIR / "reviews.json"
        st = path.stat()
        doc = _read_ledger(str(path), st.st_size, st.st_mtime_ns)
        if (doc.get("schema") != SCHEMA or doc.get("human_gold") is not False
                or doc.get("reference_engine") != ENGINE):
            return rows
        batch = doc["units"].get(f"{sha}:{unit}")
        if not batch or (batch["grade"], batch["volume"], batch["unit"]) != (grade, volume, unit):
            return rows
        book = reader.registered_source(grade, volume)
        if book.source_sha256 != sha:
            return rows
        original = ROOT / "data/canonical" / ("s-" + sha[:32]) / "sources/original.pdf"
        st = original.stat()
        if _cached_verified_pdf(str(original), st.st_size, st.st_mtime_ns) != sha:
            return rows
        physical = {(int(p["page_number"]), b["block_id"]): str(b.get("normalized_text") or "")
                    for p in reader._dataset(book)["pages"]
                    for b in p.get("blocks", []) if b.get("block_id")}
        allowed = [r for r in rows if (r.get("source") or {}).get("graph") == graph]
        keys = Counter(row_identity(r) for r in allowed)
        words = Counter(k[0] for k in keys)
        seen, accept = set(), {}
        for x in batch["entries"]:
            word = x["word"]
            key = (word, x["source_page"], x["source_block"])
            if key in seen:
                return rows
            seen.add(key)
            ipa = valid_ipa(x["ipa"])
            if (not ipa or keys[key] != 1 or not x["source_raw"]
                    or physical.get(key[1:]) != x["source_raw"]):
                continue
            shown = x["display_word"]
            if not re.fullmatch(r"[A-Za-z][A-Za-z'’ -]{0,88}", shown):
                continue
            if x["kind"] == "book":
                proof = (x["proof_page"], x["proof_block"])
                if not x["proof_raw"] or physical.get(proof) != x["proof_raw"]:
                    continue
                image = DIR / f"{sha}-p{proof[0]:04d}.jpg"
                st = image.stat()
                if _image_sha(str(image), st.st_size, st.st_mtime_ns) != x["image_sha256"]:
                    continue
                if shown.casefold() != word and words[shown.casefold()]:
                    continue
                accept[key] = (ipa, shown, PRINTED, proof)
            elif (x["kind"] == "reference" and shown.casefold() == word
                  and x["reference_headword"].casefold() == word
                  and x["engine_ipa_raw"] and x["engine"] == ENGINE):
                accept[key] = (ipa, shown, REFERENCE, None)
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return rows
    result = []
    for row in rows:
        record = accept.get(row_identity(row))
        if (not record or (row.get("source") or {}).get("graph") != graph
                or row.get("ipa_required") is False or learner_ipa(row)[0]):
            result.append(row)
            continue
        ipa, shown, origin, proof = record
        cooked = {**row, "ipa": ipa, "display_ipa_origin": origin}
        cooked.pop("display_ocr_needs_repair", None)
        if proof:
            cooked.update(word=shown, reviewed_glossary_page=proof[0], pdf_visual_review_source=True,
                          reviewed_ipa_source={"page":proof[0],"block":proof[1]})
            if shown.casefold() != str(row["word"]).casefold():
                cooked["wordlist_review_original_word"] = row["word"]
        else:
            cooked.update(ipa_reference_label=LABEL, pronunciation_reference=ENGINE)
        result.append(cooked)
    return result
