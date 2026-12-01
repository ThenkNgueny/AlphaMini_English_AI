from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACTIVE_FILES = (
    ROOT / "frontend" / "index.html",
    ROOT / "frontend" / "control.html",
    ROOT / "frontend" / "assistant.html",
    ROOT / "frontend" / "camera.html",
    ROOT / "backend" / "bridge.py",
    ROOT / "backend" / "workers" / "windows_alpha_worker.py",
)
PAGES = ("index.html", "control.html", "assistant.html", "camera.html")
# Multi-character only: single characters such as Ã are valid Vietnamese in ĐÃ.
MOJIBAKE = (
    "Ã¡", "Ã¢", "Ã ", "Ã©", "Ãª", "Ã³", "Ã´", "Ãº",
    "Ä‘", "Ä", "áº", "á»", "â€", "â†", "âœ", "ðŸ",
    "Â·", "Â ", "Æ°", "Æ¡",
)


def inspect_text(label: str, text: str) -> list[str]:
    errors: list[str] = []
    for sig in MOJIBAKE:
        if sig in text:
            errors.append(f"{label}: mojibake signature {sig!r} x{text.count(sig)}")
    controls = [ord(ch) for ch in text if (0x80 <= ord(ch) <= 0x9F) or ch == "\ufffd"]
    if controls:
        errors.append(f"{label}: C1/replacement characters {controls[:12]!r}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8765")
    parser.add_argument("--skip-http", action="store_true")
    args = parser.parse_args()
    errors: list[str] = []

    for path in ACTIVE_FILES:
        text = path.read_text("utf-8")
        errors.extend(inspect_text(str(path.relative_to(ROOT)), text))

    # Verify the runtime repair function independently.
    sys.path.insert(0, str(ROOT))
    from backend import bridge  # noqa: E402

    clean = "Không phản hồi · ĐÃ XẾP HÀNG · Âm lượng"
    broken = clean.encode("utf-8").decode("latin1")
    repaired = bridge._repair_display_text(broken)
    if repaired != clean:
        errors.append(
            "runtime repair mismatch: "
            + repaired.encode("unicode_escape").decode("ascii")
        )
    if bridge._repair_display_text(clean) != clean:
        errors.append("runtime repair altered valid Vietnamese text")

    if not args.skip_http:
        for page in PAGES:
            url = args.base_url.rstrip("/") + "/" + page
            with urllib.request.urlopen(url, timeout=5) as response:
                raw = response.read()
                content_type = response.headers.get("Content-Type", "")
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                errors.append(f"{page}: HTTP body is not UTF-8: {exc}")
                continue
            if "charset=utf-8" not in content_type.lower():
                errors.append(f"{page}: missing UTF-8 Content-Type: {content_type}")
            errors.extend(inspect_text("served:" + page, text))

    result = {"ok": not errors, "errors": errors}
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
