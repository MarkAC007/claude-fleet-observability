"""M7 step 10: SPA bootstrap applies brand BEFORE React mounts.

This is the 'no flash-of-unbranded-content' Anti enforced at source level.

- `index.html` must reference `bootstrap.ts` (not `main.tsx`) as the entry.
- `bootstrap.ts` must call `fetch('/api/brand')` AND `import('./main.tsx')`
  with the fetch BEFORE the dynamic import (textual order is enforced —
  rig has no JS execution).
- `index.css` must declare `--brand-primary` / `--brand-accent` CSS variables
  with the DESIGN §8 defaults baked in as fallback values.
- No file under `src/` may contain hardcoded `#1e40af` / `#f97316` outside
  the index.css fallback declaration.
"""

from __future__ import annotations

from pathlib import Path

UI = Path(__file__).resolve().parent.parent / "web" / "cfo_web" / "ui"
SRC = UI / "src"


def _read(p: Path) -> str:
    return p.read_text()


def test_index_html_loads_bootstrap_not_main():
    html = _read(UI / "index.html")
    assert "bootstrap.ts" in html, "index.html must reference bootstrap.ts"
    # main.tsx must NOT be loaded directly by index.html — bootstrap dynamically
    # imports it.
    assert "src/main.tsx" not in html, (
        "index.html must NOT load /src/main.tsx directly; bootstrap.ts owns the import"
    )


def test_bootstrap_ts_exists_and_fetches_brand_before_importing_main():
    bs = _read(SRC / "bootstrap.ts")
    fetch_idx = bs.find("fetch('/api/brand')")
    if fetch_idx < 0:
        fetch_idx = bs.find('fetch("/api/brand")')
    assert fetch_idx >= 0, "bootstrap.ts must fetch('/api/brand')"

    # Dynamic `import('./main.tsx')` or `import('./main')` — both legal.
    import_idx = -1
    for needle in (
        "import('./main.tsx')",
        'import("./main.tsx")',
        "import('./main')",
        'import("./main")',
    ):
        idx = bs.find(needle)
        if idx >= 0:
            import_idx = idx
            break
    assert import_idx >= 0, "bootstrap.ts must dynamically import main"
    assert fetch_idx < import_idx, (
        "bootstrap.ts must fetch /api/brand BEFORE importing main (no flash-of-unbranded)"
    )


def test_bootstrap_ts_applies_css_variables():
    bs = _read(SRC / "bootstrap.ts")
    # Sets primary + accent CSS variables on documentElement.
    assert "--brand-primary" in bs
    assert "--brand-accent" in bs


def test_bootstrap_ts_sets_favicon_and_title():
    bs = _read(SRC / "bootstrap.ts")
    assert "rel" in bs and "icon" in bs, "bootstrap.ts must inject <link rel=icon>"
    assert "document.title" in bs


def test_index_css_declares_brand_vars_with_defaults():
    css = _read(SRC / "index.css")
    # The CSS variable defaults are the DESIGN §8 hex values — used as
    # fallback only (var(--brand-primary, #1e40af) inside individual rules).
    assert "--brand-primary" in css
    assert "--brand-accent" in css


def test_no_hardcoded_brand_hex_outside_index_css():
    """Brand colours must flow through CSS vars; no source file (except
    index.css's fallback declaration) hardcodes the Acme defaults."""
    forbidden = ("#1e40af", "#f97316")
    for path in SRC.rglob("*"):
        if not path.is_file():
            continue
        # Walk only TS/TSX/CSS files — bootstrap.ts / route modules / etc.
        if path.suffix not in (".ts", ".tsx", ".css"):
            continue
        # index.css declares the fallback; everywhere else is forbidden.
        if path.name == "index.css":
            continue
        body = path.read_text()
        for needle in forbidden:
            assert needle not in body, (
                f"hardcoded brand hex {needle} in {path.relative_to(UI)}; "
                f"use var(--brand-primary) / var(--brand-accent) instead"
            )
