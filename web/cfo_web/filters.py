"""M3 — query-time filter parsing per DESIGN §10.

The flow (do not skip steps):

  request query → parse_query(...) → FilterSpec
                                   → scope_to_filter(spec, ctx)  [cfo_web.scope]
                                   → ch_query.build(spec)        [cfo_web.ch_query]
                                   → prom_query.build(spec)      [cfo_web.prom_query]

Email is accepted as a *convenience* in `?user=`, resolved here via the users
table to `account_uuid` / `enduser_id`, then never threaded further. The
executed query MUST NOT reference email.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol


class _Resolver(Protocol):
    def find_by_email_normalized(self, norm: str) -> Any | None: ...
    # PR #3: team filter resolves through the admin-managed users.team
    # column to the set of users in that team. parse_query then forces
    # those identities into the scope predicate so the team filter works
    # without relying on the OTLP `team` resource attribute the client
    # may or may not have set.
    def list_by_team(self, team: str) -> list[Any]: ...


@dataclass
class FilterSpec:
    account_uuids: list[str] = field(default_factory=list)
    enduser_ids: list[str] = field(default_factory=list)
    # Legacy OTLP team resource-attr passthrough. Kept on the dataclass
    # for older callers but never set by parse_query — PR #3 migrated
    # the dashboard team filter to a Postgres `users.team` resolution.
    team: str | None = None
    # PR #3: when the operator applied a `?team=` filter that resolved
    # through users.team, this carries the team name. The resolved
    # account_uuids / enduser_ids live in the main identity lists, but
    # this flag lets scope_to_filter detect "team-scoping was intentional"
    # so a non-admin asking for a team they're not in gets deny_all
    # instead of silently falling back to their own data.
    team_filter: str | None = None
    app_entrypoint: str | None = None
    source: str | None = None
    # Host filter scopes panels to a single emitting host so an operator
    # can isolate one machine's telemetry. Maps to the OTLP
    # `host.name` resource attribute (ClickHouse) and the `host_name`
    # Prometheus label (collector promotes resource attrs to labels).
    host_name: str | None = None
    range_start: datetime | None = None
    range_end: datetime | None = None
    range_step: int | None = None
    deny_all: bool = False


_RANGE_TABLE = {
    "today": (timedelta(days=1), 300),
    "7d": (timedelta(days=7), 3600),
    "30d": (timedelta(days=30), 21600),
    "90d": (timedelta(days=90), 86400),
}


def parse_range(
    raw: str | None, *, now: datetime | None = None
) -> tuple[datetime, datetime, int]:
    """Map ?range=today|7d|30d|90d → (start, end, step_seconds).

    Unknown / missing values fall back to 30d (DESIGN §10).
    """
    end = now if now is not None else datetime.now(timezone.utc)
    delta, step = _RANGE_TABLE.get((raw or "30d").lower(), _RANGE_TABLE["30d"])
    return end - delta, end, step


def _resolve_one_identity(
    value: str, store: _Resolver
) -> tuple[str | None, str | None]:
    """Return (account_uuid, enduser_id) — exactly one is set, or both None."""
    if "@" in value:
        norm = value.strip().lower()
        row = store.find_by_email_normalized(norm)
        if row is None:
            return None, None
        if getattr(row, "account_uuid", None):
            return row.account_uuid, None
        if getattr(row, "enduser_id", None):
            return None, row.enduser_id
        return None, None
    # Raw identifier (account_uuid or other immutable id) passes through. We
    # don't try to distinguish account_uuid vs enduser_id heuristically — the
    # caller (or scope) treats it as account_uuid for filter intent.
    return value, None


def parse_query(
    params: dict[str, str], *, store: _Resolver, now: datetime | None = None
) -> FilterSpec:
    """Parse the §10 filter contract into a FilterSpec."""
    spec = FilterSpec()

    raw_users: list[str] = []
    if "user" in params and params["user"]:
        raw_users.append(params["user"])
    if "users" in params and params["users"]:
        raw_users.extend(p for p in params["users"].split(",") if p.strip())

    # Stage 1 — explicit `?user=` filter into per-side identity lists.
    user_account_uuids: list[str] = []
    user_enduser_ids: list[str] = []
    for raw in raw_users:
        acct, eu = _resolve_one_identity(raw.strip(), store)
        if acct:
            user_account_uuids.append(acct)
        if eu:
            user_enduser_ids.append(eu)

    # Stage 2 — `?team=` filter resolved through admin-managed users.team.
    team_account_uuids: list[str] = []
    team_enduser_ids: list[str] = []
    if (team := params.get("team")) is not None and team != "":
        spec.team_filter = team
        matching = store.list_by_team(team)
        if not matching:
            # No users tagged with this team. Without deny_all, the
            # request would silently fall back to the full-fleet query —
            # an operator who typed `team=` specifically to scope down
            # would be misled by data from the entire fleet.
            spec.deny_all = True
        else:
            for u in matching:
                acct = getattr(u, "account_uuid", None)
                eu = getattr(u, "enduser_id", None)
                if acct:
                    team_account_uuids.append(acct)
                elif eu:
                    team_enduser_ids.append(eu)
            # Every matching user is unlinked (no account_uuid AND no
            # enduser_id) — typically a placeholder row tagged in advance.
            if not team_account_uuids and not team_enduser_ids:
                spec.deny_all = True

    # Stage 3 — combine user + team identities into spec.
    #
    # When both filters are given, intersect (AND semantics): "show me
    # bob's data scoped to the engineering team", not "bob's data OR
    # engineering's data". Operators typing both filters almost always
    # mean AND; if they wanted OR they'd type each independently.
    #
    # When only one is given, use it directly.
    if spec.team_filter and (user_account_uuids or user_enduser_ids):
        spec.account_uuids = [
            a for a in user_account_uuids if a in team_account_uuids
        ]
        spec.enduser_ids = [
            e for e in user_enduser_ids if e in team_enduser_ids
        ]
        if not spec.account_uuids and not spec.enduser_ids:
            # Empty intersection means no users match both filters.
            spec.deny_all = True
    elif spec.team_filter:
        spec.account_uuids = team_account_uuids
        spec.enduser_ids = team_enduser_ids
    else:
        spec.account_uuids = user_account_uuids
        spec.enduser_ids = user_enduser_ids

    if (ae := params.get("app_entrypoint")) is not None and ae != "":
        spec.app_entrypoint = ae
    if (host := params.get("host")) is not None and host != "":
        spec.host_name = host
    if (src := params.get("source")) is not None and src != "":
        spec.source = src

    spec.range_start, spec.range_end, spec.range_step = parse_range(
        params.get("range"), now=now
    )

    return spec
