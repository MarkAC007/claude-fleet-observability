"""M7 step 7: Caddyfile `/brand/*` handle block bypasses forward_auth.

The login page renders for unauthenticated visitors and must show the org
logo. So /brand/<asset> needs to be served without the OIDC gate. Implemented
as a new `handle /brand/*` block that mirrors the existing /auth/* pattern.
"""

from __future__ import annotations

import re
from pathlib import Path

CADDY = Path(__file__).resolve().parent.parent / "Caddyfile"


def _text() -> str:
    return CADDY.read_text()


def test_brand_handle_block_exists_and_reverse_proxies_web():
    text = _text()
    assert re.search(
        r"handle\s+/brand/\*\s*\{[^}]*reverse_proxy\s+web:8000",
        text,
        re.DOTALL,
    ), "Caddyfile must `handle /brand/* { reverse_proxy web:8000 }`"


def test_brand_handle_block_does_not_include_forward_auth():
    text = _text()
    m = re.search(
        r"handle\s+/brand/\*\s*\{([^}]*)\}",
        text,
        re.DOTALL,
    )
    assert m, "no `handle /brand/* { … }` block found"
    body = m.group(1)
    assert "forward_auth" not in body, (
        "/brand/* must NOT pass through forward_auth — login page needs the logo while anon"
    )


def test_api_brand_handle_block_bypasses_forward_auth():
    """`/api/brand` is the unauthenticated bootstrap endpoint — the SPA and
    login page both fetch it before any session exists. Caddy's catchall
    forward_auth gates everything not explicitly bypassed, so /api/brand
    must have its own `handle /api/brand` block that goes straight to web."""
    text = _text()
    assert re.search(
        r"handle\s+/api/brand\s*\{[^}]*reverse_proxy\s+web:8000",
        text,
        re.DOTALL,
    ), "Caddyfile must `handle /api/brand { reverse_proxy web:8000 }`"
    m = re.search(r"handle\s+/api/brand\s*\{([^}]*)\}", text, re.DOTALL)
    assert m and "forward_auth" not in m.group(1), (
        "/api/brand handle must NOT pass through forward_auth"
    )


def test_brand_handle_block_precedes_catchall_handle():
    """In Caddy, handle blocks are mutually exclusive but the first matching
    block wins for a given request — listing /brand/* before the catchall
    `handle { … forward_auth … }` block makes the bypass explicit."""
    text = _text()
    # Strip comments so directive ordering is unambiguous.
    live = "\n".join(ln.split("#", 1)[0] for ln in text.splitlines())
    brand_pos = live.find("handle /brand/*")
    assert brand_pos >= 0, "no `handle /brand/*` directive"
    # Find the catchall — `handle {` with no matcher.
    catchall_match = re.search(r"\n\s*handle\s*\{", live)
    assert catchall_match, "no catchall `handle { … }` block found"
    assert brand_pos < catchall_match.start(), (
        "`handle /brand/*` must appear before the catchall `handle { … }`"
    )
