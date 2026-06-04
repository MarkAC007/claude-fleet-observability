"""/api/filters/options — distinct users + teams.

Admin: every linked user + every distinct team.
Member/viewer: just the requester's own row + their own team.
"""

from __future__ import annotations

from cfo_web.scope import AuthCtx
from cfo_web.users import UserStore


def filter_options(
    ctx: AuthCtx,
    *,
    store: UserStore,
    teams_by_account_uuid: dict[str, str],
    teams_by_enduser_id: dict[str, str],
) -> dict:
    if ctx.role != "admin":
        if ctx.account_uuid:
            team = teams_by_account_uuid.get(ctx.account_uuid)
            return {
                "users": [
                    {
                        "key": ctx.account_uuid,
                        "label": ctx.account_uuid,
                        "kind": "account_uuid",
                    }
                ],
                "teams": [team] if team else [],
            }
        if ctx.enduser_id:
            team = teams_by_enduser_id.get(ctx.enduser_id)
            return {
                "users": [
                    {
                        "key": ctx.enduser_id,
                        "label": ctx.enduser_id,
                        "kind": "enduser_id",
                    }
                ],
                "teams": [team] if team else [],
            }
        return {"users": [], "teams": []}

    users: list[dict] = []
    teams: set[str] = set()
    # Both InMemoryUserStore and PgUserStore expose list_users() — reach via
    # the protocol method, not the private _rows attribute (the previous
    # implementation worked only on the in-memory impl, so on the Pg-backed
    # stack the admin saw a permanently empty filter dropdown — GH #36).
    for row in store.list_users():
        if row.account_uuid:
            label = row.display_name or row.account_uuid
            users.append(
                {"key": row.account_uuid, "label": label, "kind": "account_uuid"}
            )
            team = teams_by_account_uuid.get(row.account_uuid)
            if team:
                teams.add(team)
        elif row.enduser_id:
            label = row.display_name or row.enduser_id
            users.append({"key": row.enduser_id, "label": label, "kind": "enduser_id"})
            team = teams_by_enduser_id.get(row.enduser_id)
            if team:
                teams.add(team)
    return {"users": users, "teams": sorted(teams)}
