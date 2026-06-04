"""GH #85 / CFO-INJ-01 — ClickHouse literal renderer must escape backslash
before quote-doubling, otherwise a trailing `\\` in operator input could
break out of the literal even with the quote-doubling.
"""

from __future__ import annotations

from cfo_web.ch_client import _render_literal


def test_backslash_doubled():
    assert _render_literal("a\\b") == "'a\\\\b'"


def test_single_quote_still_escaped():
    """Existing quote-doubling preserved alongside the new backslash escape."""
    assert _render_literal("o'reilly") == "'o''reilly'"


def test_trailing_backslash_does_not_escape_closing_quote():
    """The CFO-INJ-01 exploit shape: a trailing `\\` would have made the
    closing quote a literal in the rendered SQL, opening a break-out path.
    With both escapes applied, the value stays inside the literal."""
    rendered = _render_literal("payload\\")
    # The rendered string MUST end with a doubled-backslash + closing quote,
    # so the literal closes properly: …\\'.
    assert rendered.endswith("\\\\'")
    # And the value is wrapped in single quotes overall.
    assert rendered.startswith("'")


def test_combined_backslash_and_quote():
    """`\\'` (the SQL injection shape — escaped quote) must double both
    characters so the rendered literal contains four characters: \\\\''."""
    rendered = _render_literal("a\\'b")
    assert rendered == "'a\\\\''b'"


def test_int_unchanged():
    """Numeric values are not quoted; backslash logic doesn't apply."""
    assert _render_literal(42) == "42"


def test_none_renders_as_null():
    assert _render_literal(None) == "NULL"


def test_plain_string():
    """Sanity: a no-special-char string still gets the wrapping quotes."""
    assert _render_literal("plain") == "'plain'"
