"""DESIGN §5 query scoping injector.

The contract (verbatim from the design):
  - admin → query is unchanged.
  - non-admin with an immutable telemetry-join key → filter on that key.
  - non-admin without a join key → see nothing (WHERE FALSE).

The join key is always the immutable telemetry identifier (account_uuid for
OAuth, the equivalent free-text id for non-OAuth). The mutable identifier
that is documented as DISPLAY ONLY is intentionally not consulted here —
structural assertions in tests/test_scope_to_user.py enforce this at the AST
level.
"""

from __future__ import annotations

from dataclasses import dataclass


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
