"""Regression: Robot Chat assistant answers must stay readable in BOTH themes.

Runs installed headless Chrome against the real CSS stack. Uses a temporary
isolated Chrome profile, never the user's browser session. The browser returns
computed CSS color values; the test calculates WCAG contrast ratios.
"""
from __future__ import annotations

import html
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)
BROWSER = next((p for p in CANDIDATES if Path(p).is_file()), None)


def _ratio(foreground: str, background: str) -> float:
    def luminance(css: str):
        match = re.match(r"rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)", css)
        assert match, css
        channels = [float(n) / 255 for n in match.groups()]
        linear = [c / 12.92 if c <= 0.04045 else
                  ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return sum(c * weight for c, weight in zip(linear,
                                                    (0.2126, 0.7152, 0.0722)))
    a, b = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def _computed_theme(mode: str) -> dict:
    if BROWSER is None:
        pytest.skip("Chrome/Edge binary not installed")
    hrefs = [
        (ROOT / "src/web/static/css" / name).as_uri()
        for name in (
            "robot-native.css", "student-experience.css",
            "robot-chat-focus.css", "qa-markdown.css",
        )
    ]
    css = "".join(f'<link rel="stylesheet" href="{href}">' for href in hrefs)
    document = f"""<!doctype html><html lang="vi" data-theme="{mode}"><head>
<meta charset="utf-8">{css}
</head><body data-page="robot_chat"><main class="workbench-content container">
<section class="robot-chat-native native-robot">
<div class="messages"><article class="msg">
<strong>AlphaMini</strong>
<div class="rb-msg-text rb-workspace-answer">
<div class="qa-markdown">
<h2>2. Luyện đọc</h2><p>What do you do at break time?</p>
<ol><li>Volleyball.</li></ol></div></div>
</article></div></section></main>
<output id="results"></output>
<script>
window.addEventListener("load",()=>{{
  const color=x=>getComputedStyle(document.querySelector(x)).color;
  const value=x=>getComputedStyle(document.querySelector(x));
  const answer=value(".rb-workspace-answer");
  document.getElementById("results").textContent=JSON.stringify({{
    inkToken:value(".robot-chat-native").getPropertyValue("--rb-focus-ink").trim(),
    answer:color(".rb-workspace-answer"),
    heading:color(".qa-markdown h2"),
    paragraph:color(".qa-markdown p"),
    list:color(".qa-markdown li"),
    label:color(".msg > strong"),
    surface:value(".messages").backgroundColor
  }});
}});
</script></body></html>"""
    with tempfile.TemporaryDirectory(prefix="alphamini-dark-probe-") as tmp:
        path = Path(tmp) / "probe.html"
        path.write_text(document, encoding="utf-8")
        args = [
            BROWSER, "--headless=new", "--no-first-run", "--disable-gpu",
            "--disable-background-networking", "--disable-extensions",
            "--no-default-browser-check",
            "--user-data-dir=" + str(Path(tmp) / "profile"),
            "--virtual-time-budget=2200", "--dump-dom", path.as_uri()
        ]
        result = subprocess.run(
            args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace", timeout=28, check=True,
        )
        match = re.search(r'<output id="results">([^<]+)</output>',
                          result.stdout)
        assert match, (result.stdout[-700:], result.stderr[-500:])
        return json.loads(html.unescape(match.group(1)))


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_robot_answers_and_headings_have_wcag_aa_contrast(mode):
    colors = _computed_theme(mode)
    assert colors["inkToken"] == ("#edf3ff" if mode == "dark" else "#243957")
    for item in ("answer", "heading", "paragraph", "list", "label"):
        contrast = _ratio(colors[item], colors["surface"])
        assert contrast >= 4.5, (mode, item, contrast, colors)


def test_dark_mode_uses_light_ink_and_light_mode_uses_dark_ink():
    light = _computed_theme("light")
    dark = _computed_theme("dark")
    assert _ratio(light["answer"], light["surface"]) >= 7
    assert _ratio(dark["answer"], dark["surface"]) >= 7
    assert light["answer"] != dark["answer"]
    assert light["surface"] != dark["surface"]


def test_dark_ink_is_theme_aware_not_a_hardcoded_navy_literal():
    focus = (ROOT / "src/web/static/css/robot-chat-focus.css").read_text("utf-8")
    assert "--rb-focus-ink: var(--rb-focus-fg);" in focus
    assert "--rb-focus-fg: var(--rb-text" in focus
    assert "color:var(--rb-focus-ink" in focus
    assert 'html[data-theme="dark"] .robot-chat-native' in (
        ROOT / "src/web/static/css/student-experience.css").read_text("utf-8")
