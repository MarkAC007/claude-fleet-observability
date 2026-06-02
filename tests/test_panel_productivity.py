"""/api/productivity — commit / pull_request / lines_of_code from Prometheus."""

from __future__ import annotations

from cfo_web.ch_client import InMemoryChClient
from cfo_web.panels.productivity import productivity
from cfo_web.prom_client import InMemoryPromClient
from cfo_web.scope import AuthCtx
from cfo_web.users import InMemoryUserStore


def _store():
    s = InMemoryUserStore()
    s.insert(account_uuid="acc_M", email="m@x", role="member")
    return s


def _series(value: float) -> list[dict]:
    return [{"metric": {}, "values": [["0", str(value)]]}]


def test_admin_sums_multi_metric():
    prom = InMemoryPromClient(
        responses=[
            ("commit_count", _series(42)),
            ("pull_request_count", _series(7)),
            ("lines_of_code", _series(1234)),
        ]
    )
    out = productivity(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=InMemoryChClient(),
        prom=prom,
        store=_store(),
    )
    assert out["commits"] == 42
    assert out["pull_requests"] == 7
    assert out["lines_of_code"] == 1234


def test_member_promql_scopes_each_metric():
    prom = InMemoryPromClient(
        responses=[
            ("commit_count", []),
            ("pull_request_count", []),
            ("lines_of_code", []),
        ]
    )
    productivity(
        ctx=AuthCtx(role="member", account_uuid="acc_M"),
        params={},
        ch=InMemoryChClient(),
        prom=prom,
        store=_store(),
    )
    # All three PromQL queries should have the scope label first.
    assert len(prom.queries) == 3
    for promql, *_ in prom.queries:
        lbrace = promql.index("{")
        rbrace = promql.index("}")
        first = promql[lbrace + 1 : rbrace].split(",")[0].strip()
        assert 'user_account_uuid="acc_M"' == first or first.startswith(
            'user_account_uuid="acc_M"'
        )
