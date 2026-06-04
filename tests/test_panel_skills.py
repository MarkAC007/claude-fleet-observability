"""/api/skills/activity — per-skill invocation + cost + token aggregation."""

from __future__ import annotations

from cfo_web.ch_client import InMemoryChClient
from cfo_web.panels.skills import skills
from cfo_web.scope import AuthCtx
from cfo_web.users import InMemoryUserStore


def _store():
    s = InMemoryUserStore()
    s.insert(account_uuid="acc_M", email="m@x", role="admin")
    return s


def _ch_with(items_rows: list[dict], overall_n: int) -> InMemoryChClient:
    """Route the two CH queries the panel issues:
      1. the big CTE SELECT … FROM skill_acts → items rows
      2. SELECT uniqExact(LogAttributes['skill.name']) AS n → [{n: …}]
    """
    return InMemoryChClient(
        responses=[
            (lambda sql, _p: "WITH skill_acts" in sql, items_rows),
            (lambda sql, _p: "uniqExact" in sql, [{"n": overall_n}]),
        ]
    )


def test_returns_skills_sorted_by_invocations_desc():
    """The final SQL is a single big CTE; the InMemoryChClient just
    canned-responds to it, so this test verifies the panel's reshape
    of the row set, not the CH query itself."""
    items_rows = [
        {
            "skill": "Thinking",
            "trigger": "user-slash",
            "invocations": 5,
            "sessions": 2,
            "cost_usd": 1.25,
            "tokens": 12000,
        },
        {
            "skill": "GRCBriefing",
            "trigger": "user-slash",
            "invocations": 3,
            "sessions": 1,
            "cost_usd": 3.5,
            "tokens": 80000,
        },
        {
            "skill": "custom_skill",
            "trigger": "nested-skill",
            "invocations": 1,
            "sessions": 1,
            "cost_usd": 0.4,
            "tokens": 9000,
        },
    ]
    ch = _ch_with(items_rows, overall_n=3)
    out = skills(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        store=_store(),
    )
    assert out["shown"] == 3
    assert out["total_skills_overall"] == 3
    assert out["truncated"] is False
    assert [i["skill"] for i in out["items"]] == [
        "Thinking",
        "GRCBriefing",
        "custom_skill",
    ]
    top = out["items"][0]
    assert top["invocations"] == 5
    assert top["sessions"] == 2
    assert top["cost_usd"] == 1.25
    assert top["tokens"] == 12000
    assert "may over-attribute" in out["attribution_note"]


def test_truncated_flag_fires_when_overall_exceeds_shown():
    """If there are 80 distinct skills fleet-wide but the items list only
    has 12 distinct skill names, truncated=True."""
    items_rows = [
        {
            "skill": f"skill_{i}",
            "trigger": "user-slash",
            "invocations": 1,
            "sessions": 1,
            "cost_usd": 0,
            "tokens": 0,
        }
        for i in range(12)
    ]
    ch = _ch_with(items_rows, overall_n=80)
    out = skills(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        store=_store(),
    )
    assert out["total_skills_overall"] == 80
    assert out["truncated"] is True


def test_sql_uses_a_cte_with_skill_acts_and_prompt_totals():
    """Structural anti: the panel must use the two-stage CTE that avoids
    JOIN row blow-up. If a future refactor switches to a row-level join,
    this test catches it."""
    ch = InMemoryChClient(seed=[])
    skills(
        ctx=AuthCtx(role="admin"),
        params={"range": "30d"},
        ch=ch,
        store=_store(),
    )
    sql, params = ch.queries[0]
    assert "WITH skill_acts AS" in sql
    assert "prompt_totals AS" in sql
    assert "LEFT JOIN prompt_totals" in sql
    values = list(params.values())
    assert "claude_code.skill_activated" in values
    assert "claude_code.api_request" in values


def test_deny_all_returns_empty():
    ch = InMemoryChClient(seed=[{"skill": "should-be-ignored"}])
    out = skills(
        ctx=AuthCtx(role="member"),
        params={},
        ch=ch,
        store=_store(),
    )
    assert out == {
        "items": [],
        "total_skills_overall": 0,
        "attribution_note": "denied",
    }


def test_member_scope_emits_account_uuid_filter():
    ch = InMemoryChClient(seed=[])
    skills(
        ctx=AuthCtx(role="member", account_uuid="acc_M"),
        params={},
        ch=ch,
        store=_store(),
    )
    sql, params = ch.queries[0]
    assert any("scope_account_uuid" in k for k in params.keys())
    assert sql.count("account_uuid IN") >= 2


def test_empty_skill_names_filtered_out():
    ch = InMemoryChClient(seed=[])
    skills(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        store=_store(),
    )
    sql, _ = ch.queries[0]
    assert "sk.skill_name != ''" in sql
