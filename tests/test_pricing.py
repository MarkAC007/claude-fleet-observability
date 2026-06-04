"""cfo_web.pricing — Anthropic list-price table."""

from __future__ import annotations

from cfo_web.pricing import lookup


def test_opus_4_7_is_post_2026_pricing():
    """Opus 4.7 dropped to $5 / $25 with $0.50 cache read in 2026.
    Validated against live event cost_usd field (back-solved on 2026-06-04)."""
    r = lookup("claude-opus-4-7")
    assert r is not None
    assert r.input == 5.0
    assert r.output == 25.0
    assert r.cache_read == 0.50
    assert r.cache_creation == 6.25


def test_opus_4_8_uses_same_new_pricing():
    r = lookup("claude-opus-4-8")
    assert r is not None
    assert r.input == 5.0
    assert r.output == 25.0


def test_opus_4_1_still_premium():
    """Earlier Opus 4.x kept the original $15/$75 list price."""
    r = lookup("claude-opus-4-1")
    assert r is not None
    assert r.input == 15.0
    assert r.output == 75.0


def test_opus_4_0_falls_back_to_family_rate():
    """No 4-0 specific entry → matches the `claude-opus-4` family fallback
    (premium rate). Documents the fallback behavior so a future maintainer
    can't accidentally collapse the new + old Opus pricing."""
    r = lookup("claude-opus-4-0-20250514")
    assert r is not None
    assert r.input == 15.0


def test_known_sonnet_returns_rates():
    r = lookup("claude-sonnet-4-6")
    assert r is not None
    assert r.input == 3.0
    assert r.output == 15.0


def test_known_haiku_returns_rates():
    r = lookup("claude-haiku-4-5-20251001")
    assert r is not None
    assert r.input == 1.0
    assert r.output == 5.0


def test_unknown_model_returns_none():
    assert lookup("claude-banana-9-9") is None
    assert lookup("gpt-4") is None


def test_empty_string_returns_none():
    assert lookup("") is None


def test_lookup_is_case_insensitive():
    """Some emitters upcase model names; the table must match either way."""
    assert lookup("CLAUDE-SONNET-4-6") is not None


def test_prefix_match_respects_version_boundary():
    """Codex review: `startswith` alone would let `claude-opus-49` (a
    hypothetical future family) silently inherit Opus 4 pricing. The
    boundary rule must require an exact match or a `-` separator."""
    # claude-opus-4 prefix must NOT match claude-opus-40-...
    assert lookup("claude-opus-40-something") is None
    # But it DOES match claude-opus-4-1 (proper version separator).
    assert lookup("claude-opus-4-1") is not None


def test_opus_4_7_output_is_5x_sonnet_output():
    """Operationally important check: the panel exists to surface this ratio.
    Opus 4.7 output is $25/Mtok vs Sonnet $15/Mtok → 5/3 ≈ 1.67×.
    (Pre-2026 Opus was 5× Sonnet; that's now true only for older Opus 4.1.)
    If somebody silently breaks the table by editing the Opus row to match
    Sonnet (or vice versa), this test catches it."""
    opus = lookup("claude-opus-4-7")
    sonnet = lookup("claude-sonnet-4-6")
    assert opus is not None and sonnet is not None
    assert round(opus.output / sonnet.output, 3) == round(25.0 / 15.0, 3)


def test_legacy_opus_output_is_5x_sonnet_output():
    """Pre-2026 Opus pricing (claude-opus-4-1) was a clean 5×."""
    opus = lookup("claude-opus-4-1")
    sonnet = lookup("claude-sonnet-4-6")
    assert opus is not None and sonnet is not None
    assert opus.output / sonnet.output == 5.0
