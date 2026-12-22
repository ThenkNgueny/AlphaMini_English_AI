"""Read-only AlphaMini volume probe. Uses Android 7 IAudioService on actual hardware.

Termux worker UID cannot call dumpsys audio (permission.DUMP denied), nor
Settings provider (ACCESS_CONTENT_PROVIDERS_EXTERNALLY denied). Android 7
IAudioService provides public read-only Binder methods:
  8 getStreamVolume(3), 9 getStreamMinVolume(3), 10 getStreamMaxVolume(3).
Do not reuse these transaction IDs for other Android API levels.
"""
from __future__ import annotations

from typing import Any


def make_probe_script(callback_url: str) -> bytes:
    script = r'''import json, os, re, subprocess, urllib.request
result = {'source': None, 'stream': 'STREAM_MUSIC', 'ok': False,
          'min_step': None, 'max_step': None, 'step': None, 'muted': None,
          'error': None}
def call_readonly(command, timeout=5):
    process = subprocess.run(command, capture_output=True, timeout=timeout)
    if process.returncode != 0:
        raise RuntimeError('Read command failed')
    return (process.stdout or b'').decode('utf-8', 'ignore')
def get_binder_number(code):
    # Verified on AlphaMini Android 7.0, API 24: 8/9/10 are getters.
    stdout = call_readonly(['/system/bin/service','call','audio',
                           str(code),'i32','3'])
    match = re.search(r'Result:\s*Parcel\(\s*([0-9a-fA-F]{8})\s+([0-9a-fA-F]{8})\b',
                      stdout)
    if not match:
        raise RuntimeError('Audio Binder returned no valid value')
    if int(match.group(1), 16) != 0:
        raise RuntimeError('Audio Binder returned an exception')
    return int(match.group(2), 16)
try:
    sdk = call_readonly(['/system/bin/getprop','ro.build.version.sdk'], timeout=3).strip()
    if sdk in ('24', '25'):
        # All three are read-only IAudioService getters on Android 7.
        step = get_binder_number(8)
        low = get_binder_number(9)
        high = get_binder_number(10)
        if not (0 <= low < high <= 100 and low <= step <= high):
            raise RuntimeError('Invalid Android audio stream indices')
        result.update({'ok':True, 'source':'android7-binder-iaudioservice',
                       'step':step, 'min_step':low, 'max_step':high,
                       'muted': step == 0})
    else:
        # Do not guess transaction IDs on other Android releases. Privileged
        # dumpsys is the only other supported implementation.
        output = call_readonly(['/system/bin/dumpsys','audio'], timeout=6)
        if 'Security exception' in output or 'Permission Denial' in output:
            raise RuntimeError('Android audio service denies DUMP permission')
        match = re.search(r'(?ims)^\s*-?\s*STREAM_MUSIC\s*:\s*(.*?)(?=^\s*-?\s*STREAM_[A-Z_]+\s*:|\Z)',output)
        if match is None: raise RuntimeError('STREAM_MUSIC section unavailable')
        section = match.group(1)
        minimum = re.search(r'(?im)^\s*Min\s*:\s*(\d+)',section)
        maximum = re.search(r'(?im)^\s*Max\s*:\s*(\d+)',section)
        current = re.search(r'(?im)^\s*Current\s*:\s*([^\n\r]+)',section)
        if not (maximum and current): raise RuntimeError('STREAM_MUSIC values missing')
        speaker = re.search(r'(?:^|,)\s*2\s*\(speaker\)\s*:\s*(\d+)',current.group(1),re.I)
        if not speaker:
            speaker = re.search(r'\bspeaker\s*\)?\s*:\s*(\d+)',current.group(1),re.I)
        if not speaker: raise RuntimeError('Speaker volume not available')
        low = int(minimum.group(1)) if minimum else 0
        high = int(maximum.group(1))
        step = int(speaker.group(1))
        if not (0 <= low < high <= 100 and low <= step <= high):
            raise RuntimeError('Invalid STREAM_MUSIC values')
        muted = re.search(r'(?im)^\s*Muted\s*:\s*(true|false)',section)
        result.update({'ok':True,'source':'android-dumpsys-audio-STREAM_MUSIC',
                       'step':step,'min_step':low,'max_step':high,
                       'muted':bool(muted and muted.group(1).lower()=='true')})
except Exception as exc:
    result['error'] = str(exc)[:175]
try:
    req=urllib.request.Request(CALLBACK_URL,data=json.dumps(result).encode('utf-8'),
                               headers={'Content-Type':'application/json'},method='POST')
    urllib.request.urlopen(req,timeout=8).read()
except Exception:
    pass
'''
    return ("CALLBACK_URL = " + repr(callback_url) + "\n" + script).encode("utf-8")


def normalized_status(payload: dict[str, Any]) -> dict[str, Any]:
    """Reject all unverified/implausible Android readings."""
    if not payload.get("ok"):
        raise ValueError(str(payload.get("error") or "Android volume probe failed"))
    source = payload.get("source", "android-dumpsys-audio-STREAM_MUSIC")
    if source not in {"android7-binder-iaudioservice", "android-dumpsys-audio-STREAM_MUSIC"}:
        raise ValueError("Unknown volume probe source")
    low, high, step = (int(payload[k]) for k in ("min_step", "max_step", "step"))
    if not (0 <= low < high <= 100 and low <= step <= high):
        raise ValueError("Invalid Android stream step values")
    muted = payload.get("muted") is True
    return {
        "volume": 0 if muted else round(100 * (step - low) / (high - low)),
        "raw_volume": step, "min_volume": low, "max_volume": high,
        "muted": muted, "volume_source": source, "verified": True,
    }
