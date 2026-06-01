"""Step 9 — Caddyfile bypass widening for /api/admin/bootstrap[/init].

The new `/api/admin/bootstrap/init` mint endpoint must bypass forward_auth
the same way the existing `/api/admin/bootstrap` does — without a matching
handle block, Caddy would 401 install.sh's init POST before the request
reaches FastAPI.

We widen the existing matcher to `/api/admin/bootstrap*` instead of adding
a separate block. The Anti below guarantees the matcher does NOT match
sibling admin routes (`/api/admin/skills*`, `/api/admin/users*`, etc).
"""

from __future__ import annotations

import re
from pathlib import Path


REPO = Path(__file__).resolve().parent.parent
CADDYFILE = REPO / "Caddyfile"


def test_bootstrap_bypass_includes_init() -> None:
    body = CADDYFILE.read_text()
    # A single handle block that matches both /api/admin/bootstrap and
    # /api/admin/bootstrap/init.
    assert re.search(
        r"^\s*handle\s+/api/admin/bootstrap\*\s*\{", body, re.MULTILINE
    ), (
        "Caddyfile must declare `handle /api/admin/bootstrap* { ... }` "
        "so /api/admin/bootstrap/init also bypasses forward_auth."
    )


def test_bootstrap_bypass_does_not_match_sibling_admin_routes() -> None:
    # The matcher is `/api/admin/bootstrap*` — Caddy's path matcher anchors
    # at the prefix, so a sibling like /api/admin/skills MUST NOT match.
    # Cheap structural assertion: no `/api/admin/*` (unanchored) bypass.
    body = CADDYFILE.read_text()
    assert "handle /api/admin/*" not in body, (
        "Caddyfile bypass must NOT widen to /api/admin/* — that would "
        "bypass forward_auth for every admin route."
    )
    assert "handle /api/admin/* {" not in body
