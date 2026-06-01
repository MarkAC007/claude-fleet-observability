"""M6 step 17 anti — backfill must not import or read the per-user token.

Static-analysis assertion that bin/cc-agent/cc_agent/backfill.py does NOT
reference cc_agent.config.token_path / token_path_for. The per-user bearer
is scoped to the dashboard endpoints (manifest, content, release); the
OTLP ingest path uses the separate --otlp-token org-shared bearer.
"""

from __future__ import annotations

import ast
from pathlib import Path


REPO = Path(__file__).resolve().parent.parent
BACKFILL = REPO / "bin" / "cc-agent" / "cc_agent" / "backfill.py"


def test_backfill_does_not_import_token_path():
    text = BACKFILL.read_text()
    tree = ast.parse(text)
    forbidden = {"token_path", "token_path_for"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for n in node.names:
                assert n.name not in forbidden, (
                    f"backfill.py must not import {n.name} — per-user bearer is "
                    "out of scope for OTLP ingest (use --otlp-token)"
                )
        if isinstance(node, ast.Attribute):
            assert node.attr not in forbidden, (
                f"backfill.py references {node.attr} — forbidden per DESIGN §5"
            )
        if isinstance(node, ast.Name):
            assert node.id not in forbidden, (
                f"backfill.py references {node.id} — forbidden per DESIGN §5"
            )


def test_backfill_does_not_mention_per_user_token_string():
    text = BACKFILL.read_text()
    for forbidden in ("cc_agent.config.token_path", "from cc_agent.config import token_path"):
        assert forbidden not in text, (
            f"backfill.py must not reference {forbidden!r}"
        )
