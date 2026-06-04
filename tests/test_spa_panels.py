"""SPA source contains each of the seven panel components, and they're
referenced from `src/routes/index.tsx`.

Source-level checks only — Vite mangles class names per [memory:pattern].
"""

from pathlib import Path

UI_SRC = Path(__file__).resolve().parent.parent / "web" / "cfo_web" / "ui" / "src"
PANELS_DIR = UI_SRC / "components" / "panels"

PANELS = [
    "KpiRow",
    "SessionsTable",
    "TokenUsageChart",
    "ToolLatency",
    "EditAcceptance",
    "HookActivity",
    "CostPanel",
    "ErrorsPanel",
    "SkillsPanel",
    "PluginsPanel",
    "SubagentsPanel",
    "ModelsPanel",
    # Productivity removed when the dashboard dropped the all-zero
    # Commits/PRs/LoC tile — see feat/dashboard-improvements. If the
    # producer for those metrics ever lands, re-add it here AND in
    # routes/index.tsx.
]


def test_each_panel_component_file_exists():
    for name in PANELS:
        path = PANELS_DIR / f"{name}.tsx"
        assert path.exists(), f"missing panel component: {path}"


def test_routes_index_references_every_panel():
    index_tsx = (UI_SRC / "routes" / "index.tsx").read_text()
    missing = [n for n in PANELS if n not in index_tsx]
    assert not missing, f"src/routes/index.tsx missing references: {missing}"


def test_no_third_party_host_in_sources():
    """Anti: no fonts.googleapis.com / cdn.jsdelivr.net / unpkg.com in SPA sources."""
    bad = ("fonts.googleapis.com", "cdn.jsdelivr.net", "unpkg.com")
    for ts in UI_SRC.rglob("*.ts*"):
        text = ts.read_text()
        for b in bad:
            assert b not in text, f"{ts}: contains {b}"
    # Also check index.html.
    index_html = (UI_SRC.parent / "index.html").read_text()
    for b in bad:
        assert b not in index_html, f"index.html: contains {b}"
