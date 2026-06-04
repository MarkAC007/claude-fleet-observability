"""ClickHouse read-client wrapper.

Two impls:
  - `InMemoryChClient` — list-of-dicts seed, used by panel unit tests so they
    can run in-process without testcontainers.
  - `HttpChClient` — thin httpx wrapper over the ClickHouse HTTP API
    (port 8123). Used in production. Stdlib + httpx (already shipped); no
    extra dep on `clickhouse-connect`. JSON output format is the contract.

The Protocol surfaces `execute(sql, params)` returning a list[dict]. Panel
modules consume that shape directly.
"""

from __future__ import annotations

import os
from typing import Any, Protocol


class ChClient(Protocol):
    def execute(self, sql: str, params: dict[str, Any] | None = None) -> list[dict]: ...


class InMemoryChClient:
    """Test-only client.

    Behaviour: `execute()` returns the canned `responses` dict keyed by a
    matcher function: each (predicate, rows) entry's predicate is called with
    (sql, params); the first matching predicate's rows are returned. Falls
    back to the seed when nothing matches — so a simple seed-only setup works.
    """

    def __init__(
        self,
        *,
        seed: list[dict] | None = None,
        responses: list[tuple[Any, list[dict]]] | None = None,
    ) -> None:
        self.seed = list(seed or [])
        self.responses = list(responses or [])
        self.queries: list[tuple[str, dict[str, Any]]] = []

    def execute(self, sql: str, params: dict[str, Any] | None = None) -> list[dict]:
        self.queries.append((sql, dict(params or {})))
        for pred, rows in self.responses:
            if callable(pred):
                if pred(sql, params or {}):
                    return list(rows)
            elif isinstance(pred, str):
                if pred in sql or any(pred in str(v) for v in (params or {}).values()):
                    return list(rows)
        return list(self.seed)


class HttpChClient:
    """Real ClickHouse client via the HTTP interface.

    Used in container; reads `CFO_CH_URL` (default
    `http://clickhouse:8123/?database=cfo`) and basic auth from `CFO_CH_USER` /
    `CFO_CH_PASSWORD`.
    """

    def __init__(self, *, url: str | None = None, auth: tuple[str, str] | None = None):
        self.url = url or os.environ.get(
            "CFO_CH_URL", "http://clickhouse:8123/?database=cfo"
        )
        if auth is None:
            user = os.environ.get("CFO_CH_USER", "cfo")
            pw = os.environ.get("CFO_CH_PASSWORD", "cfo")
            auth = (user, pw)
        self.auth = auth

    def execute(self, sql: str, params: dict[str, Any] | None = None) -> list[dict]:
        import httpx

        # ClickHouse HTTP bind syntax: pass params via query string with
        # `param_<name>=<value>` per binding. The SQL must use `{name:Type}`
        # placeholders, but our builder emits psycopg `%(name)s` style.
        # For M3 we substitute the placeholders client-side at execute time —
        # safe because every value originates from FilterSpec (typed
        # dataclass), never untrusted strings, and the builder uses fixed
        # column/table names.
        formatted = _format_psycopg_params(sql, params or {})
        with httpx.Client(timeout=10.0) as client:
            r = client.post(
                self.url,
                content=formatted + " FORMAT JSONEachRow",
                auth=self.auth,
            )
            r.raise_for_status()
            text = r.text.strip()
            if not text:
                return []
            import json

            return [json.loads(line) for line in text.splitlines() if line.strip()]


def _format_psycopg_params(sql: str, params: dict[str, Any]) -> str:
    """Inline `%(name)s` placeholders with quoted values.

    Used only by the real HttpChClient. Inputs come from FilterSpec which is a
    typed dataclass — there's no untrusted-string path here. Datetimes are
    rendered ISO-8601 in UTC; strings are single-quoted with single-quote
    escaping; lists never reach this layer (the builder expands them into
    multiple binds).
    """
    out = sql
    for k, v in params.items():
        marker = f"%({k})s"
        rendered = _render_literal(v)
        out = out.replace(marker, rendered)
    return out


def _render_literal(v: Any) -> str:
    import datetime as _dt

    if isinstance(v, _dt.datetime):
        return "'" + v.astimezone(_dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S") + "'"
    if isinstance(v, (int, float)):
        return str(v)
    if v is None:
        return "NULL"
    # GH #85 / CFO-INJ-01: escape backslash BEFORE quote-doubling. In
    # ClickHouse a backslash is an escape character, so `\'` inside a
    # single-quoted literal is a *single* quote — a trailing `\` in the
    # operator input would otherwise break out of the literal even with
    # the quote-doubling below. Backslash first; quote second. Matches the
    # discipline in prom_query._quote.
    s = str(v).replace("\\", "\\\\").replace("'", "''")
    return f"'{s}'"
