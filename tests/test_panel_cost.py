"""/api/cost panel — surfaces claude_code_cost_usage_USD_total."""

from __future__ import annotations

from cfo_web.panels.cost import cost
from cfo_web.prom_client import InMemoryPromClient
from cfo_web.scope import AuthCtx
from cfo_web.users import InMemoryUserStore


def _store():
    s = InMemoryUserStore()
    s.insert(account_uuid="acc_M", email="m@x", role="admin")
    return s


def _prom_with(series: list[dict]) -> InMemoryPromClient:
    # Match the cost_usage promql substring; the InMemory client routes by it.
    return InMemoryPromClient(responses=[("cost_usage_USD_total", series)])


def test_total_sums_last_bucket_per_series():
    series = [
        {
            "metric": {"user_account_uuid": "acc_A"},
            "values": [["0", "1.50"], ["1", "2.00"]],
        },
        {
            "metric": {"user_account_uuid": "acc_B"},
            "values": [["0", "0.10"], ["1", "0.40"]],
        },
    ]
    out = cost(
        ctx=AuthCtx(role="admin"),
        params={},
        prom=_prom_with(series),
        store=_store(),
    )
    # Last buckets: 2.00 + 0.40 = 2.4
    assert out["total_usd"] == 2.4


def test_daily_buckets_sum_across_series():
    series = [
        {
            "metric": {"user_account_uuid": "acc_A"},
            "values": [["10", "1.0"], ["20", "2.0"]],
        },
        {
            "metric": {"user_account_uuid": "acc_B"},
            "values": [["10", "0.5"], ["20", "1.5"]],
        },
    ]
    out = cost(
        ctx=AuthCtx(role="admin"),
        params={},
        prom=_prom_with(series),
        store=_store(),
    )
    by_ts = {d["ts"]: d["usd"] for d in out["daily"]}
    assert by_ts["10"] == 1.5
    assert by_ts["20"] == 3.5


def test_top_users_admin_sees_all():
    series = [
        {"metric": {"user_account_uuid": "acc_A"}, "values": [["0", "5.0"]]},
        {"metric": {"user_account_uuid": "acc_B"}, "values": [["0", "10.0"]]},
        {"metric": {"enduser_id": "carol@x"}, "values": [["0", "2.0"]]},
    ]
    out = cost(
        ctx=AuthCtx(role="admin"),
        params={},
        prom=_prom_with(series),
        store=_store(),
    )
    keys = {row["user"] for row in out["top_users"]}
    assert keys == {"acc_A", "acc_B", "carol@x"}
    # Sorted descending by usd.
    assert out["top_users"][0]["user"] == "acc_B"
    assert out["top_users"][0]["usd"] == 10.0


def test_top_users_empty_for_non_admin():
    series = [
        {"metric": {"user_account_uuid": "acc_M"}, "values": [["0", "1.0"]]},
    ]
    out = cost(
        ctx=AuthCtx(role="member", account_uuid="acc_M"),
        params={},
        prom=_prom_with(series),
        store=_store(),
    )
    # Member scope: total surfaces; top_users intentionally suppressed.
    assert out["total_usd"] == 1.0
    assert out["top_users"] == []


def test_deny_all_returns_zeros():
    out = cost(
        ctx=AuthCtx(role="member", account_uuid=""),
        params={},
        prom=_prom_with([]),
        store=_store(),
    )
    assert out == {
        "total_usd": 0.0,
        "daily": [],
        "top_users": [],
        "scope": "denied",
    }
