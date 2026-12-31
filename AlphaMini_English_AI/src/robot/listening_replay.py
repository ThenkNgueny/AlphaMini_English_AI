"""Replay only a listening TXT represented by current, saved Core evidence."""
import hashlib,re
from src.audio_transcripts.library import COMMIT,source_from_evidence,verified_transcript
from src.audio_transcripts.verified_catalog import by_id

def _visible_track(display,number,page,direct):
    if direct:
        return bool(re.search(r"(?mi)^(?:\*\*)?Bản TXT bài nghe[^\n]*\bTrack\s+"+str(number)+r"\b",display))
    return bool(re.search(r"(?mi)^(?:\*\*)?Bản nghe bằng văn bản:(?:\*\*)?\s*Track(?: gợi ý)?\s+"+str(number)+
        r"\s*\(PDF(?: trang)?\s+"+str(page)+r"(?:[;).]|\s)",display))

def replay_tracks(result,display):
    if result.get("error") or not result.get("evidence"):return []
    if "Bản nghe bằng văn bản:" not in display and "Bản TXT bài nghe" not in display:return []
    gradescope=result.get("grade_scope");unitscope=result.get("unit_scope")
    tracks={}
    def accept(entry,page,direct,link=None):
        if not entry:return
        if gradescope and str(entry["grade"])!=str(gradescope):return
        if unitscope and (entry["section_kind"]!="unit" or str(entry["section_number"])!=str(unitscope)):return
        if link and entry["sha256"]!=link.get("transcript_sha256"):return
        if not _visible_track(display,entry["track_number"],page,direct):return
        try:
            if not verified_transcript(entry).strip():return
        except (OSError,ValueError,UnicodeError):return
        tracks[entry["id"]]={"track_id":entry["id"],"track_number":entry["track_number"],"page":page,"direct":direct}
    if result.get("intent")=="GET_AUDIO_TRANSCRIPT":
        ev=result["evidence"]
        if source_from_evidence(ev):
            raw=ev[0]["raw"]
            accept(by_id(ev[0].get("subject")),raw.get("pdf_page"),True)
        return list(tracks.values())
    from src.question_answering.coursework_audio_link_v1 import audio_link_for_item,links_for_book
    for ev in result["evidence"]:
        raw=ev.get("raw") if isinstance(ev,dict) else None
        if not isinstance(raw,dict):continue
        try:
            if raw.get("source_type")=="kb_canonical_source_block":
                graph=raw.get("source_graph","")
                sha=raw.get("source_sha256","")
                if graph!="urn:alphamini:kb-v3:source:"+sha or ev.get("subject")!=graph or not re.fullmatch(r"[a-f0-9]{64}",sha):continue
                # RAG-only citations carry actual physical instruction blocks
                # but no row metadata. Resolve only the same current anchors.
                links=links_for_book(graph)
                for block in raw.get("source_block_ids") or []:
                    link=links.get(block)
                    if not link or str(link["page"])!=str(raw.get("pdf_page")) or str(link["grade"])!=str(raw.get("grade")) or str(link["volume"])!=str(raw.get("volume")):continue
                    if link.get("section_id","").startswith("unit-") and str(link["section_id"])!="unit-"+str(raw.get("unit_number")):continue
                    accept(by_id(link["track_id"]),link["page"],False,link)
            else:
                if not raw.get("audio_links"):continue
                link=audio_link_for_item(raw)
                if link and any(x.get("track_id")==link["track_id"] and x.get("transcript_sha256")==link["transcript_sha256"] for x in raw["audio_links"]):
                    accept(by_id(link["track_id"]),link["page"],False,link)
        except (OSError,KeyError,ValueError,TypeError,UnicodeError):continue
    # A displayed Track label must resolve uniquely to prevent selecting a
    # different class/volume's equally numbered exercise.
    items=list(tracks.values())
    return [x for x in items if sum(y["track_number"]==x["track_number"] and y["page"]==x["page"] and y["direct"]==x["direct"] for y in items)==1]

def replay_track(result,display,track_id):
    if not any(x["track_id"]==track_id for x in replay_tracks(result,display)):return None
    entry=by_id(track_id)
    if not entry:return None
    try:spoken=" ".join(verified_transcript(entry).split())
    except (OSError,ValueError,UnicodeError):return None
    if not spoken or len(spoken)>3200:return None
    digest=hashlib.sha256(spoken.encode("utf8")).hexdigest()
    return spoken,{"method":"source_verified_audio_transcript","speech_policy":"verified_audio_transcript_only",
                   "speech_contract_version":2,"language":"en","source":"git_commit_txt_not_pdf_verified",
                   "source_commit":COMMIT,"spoken_sha256":digest,"transcript_sha256":digest,"speech_available":True}
