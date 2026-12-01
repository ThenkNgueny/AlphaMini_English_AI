# AlphaMini Web module (standalone)

This folder contains the active Python backend, LAN/BLE robot SDK, web frontend, assistant, camera controls, tests, Windows launch scripts, and essential development tools. It is intentionally separate from the AlphaMini English AI FastAPI/KB/RAG application.

## Run on Windows

Install Python requirements and launch `start.bat` from this folder. Web: http://127.0.0.1:8765, BLE bridge: 8766, per-robot workers: 8770–8785. Use `verify.bat` or `health-check.bat` to check the deployment. Robot connections must be initiated manually.

## Security and excluded data

The original `config/assistant.json` and `config/gemini-alphamini.json` were exported with credential-like fields cleared; reconfigure private provider keys locally. The original runtime, logs, archives, release bundles, virtual environments, reverse-engineering reference binaries and cache artifacts were not exported.

Audio source metadata and hashes are in `audio/`; third-party MP3s and ZIP were not included in this public-repository export pending distribution rights. To restore legitimately obtained MP3 recordings locally, use `python scripts/install_listening_audio.py --source <local_audio_folder>`; the installer checks SHA-256 before copying.
