"""Caddyfile invariants — listens on :7780, proxies OTLP-HTTP to collector, /healthz=200, no TLS in M1."""

import re
from pathlib import Path

CADDY = Path(__file__).resolve().parent.parent / "Caddyfile"


def _text():
    return CADDY.read_text()


def test_listens_on_7780():
    assert re.search(r":7780\s*\{", _text()), (
        "Caddyfile must declare a `:7780 {` site block"
    )


def test_proxies_otlp_to_collector_4318():
    """OTLP paths reach the collector. Allow both top-level `reverse_proxy /v1/logs*`
    and `handle /v1/*  { reverse_proxy otel-collector:4318 }` forms — M2 moved to
    the second so handle's mutual-exclusion bypasses forward_auth."""
    text = _text()
    has_handle_block = re.search(
        r"handle\s+/v1/\*?\s*\{[^}]*reverse_proxy\s+otel-collector:4318",
        text,
        re.DOTALL,
    )
    has_topflat_logs = re.search(
        r"reverse_proxy\s+/v1/logs\*?\s+otel-collector:4318", text
    )
    assert has_handle_block or has_topflat_logs, (
        "Caddy must route /v1/* (logs/metrics/traces) to otel-collector:4318"
    )


def test_healthz_returns_200():
    """Allow either `respond /healthz 200` top-level OR
    `handle /healthz { ... respond <body|status> 200 }`."""
    text = _text()
    flat = re.search(r"respond\s+/healthz\s+200", text)
    blocky = re.search(
        r"handle\s+/healthz\s*\{[^}]*respond\s+[^\n]*\b200\b", text, re.DOTALL
    )
    assert flat or blocky, (
        "Caddyfile must answer /healthz with 200 so runs_end_to_end has a probe"
    )


def test_healthz_returns_json_body():
    """Regression for #33: the probe used to respond with an empty body.
    Operators expect a typed JSON status payload (so the response can be
    parsed and asserted against, not just status-code-checked)."""
    text = _text()
    block = re.search(r"handle\s+/healthz\s*\{([^}]*)\}", text, re.DOTALL)
    assert block is not None, "no handle /healthz block in Caddyfile"
    body = block.group(1)
    assert "application/json" in body, (
        "Caddyfile /healthz handler must set Content-Type to application/json (#33)"
    )
    assert re.search(r'"status"\s*:\s*"ok"', body), (
        "Caddyfile /healthz handler must respond with a JSON status payload (#33)"
    )


def test_forward_auth_block_targets_web_auth_forward():
    """M2: every non-/healthz, non-/v1/*, non-/auth/* request goes through
    forward_auth against web:8000/auth/forward."""
    text = _text()
    assert re.search(r"forward_auth\s+web:8000\b", text), (
        "Caddyfile must wire forward_auth to web:8000"
    )
    assert re.search(r"uri\s+/auth/forward", text), (
        "forward_auth block must `uri /auth/forward`"
    )


def test_request_header_strip_runs_before_forward_auth():
    """Regression: inside `handle {}`, Caddy's default directive order
    puts `request_header` AFTER `forward_auth`, which means a strip on
    X-Auth-* would delete the headers forward_auth had just set —
    silently breaking auth. The defensive strip MUST live inside a
    `route {}` block so directives execute in source order, AND the
    strip MUST appear before the forward_auth in source."""
    # Strip comments before matching so a `forward_auth` mention inside
    # a docstring doesn't shadow the live directive.
    text = "\n".join(ln.split("#", 1)[0] for ln in _text().splitlines())
    block = re.search(r"route\s*\{(.*?forward_auth.*?)\}", text, re.DOTALL)
    assert block, (
        "Catch-all handler must wrap its directives in `route {}` "
        "so source order overrides Caddy's default directive order; "
        "see GH #76 follow-up"
    )
    body = block.group(1)
    strip_pos = body.find("request_header -X-Auth-Role")
    forward_pos = body.find("forward_auth")
    assert strip_pos != -1, "must strip X-Auth-Role before forward_auth"
    assert strip_pos < forward_pos, (
        "X-Auth-Role strip must appear BEFORE forward_auth in source "
        "(else it deletes the header forward_auth sets)"
    )


def test_forward_auth_copies_auth_headers():
    """X-Auth-* headers Caddy lifts from /auth/forward into the upstream."""
    # Strip comments so a `copy_headers` mention inside a comment block
    # doesn't shadow the live directive.
    text = "\n".join(ln.split("#", 1)[0] for ln in _text().splitlines())
    m = re.search(r"copy_headers\s+([^\n}]+)", text)
    assert m, "forward_auth must `copy_headers …`"
    listed = m.group(1)
    for h in (
        "X-Auth-User-Id",
        "X-Auth-Role",
        "X-Auth-Account-Uuid",
        "X-Auth-Enduser-Id",
    ):
        assert h in listed, f"copy_headers missing {h}; got: {listed}"


def test_auth_paths_bypass_forward_auth():
    """/auth/* must NOT loop through forward_auth (would be infinite)."""
    text = _text()
    assert re.search(
        r"handle\s+/auth/\*\s*\{[^}]*reverse_proxy\s+web:8000",
        text,
        re.DOTALL,
    ), (
        "Caddyfile must `handle /auth/* { reverse_proxy web:8000 }` to bypass forward_auth"
    )


def test_otlp_paths_not_behind_forward_auth():
    """The /v1/* OTLP receiver paths stay unauthenticated (org-shared bearer
    in OTLP headers is the auth surface there, NOT the dashboard OIDC)."""
    text = _text()
    # Strip comments so we only inspect live directives.
    live = "\n".join(ln.split("#", 1)[0] for ln in text.splitlines())
    # forward_auth must not appear inside a `handle /v1/...` block.
    bad = re.search(r"handle\s+/v1/[^\{]*\{[^}]*forward_auth", live, re.DOTALL)
    assert not bad, "OTLP /v1/* paths must not be behind forward_auth"
    # The /v1/* routing must still exist — either as a top-level matcher or
    # as a `handle /v1/*` block. (M2 moved to the second form so the handle's
    # mutual-exclusion semantics bypass the catch-all forward_auth handler.)
    handle_v1 = re.search(
        r"handle\s+/v1/\*?\s*\{[^}]*reverse_proxy\s+otel-collector", live, re.DOTALL
    )
    flat_v1 = re.search(r"reverse_proxy\s+/v1/", live)
    assert handle_v1 or flat_v1, "OTLP /v1/* must still be routed to otel-collector"


def test_no_tls_directives_in_m1():
    text = _text()
    # M1 is plain HTTP (Anti: in the plan). Specifically forbid `tls`, `acme_*`,
    # and `auto_https` enable. Allow `auto_https off` since that's a disable.
    stripped = "\n".join(ln.split("#", 1)[0] for ln in text.splitlines())
    assert not re.search(r"^\s*tls\b", stripped, re.MULTILINE), (
        "M1 must NOT terminate TLS"
    )
    assert not re.search(r"\bacme_[a-z_]+\b", stripped), "M1 must NOT configure ACME"
