"""Group claim → role mapping (configurable claim name, case-insensitive)."""

import pytest

from cfo_web.oidc import OidcConfig
from cfo_web.users import resolve_role


def _cfg(
    *,
    groups_claim: str = "groups",
    admin: list[str] | None = None,
    member: list[str] | None = None,
    viewer: list[str] | None = None,
) -> OidcConfig:
    return OidcConfig(
        issuer="x",
        client_id="x",
        client_secret="x",
        redirect_uri="x",
        groups_claim=groups_claim,
        role_admin_groups=admin or ["admins"],
        role_member_groups=member or ["members"],
        role_viewer_groups=viewer or ["viewers"],
    )


def test_admin_group_match():
    assert resolve_role({"groups": ["admins"]}, _cfg()) == "admin"


def test_member_group_match():
    assert resolve_role({"groups": ["members"]}, _cfg()) == "member"


def test_viewer_group_match():
    assert resolve_role({"groups": ["viewers"]}, _cfg()) == "viewer"


def test_no_match_defaults_to_member():
    assert resolve_role({"groups": ["nobody"]}, _cfg()) == "member"


def test_admin_wins_over_member_and_viewer():
    assert resolve_role({"groups": ["admins", "members", "viewers"]}, _cfg()) == "admin"


def test_member_wins_over_viewer_when_both_present():
    assert resolve_role({"groups": ["members", "viewers"]}, _cfg()) == "member"


def test_case_insensitive():
    assert resolve_role({"groups": ["ADMINS"]}, _cfg()) == "admin"
    assert resolve_role({"groups": ["Admins"]}, _cfg(admin=["admins"])) == "admin"


def test_configurable_claim_name():
    cfg = _cfg(groups_claim="roles", admin=["admins"])
    assert resolve_role({"roles": ["admins"], "groups": []}, cfg) == "admin"


def test_missing_claim_defaults_to_member():
    assert resolve_role({}, _cfg()) == "member"


def test_object_shaped_groups_supported():
    # Azure / Entra style: groups is a list of objects with `name` (or display).
    assert resolve_role({"groups": [{"name": "admins"}]}, _cfg()) == "admin"


@pytest.mark.parametrize(
    "groups, expected",
    [
        (["fleet-admins"], "admin"),
        (["some-other"], "member"),
        (["viewers"], "viewer"),
    ],
)
def test_alternate_admin_group_label(groups, expected):
    cfg = _cfg(admin=["admins", "fleet-admins"])
    assert resolve_role({"groups": groups}, cfg) == expected
