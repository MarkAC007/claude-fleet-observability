"""M10 step 8 — synthetic spans fixture sanity checks.

The fixture ships as a load-bearing reference for what claude_code spans
ACTUALLY look like (DESIGN §4 hierarchy, REFERENCES §1 attributes). Future
collector/Tempo/web tests load it instead of inventing ad-hoc shapes.

This test pins the structural contract:
  * root span name == claude_code.interaction
  * every child span name in {claude_code.llm_request, .tool, .hook}
  * every span carries the SAME session.id (the trace<->event join key)
  * every child's parent_span_id points at the root's span_id
  * fixture is valid JSON
"""

from __future__ import annotations

import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "synthetic_spans.json"

ALLOWED_CHILD_NAMES = {
    "claude_code.llm_request",
    "claude_code.tool",
    "claude_code.hook",
}


def _load() -> dict:
    assert FIXTURE.exists(), f"synthetic spans fixture missing at {FIXTURE}"
    return json.loads(FIXTURE.read_text())


def _spans(payload: dict) -> list[dict]:
    return payload["spans"]


def test_fixture_parses_as_json() -> None:
    _load()  # raises on parse error


def test_root_span_is_claude_code_interaction() -> None:
    spans = _spans(_load())
    roots = [s for s in spans if not s.get("parent_span_id")]
    assert len(roots) == 1, f"fixture must declare exactly one root span; got {len(roots)}"
    assert roots[0]["name"] == "claude_code.interaction", (
        f"root span must be claude_code.interaction per DESIGN §4; "
        f"got {roots[0]['name']!r}"
    )


def test_every_child_name_is_in_allowed_set() -> None:
    spans = _spans(_load())
    children = [s for s in spans if s.get("parent_span_id")]
    assert children, "fixture must declare at least one child span"
    for child in children:
        assert child["name"] in ALLOWED_CHILD_NAMES, (
            f"child span name {child['name']!r} not in §4 allowed set "
            f"{ALLOWED_CHILD_NAMES}"
        )


def test_all_three_child_kinds_present() -> None:
    """Fixture must exercise all three §4 child kinds — that's what makes it
    a useful reference for tests across the stack."""
    spans = _spans(_load())
    child_names = {s["name"] for s in spans if s.get("parent_span_id")}
    assert child_names == ALLOWED_CHILD_NAMES, (
        f"fixture must cover all three child kinds {ALLOWED_CHILD_NAMES}; "
        f"got {child_names}"
    )


def test_every_span_has_same_session_id() -> None:
    """session.id is the trace<->event join key — every span on the trace
    must carry the same value."""
    spans = _spans(_load())
    session_ids = {
        s["attributes"]["session.id"]
        for s in spans
    }
    assert len(session_ids) == 1, (
        f"all spans must share one session.id; got {session_ids}"
    )
    # Non-empty + plausible
    sid = next(iter(session_ids))
    assert sid, "session.id must not be empty"


def test_children_parent_span_id_matches_root() -> None:
    spans = _spans(_load())
    roots = [s for s in spans if not s.get("parent_span_id")]
    root = roots[0]
    root_span_id = root["span_id"]
    for child in (s for s in spans if s.get("parent_span_id")):
        assert child["parent_span_id"] == root_span_id, (
            f"child {child['name']!r} parent_span_id {child['parent_span_id']!r} "
            f"does not match root span_id {root_span_id!r}"
        )


def test_root_has_user_account_uuid_attribute() -> None:
    """Per REFERENCES §1, traces carry the same identity attributes as events.
    account_uuid is the immutable OAuth join key — pin it on the root."""
    spans = _spans(_load())
    root = next(s for s in spans if not s.get("parent_span_id"))
    assert "user.account_uuid" in root["attributes"], (
        f"root span must carry user.account_uuid (the immutable join key); "
        f"got attrs={list(root['attributes'])}"
    )
