"""Export current local SGK audio coverage without guessing recording links."""
from __future__ import annotations
from collections import Counter
from pathlib import Path
import csv
import json
import os
import sys

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from src.audio_transcripts.library import catalog
from src.audio_transcripts.recording_catalog import _load, info

def main():
    root = PROJECT / ".runtime" / "audio_candidates"
    out = root / "inventory"
    out.mkdir(parents=True, exist_ok=True)
    records = _load()
    downloaded = {}
    for p in root.glob("gs-*/download_progress.json"):
        grade = int(p.parent.name.split("-")[-1])
        for row in json.loads(p.read_text("utf8")):
            downloaded[(grade, str(row.get("section", "")).lower(), row.get("track"))] = row
    for drive_progress in (root / "drive-source" / "download_progress.json",
                           root / "drive-source" / "supplement" / "download_progress.json"):
        if drive_progress.is_file():
            for ident, row in json.loads(drive_progress.read_text("utf8")).items():
                if row.get("status") == "downloaded":
                    section = row["section_kind"] + " " + str(row["section_number"])
                    downloaded[(row["grade"], section, row["track"])] = {**row, "state": "downloaded"}
    state = Counter()
    grade_state = Counter()
    fields = ("grade", "section", "track", "track_id", "status", "expected_local_mp3")
    tmp = out / "listening_inventory.csv.tmp"
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for e in sorted(catalog(), key=lambda e: (e["grade"], e["section_kind"], e["section_number"], e["track_number"])):
            section = e["section_kind"] + " " + str(e["section_number"])
            d = downloaded.get((e["grade"], section, e["track_number"]), {})
            if info(e, records):
                status = "local_verified"
            elif d.get("state") == "downloaded" and (PROJECT / d["path"]).is_file():
                status = "downloaded_needs_verification"
            else:
                status = "original_mp3_missing"
            state[status] += 1
            grade_state[e["grade"], status] += 1
            writer.writerow(dict(grade=e["grade"], section=section, track=e["track_number"],
                                 track_id=e["id"], status=status,
                                 expected_local_mp3=f'gs-{e["grade"]:02d}/{section.title()}/Track {e["track_number"]}.mp3'))
    os.replace(tmp, out / "listening_inventory.csv")
    result = {"total": sum(state.values()), "status": dict(state), "by_grade": {
        str(g): {s: grade_state[g, s] for s in ("local_verified", "downloaded_needs_verification", "original_mp3_missing")}
        for g in range(1, 13)}}
    tmp = out / "coverage.json.tmp"
    tmp.write_text(json.dumps(result, indent=2), encoding="utf8")
    os.replace(tmp, out / "coverage.json")
    print(json.dumps(result, ensure_ascii=True))
if __name__ == "__main__":
    main()