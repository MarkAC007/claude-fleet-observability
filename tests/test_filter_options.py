"""/api/filters/options — distinct users + teams for the filter UI.

Admin: distinct users + teams across the fleet.
Member/viewer: just self (no broad surface).
"""

from __future__ import annotations

from cfo_web.panels.filter_options import filter_options
from cfo_web.scope import AuthCtx
from cfo_web.users import InMemoryUserStore


def _multi_store():
    s = InMemoryUserStore()
    s.insert(account_uuid="acc_A", email="alice@x", display_name="Alice", role="member")
    s.insert(account_uuid="acc_B", email="bob@x", display_name="Bob", role="member")
    s.insert(enduser_id="carol@x", email="carol@x", display_name="Carol", role="viewer")
    return s


def test_admin_lists_all_users(monkeypatch):
    store = _multi_store()
    teams_by_account_uuid = {"acc_A": "platform", "acc_B": "research"}
    teams_by_enduser_id = {"carol@x": "platform"}

    out = filter_options(
        ctx=AuthCtx(role="admin"),
        store=store,
        teams_by_account_uuid=teams_by_account_uuid,
        teams_by_enduser_id=teams_by_enduser_id,
    )
    user_ids = {u["key"] for u in out["users"]}
    assert user_ids == {"acc_A", "acc_B", "carol@x"}
    assert sorted(out["teams"]) == ["platform", "research"]


def test_admin_uses_list_users_not_private_rows():
    """Regression for #36: filter_options reached into the InMemory store's
    private `_rows` attribute, so on the Pg-backed stack the admin saw an
    empty dropdown even when users existed. Any store that implements the
    `list_users()` protocol method must work — the test asserts via a stub
    that exposes only `list_users`."""

    from dataclasses import dataclass

    @dataclass
    class _StubUser:
        account_uuid: str = ""
        enduser_id: str = ""
        display_name: str | None = None
        email: str | None = None

    class _StoreWithoutRows:
        """Implements the list_users protocol method only — no `_rows`."""

        def __init__(self, users):
            self._users = users

        def list_users(self):
            return list(self._users)

    store = _StoreWithoutRows(
        [
            _StubUser(account_uuid="acc_X", display_name="Xenia"),
            _StubUser(enduser_id="yuri@x", display_name="Yuri"),
        ]
    )
    out = filter_options(
        ctx=AuthCtx(role="admin"),
        store=store,
        teams_by_account_uuid={"acc_X": "platform"},
        teams_by_enduser_id={"yuri@x": "research"},
    )
    user_ids = {u["key"] for u in out["users"]}
    assert user_ids == {"acc_X", "yuri@x"}, (
        "filter_options must enumerate users via list_users(), not via private "
        "store._rows — see GH #36"
    )
    assert sorted(out["teams"]) == ["platform", "research"]


def test_member_sees_only_self():
    store = _multi_store()
    out = filter_options(
        ctx=AuthCtx(role="member", account_uuid="acc_A"),
        store=store,
        teams_by_account_uuid={"acc_A": "platform"},
        teams_by_enduser_id={},
    )
    assert len(out["users"]) == 1
    assert out["users"][0]["key"] == "acc_A"
    # Member sees only their own team.
    assert out["teams"] == ["platform"]


def test_viewer_with_enduser_id_sees_only_self():
    store = _multi_store()
    out = filter_options(
        ctx=AuthCtx(role="viewer", enduser_id="carol@x"),
        store=store,
        teams_by_account_uuid={},
        teams_by_enduser_id={"carol@x": "platform"},
    )
    assert len(out["users"]) == 1
    assert out["users"][0]["key"] == "carol@x"


def test_unlinked_member_sees_empty():
    store = _multi_store()
    out = filter_options(
        ctx=AuthCtx(role="member"),
        store=store,
        teams_by_account_uuid={},
        teams_by_enduser_id={},
    )
    assert out["users"] == []
    assert out["teams"] == []
