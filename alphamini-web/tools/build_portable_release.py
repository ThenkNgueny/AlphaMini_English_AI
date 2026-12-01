"""Build a relocatable, offline AlphaMini Studio distribution for Windows x64.

Safelist-only build: deliberately excludes cookies, API keys, PIN, robot history,
existing venv's absolute paths, runtime caches, logs and reverse-engineering tools.
Run on the source Windows machine with Python 3.14 and a working .venv.
"""
from __future__ import annotations
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

SRC = Path(__file__).resolve().parents[1]
PACK_DIR = SRC / "releases"
RELEASE_TAG = "20261103-action-hotkeys"
STAGE = PACK_DIR / ("staging-" + RELEASE_TAG) / "AlphaMini-Studio"
ARCHIVE = PACK_DIR / f"AlphaMini-Studio-Windows-x64-{RELEASE_TAG}.zip"
PORTABLE = SRC / "tools" / "portable"
PYTHON = Path(sys.base_prefix)
VENDOR = SRC / ".venv" / "Lib" / "site-packages"
ASR_VENDOR = Path(os.getenv("ALPHA_ASR_BUILD_SITE_PACKAGES", str(
    SRC.parents[1] / "tools" / "alphamini-asr-venv" / "Lib" / "site-packages"
)))
HF_CACHE = Path(os.getenv("ALPHA_ASR_BUILD_MODEL_CACHE", str(
    Path.home() / ".cache" / "huggingface" / "hub"
)))
if os.name != "nt" or sys.maxsize <= 2**32:
    raise RuntimeError("Build requires Windows x64 Python.")
if not (VENDOR / "bleak").exists():
    raise RuntimeError(f"AlphaMini venv dependencies are missing: {VENDOR}")
if not (PYTHON / "python314.dll").exists():
    raise RuntimeError(f"Python 3.14 runtime missing: {PYTHON}")

def copy(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src,dst)

def folder(src: Path, dst: Path, *, exts: set[str] | None = None):
    ignored = {".git",".venv","__pycache__", ".pytest_cache", ".mypy_cache",
               ".ruff_cache", ".cache", "cache", "tests", "test", "testing"}
    for f in src.rglob("*"):
        if not f.is_file(): continue
        rel=f.relative_to(src)
        if any(x.lower() in ignored for x in rel.parts): continue
        if f.suffix.lower() in (".pyc", ".pyo"): continue
        if f.name.lower() in (".env", ".env.local", ".env.production", ".ds_store",
                             "control-pin.txt","gemini-auth.json", "credentials.json"):
            continue
        if exts and f.suffix.lower() not in exts: continue
        copy(f,dst/rel)

def main():
    if STAGE.exists(): shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    print("Staging", STAGE,flush=True)
    # The python interpreter + standard libraries are copied, not a location-bound venv.
    for filename in ("python.exe", "python3.dll", "python314.dll",
                     "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt"):
        copy(PYTHON / filename, STAGE / "python" / filename)
    folder(PYTHON / "Lib", STAGE / "python" / "Lib")
    # Remove installed packages in base Python to avoid accidentally shipping user libraries.
    base_site=STAGE/"python"/"Lib"/"site-packages"
    if base_site.exists(): shutil.rmtree(base_site)
    folder(PYTHON / "DLLs",STAGE / "python" / "DLLs")
    # Dependent native wheels (bleak/WinRT) are in a separate path to preserve relocatability.
    folder(VENDOR,STAGE / "vendor")
    # Self-contained, offline CPU ASR sidecar: separate native wheel namespace.
    if not (ASR_VENDOR / "faster_whisper").is_dir() or not (ASR_VENDOR / "ctranslate2").is_dir():
        raise RuntimeError(f"ASR dependencies missing: {ASR_VENDOR}")
    folder(ASR_VENDOR, STAGE / "asr_vendor")
    for model_name in ("base", "small"):
        cache_root = HF_CACHE / f"models--Systran--faster-whisper-{model_name}" / "snapshots"
        snapshots = sorted(
            (p for p in cache_root.iterdir() if p.is_dir() and (p / "model.bin").is_file()),
            key=lambda p: p.name,
        ) if cache_root.is_dir() else []
        if not snapshots:
            raise RuntimeError(f"Offline Whisper {model_name} weights missing in {cache_root}")
        snap = snapshots[-1]
        dest = STAGE / "models" / f"whisper-{model_name}"
        for filename in ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt"):
            source = snap / filename
            if not source.is_file():
                raise RuntimeError(f"Whisper {model_name} incomplete: {source}")
            copy(source, dest / filename)  # dereference cache links
        if (dest / "model.bin").stat().st_size < 10 * 1024 * 1024:
            raise RuntimeError(f"Whisper {model_name} weights truncated")
    for dirname in ("backend","frontend","sdk"):
        folder(SRC / dirname, STAGE / dirname)
    # Silent camera preview requires a small robot-side helper file. Ship only
    # this runtime asset, not any experimental APK, ADB or Smali tooling.
    preview_dex = SRC / "tools" / "camera" / "silent_preview.dex"
    if not preview_dex.is_file() or preview_dex.stat().st_size < 1024:
        raise RuntimeError(f"Required silent camera preview helper missing: {preview_dex}")
    copy(preview_dex, STAGE / "tools" / "camera" / "silent_preview.dex")
    for filename in ("START-MINI.bat","STOP-MINI.bat","CHECK-MINI.bat",
                     "HUONG-DAN-CHEP-SANG-MAY-KHAC.txt"):
        copy(PORTABLE/filename,STAGE/filename)
    for filename in ("start-portable.ps1","stop-portable.ps1","check-portable.ps1"):
        copy(PORTABLE/filename, STAGE / "scripts" / filename)
    # Preserve actual sample audio, but not the duplicate ZIP or per-machine runtime state.
    music=SRC/"runtime"/"listening_audio"/"global_success"
    for mp3 in sorted(music.glob("*.mp3")):
        copy(mp3,STAGE/"runtime"/"listening_audio"/"global_success"/mp3.name)
    if (music/"README.md").exists():
        copy(music/"README.md",STAGE/"runtime"/"listening_audio"/"global_success"/"README.md")
    # Ship no credential material: DPAPI encrypted keys are not portable anyway.
    cfg=json.loads((SRC/"config"/"assistant.json").read_text(encoding="utf-8-sig"))
    for field in tuple(cfg):
        if field in ("provider_keys_protected","api_keys","provider_api_keys",
                     "provider_keys", "api_key", "cookies", "session_tokens"):
            del cfg[field]
    cfg["provider"]="openai"
    (STAGE/"config").mkdir()
    (STAGE/"config"/"assistant.json").write_text(
        json.dumps(cfg,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    for dirname in ("logs",):
        (STAGE/dirname).mkdir(exist_ok=True)
        (STAGE/dirname/".keep").write_text("",encoding="utf-8")
    # Document included files for audit. Never include secrets or user-state from the source machine.
    files=sorted([p for p in STAGE.rglob("*") if p.is_file() and p.name!="MANIFEST-SHA256.txt"])
    hashes=["SHA256  RELATIVE_PATH"]
    hashes += [hashlib.sha256(p.read_bytes()).hexdigest()+"  "+p.relative_to(STAGE).as_posix() for p in files]
    (STAGE/"MANIFEST-SHA256.txt").write_text("\n".join(hashes)+"\n",encoding="utf-8")
    names=[p.relative_to(STAGE).as_posix() for p in STAGE.rglob("*") if p.is_file()]
    prohibited=["runtime/control-pin.txt","config/gemini-alphamini.json", ".env",
                "runtime/known_robots.json","runtime/fleet_action_queue.json"]
    for name in names:
        if any(item in name for item in prohibited):
            raise RuntimeError("Sensitive file leaked into distribution: "+name)
    assert len(list((STAGE/"runtime"/"listening_audio"/"global_success").glob("*.mp3")))==5
    assert (STAGE/"frontend"/"control.html").read_text(encoding="utf-8").count('id="alphamini-premium-ui"')==1
    print(f"Staged {len(names)} files, {sum(p.stat().st_size for p in STAGE.rglob('*') if p.is_file())/1048576:.1f} MiB",flush=True)
    # Deflated ZIP is portable to Explorer's native "Extract All".
    with ZipFile(ARCHIVE,"w",compression=ZIP_DEFLATED,compresslevel=6,allowZip64=True) as z:
        for p in sorted(STAGE.rglob("*")):
            if p.is_file():
                z.write(p,arcname=(Path(STAGE.name)/p.relative_to(STAGE)).as_posix())
    with ZipFile(ARCHIVE,"r") as z:
        bad=z.testzip()
        if bad is not None: raise RuntimeError("Corrupt file inside ZIP: "+bad)
        files_in_zip=set(z.namelist())
        assert all(("AlphaMini-Studio/"+key) in files_in_zip for key in
                   ("START-MINI.bat","python/python.exe","vendor/bleak/__init__.py",
                    "frontend/index.html","frontend/system.html","backend/system_health.py",
                     "tools/camera/silent_preview.dex","sdk/mini/__init__.py","config/assistant.json",
                     "asr_vendor/faster_whisper/__init__.py",
                     "models/whisper-small/model.bin","models/whisper-base/model.bin"))
    with ARCHIVE.open("rb") as zipped:
        digest = hashlib.file_digest(zipped, "sha256").hexdigest()
    (PACK_DIR/f"AlphaMini-Studio-Windows-x64-{RELEASE_TAG}.sha256").write_text(
        digest+"  "+ARCHIVE.name+"\n",encoding="ascii")
    print(json.dumps({"zip":str(ARCHIVE),"files":len(files_in_zip),
         "bytes":ARCHIVE.stat().st_size,"sha256":digest},indent=2),flush=True)

if __name__ == "__main__":
    main()
