"""Anthropic Claude model pricing in $ per 1M tokens, by token class.

Used by the Models panel to render per-row rate columns so the operator
can answer "Opus is N× the rate of Sonnet on output" at a glance, without
hunting through pricing pages.

The OTLP `cost_usd` Claude Code emits already uses these list rates
under the hood, so the rates here match what produced the observed
spend in the events table — they're not a parallel computation. The
rates in this table were validated against live event data on
2026-06-04: total observed cost matched the per-class rate × token
counts to within rounding for every model in the fleet.

Update cadence: Anthropic adjusts public list pricing roughly twice a
year; refresh this table when pricing.anthropic.com changes.

Source: https://docs.anthropic.com/en/docs/about-claude/pricing
Last reviewed: 2026-06-04.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Rates:
    """Per-1M-token rates in USD, list price."""

    input: float
    output: float
    cache_read: float
    cache_creation: float


# Pricing notes:
#
# * Opus 4.7+ dropped substantially vs. Opus 4.0–4.1 ($15/$75 → $5/$25 with
#   cache read $1.50 → $0.50 and cache create $18.75 → $6.25). The more
#   specific `claude-opus-4-7` / `claude-opus-4-8` entries below ensure the
#   new prices apply; older Opus 4.x deployments still fall back to the
#   `claude-opus-4` family rates.
# * Sonnet 4.x and Haiku 4.5 are unchanged from earlier 4.x.
#
# Keys are prefixes; the longest matching prefix wins. Matching is
# boundary-aware (see `lookup`): `claude-opus-4` matches `claude-opus-4-1`
# but does NOT match a hypothetical `claude-opus-40`.
_PRICING: dict[str, Rates] = {
    # Current-generation Opus (post-2026 pricing drop).
    "claude-opus-4-7": Rates(
        input=5.0, output=25.0, cache_read=0.50, cache_creation=6.25
    ),
    "claude-opus-4-8": Rates(
        input=5.0, output=25.0, cache_read=0.50, cache_creation=6.25
    ),
    # Earlier Opus 4.x (4.0, 4.1, 4.5) on the original premium rate.
    "claude-opus-4": Rates(
        input=15.0, output=75.0, cache_read=1.50, cache_creation=18.75
    ),
    # Sonnet + Haiku 4.x.
    "claude-sonnet-4": Rates(
        input=3.0, output=15.0, cache_read=0.30, cache_creation=3.75
    ),
    "claude-haiku-4": Rates(
        input=1.0, output=5.0, cache_read=0.10, cache_creation=1.25
    ),
}


def lookup(model_name: str) -> Rates | None:
    """Return list-price rates for the model, or None if not in the table.

    Matching: longest matching prefix wins. A prefix matches when the
    model name equals it exactly OR continues with a `-` separator —
    so `claude-opus-4` matches `claude-opus-4-1-20250514` but not the
    hypothetical `claude-opus-40`. Empty / unknown returns None so the
    panel can render "—" rather than fabricating numbers.
    """
    if not model_name:
        return None
    needle = model_name.lower()
    best: tuple[int, Rates] | None = None
    for prefix, rates in _PRICING.items():
        is_match = needle == prefix or needle.startswith(prefix + "-")
        if is_match and (best is None or len(prefix) > best[0]):
            best = (len(prefix), rates)
    return best[1] if best else None
