"""DESIGN §5 query scoping injector.

The contract (verbatim from the design):
  - admin → query is unchanged.
  - non-admin with an immutable telemetry-join key → filter on that key.
  - non-admin without a join key → see nothing (WHERE FALSE).

The join key is always the immutable telemetry identifier (account_uuid for
OAuth, the equivalent free-text id for non-OAuth). The mutable identifier
that is documented as DISPLAY ONLY is intentionally not consulted here —
structural assertions in tests/test_scope_to_user.py + tests/test_scope_filter.py
enforce this at the AST level.

M3 adds `scope_to_filter`, which is the same contract reified on FilterSpec
*before* any backend translates to SQL/PromQL. This makes the scope predicate
the first WHERE clause / first label selector mechanically — there is no
"did we remember to inject it?" failure mode.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cfo_web.filters import FilterSpec


@dataclass
class AuthCtx:
    role: str
    account_uuid: str | None = None
    enduser_id: str | None = None


def scope_to_user(query: str, ctx: AuthCtx) -> tuple[str, dict[str, str]]:
    """Inject the join-key WHERE clause per DESIGN §5.

    Returns the (possibly modified) SQL string + a params dict for psycopg.
    The :join_key bind name is namespaced so callers can keep their own
    parameter dicts without collision.
    """
    if ctx.role == "admin":
        return query, {}

    join_col, join_val = _resolve_join(ctx)
    if join_val is None:
        return _append_where(query, "FALSE"), {}

    return _append_where(query, f"{join_col} = :join_key"), {"join_key": join_val}


def _resolve_join(ctx: AuthCtx) -> tuple[str, str | None]:
    if ctx.account_uuid is not None:
        return "account_uuid", ctx.account_uuid
    if ctx.enduser_id is not None:
        return "enduser_id", ctx.enduser_id
    return "account_uuid", None


def _append_where(query: str, clause: str) -> str:
    if " WHERE " in query.upper():
        return f"{query} AND {clause}"
    return f"{query} WHERE {clause}"


def scope_to_filter(spec: "FilterSpec", ctx: AuthCtx) -> "FilterSpec":
    """Reify the §5 scope contract on a FilterSpec.

    admin → identity. non-admin → forced-scope to own immutable join key;
    cannot widen via incoming identity filters. non-admin without a link → deny.

    PR #3 team-filter interaction: when a non-admin applies `?team=foo`,
    parse_query has populated spec.account_uuids / spec.enduser_ids with
    the resolved members of that team. If the non-admin's own identity
    isn't in that resolved set, the membership-based intent ("I want to
    look at team foo") can't honestly be served — they'd otherwise see
    their own data, which would silently mislead them into thinking
    that's the team's data. Deny instead.
    """
    if ctx.role == "admin":
        return spec
    if spec.team_filter is not None:
        in_resolved_team = (
            ctx.account_uuid is not None
            and ctx.account_uuid in spec.account_uuids
        ) or (
            ctx.enduser_id is not None
            and ctx.enduser_id in spec.enduser_ids
        )
        if not in_resolved_team:
            spec.deny_all = True
            spec.account_uuids = []
            spec.enduser_ids = []
            return spec
        # In the team — narrow to own identity (the §5 contract still
        # applies; the operator only ever sees their own data).
        if ctx.account_uuid:
            spec.account_uuids = [ctx.account_uuid]
            spec.enduser_ids = []
        else:
            spec.enduser_ids = [ctx.enduser_id]
            spec.account_uuids = []
        return spec
    if ctx.account_uuid:
        spec.account_uuids = [ctx.account_uuid]
        spec.enduser_ids = []
        return spec
    if ctx.enduser_id:
        spec.enduser_ids = [ctx.enduser_id]
        spec.account_uuids = []
        return spec
    spec.deny_all = True
    spec.account_uuids = []
    spec.enduser_ids = []
    return spec
