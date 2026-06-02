"""Anti: SPA must not reference any third-party CDN host.

[memory:pattern] / [memory:process] — third project in a row.

Scope: every .ts/.tsx/.css source in `web/cfo_web/ui/src/` and the
top-level `index.html`. If a built `dist/` exists we scan it too (it's
generated from sources, so this is belt-and-braces).
"""

from pathlib import Path

UI = Path(__file__).resolve().parent.parent / "web" / "cfo_web" / "ui"
STATIC = Path(__file__).resolve().parent.parent / "web" / "cfo_web" / "static"

BAD_HOSTS = (
    "fonts.googleapis.com",
    "fonts.gstatic.com",
    "cdn.jsdelivr.net",
    "unpkg.com",
    "cdnjs.cloudflare.com",
)


def _walk(root: Path):
    if not root.exists():
        return
    for p in root.rglob("*"):
        # Skip vendored deps — node_modules is a build artefact, never ours.
        if "node_modules" in p.parts:
            continue
        if p.is_file() and p.suffix in {".ts", ".tsx", ".js", ".jsx", ".css", ".html"}:
            yield p


def test_no_cdn_in_sources():
    leaks: list[str] = []
    for p in _walk(UI):
        text = p.read_text(errors="replace")
        for host in BAD_HOSTS:
            if host in text:
                leaks.append(f"{p}: contains {host}")
    assert not leaks, "third-party CDN references found:\n" + "\n".join(leaks)


def test_no_cdn_in_built_dist():
    """If a built dist/ is present, double-check it. Skip if absent."""
    dist = STATIC / "dist"
    if not dist.exists():
        return
    leaks: list[str] = []
    for p in _walk(dist):
        text = p.read_text(errors="replace")
        for host in BAD_HOSTS:
            if host in text:
                leaks.append(f"{p}: contains {host}")
    assert not leaks, "third-party CDN references found in dist:\n" + "\n".join(leaks)
