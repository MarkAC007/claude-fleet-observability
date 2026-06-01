"""M3 stub — the cfo_web.filters module must be importable.

This is step 1 of M3 (multi-user dashboard). Subsequent steps grow filters.py
into the FilterSpec dataclass + email-to-join-key resolver.
"""


def test_filters_module_is_importable():
    import cfo_web.filters  # noqa: F401


def test_filters_module_exposes_parse_query():
    from cfo_web import filters

    assert hasattr(filters, "parse_query")
