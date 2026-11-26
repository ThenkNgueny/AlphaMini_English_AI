"""Regression: every dashboard dashboard card/step/notice must stay legible in dark mode.

The reported bug was dark-mode headings/text on light-only dashboard surfaces.
These checks prevent a reintroduction without needing a browser plugin.
"""
from pathlib import Path
import re

from src.web import routes_pages

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "src/web/static/css/themes.css").read_text(encoding="utf8")
DASHBOARD = routes_pages.index().body.decode("utf8")


def _rgb(value: str) -> tuple[float, float, float]:
    n = value.lstrip("#")
    assert len(n) == 6
    return tuple(int(n[i:i+2], 16) / 255 for i in (0, 2, 4))


def _luminance(color: str) -> float:
    def linear(v):
        return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
    r, g, b = map(linear, _rgb(color))
    return .2126*r + .7152*g + .0722*b


def _ratio(a: str, b: str) -> float:
    x, y = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (x + .05) / (y + .05)


def test_dark_surface_override_matches_dashboard_markup():
    for classname, expected in [
        ("workbench-feature-link", 3),
        ("workbench-process-step", 4),
        ("workbench-side-note", 1),
        ("workbench-kpi", 3),
    ]:
        assert DASHBOARD.count(f'class="{classname}') >= expected
        assert f".workbench-content .{classname} " in CSS or (
            f".workbench-content .{classname} {{" in CSS
        )
    assert 'html[data-theme="dark"] .workbench-content .workbench-feature-link {' in CSS
    assert 'html[data-theme="dark"] .workbench-content .workbench-process-step {' in CSS
    assert 'html[data-theme="dark"] .workbench-content .workbench-side-note {' in CSS


def test_dark_card_typography_is_explicit_not_inherited_white_on_white():
    marker = "=== Dark surface completion"
    assert marker in CSS
    section = CSS[CSS.index(marker):]
    for cls in (
        ".workbench-feature-link h3", ".workbench-feature-link p",
        ".workbench-feature-link .go", ".workbench-process-step strong",
        ".workbench-process-step small", ".workbench-side-note strong",
    ):
        assert f"html[data-theme=\"dark\"] .workbench-content {cls}" in section
    # Also covers other pages which use hard-coded light-only backgrounds.
    for cls in (
        ".workbench-upload-drop", ".workbench-upload-drop-icon",
        ".workbench-flow-list li", ".workbench-heading-badge",
        ".workbench-kpi-icon", ".workbench-topbar-shortcut",
    ):
        assert cls in section


def test_dark_and_light_colors_meet_wcag_aa_for_normal_text():
    # Design decisions are intentionally explicit, not guessed at runtime.
    dark_background = "#1b293d"
    dark_inset = "#23334a"
    dark_note = "#26384f"
    dark_pairs = [
        ("#ebf1fc", dark_background),
        ("#bac9dc", dark_background),
        ("#aac4ff", dark_background),
        ("#f0f5ff", dark_inset),
        ("#c0ccdf", dark_inset),
        ("#d4e1f4", dark_note),
    ]
    for fg, bg in dark_pairs:
        assert _ratio(fg, bg) >= 4.5, (fg, bg, _ratio(fg, bg))
    for fg, bg in [
        ("#263950", "#ffffff"),
        ("#5d6e85", "#ffffff"),
        ("#233750", "#f7f9fd"),
        ("#344965", "#eef4ff"),
    ]:
        assert _ratio(fg, bg) >= 4.5, (fg, bg, _ratio(fg, bg))


def test_theme_css_version_changed_to_refresh_existing_browser_cache():
    html = routes_pages.index().body.decode("utf8")
    assert "kb-rag-compact-toggles-20261120" in html
    assert "slider-theme-palette-20261120" not in html
    assert html.index("/static/css/workbench-v4.css") < html.index("/static/css/themes.css")
