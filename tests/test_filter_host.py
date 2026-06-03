"""host_name filter end-to-end through parse_query → ch_query / prom_query."""

from __future__ import annotations

from cfo_web.ch_query import build as ch_build
from cfo_web.filters import parse_query
from cfo_web.prom_query import build as prom_build


class _Resolver:
    """No-op resolver for parse_query — host filter doesn't touch the
    identity-resolution path."""

    def find_by_email_normalized(self, _norm):
        return None


def test_parse_query_picks_up_host_param():
    spec = parse_query({"host": "mark-macbook-pro"}, store=_Resolver())
    assert spec.host_name == "mark-macbook-pro"


def test_parse_query_empty_host_is_none():
    # Empty string must NOT become a host filter — leaves it None.
    spec = parse_query({"host": ""}, store=_Resolver())
    assert spec.host_name is None


def test_ch_build_emits_host_clause_with_param():
    spec = parse_query({"host": "mark-macbook-pro"}, store=_Resolver())
    sql, params = ch_build(
        spec,
        "SELECT COUNT(*) AS n FROM cfo.claude_events",
        event_names=["tool_result"],
    )
    assert "resources['host.name'] = %(host_name)s" in sql
    assert params["host_name"] == "mark-macbook-pro"


def test_prom_build_appends_host_label_selector():
    spec = parse_query({"host": "mark-workstation"}, store=_Resolver())
    promql, _, _, _ = prom_build(spec, metric="token_usage")
    assert 'host_name="mark-workstation"' in promql


def test_no_host_no_clause():
    """Sanity: when host isn't set, no host-related clause appears."""
    spec = parse_query({}, store=_Resolver())
    sql, params = ch_build(
        spec,
        "SELECT COUNT(*) FROM cfo.claude_events",
        event_names=["tool_result"],
    )
    assert "host.name" not in sql
    assert "host_name" not in params
    promql, _, _, _ = prom_build(spec, metric="token_usage")
    assert "host_name" not in promql
