# Listening audio

Five locally available MP3 listening exercise recordings for Grades 1–5 and one ZIP archive were inventoried in `audio_manifest.json`. The recordings came from third-party educational sites, not from a verified redistribution license.

To run the robot listening functionality, place the properly licensed MP3 files under `runtime/listening_audio/global_success/` locally. The runtime directory is deliberately excluded from Git. Use the SHA-256 values in the manifest to verify file integrity.

Offline installation (from a legally obtained local audio folder):

```powershell
python scripts/install_listening_audio.py --source "D:\\path\\to\\global_success"
python scripts/install_listening_audio.py --source "D:\\path\\to\\global_success" --verify-only
```

Do not check files in `runtime/` into version control.

This export does not claim to contain complete Global Success Unit-by-Unit book audio. See `SOURCE_NOTES.md` for original attribution and limitations.
