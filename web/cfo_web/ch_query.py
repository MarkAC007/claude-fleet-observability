"""ClickHouse SQL builder for the M3 panel read-path.

Translates a FilterSpec into a parameterized SQL string.

Hard contracts (enforced by tests/test_ch_query.py and test_scope_predicate_first.py):
  - For non-admin specs, the scope predicate (account_uuid IN (...) or
    enduser_id IN (...)) is the FIRST clause in the WHERE list. This is
    mechanical, not "remembered" — the build pass writes scope predicates
    first by construction.
  - `event_names` arguments are always the SHORT form (e.g. "tool_result");
    `build()` prepends "claude_code." so callers never construct the
    unprefixed literal that silently returns zero rows
    ([memory:pattern] M1 learning).
  - `spec.deny_all` short-circuits to `WHERE FALSE`.
  - Team attribution for the Claude Code surface uses the event
    `resources['team']` map (set by managed-settings.json per-group); the
    Cowork branch is handled in panel modules that JOIN against the
    `users` Postgres table (DESIGN §4 two paths).

Parameter binds use psycopg/clickhouse-connect-style `%(name)s` placeholders;
the bind name namespace is `scope_*` for forced-scope clauses and per-field
names otherwise.
"""

from __future__ import annotations

from typing import Any

from cfo_web.filters import FilterSpec

_PREFIX = "claude_code."


def _prefix(name: str) -> str:
    if name.startswith(_PREFIX):
        return name
    return _PREFIX + name


def build(
    spec: FilterSpec,
    base_sql: str,
    *,
    event_names: list[str],
) -> tuple[str, dict[str, Any]]:
    """Append WHERE clauses to `base_sql`. Returns (sql, params).

    Order of clauses (left to right) is fixed:
      1. scope predicate (account_uuid or enduser_id) — non-admin only.
      2. range window
      3. event_name IN (...)
      4. team (Claude Code surface event resource-attr path)
      5. app_entrypoint
      6. source (workspace.host_paths presence)
    """
    if spec.deny_all:
        return f"{base_sql} WHERE FALSE", {}

    clauses: list[str] = []
    params: dict[str, Any] = {}

    # 1. Scope predicate (first).
    #
    # Both identity types can be populated at once when the team filter
    # resolves to a mix of OAuth (account_uuid) and non-OAuth (enduser_id)
    # users — typical for an enterprise team that has both human laptops
    # signed in via OIDC and CI bots reporting under a stable enduser_id.
    # The old `if/elif` silently dropped the non-OAuth side; OR-combine
    # them so neither identity type leaks past the scope.
    account_clause: str | None = None
    enduser_clause: str | None = None
    if spec.account_uuids:
        names = []
        for i, v in enumerate(spec.account_uuids):
            key = f"scope_account_uuid_{i}"
            params[key] = v
            names.append(f"%({key})s")
        account_clause = f"account_uuid IN ({', '.join(names)})"
    if spec.enduser_ids:
        names = []
        for i, v in enumerate(spec.enduser_ids):
            key = f"scope_enduser_id_{i}"
            params[key] = v
            names.append(f"%({key})s")
        enduser_clause = f"enduser_id IN ({', '.join(names)})"
    if account_clause and enduser_clause:
        clauses.append(f"({account_clause} OR {enduser_clause})")
    elif account_clause:
        clauses.append(account_clause)
    elif enduser_clause:
        clauses.append(enduser_clause)

    # 2. Range window — always present when range is set.
    if spec.range_start is not None and spec.range_end is not None:
        clauses.append("Timestamp >= %(range_start)s AND Timestamp < %(range_end)s")
        params["range_start"] = spec.range_start
        params["range_end"] = spec.range_end

    # 3. event_name IN (...) — prefix the short form.
    if event_names:
        en_keys = []
        for i, raw in enumerate(event_names):
            key = f"event_name_{i}"
            params[key] = _prefix(raw)
            en_keys.append(f"%({key})s")
        clauses.append(f"event_name IN ({', '.join(en_keys)})")

    # 4. Team (Claude Code surface).
    if spec.team is not None:
        clauses.append("resources['team'] = %(team)s")
        params["team"] = spec.team

    # 5. app_entrypoint.
    if spec.app_entrypoint is not None:
        clauses.append("app_entrypoint = %(app_entrypoint)s")
        params["app_entrypoint"] = spec.app_entrypoint

    # 6. source — claude_code | claude_desktop_cowork (workspace.host_paths presence).
    if spec.source is not None:
        if spec.source == "claude_desktop_cowork":
            clauses.append("resources['workspace.host_paths'] != ''")
        else:
            # claude_code (default) — workspace.host_paths missing/empty
            clauses.append(
                "(resources['workspace.host_paths'] = '' "
                "OR resources['workspace.host_paths'] IS NULL)"
            )

    # 7. host_name — OTLP `host.name` resource attribute.
    if spec.host_name is not None:
        clauses.append("resources['host.name'] = %(host_name)s")
        params["host_name"] = spec.host_name

    if not clauses:
        return base_sql, params
    return f"{base_sql} WHERE " + " AND ".join(clauses), params
