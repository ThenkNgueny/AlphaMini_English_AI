#!/usr/bin/env python3
"""Safe integration smoke test for the Global Success listening page.

Reads only the five whitelisted sample MP3 files. Never connects a robot or
sends actual playback commands to a connected robot.
"""
from __future__ import annotations

import hashlib
import http.cookiejar
import json
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8765"
ROOT = Path(__file__).resolve().parents[2]
TEST_MEDIA = ROOT / "runtime" / "listening_audio" / "global_success"
session = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
)


def request(path, method="GET", obj=None, headers=None):
    body = None if obj is None else json.dumps(obj).encode("utf-8")
    h = dict(headers or {})
    if body is not None:
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, method=method, data=body, headers=h)
    try:
        with session.open(req, timeout=20) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def check(condition, msg):
    if not condition:
        raise AssertionError(msg)
    print("PASS", msg)


def main():
    code, _, raw = request("/api/health")
    check(code == 200 and json.loads(raw).get("ok"), "Web health")
    code, _, raw = request("/listening.html")
    check(code == 200 and b"Listening Lab" in raw, "Listening UI available")
    code, _, _ = request("/api/listening/tracks")
    check(code == 401, "Track metadata requires authentication")
    code, _, _ = request("/api/listening/preview/grade1")
    check(code == 401, "MP3 preview requires authentication")
    code, _, _ = request("/media/listening/not-a-valid-token")
    check(code == 404, "Random invalid robot media token rejected")

    pin = (ROOT / "runtime" / "control-pin.txt").read_text(encoding="utf-8").strip()
    code, _, raw = request("/api/auth/login", "POST", {"pin": pin})
    check(code == 200 and json.loads(raw).get("authenticated"), "PIN-based session")

    code, _, raw = request("/api/listening/tracks")
    catalog = json.loads(raw)
    check(code == 200 and len(catalog.get("tracks", [])) == 5, "Five Grade 1-5 test tracks")

    for track in catalog["tracks"]:
        file_path = TEST_MEDIA / track["filename"]
        check(file_path.is_file(), "File exists: " + track["filename"])
        url = track["preview_url"]
        code, headers, data = request(url, "HEAD")
        check(code == 200 and int(headers["Content-Length"]) == file_path.stat().st_size,
              "HEAD file size: " + track["filename"])
        code, headers, data = request(url, headers={"Range": "bytes=0-127"})
        check(code == 206 and len(data) == 128 and headers.get("Content-Range", "").startswith("bytes 0-127/"),
              "Partial MP3 delivery: " + track["filename"])
        check(data == file_path.open("rb").read(128), "First 128 bytes intact: " + track["filename"])
        code, headers, data = request(url)
        check(code == 200 and len(data) == file_path.stat().st_size,
              "Complete HTTP file transfer: " + track["filename"])
        check(hashlib.sha256(data).digest() == hashlib.file_digest(file_path.open("rb"), "sha256").digest(),
              "SHA-256 intact: " + track["filename"])

    code, _, _ = request("/api/listening/preview/grade1", headers={"Range": "bytes=999999999-"})
    check(code == 416, "Invalid HTTP Range rejected")

    code, _, raw = request("/api/robots")
    robots = json.loads(raw).get("robots", [])
    disconnected = next((r for r in robots if not r.get("connected")), None)
    if disconnected:
        rid = disconnected["robot_id"]
        code, _, raw = request(f"/api/robots/{rid}/listening/play", "POST",
                               {"track_id": "grade1", "volume": 75})
        check(code == 409, "Offline robot will NOT auto-connect or play")
        code, _, _ = request(f"/api/robots/{rid}/listening/stop", "POST", {})
        check(code == 409, "Offline robot will NOT accept stop commands")
        code, _, raw = request(f"/api/robots/{rid}/volume")
        volume_state = json.loads(raw)
        check(code == 409 and volume_state.get("volume") is None and volume_state.get("volume_verified") is False,
              "Offline robot has no invented real audio percentage")
    else:
        print("SKIP disconnected-robot guard: no known disconnected robot")

    print("PASS all safe listening audio HTTP tests")
    print("NOTE: Robot speaker playback remains UNVERIFIED until an operator connects a robot.")


if __name__ == "__main__":
    main()
