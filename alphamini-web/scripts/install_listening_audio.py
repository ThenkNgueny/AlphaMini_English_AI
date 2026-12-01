"""Offline installer for locally authorized AlphaMini listening MP3s.

Audio binaries are not redistributed through the public Git repository.
The manifest's SHA-256 hashes bind the expected sample recordings.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
MANIFEST = PROJECT / "audio" / "audio_manifest.json"
DEFAULT_DEST = PROJECT / "runtime" / "listening_audio" / "global_success"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Directory holding locally licensed listening MP3 files")
    parser.add_argument("--destination", type=Path, default=DEFAULT_DEST)
    parser.add_argument("--overwrite", action="store_true", help="Replace an existing mismatched file")
    parser.add_argument("--verify-only", action="store_true", help="Read and check files already in destination; do not copy")
    args = parser.parse_args()
    src_dir = args.source.expanduser().resolve()
    dest_dir = args.destination.expanduser().resolve()

    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    recordings = [x for x in data["files"] if x["relative_path"].lower().endswith(".mp3")]
    if not recordings:
        raise SystemExit("No MP3 entries in listening manifest")

    if not args.verify_only and not src_dir.is_dir():
        raise SystemExit(f"Source folder does not exist: {src_dir}")

    installed = 0
    already = 0
    for record in recordings:
        name = Path(record["relative_path"]).name
        expected = record["sha256"].lower()
        output = dest_dir / name
        if output.is_file() and sha256(output) == expected:
            print(f"OK existing: {name}")
            already += 1
            continue
        if args.verify_only:
            raise SystemExit(f"Missing or mismatched audio: {name}")
        if output.exists() and not args.overwrite:
            raise SystemExit(f"File exists but checksum differs (use --overwrite): {output}")

        candidate = src_dir / name
        if not candidate.is_file():
            candidate = src_dir / "global_success" / name
        if not candidate.is_file():
            raise SystemExit(f"Source MP3 missing: {name}")
        if candidate.stat().st_size != record["size_bytes"] or sha256(candidate) != expected:
            raise SystemExit(f"SHA-256 mismatch, refusing unsafe or wrong audio: {name}")

        dest_dir.mkdir(parents=True, exist_ok=True)
        fd, temp_path = tempfile.mkstemp(prefix=".alphamini-audio-", dir=str(dest_dir))
        os.close(fd)
        try:
            shutil.copyfile(candidate, temp_path)
            if sha256(Path(temp_path)) != expected:
                raise SystemExit(f"Copy verification failed: {name}")
            os.replace(temp_path, output)
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
        installed += 1
        print(f"Installed: {name}")

    print(f"Verified {len(recordings)} MP3 file(s): {installed} installed, {already} already present")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
